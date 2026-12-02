"""The vision reading of a paper's pages (agents/reader.py), with a scripted model."""

import asyncio

import pytest

from agents import reader
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import consent
from server.config import role_config

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def collect(gen):
    async def run():
        return [x async for x in gen]
    return asyncio.run(run())


def test_each_page_is_read_from_its_image_with_its_type():
    llm = FakeLLM([{"tag": "reader", "match": "page 2", "reply": "```markdown\nLemma 4.1. $x^2 \\ge 0$.\n```"},
                   {"tag": "reader", "match": "", "reply": "Theorem 1.1. Every $n$."}], Ledger())
    got = collect(reader.read_pages(llm, {1: JPEG, 2: PNG}, title="Sum-free sets", total=2))
    assert sorted(got) == [(1, "Theorem 1.1. Every $n$.", None), (2, "Lemma 4.1. $x^2 \\ge 0$.", None)], "the fence is taken off"
    assert sorted(c["mime"] for c in llm.calls) == ["image/jpeg", "image/png"]
    assert all(c["reasoning"] == {"enabled": False} and c["image"] for c in llm.calls)
    assert any("page 2 of 2 of “Sum-free sets”" in c["last"] for c in llm.calls)


class Slow:
    """A model that answers after a while and counts how many calls are in flight at once."""

    def __init__(self, fail: set[str] = frozenset()):
        self.now = self.most = 0
        self.fail = fail

    async def chat(self, messages, **kw):
        self.now += 1
        self.most = max(self.most, self.now)
        await asyncio.sleep(0.01)
        self.now -= 1
        page = messages[-1]["content"]
        if any(f in page for f in self.fail):
            return {"content": None, "error": "TimeoutError"}
        return {"content": f"text of {page}"}


def test_pages_are_read_at_once_within_the_limit_and_a_failed_page_leaves_the_others():
    m = Slow(fail={"page 3 "})
    got = collect(reader.read_pages(m, {n: JPEG for n in range(1, 9)}, at_once=3, total=8))
    assert m.most == 3
    assert len(got) == 8 and [n for n, t, why in got if why] == [3]
    assert "did not answer" in next(why for n, t, why in got if n == 3)


def test_the_readers_model_is_its_own_whatever_the_page_chose():
    agents = {"conjecturer": {"url": "u", "model": "vision-model", "controlled": False},
              "genius": {"url": "u", "model": "g", "controlled": False}}
    assert role_config(agents, "reader", {"model": "text-only-model"})["model"] == "vision-model"
    assert role_config(agents, "genius", {"model": "text-only-model"})["model"] == "text-only-model"


def test_without_models_consent_and_no_local_reader_there_is_no_route():
    cfg = {"url": "http://127.0.0.1:8402/agents/v1", "model": "m", "controlled": False}
    with pytest.raises(consent.NotAllowed):
        consent.model_table(cfg, {c: False for c in consent.COMPONENTS})
    local = {**cfg, "local": {"url": "http://127.0.0.1:8501/v1", "model": "qwen3-vl-8b", "controlled": True}}
    assert consent.model_table(local, {c: False for c in consent.COMPONENTS})["model"] == "qwen3-vl-8b"
    assert "models consent is off" in reader.NO_READER


def test_latex_brackets_become_dollars():
    assert reader.dollars("for \\(n \\geq 1\\),\n\\[\n\\sum_k k = 1\n\\]") == "for $n \\geq 1$,\n$$\\sum_k k = 1$$"
