"""The Formaliser's work on a row, task by task (R-291): the `work` events, what the record makes of them, and that a
Stop keeps them."""
import asyncio

import pytest

from agents import work
from server.store import validate, work_of

CID = "c-2"


def w(task, state, t0, job="jb-1", **f):
    return {"type": "work", "id": f"wk-{task}-{t0}", "claimId": CID, "author": "formaliser", "task": task, "state": state,
            "t0": t0, "job": job, **f}


# the row stopped on Bla/1: a Genius answer, its negation from the first turn, its plan not started
BLA = [
    w("formalise", "running", 1, job="jb-0", stage="begun"),
    w("formalise", "running", 2, job="jb-0", stage="Sage: round 2 of 5, the Rater"),
    w("formalise", "done", 3, job="jb-0", outcome="the statement awaits signature"),
    w("closing", "running", 10), w("closing", "done", 11, outcome="not closed by a Mathlib declaration", seconds=0.5),
    w("deciding", "running", 12), w("deciding", "done", 13, outcome="not decided", seconds=3.1),
    w("computed", "running", 14, stage="a computed proof: its structure, then code closes the steps"),
    w("computed", "done", 15, outcome="The reverse direction fails: f(x) = x + 1 …", seconds=1.4),
    w("negation", "waiting", 16, until="from the first turn (a Genius answer)"),
    w("plan", "waiting", 17, until="when the first context of the proof search ends without a proof"),
    w("proof", "running", 18, context=1, contexts=4, turn=0, of=10),
    w("proof", "running", 19, context=1, contexts=4, turn=1, of=10, note="1 errors"),
    w("negation", "running", 20, reason="from the first turn: a Genius answer is the statement most likely to be false", turn=0, of=20),
    w("proof", "running", 21, context=1, contexts=4, turn=6, of=10, note="4 errors"),
]


def test_the_record_keeps_the_newest_state_of_each_task_in_the_order_they_began():
    got = work_of(CID, {"work": BLA})
    assert [t["task"] for t in got] == ["formalise", "closing", "deciding", "computed", "negation", "plan", "proof"]
    by = {t["task"]: t for t in got}
    assert by["proof"]["state"] == "running" and by["proof"]["turn"] == 6 and by["proof"]["context"] == 1
    assert by["negation"]["state"] == "running" and "Genius answer" in by["negation"]["reason"]
    assert by["plan"]["state"] == "waiting" and "first context" in by["plan"]["until"]
    assert by["computed"]["outcome"].startswith("The reverse direction fails")
    assert work_of("other", {"work": BLA}) is None and work_of(CID, {}) is None     # a page recorded before them


def test_a_stop_keeps_the_overview_and_says_what_it_stopped():
    stop = {"type": "cancel", "id": "cn-1", "claimId": CID, "lane": "formal", "job": "jb-1", "t0": 30, "requestIds": []}
    by = {t["task"]: t for t in work_of(CID, {"work": BLA, "cancel": [stop]})}
    assert by["proof"]["state"] == "stopped" and by["proof"]["reason"] == "stopped by the row's Stop"
    assert by["negation"]["state"] == "stopped"
    assert by["plan"]["state"] == "stopped" and by["plan"]["reason"].startswith("never started")
    assert by["computed"]["state"] == "done" and by["formalise"]["state"] == "done"    # what had ended stays as it ended
    # another job's Stop leaves this job's tasks alone
    other = {**stop, "job": "jb-9"}
    assert {t["task"]: t for t in work_of(CID, {"work": BLA, "cancel": [other]})}["proof"]["state"] == "running"
    # a Stop is not a type that takes `work` back
    from server.store import CANCELS
    assert all("work" not in kinds for kinds in CANCELS.values())


def test_a_new_formalisation_starts_the_overview_again():
    again = BLA + [w("formalise", "running", 40, job="jb-2", stage="begun")]
    assert [t["task"] for t in work_of(CID, {"work": again})] == ["formalise"]


