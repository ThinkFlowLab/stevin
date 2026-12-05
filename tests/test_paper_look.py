"""paper.look: the image of a page of an attached paper goes to the model itself, after the tool's result, so that what a
text reading loses (a figure read as its caption) can be seen; offered only with page images and a sandbox to render
them, and never to a model that reads text only (doc/spec/5-agents/papers.md)."""

import asyncio
import json

import pytest

from agents.context import set_page_papers, set_page_render
from agents.prompts import page_tools_block
from agents.tools import Tool, paper_tools, run_with_tools
from agents.views import Out

PHOTO = {"id": "pa-1000-aa", "ref": "r1", "state": "ready", "name": "map.jpg", "format": "jpg"}
PDF = {"id": "pa-1000-bb", "ref": "r2", "state": "ready", "name": "paper.pdf", "format": "pdf"}
HTML = {"id": "pa-1000-cc", "ref": "r3", "state": "ready", "name": "notes.html", "format": "html"}


class Resp:
    def __init__(self, status, body):
        self.status, self.body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def json(self):
        return self.body

    async def read(self):
        return self.body


class Session:
    def __init__(self):
        self.asked = []

    def get(self, url, params=None):
        self.asked.append((url, dict(params or {})))
        if url.endswith("/at"):
            at = (params or {}).get("at", "")
            return Resp(200, {"ref": url.split("/")[-2], "at": at, "page": 3 if "Lemma" in at else 1, "text": "[Figure: Fig. 1.]"})
        if url.endswith("/file"):
            return Resp(200, b"the file")
        return Resp(404, {"error": "no"})


class Bus:
    http, board, page = "http://server", "b", "1"

    def __init__(self):
        self.session = Session()


@pytest.fixture
def page():
    yield
    set_page_papers([])
    set_page_render(None)


def names(tools):
    return [t.name for t in tools]


def test_paper_look_comes_with_page_images_and_a_sandbox_to_render_them(page):
    set_page_papers([PHOTO])
    assert "paper.look" not in names(paper_tools(Bus())), "no sandbox: nothing to render with"
    assert "paper.look" not in page_tools_block(8)
    set_page_render(object())
    assert names(paper_tools(Bus())) == ["paper.search", "paper.get", "paper.look"]
    assert {t.pool for t in paper_tools(Bus())} == {"paper"}, "counted with the paper reads"
    assert "paper.look" in page_tools_block(8)
    set_page_papers([HTML])
    assert "paper.look" not in names(paper_tools(Bus())), "an HTML paper has no page images"
    assert "paper.look" not in page_tools_block(8)


def test_paper_look_renders_the_page_the_reference_is_on(page, monkeypatch):
    from corpus import parse as cparse
    rendered = []

    async def render(client, fmt, data, first, last, **kw):
        rendered.append((client, fmt, data, first, last))
        return {first: b"\xff\xd8jpeg"}, 9, None
    monkeypatch.setattr(cparse, "render", render)
    sandbox = object()
    set_page_papers([PHOTO, PDF, HTML])
    set_page_render(sandbox)
    bus = Bus()
    look = next(t for t in paper_tools(bus) if t.name == "paper.look")
    out = asyncio.run(look.handler({"paper": "r2", "at": "Lemma 4.1"}))
    assert isinstance(out, Out) and out.image == b"\xff\xd8jpeg" and out.image_mime == "image/jpeg"
    assert "r2, p. 3" in out.text
    assert rendered == [(sandbox, "pdf", b"the file", 3, 3)], "the page the server places Lemma 4.1 on, in the job's sandbox"
    out = asyncio.run(look.handler({"paper": "r1", "at": "p. 1"}))
    assert out.image and rendered[-1][1:] == ("jpg", b"the file", 1, 1)
    said = asyncio.run(look.handler({"paper": "r3", "at": "p. 1"}))
    assert isinstance(said, str) and "paper.get" in said, "a format without page images is said, not rendered"
    assert isinstance(asyncio.run(look.handler({"paper": "r9", "at": "p. 1"})), str)


class Native:
    """A model with the provider's tool calling: one call of each tool named, then an answer."""
    native_tools = True

    def __init__(self, calls, vision=True):
        self.calls, self.vision, self.sent = list(calls), vision, []

    async def chat(self, messages, **kw):
        self.sent.append(json.loads(json.dumps(messages)))
        if self.calls:
            name = self.calls.pop(0)
            return {"tool_calls": [{"id": "c1", "name": name, "arguments": json.dumps({"paper": "r1", "at": "p. 1"})},
                                   {"id": "c2", "name": "paper_get", "arguments": json.dumps({"paper": "r1", "at": "p. 1"})}],
                    "message": {"role": "assistant", "content": None}}
        return {"content": "done"}


def tools_with_image():
    async def look(args):
        return Out("r1, p. 1: the page's image is in the next message", "paper", image=b"\xff\xd8jpeg")

    async def get(args):
        return "r1, p. 1: [Figure: Fig. 1.]"
    return [Tool("paper.look", look, pool="paper", kind="paper"), Tool("paper.get", get, pool="paper", kind="paper")]


def test_the_image_follows_the_tools_results_as_a_user_message():
    llm = Native(["paper_look"])
    msgs = [{"role": "user", "content": "go"}]
    r, why = asyncio.run(run_with_tools(llm, msgs, tools_with_image(), tag="t"))
    assert r["content"] == "done"
    roles = [m["role"] for m in llm.sent[-1]]
    assert roles == ["user", "assistant", "tool", "tool", "user"], "every call's result first, then the images"
    parts = llm.sent[-1][-1]["content"]
    assert parts[0]["type"] == "text"
    assert parts[1] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,/9hqcGVn"}}


def test_a_text_only_model_is_never_offered_paper_look():
    llm = Native(["paper_look"], vision=False)
    msgs = [{"role": "user", "content": "go"}]
    r, why = asyncio.run(run_with_tools(llm, msgs, tools_with_image(), tag="t"))
    assert r["content"] == "done"
    tool_msgs = [m for m in llm.sent[-1] if m["role"] == "tool"]
    assert "There is no tool paper_look" in tool_msgs[0]["content"]
    assert all(isinstance(m["content"], str) or m["content"] is None for m in llm.sent[-1]), "no image sent"


def test_the_text_protocol_carries_the_image_in_the_result_message():
    class Text:
        native_tools = False
        vision = True

        def __init__(self):
            self.sent, self.n = [], 0

        async def chat(self, messages, **kw):
            self.sent.append(json.loads(json.dumps(messages)))
            self.n += 1
            return {"content": '{"tool": "paper.look", "args": {"paper": "r1", "at": "p. 1"}}' if self.n == 1 else "done"}
    llm = Text()
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "go"}], tools_with_image(), tag="t"))
    assert r["content"] == "done"
    last = llm.sent[-1][-1]["content"]
    assert last[0]["text"].startswith("Result of paper.look:") and last[1]["type"] == "image_url"
