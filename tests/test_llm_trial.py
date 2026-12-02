"""A reasoning that loops is cut, and the provider that served it is tried against the most trusted one on the same
call (fast; a local aiohttp server stands in for OpenRouter): doc/spec/6-runtime/providers.md."""

import asyncio
import json
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import llm as L
from agents.ledger import Ledger
from agents.llm import LLM
from server import providers as P

M = "lab/open-27b"
LINE = "We need HasDerivAt.prod for the product of the two components here.\n"
TOLD = "without writing an answer"            # what the remedy's note says (agents/reasoning.note_text)
ASK = [{"role": "system", "content": "You plan."}, {"role": "user", "content": "plan it"}]


async def router(hosts: dict[str, str]):
    """OpenRouter with `hosts`, {provider: how it serves}: a call goes to the first of its `order` that is not ignored,
    else to the first host that is not. "good" answers; "loops" reasons one line again and again, for as long as it is
    read (2 000 pieces); "loops-untold" does so unless the call carries the remedy's note; "thinks" reasons at length
    without a loop and answers."""
    bodies, served, written = [], [], []

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        prov = body.get("provider") or {}
        ignored = {str(x).lower() for x in prov.get("ignore") or []}
        left = [h for h in hosts if h.lower() not in ignored]
        if not left:
            return web.json_response({"error": {"message": "All providers have been ignored.", "code": 404}}, status=404)
        ordered = [h for o in prov.get("order") or [] for h in left if h.lower() == str(o).lower()]
        host = (ordered or left)[0]
        served.append(host)
        how = hosts[host]
        if how == "loops-untold":
            how = "good" if TOLD in json.dumps(body["messages"]) else "loops"
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)

        async def say(chunk):
            await resp.write(f"data: {json.dumps({'model': M, 'provider': host, **chunk})}\n\n".encode())
        pieces = 0
        try:
            if how == "loops":
                for _ in range(2000):
                    await say({"choices": [{"delta": {"reasoning": LINE * 20}}]})
                    pieces += 1
                    await asyncio.sleep(0.002)
            else:
                if how == "thinks":
                    for k in range(40):
                        await say({"choices": [{"delta": {"reasoning": "".join(f"Step {k}.{j}: the case of residue {j} is settled.\n" for j in range(30))}}]})
                await say({"choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]})
                await say({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}})
                await resp.write(b"data: [DONE]\n\n")
        except (ConnectionResetError, RuntimeError):
            pass
        written.append(pieces)
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, bodies, served, written


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    """Kept reasoning in a directory of the test's own, no loops remembered from another test, and a scan in which
    TrustCo answered 30 of 30 and LoopCo and OtherCo 27 of 30."""
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")
    monkeypatch.setattr(L, "_LOOPS", {})
    (P.ROOT / "config").mkdir(exist_ok=True)
    fair = {"verdict": "passed", "asked": 30, "answered": 27, "failed": 3}
    P.write_scan({M: {"scanned": time.strftime("%Y-%m-%d"), "probes": ["P2"], "providers": {
        "trustco": {"text": {"verdict": "passed", "asked": 30, "answered": 30, "failed": 0}},
        "loopco": {"text": fair}, "otherco": {"text": fair}}}}, P.ROOT)


def client(srv, logs=None, **cfg):
    return LLM({"url": f"http://127.0.0.1:{srv.port}", "model": M, "reasoning": {"effort": "low"}, "retry_reasoning": {"effort": "low"},
                "provider": {"order": ["loopco"]}, **cfg}, {}, Ledger(), name="genius", log=(logs.append if logs is not None else lambda _l: None))


def log_of(what):
    f = P.log_file(P.ROOT)
    return [l for l in map(json.loads, f.read_text().splitlines()) if l["what"] == what] if f.exists() else []


async def test_a_loop_is_cut_and_the_provider_is_convicted_when_the_most_trusted_one_answers_the_same_call():
    srv, bodies, served, written = await router({"LoopCo": "loops", "OtherCo": "good", "TrustCo": "good"})
    try:
        logs = []
        llm = client(srv, logs)
        r = await llm.chat(ASK, tag="genius")
        assert r["content"] == "the answer" and r["provider"] == "TrustCo" and "runaway_note" not in r, r
        assert served == ["LoopCo", "TrustCo"], "the trial is held before the most trusted provider, not the next one"
        await asyncio.sleep(0.05)
        assert written[0] < 100, f"the loop was cut while it streamed, after {written[0]} of 2000 pieces"
        # the trial is the same call: nothing of it changed but who may serve it
        first, trial = bodies
        assert trial["messages"] == first["messages"] and trial["reasoning"] == first["reasoning"]
        assert trial["max_tokens"] == first["max_tokens"] and trial["temperature"] == first["temperature"]
        assert trial["provider"]["ignore"] == ["LoopCo"] and trial["provider"]["order"][0] == "trustco"
        out = P.excluded(M, "text", P.ROOT)
        assert list(out) == ["loopco"] and out["loopco"]["source"] == "trial" and "until" not in out["loopco"], out
        assert out["loopco"]["why"].startswith("its reasoning looped: one passage") and out["loopco"]["why"].endswith("TrustCo answered the same call")
        assert P.kept_prompt(M, "LoopCo", "text", P.ROOT)["messages"] == first["messages"], "the call is kept to probe it with"
        assert P.trust(M, "trustco", "text", P.ROOT) > 32 / 34, "the provider that answered gained a little"
        assert log_of("convicted")[0]["before"] == "TrustCo" and log_of("convicted")[0]["where"] == "genius genius"
        assert any("LoopCo is arrested" in l and "asked of trustco" in l for l in logs), logs
        assert len(r["reasoning_files"]) == 1 and "cut: looping" in open(r["reasoning_files"][0]).read(2000), "the loop's reasoning is kept"
        # from now on the convicted provider is left out from the start
        await llm.chat([{"role": "user", "content": "another"}], tag="genius")
        assert "loopco" in bodies[2]["provider"]["ignore"]
    finally:
        await srv.close()


async def test_when_the_trusted_provider_loops_too_the_call_is_the_cause_and_it_is_asked_again_told():
    srv, bodies, served, _w = await router({"LoopCo": "loops-untold", "TrustCo": "loops-untold"})
    try:
        logs = []
        before = {p: P.trust(M, p, "text", P.ROOT) for p in ("loopco", "trustco")}
        r = await client(srv, logs).chat(ASK, tag="genius")
        assert r["content"] == "the answer" and TOLD in r["runaway_note"], r
        assert len(bodies) == 3 and served[:2] == ["LoopCo", "TrustCo"]
        assert bodies[1]["messages"] == bodies[0]["messages"], "the trial is the call unchanged"
        assert TOLD in bodies[2]["messages"][0]["content"] and TOLD not in json.dumps(bodies[1]["messages"]), "only the third asking is told"
        assert "ignore" not in (bodies[2].get("provider") or {}) or "TrustCo" not in bodies[2]["provider"]["ignore"]
        assert P.excluded(M, "text", P.ROOT) == {}, "nobody is convicted: LoopCo is released"
        for p in before:
            assert before[p] - 0.06 < P.trust(M, p, "text", P.ROOT) < before[p] - 0.04, "both lose a little trust"
        assert log_of("released")[0]["provider"] == "loopco" and log_of("released")[0]["before"] == "TrustCo"
        assert any("the call is the cause" in l for l in logs), logs
        assert len(r["reasoning_files"]) == 2
    finally:
        await srv.close()


async def test_a_model_with_no_other_provider_is_told_and_after_three_loops_is_not_asked_again():
    srv, bodies, _served, _w = await router({"OnlyCo": "loops"})
    try:
        logs = []
        llm = client(srv, logs, provider=None)
        first = await llm.chat(ASK, tag="prover")
        assert first["content"] is None and first["error"].startswith("looped again after it was told"), first
        # asked; a trial tried, which no provider can take; then told. The call is not asked unchanged of the one
        # provider that looped on it
        assert [(b.get("provider") or {}).get("ignore") for b in bodies] == [None, ["OnlyCo"], None]
        assert TOLD in bodies[2]["messages"][0]["content"] and TOLD not in json.dumps(bodies[1]["messages"])
        assert _served == ["OnlyCo", "OnlyCo"], "two loops are paid for, not three"
        asked = len(bodies)
        for _ in range(2):
            await llm.chat([{"role": "user", "content": "next"}], tag="prover")
        stopped = await llm.chat([{"role": "user", "content": "and again"}], tag="prover")
        assert stopped["error"].startswith(f"{M} keeps looping") and "choose a different model" in stopped["error"], stopped
        assert stopped["stop"] == "model loops" and stopped["cost"] == 0.0
        calls = len(bodies)
        await llm.chat([{"role": "user", "content": "once more"}], tag="prover")
        assert len(bodies) == calls > asked, "no call is made, and none is paid for"
    finally:
        await srv.close()


async def test_a_server_of_one_s_own_holds_no_trial():
    srv, bodies, _served, _w = await router({"local": "loops-untold"})
    try:
        r = await client(srv, provider=None, controlled=True).chat(ASK, tag="prover")
        assert r["content"] == "the answer" and len(bodies) == 2 and TOLD in bodies[1]["messages"][0]["content"], r
        assert P.excluded(M, "text", P.ROOT) == {}
    finally:
        await srv.close()


async def test_an_expensive_model_s_provider_is_arrested_like_any_other(monkeypatch):
    """A loop costs more than the conversation's cache: price keeps no call with the provider that looped."""
    monkeypatch.setitem(L._LIMITS, M, {"out_price": 15.0})
    srv, _bodies, served, _w = await router({"LoopCo": "loops", "TrustCo": "good"})
    try:
        r = await client(srv).chat(ASK, tag="genius")
        assert r["content"] == "the answer" and served == ["LoopCo", "TrustCo"] and list(P.excluded(M, "text", P.ROOT)) == ["loopco"]
    finally:
        await srv.close()


async def test_a_long_reasoning_that_does_not_repeat_is_never_cut():
    srv, bodies, _served, _w = await router({"LoopCo": "thinks"})
    try:
        r = await client(srv).chat(ASK, tag="genius")
        assert r["content"] == "the answer" and len(bodies) == 1 and P.excluded(M, "text", P.ROOT) == {}
    finally:
        await srv.close()


def test_a_lean_proof_is_no_loop():
    """Forty `simp` lines and a tactic block said again are far from a passage fifty times."""
    from agents.reasoning import repeats
    from agents.serving import LOOP_REPEATS
    lean = "theorem t (n : ℕ) : n + 0 = n := by\n" + "  simp only [Nat.add_zero, Nat.zero_add, Nat.mul_one]\n" * 40 + "  rfl\n"
    assert repeats(lean).get("count", 0) < LOOP_REPEATS
    assert repeats(LINE * 60)["count"] >= LOOP_REPEATS
