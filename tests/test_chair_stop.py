"""The Chair with no time limit: its calls stream, a live count of tokens and money goes to the page (never
logged), the mathematician stops a turn with a button and says why, and the reason goes with the next turn. Also: a reply
that reports tokens and no cost is charged at the listed prices, by the model client and by the proxy."""

import asyncio
import importlib
import json
import sys

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import chair
from agents import llm as llm_mod
from agents.ledger import Ledger
from agents.llm import LLM
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver


async def streaming_model(chunks: list[dict], *, delay: float = 0.0):
    """A model that streams `chunks` as server-sent events, then [DONE]."""
    async def completions(req):
        body = await req.json()
        assert body.get("stream") is True and body.get("stream_options") == {"include_usage": True}
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        for c in chunks:
            await resp.write(f"data: {json.dumps(c)}\n\n".encode())
            await asyncio.sleep(delay)
        await resp.write(b"data: [DONE]\n\n")
        return resp
    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv


def delta(**d):
    return {"model": "test/m", "choices": [{"delta": d}]}


async def test_a_streamed_reply_is_counted_as_it_comes_and_charged_at_the_end():
    llm_mod._LIMITS["test/m"] = {"max_out": 100000, "out_price": 0.000001, "in_price": 0.0000005}
    srv = await streaming_model([delta(reasoning="x" * 400), delta(reasoning="y" * 400), delta(content="The answer."),
                                 {"model": "test/m", "choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 210,
                                                                              "completion_tokens_details": {"reasoning_tokens": 200}}}], delay=0.3)
    try:
        ticks = []

        async def on_tokens(c):
            ticks.append(c)
        m = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "test/m"}, {}, Ledger(), name="t")
        r = await m.chat([{"role": "user", "content": "q"}], tag="chair", on_tokens=on_tokens)
        assert r["content"] == "The answer."
        assert any(t["thinking"] > 0 and not t.get("final") for t in ticks)               # counted while it thought
        final = ticks[-1]
        assert final["final"] and (final["in"], final["thinking"], final["answer"]) == (50, 200, 10)
        # the reply gave no cost: charged at the listed prices, in the ledger too
        assert final["usd"] == pytest.approx(50 * 0.0000005 + 210 * 0.000001)
        assert r["cost"] == pytest.approx(50 * 0.0000005 + 210 * 0.000001)
    finally:
        await srv.close()


async def test_cancelling_a_streamed_call_stops_it():
    llm_mod._LIMITS["test/m"] = {"max_out": 100000, "out_price": 0.000001, "in_price": 0.0000005}
    srv = await streaming_model([delta(reasoning="z" * 40)] * 100, delay=0.1)
    try:
        ticks = []

        async def on_tokens(c):
            ticks.append(c)
        m = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "test/m"}, {}, Ledger(), name="t")
        task = asyncio.create_task(m.chat([{"role": "user", "content": "q"}], tag="chair", on_tokens=on_tokens))
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert ticks and not any(t.get("final") for t in ticks)
    finally:
        await srv.close()


def test_the_proxy_charges_a_cost_less_reply_at_the_listed_prices(monkeypatch, tmp_path):
    monkeypatch.setenv("UPSTREAM", "https://openrouter.ai/api")
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    sys.modules.pop("proxy.broker", None)
    broker = importlib.import_module("proxy.broker")
    broker._PRICES[broker.UPS.default.name] = {"deepseek/deepseek-v4.1-flash": (0.0000003, 0.0000012)}
    u = broker.usage_from({"model": "deepseek/deepseek-v4.1-flash", "usage": {"prompt_tokens": 8981, "completion_tokens": 113681, "cost": 0}})
    assert u["cost"] == pytest.approx(0.1391, abs=0.0001) and u["estimated"]
    assert "estimated" not in broker.usage_from({"model": "deepseek/deepseek-v4.1-flash", "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.5}})


# ---- the stop and its reason ----

def test_a_stop_and_its_reason_are_said_to_the_next_turn():
    thread = [{"type": "say", "id": "sy-1", "text": "How do I fix this?"}, {"type": "stop", "id": "stop-1", "sayIds": ["sy-1"]}]
    block = chair.thread_block(thread)
    assert block.splitlines() == ["Mathematician: How do I fix this?", "(The mathematician stopped your answer to this)"]
    msgs = chair.turn_messages([], {"claims": []}, thread, [{"id": "sy-2", "text": "It took too long", "stopReason": "stop-1"},
                                                            {"id": "sy-3", "text": "Just c3, please."}], page_calls=6)
    user = msgs[1]["content"]
    assert "(why they stopped your last answer) It took too long" in user and "take their reason into account" in user


@pytest.mark.parametrize("ev, ok", [
    ({"type": "stop", "id": "s", "sayIds": ["sy-1"]}, True),
    ({"type": "stop", "id": "s", "sayIds": "sy-1"}, False),
    ({"type": "say", "id": "y", "text": "too slow", "stopReason": "stop-1"}, True),
    ({"type": "say", "id": "y", "text": "too slow", "stopReason": 3}, False),
])
def test_the_events(ev, ok):
    assert (validate(ev) is None) == ok


def test_the_thread_keeps_the_stop():
    evs = [dict(e, seq=i + 1, ts=1000 + i) for i, e in enumerate([
        {"type": "say", "id": "sy-1", "text": "q", "source": "keyboard"}, {"type": "stop", "id": "stop-1", "sayIds": ["sy-1"]},
        {"type": "say", "id": "sy-2", "text": "too slow", "source": "keyboard", "stopReason": "stop-1"}])]
    assert [(e["type"], e.get("stopReason")) for e in fold(evs)["thread"]] == [("say", None), ("stop", None), ("say", "stop-1")]


@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path, recogniser={})


async def test_a_ticker_reaches_the_browser_and_is_never_logged(aiohttp_client, app):
    client = await aiohttp_client(app)
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()
    await agent.send_json({"type": "ticker", "sayIds": ["sy-1"], "in": 9000, "thinking": 1200, "answer": 0, "usd": 0.0021, "calls": 1, "secret": "x"})
    while (m := await asyncio.wait_for(page.receive_json(), 5))["type"] == "margin":     # the agents' arrival pushes the margin
        pass
    assert m == {"type": "ticker", "sayIds": ["sy-1"], "in": 9000, "thinking": 1200, "answer": 0, "usd": 0.0021, "calls": 1}
    st = await (await client.get("/api/pages/t/1")).json()
    assert st["seq"] == 0                                        # nothing logged
    # and the browser cannot send one
    await page.send_json({"type": "ticker", "id": "tk", "in": 1})
    while (m := await asyncio.wait_for(page.receive_json(), 5))["type"] == "margin":
        pass
    assert m["type"] == "error"
    await page.close(); await agent.close()


async def test_a_stopped_stream_is_charged_at_an_estimate():
    llm_mod._LIMITS["test/m"] = {"max_out": 100000, "out_price": 0.000001, "in_price": 0.0000005}
    srv = await streaming_model([delta(reasoning="z" * 400)] * 100, delay=0.1)
    try:
        ledger = Ledger()

        async def on_tokens(c):
            pass
        m = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "test/m"}, {}, ledger, name="t")
        task = asyncio.create_task(m.chat([{"role": "user", "content": "q"}], tag="chair", on_tokens=on_tokens))
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert ledger.cost_usd > 0 and ledger.tokens_out > 500           # what was written was charged
    finally:
        await srv.close()
