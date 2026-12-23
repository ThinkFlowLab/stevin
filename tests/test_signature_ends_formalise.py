"""The signature is Formalise's last step. A signature does not resume the Formaliser's job, with the Librarian's
name check and a closing turn with one Mathlib theorem, before the row says "signed · tap prove to search"; that
closing turn opens Prove."""

import asyncio
import time

from server.store import fold
from test_chair_task import LoopBus, until

STATEMENT = {"type": "statement", "id": "st-1", "claimId": "c-q", "author": "formaliser", "version": 1, "name": "CQV1",
             "theorem": "claim_q", "readback": "the identity is unique", "preambleDecls": 0,
             "lean": "import Mathlib\n\ntheorem claim_q : True := by\n  sorry\n"}


async def run(monkeypatch, signature, statement=STATEMENT):
    from agents import driver
    worked = []

    async def work_claim(ctx, claim, *, verb, **kw):
        worked.append(verb)
        return "proved"
    monkeypatch.setattr(driver, "work_claim", work_claim)

    async def forever(*a, **kw):
        await asyncio.sleep(100)
    monkeypatch.setattr(driver, "work_genius", forever)
    bus = LoopBus()
    for e in bus.log:                       # c-q as a claim, so that it is formalisable and gets no answer of its own
        if e.get("id") == "c-q":
            e.update(kind="claim", prose="The identity of $G$ is unique.")
    bus._put(statement)
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: None}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await asyncio.sleep(0.2)
        bus._put({"type": "signature", "id": "sg-1", "author": "author1", "claimId": "c-q", "statementId": "st-1", "signer": "author1", **signature})
        if signature.get("prove") or statement.get("trivial"):
            await until(lambda: worked, "the prove job")
        else:
            await until(lambda: any(e["type"] == "search" for e in bus.log), "the row's note")
            await asyncio.sleep(0.3)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    return bus, worked


async def test_a_signature_starts_no_job(monkeypatch):
    bus, worked = await run(monkeypatch, {})
    assert worked == [], "nothing runs after the signature"
    se = next(e for e in bus.log if e["type"] == "search")
    assert se["status"] == "skipped" and se["note"] == "signed · tap prove to search"
    assert next(c for c in fold(bus.log)["claims"] if c["id"] == "c-q")["record"]["search"]["status"] == "skipped"


async def test_sign_and_prove_starts_prove(monkeypatch):
    bus, worked = await run(monkeypatch, {"prove": True})
    assert worked == ["prove"] and not any(e["type"] == "search" and e.get("status") == "skipped" for e in bus.log)


async def test_a_plan_job_stops_when_every_row_of_its_plan_is_forgotten(monkeypatch):
    """The plan's job runs on the question, so forgetting its steps does not reach it: a forget of the last of its rows
    stops it, as a Stop would."""
    from agents import driver
    started = []

    async def work_plan(ctx, parent, *, request_id=None):
        ctx.setdefault("plan_rows", {})[parent["id"]] = {"c-s1", "c-s2"}
        started.append(parent["id"])
        await asyncio.sleep(100)
        return "never"
    monkeypatch.setattr(driver, "work_plan", work_plan)

    async def forever(*a, **kw):
        await asyncio.sleep(100)
    monkeypatch.setattr(driver, "work_genius", forever)
    bus = LoopBus()
    for i in (1, 2):
        bus._put({"type": "claim", "id": f"c-s{i}", "author": "server", "strokeIds": ["s-2"], "short": f"s{i}", "kind": "claim", "prose": f"step {i}"})
    logs = []
    ctx = {"bus": bus, "log": lambda *a: logs.append(" ".join(map(str, a))), "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: None}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        bus._put({"type": "request", "id": "rq-plan", "author": "author1", "claimId": "c-q", "verb": "formalise plan", "replyId": "rp-1"})
        await until(lambda: started, "the plan's job")
        bus._put({"type": "forget", "id": "f-1", "author": "author1", "claimId": "c-s1"})
        await asyncio.sleep(0.3)
        assert not any(e["type"] == "told" and e.get("status") == "cancelled" for e in bus.log), "one row left: the job goes on"
        bus._put({"type": "forget", "id": "f-2", "author": "author1", "claimId": "c-s2"})
        await until(lambda: any("plan forgotten" in l for l in logs), "the job's end: " + " | ".join(logs[-8:]))
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    assert any("every row of c-q's plan forgotten; its job stopped" in l for l in logs)


class FreshBus:
    """The bus as a driver started after the event sees it: what came before its socket is in the page's state, never in
    its inbox (PageBus)."""
    def __init__(self, inner):
        self.inner, self.before = inner, len(inner.log)

    def __getattr__(self, k):
        return getattr(self.inner, k)

    async def wait_for(self, pred, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for m in list(self.inner.log[self.before:]):
                if pred(m):
                    return m
            await asyncio.sleep(0.01)
        return None


async def started_after(monkeypatch, since_offset):
    """A "Sign and prove" that started the driver: the signature is on the page before the
    driver's socket opens; `since` is the signature's clock plus `since_offset`."""
    from agents import driver
    worked = []

    async def work_claim(ctx, claim, *, verb, **kw):
        worked.append(verb)
        return "proved"
    monkeypatch.setattr(driver, "work_claim", work_claim)

    async def forever(*a, **kw):
        await asyncio.sleep(100)
    monkeypatch.setattr(driver, "work_genius", forever)
    inner = LoopBus()
    for e in inner.log:
        if e.get("id") == "c-q":
            e.update(kind="claim", prose="The identity of $G$ is unique.")
    inner._put(STATEMENT)
    inner._put({"type": "signature", "id": "sg-1", "author": "author1", "claimId": "c-q", "statementId": "st-1", "signer": "author1", "prove": True})
    sig_ts = inner.log[-1]["ts"]
    inner._put({"type": "search", "id": "se-ready", "author": "server", "claimId": "c-q", "statementId": "st-1", "status": "ready",
                "turn": 0, "maxTurns": 0, "note": "challenge CQV1 already frozen"})
    bus = FreshBus(inner)
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: None,
           "since": sig_ts + since_offset}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        if since_offset <= 0:
            await until(lambda: worked, "the prove job")
        await asyncio.sleep(0.3)
    finally:
        inner.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    return worked


async def test_sign_and_prove_that_started_the_driver_starts_prove(monkeypatch):
    assert await started_after(monkeypatch, 0) == ["prove"], "once, though the fold shows it on every scan"


async def test_an_older_sign_and_prove_is_not_taken_again(monkeypatch):
    assert await started_after(monkeypatch, 1000) == [], "a driver started by a later event leaves an old signature alone"


async def test_sign_on_a_trivial_statement_starts_its_proof(monkeypatch):
    """Sign on a trivial statement (R-293) is its Prove: its proof is a computation, checked by the kernel."""
    bus, worked = await run(monkeypatch, {}, {**STATEMENT, "trivial": {"why": "a fact of logic"}})
    assert worked == ["prove"] and not any(e["type"] == "search" and e.get("status") == "skipped" for e in bus.log)
