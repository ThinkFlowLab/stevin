"""A row's search over fresh contexts (driver.row_contexts, agents/contexts.py, a hidden step's rule): ten turns each,
each context after a failure given a sheet written from it (or its last file), the negation started when the first
ends, and no next context after a stop that is not the prover's (a budget). And one context of `search.search` (`restart` off) stopping where it restarted."""

import asyncio

from agents import driver


class Bus:
    def __init__(self):
        self.log, self.files = [], {}

    async def events(self):
        return list(self.log)

    async def event(self, eid):
        return self.files.get(eid)


def ctx_for(bus, **formal):
    return {"bus": bus, "log": lambda *a: None, "budgets": {"formal": {"contexts": 4, "context_turns": 10, **formal}}}


def run(bus, stops, *, sheets=("", "", "", ""), **formal):
    """`stops`: per context, (turn it stopped on, its note), or "closed"."""
    asked, ran, negated = [], [], []

    async def one(on_turn, *, turns, sheet_text, start):
        k = len(ran)
        ran.append({"turns": turns, "sheet": sheet_text, "start": start})
        if stops[k] == "closed":
            return {"type": "certificate", "accepted": True}
        turn, note = stops[k]
        bus.files[f"f{k}"] = {"id": f"f{k}", "text": f"FILE {k}"}
        bus.log.append({"type": "search", "claimId": "c1", "statementId": "st1", "status": "stopped", "turn": turn,
                        "note": note, "file": f"f{k}", "lastMessage": f"error {k}"})
        return None

    async def on_turn(turn, declined=False):
        negated.append(turn)

    async def next_sheet(attempt):
        asked.append(attempt)
        return sheets[len(asked)]
    got = asyncio.run(driver.row_contexts(ctx_for(bus, **formal), {"id": "c1", "short": "c1"}, {"id": "st1"}, one, on_turn=on_turn,
                                          sheet_text=sheets[0], start="START", next_sheet=next_sheet))
    return got, ran, asked, negated


def test_four_contexts_of_ten_turns_each_after_a_failure_with_a_sheet_from_it():
    got, ran, asked, negated = run(Bus(), [(5, "the prover gave up"), (10, "no progress in 8 turns"), (3, "x"), (2, "x")],
                                   sheets=("", "SHEET 2", "SHEET 3", "SHEET 4"))
    assert got is None and [r["turns"] for r in ran] == [10, 10, 10, 10]      # a step's contexts: ten turns each
    assert [r["sheet"] for r in ran] == ["", "SHEET 2", "SHEET 3", "SHEET 4"] and ran[0]["start"] == "START"
    assert all(r["start"] is None for r in ran[1:])                            # a sheet: a fresh context, not the old file
    assert [a["file"] for a in asked] == ["FILE 0", "FILE 1", "FILE 2"] and asked[0]["message"] == "error 0"
    assert negated == [10**9]                                                 # the negation once, after the first


def test_without_a_sheet_the_next_context_starts_from_the_last_file():
    got, ran, asked, _ = run(Bus(), [(10, "the prover gave up"), "closed"])
    assert got["accepted"] and ran[1]["start"] == "FILE 0" and ran[1]["sheet"] == ""


def test_a_stop_that_is_not_the_provers_opens_no_next_context_and_one_proof_ends_it():
    _, ran, asked, negated = run(Bus(), [(3, "budget: 40 turns for claim c1"), (1, "x")])
    assert len(ran) == 1 and not asked and not negated
    got, ran, _, negated = run(Bus(), ["closed"])
    assert got["accepted"] and len(ran) == 1 and not negated
    _, ran, _, _ = run(Bus(), [(5, "x"), (5, "x"), (5, "x")], contexts=1, context_turns=40)
    assert [r["turns"] for r in ran] == [40]                                  # one context of 40: the search as it was


def test_one_loop_and_one_setting_for_a_row_and_a_step():
    """agents/contexts.py: the loop both run; `[formal] contexts` and `context_turns` set a row's contexts and a step's
    rounds alike."""
    from agents import contexts, tree
    assert contexts.of({}) == (4, 10) and contexts.of({"formal": {"contexts": 2, "context_turns": 7}}) == (2, 7)
    ran, prepared = [], []

    async def run(k):
        ran.append(k)
        return {"ok": True} if k == 2 else None

    async def next_(k, got):
        prepared.append(k)
        return True
    assert asyncio.run(contexts.over(4, run, bool, next_)) == {"ok": True} and ran == [0, 1, 2] and prepared == [0, 1]
    ran.clear()
    assert asyncio.run(contexts.over(4, run, bool, lambda k, g: asyncio.sleep(0, result=False))) is None and ran == [0]
    t = tree.Tree({"bus": None, "budgets": {"formal": {"contexts": 2}}}, {"id": "c"}, {"id": "s"}, reply=None, slots=asyncio.Semaphore(1),
                  attack=None, search=None, plan=None, restate=None, recheck=None)
    assert t.contexts == 2


# ---- the plan beside the next contexts (driver.plan_beside, R-115) ----

