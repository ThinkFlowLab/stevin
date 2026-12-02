"""Prompt caching by the catalogue's prices, never by a model's name,
and no slow cut for an expensive model. Fast: a local aiohttp server stands in for the model."""

import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import llm as L
from agents.ledger import Ledger, cache_tokens

EXPLICIT = {"in_price": 4e-6, "out_price": 20e-6, "cache_read": 0.2e-6, "cache_write": 5e-6}     # a write costs extra
AUTOMATIC = {"in_price": 0.045e-6, "out_price": 0.5e-6, "cache_read": 0.006e-6, "cache_write": None}
NONE = {"in_price": 1e-6, "out_price": 2e-6, "cache_read": None, "cache_write": None}

SYS = {"role": "system", "content": "You are the planner."}
U1 = {"role": "user", "content": "Plan the proof of c1."}


@pytest.fixture
def prices(monkeypatch):
    monkeypatch.setitem(L._LIMITS, "x/explicit", EXPLICIT)
    monkeypatch.setitem(L._LIMITS, "x/automatic", AUTOMATIC)
    monkeypatch.setitem(L._LIMITS, "x/none", NONE)
    monkeypatch.setitem(L._LIMITS, "x/qwen-like", {"in_price": 0.15e-6, "out_price": 1.875e-6, "cache_read": 0.0375e-6})


def test_what_a_request_carries_follows_from_the_prices(prices):
    msgs = [SYS, U1]
    e = L.cache_fields("x/explicit", msgs, True)
    assert e["cache_control"] == {"type": "ephemeral"} and len(e["session_id"]) == 32
    assert set(L.cache_fields("x/explicit", msgs, False)) == {"session_id"}       # a one-off: no write that costs extra
    assert set(L.cache_fields("x/automatic", msgs, True)) == {"session_id"}       # automatic: nothing to ask for
    assert set(L.cache_fields("x/automatic", msgs, False)) == {"session_id"}
    assert L.cache_fields("x/none", msgs, True) == {}                             # no cheaper read: nothing changes
    assert L.cache_fields("x/unknown", msgs, True) == {}                          # not in the catalogue


def test_a_continuation_and_a_fork_keep_the_conversation_s_id_and_another_opening_does_not(prices):
    first = [SYS, U1]
    turn2 = first + [{"role": "assistant", "content": "calling lean.try"}, {"role": "tool", "content": "ok"}]
    fork_a = turn2 + [{"role": "assistant", "content": "plan"}, {"role": "user", "content": "Item s2 was refused"}]
    fork_b = turn2 + [{"role": "assistant", "content": "plan"}, {"role": "user", "content": "Item s4 was refused"}]
    ids = {L.session_key("x/explicit", m) for m in (first, turn2, fork_a, fork_b)}
    assert len(ids) == 1
    other_node = [SYS, {"role": "user", "content": "Plan the proof of s3."}]
    assert L.session_key("x/explicit", other_node) not in ids                     # parallel nodes are not pinned together
    assert L.session_key("x/automatic", first) not in ids                         # nor two models
    lesson = [{"role": "system", "content": SYS["content"] + "\n\nA lesson kept."}, U1]
    assert L.session_key("x/explicit", lesson) not in ids                         # the cache is lost then anyway


def test_expensive_is_a_price_of_a_dollar_per_million_output_tokens(prices):
    assert L.expensive("x/explicit") and L.expensive("x/qwen-like") and L.expensive("x/none")
    assert not L.expensive("x/automatic") and not L.expensive("x/unknown")
    assert L.priced("x/automatic") and not L.priced("x/unknown")


def test_the_ledger_keeps_what_the_cache_read_and_wrote_per_tag():
    led = Ledger()
    led.charge({"prompt_tokens": 1000, "completion_tokens": 10, "cost": 0.01,
                "prompt_tokens_details": {"cached_tokens": 900, "cache_write_tokens": 100}}, "planner", 1.0)
    led.charge({"prompt_tokens": 500, "completion_tokens": 5, "cost": 0.001, "prompt_cache_hit_tokens": 400}, "prover", 1.0)
    led.charge({"prompt_tokens": 50, "completion_tokens": 5, "cost": 0.001}, "planner", 1.0)
    s = led.summary()
    assert (s["tokens_cached"], s["tokens_cache_write"]) == (1300, 100)
    assert (s["by_tag"]["planner"]["tokens_cached"], s["by_tag"]["planner"]["tokens_cache_write"]) == (900, 100)
    assert s["by_tag"]["prover"]["tokens_cached"] == 400
    assert cache_tokens(None) == (0, 0)


def test_the_report_merges_and_shows_the_cache():
    from agents.report import merged
    a = {"ledger": {"calls": 1, "tokens_in": 10, "tokens_cached": 8, "by_tag": {"planner": {"calls": 1, "tokens_cached": 8}}}}
    b = {"ledger": {"calls": 1, "tokens_in": 10, "tokens_cached": 2, "by_tag": {"planner": {"calls": 1, "tokens_cached": 2}}}}
    m = merged([a, b])["ledger"]
    assert m["tokens_cached"] == 10 and m["by_tag"]["planner"]["tokens_cached"] == 10


