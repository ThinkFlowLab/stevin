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
