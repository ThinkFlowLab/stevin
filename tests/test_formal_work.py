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


# a row stopped while its answer was undecided: a Genius answer, its negation from the first turn, its plan not started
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


def test_the_record_keeps_the_newest_state_of_each_task_in_the_work_s_order():
    got = work_of(CID, {"work": BLA})
    assert [t["task"] for t in got] == ["formalise", "closing", "deciding", "computed", "proof", "negation", "plan"]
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


class PageBus:
    """A bus with a page: the claims `state` gives, the events appended, and `events()` that gives them back."""

    def __init__(self, claims):
        self.claims, self.written = claims, []

    async def append(self, ev):
        self.written.append(ev)
        return ev

    async def events(self):
        return list(self.written)

    async def state(self):
        return {"claims": self.claims, "definitions": []}


def definition_ctx(bus):
    return {"bus": bus, "llm_for": lambda r: None, "kernel": None, "log": lambda *a: None, "budgets": {}}


@pytest.mark.parametrize("compiles", [True, False])
async def test_a_definition_s_formalisation_is_on_its_own_overview(monkeypatch, compiles):
    """A definition row is stated, never proved: its overview has the formalisation alone, its stages, then stated or
    failed (R-291)."""
    from agents import driver, formaliser

    async def formalise_definition(bus, llm, kernel, cur, state, *, progress, **kw):
        await progress("the Distiller")
        return {"id": "st-d", "definition": True} if compiles else None

    monkeypatch.setattr(formaliser, "formalise_definition", formalise_definition)
    d1 = {"id": "cd", "ref": "d1", "short": "one", "kind": "definition", "record": {}}
    bus = PageBus([d1])

    async def progress(*a, **k):
        pass
    token = work.bind(bus, "cd", log=lambda *_: None)
    try:
        got = await driver.work_definition(definition_ctx(bus), d1, await bus.state(), verb="formalise", rule={}, signer=None,
                                           progress=progress)
    finally:
        work.unbind(token)
    seen = [(e["task"], e["state"], e.get("stage") or e.get("outcome")) for e in bus.written if e["type"] == "work"]
    assert seen[:2] == [("formalise", "running", "begun"), ("formalise", "running", "the Distiller")]
    if compiles:
        assert got == "awaiting signature" and seen[-1] == ("formalise", "done", "stated; the definition awaits signature")
        assert bus.written[-1]["statementId"] == "st-d"
    else:
        assert got == "no statement" and seen[-1][:2] == ("formalise", "failed")
    assert {e["claimId"] for e in bus.written} == {"cd"}


async def test_a_definition_stated_first_has_its_own_overview_and_the_claim_says_so(monkeypatch):
    """A claim's job states the definitions it uses first: their tasks go on their own rows, and the claim's
    formalisation says which row it is stating."""
    from agents import driver

    seen_on = []

    async def work_definition(ctx, cur, state, **kw):
        await work.note("formalise", "running", stage="begun")
        seen_on.append(work.state_of("formalise"))
        await work.note("formalise", "done", outcome="stated; the definition awaits signature")
        return "awaiting signature"

    monkeypatch.setattr(driver, "work_definition", work_definition)
    d1 = {"id": "cd", "ref": "d1", "short": "one", "kind": "definition", "place": 1, "record": {}}
    c2 = {"id": "c2", "ref": "c2", "short": "claim", "kind": "claim", "place": 2, "record": {}}
    bus = PageBus([d1, c2])

    async def progress(*a, **k):
        pass
    token = work.bind(bus, "c2", log=lambda *_: None)
    try:
        await work.note("formalise", "running", stage="begun")
        done = await driver.formalise_first(definition_ctx(bus), c2, await bus.state(), kinds=("definition",), rule={}, signer=None,
                                            progress=progress)
        assert work.state_of("formalise") == "running"      # the claim's own, untouched by d1's
    finally:
        work.unbind(token)
    assert done == ["d1"] and seen_on == ["running"]
    on = lambda cid: [(e["state"], e.get("stage") or e.get("outcome")) for e in bus.written if e["claimId"] == cid]
    assert on("c2") == [("running", "begun"), ("running", "stating d1 first, the definition this row uses")]
    assert on("cd") == [("running", "begun"), ("done", "stated; the definition awaits signature")]