async def _server(bodies: list, *, rate_pieces: int = 3, delay: float = 0.0, usage: dict | None = None):
    async def completions(req):
        bodies.append(await req.json())
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        slow = len(bodies) == 1                 # only the first serving is slow: the retry elsewhere is fast
        for _ in range(rate_pieces if slow else 3):
            chunk = {"model": "m", "provider": "Crawl", "choices": [{"delta": {"reasoning": "thinking "}}]}
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await asyncio.sleep(delay if slow else 0.0)
        for chunk in ({"model": "m", "provider": "Crawl", "choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]},
                      {"model": "m", "choices": [], "usage": usage or {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}}):
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv


async def test_the_request_carries_the_cache_and_the_line_ends_with_what_it_read(monkeypatch):
    monkeypatch.setitem(L._LIMITS, "m", EXPLICIT)
    bodies: list = []
    srv = await _server(bodies, usage={"prompt_tokens": 5000, "completion_tokens": 20, "cost": 0.002,
                                       "prompt_tokens_details": {"cached_tokens": 4800, "cache_write_tokens": 200}})
    try:
        logs = []
        llm = L.LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m"}, {}, Ledger(), name="t", log=logs.append)
        await llm.chat([SYS, U1], tag="planner")
        await llm.chat([SYS, U1], tag="readback", cache=False)
        assert bodies[0]["cache_control"] == {"type": "ephemeral"} and bodies[0]["session_id"] == bodies[1]["session_id"]
        assert "cache_control" not in bodies[1]
        line = [l for l in logs if " out (" in l][0]
        assert line.endswith(" · cached 4800, written 200"), line
        import re                       # the counts before parse as they did (the measurements' calls.py)
        assert re.match(r"^(\S+) (\S+): (\d+) in, (\d+) out \((\d+) reasoning\), \$([\d.]+), ([\d.]+) s(?: · (\S+)(?: via (\S+))?)?", line)
    finally:
        await srv.close()


@pytest.mark.parametrize("model, cut", [("x/explicit", False), ("x/automatic", True)])
async def test_a_slow_reply_is_cut_only_for_a_cheap_model(prices, model, cut):
    """A cut throws away output already paid for and the conversation's cache; an expensive model's
    slow reply is let finish, a cheap model's is cut and asked of another provider as before."""
    bodies: list = []
    srv = await _server(bodies, rate_pieces=25, delay=0.1)
    try:
        logs = []
        llm = L.LLM({"url": f"http://127.0.0.1:{srv.port}", "model": model, "slow_tokens_per_s": 100, "slow_window_s": 1.0},
                    {}, Ledger(), name="t", log=logs.append)
        r = await llm.chat([SYS, U1], tag="planner")
        assert r["content"] == "the answer"
        assert (len(bodies) > 1) is cut
        if cut:
            assert bodies[1]["provider"]["ignore"] == ["Crawl"]
            assert bodies[1]["session_id"] == bodies[0]["session_id"]
    finally:
        await srv.close()


@pytest.mark.parametrize("model, floor, cut", [("x/unknown", None, False), ("x/automatic", None, True),
                                               ("x/unknown", 100, True)])
async def test_a_model_of_unknown_price_is_cut_only_when_its_endpoint_sets_a_floor(prices, model, floor, cut):
    """Without the catalogue's price the model may be an expensive one, so its slow reply is let finish; a cheap
    model with a known price keeps the default floor, and an endpoint's own floor still applies."""
    bodies: list = []
    srv = await _server(bodies, rate_pieces=25, delay=0.1)
    try:
        table = {"url": f"http://127.0.0.1:{srv.port}", "model": model, "slow_window_s": 1.0}
        if floor is not None:
            table["slow_tokens_per_s"] = floor
        llm = L.LLM(table, {}, Ledger(), name="t", log=lambda *_: None)
        r = await llm.chat([SYS, U1], tag="planner")
        assert r["content"] == "the answer"
        assert (len(bodies) > 1) is cut
    finally:
        await srv.close()


def test_the_suite_s_prefix_check_sees_a_rewritten_conversation_and_lets_a_fork_pass():
    """Step 4: tests/conftest.py checks every fake conversation of the whole suite; it must catch a rewrite."""
    from conftest import prefix_breaks
    a = [SYS, U1, {"role": "assistant", "content": "call"}, {"role": "tool", "content": "ok"}]
    fork1 = a + [{"role": "assistant", "content": "plan"}, {"role": "user", "content": "s2 refused"}]
    fork2 = a + [{"role": "assistant", "content": "plan"}, {"role": "user", "content": "s4 refused"}]
    ok = [{"tag": "formaliser.tree", "messages": m} for m in ([SYS, U1], a, fork1, fork2, fork1 + [{"role": "assistant", "content": "x"}])]
    assert prefix_breaks(ok) == []
    U2 = {"role": "user", "content": "Plan the proof of s3."}
    first = [SYS, U2, {"role": "assistant", "content": "call"}, {"role": "tool", "content": "ok"}]
    rewritten = [SYS, U2, {"role": "assistant", "content": "call, rewritten"}, {"role": "tool", "content": "ok"},
                 {"role": "user", "content": "go on"}]
    restart = [SYS, U2, {"role": "assistant", "content": "call"}]          # a fresh start, shorter: not a break
    bad = ok + [{"tag": "planner", "messages": m} for m in ([SYS, U2], first, restart, rewritten)]
    (b,) = prefix_breaks(bad)
    assert b.startswith("planner: message 2 differs")


async def test_a_scripted_run_stops_at_its_own_ceiling():
    """Step 8's measurement is capped (`./stevinctl agents run --max-usd`): the jobs are stopped once the ledger reaches it."""
    from agents.driver import watch_ceiling
    led, hit = Ledger(), []
    w = asyncio.create_task(watch_ceiling(led, 0.5, lambda: hit.append(led.cost_usd), every=0.01))
    led.charge({"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.3}, "planner")
    await asyncio.sleep(0.05)
    assert not hit
    led.charge({"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.3}, "planner")
    await asyncio.wait_for(w, 1)
    assert hit == [pytest.approx(0.6)]