def race(search_ends, plan_ends, *, fails_first=True, outer_cancel_after=None):
    """`search_ends`: (seconds after the first context, what the search returns); `plan_ends`: (seconds, what the plan
    returns), or None for a plan never awaited to its end. Returns (got, log, ctx)."""
    log, ctx = [], {"log": lambda *a: None}

    async def search(after_first):
        log.append("context 1")
        if not fails_first:
            return {"type": "certificate", "accepted": True, "by": "search"}
        after_first()
        after_first()                           # once only
        log.append("context 2 begins")
        try:
            await asyncio.sleep(search_ends[0])
        except asyncio.CancelledError:
            log.append("search cancelled")
            raise
        log.append("search ends")
        return search_ends[1]

    async def plan():
        log.append("plan begins")
        try:
            await asyncio.sleep(plan_ends[0])
        except asyncio.CancelledError:
            log.append("plan cancelled, outrun" if "c1" in ctx.get("outrun", set()) else "plan cancelled, stopped")
            raise
        log.append("plan ends")
        return plan_ends[1]

    async def go():
        task = asyncio.create_task(driver.plan_beside(ctx, {"id": "c1"}, search, plan))
        if outer_cancel_after is not None:
            await asyncio.sleep(outer_cancel_after)
            task.cancel()
        return await task
    try:
        got = asyncio.run(go())
    except asyncio.CancelledError:
        got = "cancelled"
    return got, log, ctx


ACCEPTED = {"type": "certificate", "accepted": True}


def test_a_row_proved_in_its_first_context_is_never_planned():
    got, log, _ = race((0, None), (0, None), fails_first=False)
    assert got[0]["accepted"] and got[1] is False and "plan begins" not in log


def test_the_plan_starts_when_the_first_context_fails_beside_the_next_and_the_search_proving_first_supersedes_it():
    got, log, ctx = race((0.05, {**ACCEPTED, "by": "context 2"}), (5, "conditional"))
    assert got == ({**ACCEPTED, "by": "context 2"}, True)
    assert log.index("plan begins") < log.index("search ends")              # both at work at once
    assert "plan cancelled, outrun" in log and not ctx["outrun"]           # superseded, not stopped; the mark taken back


def test_the_plan_proving_first_stops_the_search():
    got, log, _ = race((5, ACCEPTED), (0.05, {**ACCEPTED, "assembled": True}))
    assert got == ({**ACCEPTED, "assembled": True}, True) and "search cancelled" in log
    got, log, _ = race((5, ACCEPTED), (0.05, "conditional"))
    assert got == ("conditional", True) and "search cancelled" in log


def test_a_search_that_ends_without_a_proof_leaves_the_row_to_the_plan_and_the_other_way_round():
    got, log, _ = race((0.01, None), (0.05, {**ACCEPTED, "assembled": True}))
    assert got[0]["assembled"] and log.index("search ends") < log.index("plan ends")
    got, log, _ = race((0.05, ACCEPTED), (0.01, None))                     # "no plan", or the tree ended open
    assert got == (ACCEPTED, True) and log.index("plan ends") < log.index("search ends")
    got, _, _ = race((0.01, None), (0.02, None))
    assert got == (None, True)


def test_a_stop_ends_both_as_a_stop():
    got, log, ctx = race((5, ACCEPTED), (5, ACCEPTED), outer_cancel_after=0.05)
    assert got == "cancelled" and "search cancelled" in log and "plan cancelled, stopped" in log and not ctx.get("outrun")


def test_the_contexts_start_the_plan_once_when_the_first_fails_and_not_after_a_budget_stop():
    started = []
    bus = Bus()

    async def one(on_turn, *, turns, sheet_text, start):
        k = len([e for e in bus.log if e["type"] == "search"])
        bus.files[f"f{k}"] = {"id": f"f{k}", "text": f"FILE {k}"}
        bus.log.append({"type": "search", "claimId": "c1", "statementId": "st1", "status": "stopped", "turn": 10,
                        "note": "x", "file": f"f{k}", "lastMessage": "e"})
        return None

    async def on_turn(turn, declined=False):
        pass

    async def next_sheet(attempt):
        return "SHEET"
    asyncio.run(driver.row_contexts(ctx_for(bus), {"id": "c1", "short": "c1"}, {"id": "st1"}, one, on_turn=on_turn,
                                    sheet_text="", start=None, next_sheet=next_sheet, after_first=lambda: started.append(1)))
    assert started == [1]
    bus2, started = Bus(), []

    async def budget(on_turn, *, turns, sheet_text, start):
        bus2.log.append({"type": "search", "claimId": "c1", "statementId": "st1", "status": "stopped", "turn": 3,
                         "note": "budget: 40 turns for claim c1", "file": None})
        return None
    asyncio.run(driver.row_contexts(ctx_for(bus2), {"id": "c1", "short": "c1"}, {"id": "st1"}, budget, on_turn=on_turn,
                                    sheet_text="", start=None, next_sheet=next_sheet, after_first=lambda: started.append(1)))
    assert started == []
