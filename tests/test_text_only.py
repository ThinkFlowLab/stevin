"""A model that reads text only: an endpoint that says `vision = false` is never
sent an image, a lasso of handwriting says on the page what to do instead and calls nothing, a recogniser's transcription
is read without the image, and a paper is read from its text layer with the reason said. Redraw: tests/test_figure_agents.py."""

import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import conjecturer
from agents.conjecturer import NO_HANDWRITING, read_ink
from agents.ledger import Ledger
from agents.llm import LLM, NO_VISION, FakeLLM, sees_images
from agents.papers import PaperJob
from agents.reader import NO_READER, TEXT_ONLY_READER
from server import consent
from tests.test_read_ink import LASSO, REPLY, Bus


def text_only(script=()):
    llm = FakeLLM(list(script), Ledger())
    llm.vision = False
    return llm


async def test_an_image_is_never_sent_to_a_text_only_endpoint():
    calls = []

    async def completions(req):
        calls.append(await req.json())
        return web.json_response({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "vision": False}, {}, Ledger(), name="t")
        assert not sees_images(llm)
        r = await llm.chat([{"role": "user", "content": "read this"}], image_png=b"\x89PNG", tag="conjecturer")
        assert r["content"] is None and r["error"] == NO_VISION and calls == []
        r = await llm.chat([{"role": "user", "content": "text"}], tag="conjecturer")           # text goes as before
        assert r["content"] == "ok" and len(calls) == 1
    finally:
        await srv.close()


def test_vision_is_assumed_unless_the_endpoint_says_otherwise():
    assert LLM({"url": "http://127.0.0.1:9", "model": "m"}, {}, Ledger()).vision is True
    assert LLM({"url": "http://127.0.0.1:9", "model": "m", "vision": True}, {}, Ledger()).vision is True
    assert sees_images(object()) and sees_images(FakeLLM([], Ledger()))


def test_a_lasso_of_handwriting_says_what_to_do_instead_and_calls_nothing():
    bus, llm = Bus(), text_only([{"tag": "conjecturer", "match": "", "reply": REPLY}])
    known = [{"textId": "t-1", "source": "∀ x ∈ ℝ"}]
    rec, rows = asyncio.run(read_ink(bus, llm, LASSO, [], known=known, log=lambda *a: None))
    assert rows == [] and llm.calls == []
    assert rec["error"] == NO_HANDWRITING and rec["lassoId"] == "l-1" and rec["known"] == known
    assert "text tool" in NO_HANDWRITING and "Chair" in NO_HANDWRITING
    assert [e["type"] for e in bus.events] == ["recognition"]        # the region's wait ends; Bus checks the event's schema


def test_a_transcription_is_read_without_the_image():
    """The recogniser's path (a transcription and the image): the text-only model gets the transcription alone."""
    class Answers:
        async def ask(self, *a, **kw):
            raise AssertionError("no question: the reading agrees")
    bus = Bus()
    llm = text_only([{"tag": "conjecturer", "match": "", "reply": json.dumps({**json.loads(REPLY), "agrees_with_record": True,
                                                                              "disagreement": None})}])
    recognition = {"id": "r-1", "lassoId": "l-1", "strokeIds": ["s-1"], "kind": "group", "model": "recogniser",
                   "text": "Let $f(x) = x^2$."}
    asyncio.run(conjecturer.read(bus, llm, recognition, [], Answers(), log=lambda *a: None))
    (call,) = llm.calls
    assert not call["image"] and "There is no image" in call["last"] and "Read the image" not in call["last"]


def test_a_paper_is_read_from_its_text_layer_with_the_reason():
    job = PaperJob.__new__(PaperJob)
    job.told = None
    job.ctx = {"llm_for": lambda role: text_only()}
    assert job.reader() == (None, TEXT_ONLY_READER)

    def refused(role):
        raise consent.NotAllowed(consent.Off("models", "off"))
    job.ctx = {"llm_for": refused}
    assert job.reader() == (None, NO_READER)
    job.ctx = {"llm_for": lambda role: FakeLLM([], Ledger())}
    llm, why = job.reader()
    assert why is None and llm is not None


def test_a_model_on_a_machine_of_ones_own_is_never_cut_for_slowness():
    """A restricted zone's one model often streams below the floor, and a cut only asks the same server again. An
    endpoint with `controlled = true` gets no floor unless its table sets one; one outside keeps the default."""
    from agents.llm import SLOW_TOKENS_PER_S
    def llm(**cfg):
        return LLM({"url": "http://127.0.0.1:9", "model": "m", **cfg}, {}, Ledger())
    assert llm(controlled=True).slow_rate == 0.0
    assert llm(controlled=True, slow_tokens_per_s=20).slow_rate == 20.0
    assert llm().slow_rate == SLOW_TOKENS_PER_S and llm(controlled=False).slow_rate == SLOW_TOKENS_PER_S
    assert llm(slow_tokens_per_s=40).slow_rate == 40.0


async def test_a_turn_with_reasoning_off_carries_the_models_own_switch():
    """A self-hosted DeepSeek ignores OpenRouter's `reasoning` field and thinks 8 000 tokens a prover turn;
    its chat template's own switch stops it. An endpoint's `reasoning_off_body` goes with every turn that asks reasoning
    off, and with no other."""
    seen = []

    async def completions(req):
        seen.append(await req.json())
        return web.json_response({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "controlled": True,
                   "reasoning_off_body": {"chat_template_kwargs": {"thinking": False}}}, {}, Ledger(), name="t")
        await llm.chat([{"role": "user", "content": "x"}], reasoning={"enabled": False}, tag="prover")
        await llm.chat([{"role": "user", "content": "x"}], reasoning={"effort": "high"}, tag="genius")
        plain = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m"}, {}, Ledger(), name="t")
        await plain.chat([{"role": "user", "content": "x"}], reasoning={"enabled": False}, tag="prover")
    finally:
        await srv.close()
    assert seen[0]["chat_template_kwargs"] == {"thinking": False} and seen[0]["reasoning"] == {"enabled": False}
    assert "chat_template_kwargs" not in seen[1] and "chat_template_kwargs" not in seen[2]