def test_the_event_is_checked():
    assert validate(w("proof", "running", 1)) is None
    assert "unknown task" in validate(w("lunch", "running", 1))
    assert "unknown task or state" in validate(w("proof", "asleep", 1))


class Bus:
    def __init__(self, fail=False):
        self.events, self.fail = [], fail

    async def append(self, ev):
        if self.fail:
            raise RuntimeError("refused")
        self.events.append(ev)
        return ev


async def test_a_note_goes_to_the_bound_row_and_never_fails_the_job():
    assert await work.note("proof", "running") is None                 # nothing bound: nothing written
    bus = Bus()
    token = work.bind(bus, CID, log=lambda *_: None)
    try:
        work.statement("st-1")
        with work.doing("negation", context=None):
            assert work.current() == "negation"
            await work.note(work.current(), "running", turn=1, of=20, junk="dropped")
        await work.note("plan", "waiting", until="later")
        await work.never_started()
        assert work.current() is None and work.state_of("plan") == "stopped"
    finally:
        work.unbind(token)
    assert [(e["task"], e["state"]) for e in bus.events] == [("negation", "running"), ("plan", "waiting"), ("plan", "stopped")]
    assert bus.events[0]["statementId"] == "st-1" and "junk" not in bus.events[0] and bus.events[0]["turn"] == 1
    token = work.bind(Bus(fail=True), CID, log=lambda *_: None)
    try:
        assert await work.note("proof", "running") is None             # refused: said in the log, the job goes on
    finally:
        work.unbind(token)


async def test_the_negation_says_why_it_started_and_the_proof_who_ended_it(monkeypatch):
    """prove_or_refute on a Genius answer: the negation waits for the first turn, starts with its reason, and when it
    proves the statement false the proof search is said to be stopped by it."""
    from agents import driver
    bus = Bus()

    async def refute(ctx, claim, statement, *, turns):
        await asyncio.sleep(0.01)
        return {"type": "certificate", "accepted": True, "statementId": "neg"}

    monkeypatch.setattr(driver, "refute", refute)

    async def run_search(on_turn):
        await on_turn(1)
        await asyncio.sleep(5)

    ctx = {"budgets": {"formal": {}}, "log": lambda *_: None}
    token = work.bind(bus, CID, log=lambda *_: None)
    try:
        got = await driver.prove_or_refute(ctx, {"id": CID, "short": "x", "answerOf": "c-1"}, {"id": "st-1"}, run_search)
    finally:
        work.unbind(token)
    assert got["accepted"]
    seen = [(e["task"], e["state"], e.get("reason") or e.get("until") or e.get("outcome")) for e in bus.events]
    assert seen[0] == ("negation", "waiting", "from the first turn (a Genius answer)")
    assert seen[1][:2] == ("negation", "running") and "Genius answer" in seen[1][2]
    assert ("negation", "done", "the negation is proved: the statement is false") in seen
    assert ("proof", "stopped", "the negation was proved first") in seen


@pytest.mark.parametrize("winner", ["search", "plan"])
async def test_the_plan_waits_for_the_first_context_and_says_how_it_ended(winner):
    from agents import driver
    bus = Bus()

    async def search(after_first):
        if winner == "search":
            return {"type": "certificate", "accepted": True}
        after_first()
        await asyncio.sleep(5)

    async def plan():
        return {"type": "certificate", "accepted": True}

    token = work.bind(bus, CID, log=lambda *_: None)
    try:
        await driver.plan_beside({}, {"id": CID}, search, plan)
        await work.never_started()
    finally:
        work.unbind(token)
    seen = [(e["task"], e["state"]) for e in bus.events]
    assert seen[0] == ("plan", "waiting")
    if winner == "search":
        assert seen[-1] == ("plan", "stopped") and bus.events[-1]["reason"].startswith("never started")
    else:
        assert ("plan", "running") in seen and ("plan", "done") in seen and ("proof", "stopped") in seen
        assert next(e for e in bus.events if e["state"] == "done")["outcome"] == "proved by the plan's steps"