def test_a_driver_that_ended_under_the_work_stops_it():
    """A restart or a fallen driver writes no cancel: the server's closing note on the lane says what stopped the tasks."""
    fell = {"type": "progress", "id": "pg-1", "claimId": CID, "author": "server", "lane": "formal", "done": True,
            "text": "stopped: the driver ended", "error": "the page's driver ended (exit 0) with work still open", "t0": 30}
    by = {t["task"]: t for t in work_of(CID, {"work": BLA, "progress": [fell]})}
    assert by["proof"]["state"] == "stopped" and by["proof"]["reason"] == "stopped: the driver ended"
    assert by["plan"]["reason"] == "never started: the driver ended"
    assert by["computed"]["state"] == "done"
    # an agent's ordinary note does not
    note = {**fell, "author": "formaliser", "error": None}
    assert {t["task"]: t for t in work_of(CID, {"work": BLA, "progress": [note]})}["proof"]["state"] == "running"


async def test_a_job_that_fails_says_so_on_its_tasks():
    from agents import driver

    async def broken(ctx, claim, **kw):
        await work.note("proof", "running", turn=1, of=10)
        await work.note("plan", "waiting", until="later")
        raise RuntimeError("the kernel went away")

    bus = PageBus([])
    orig = driver._work_claim
    driver._work_claim = broken
    try:
        with pytest.raises(RuntimeError):
            await driver.work_claim({"bus": bus, "log": lambda *a: None}, {"id": CID}, verb="prove")
    finally:
        driver._work_claim = orig
    last = {e["task"]: e for e in bus.written}
    assert last["proof"]["state"] == "failed" and "the kernel went away" in last["proof"]["outcome"]
    assert last["plan"]["state"] == "stopped" and last["plan"]["reason"] == "never started: the job failed"


@pytest.mark.parametrize("winner, said", [("plan", "the plan proved the row first"), ("computed", "the computed proof proved the row first"),
                                          (None, None)])
async def test_the_search_s_line_says_who_proved_the_row(winner, said):
    """A row the plan or the computed proof proved: its proof search was stopped by that, not "a proof was found"."""
    from agents import driver

    async def job(ctx, claim, **kw):
        await work.note("proof", "running", turn=3, of=10)
        if winner == "plan":
            await work.note("plan", "done", outcome="proved by the plan's steps")
        elif winner == "computed":
            await work.note("computed", "done", outcome="proved, dashed: every step closed by code")
        else:
            await work.note("plan", "done", outcome="ended open")
        return "proved"

    bus = PageBus([])
    orig = driver._work_claim
    driver._work_claim = job
    try:
        await driver.work_claim({"bus": bus, "log": lambda *a: None}, {"id": CID}, verb="prove")
    finally:
        driver._work_claim = orig
    proof = [e for e in bus.written if e["task"] == "proof"][-1]
    if said:
        assert proof["state"] == "stopped" and proof["reason"] == said
    else:
        assert proof["state"] == "done" and proof["outcome"] == "a proof was found"


def test_the_formalisation_keeps_its_stages_in_order_since_it_began():
    """Its stages, Sage's rounds among them, so the margin can say why it took the rounds it took (R-292)."""
    evs = [w("formalise", "running", 1, stage="begun"), w("formalise", "running", 2, stage="Sage: the Distiller"),
           w("formalise", "running", 3, stage="Sage: round 1 of 5: refused as trivially true; the Rater: passes"),
           w("formalise", "done", 4, outcome="the statement awaits signature"),
           w("formalise", "running", 5, stage="begun"), w("formalise", "running", 6, stage="Sage: the Formalizer")]
    assert work_of(CID, {"work": evs[:4]})[0]["steps"] == [{"stage": "Sage: the Distiller", "t0": 2},
                                                          {"stage": "Sage: round 1 of 5: refused as trivially true; the Rater: passes", "t0": 3}]
    assert work_of(CID, {"work": evs})[0]["steps"] == [{"stage": "Sage: the Formalizer", "t0": 6}]     # a Re-formalize starts again


def test_a_sage_round_says_what_the_verifier_and_the_rater_found():
    from agents import formaliser, sage
    assert sage.round_verdict(None, formaliser.TRIVIAL, []).startswith("refused as trivially true")
    assert sage.round_verdict({}, None, ["fidelity", "scope"]) == "compiled; the Rater objects: fidelity, scope"
    assert sage.round_verdict(None, "compiler errors:\nunknown identifier `Foo`", []) == "does not compile: unknown identifier `Foo`; the Rater: passes"
    assert sage.round_verdict({"lean": "x"}, None, []) == "compiled; the Rater: passes"
