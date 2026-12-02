"""An exercise (R-147 to R-149): the fifth mark `answered` by its rule and nothing
else, Check answer's stages with a fake prover and kernel, the Genius's hint, and the learning report."""

import asyncio

import pytest

from agents import exercise, formaliser, search
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import marks
from server import report_tex as rt
from server.store import fold, validate

LEAN = "theorem w_one (n : ℕ) (h : 0 < n) : 1 ≤ n := by sorry"


def stroke(i):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "2", "author": "a", "t0": 1000 + i, "seq": i,
            "points": [[1.0 * i, 2.0, 0.5, 0, 0, 0], [3.0 * i, 4.0, 0.6, 0, 0, 16]]}


def base():
    return [{"type": "page", "id": "pg-2", "author": "server", "kind": "tutor", "subject": "natural numbers", "origin": {"page": "1"},
             "seq": 1, "ts": 1},
            {"type": "say", "id": "say-2-0", "author": "w", "text": "Teach me natural numbers.", "source": "button", "opens": "tutor", "seq": 2, "ts": 2},
            {"type": "say", "id": "sy-a", "author": "w", "text": "I know Peano's axioms; it is for a paper on orders.", "source": "keyboard",
             "seq": 3, "ts": 3},
            stroke(4), stroke(5), stroke(6),
            {"type": "claim", "id": "c-y", "author": "server", "kind": "syllabus", "short": "chair-syllabus", "prose": "Syllabus\n1. Order",
             "strokeIds": ["s-4"], "sections": ["Order", "Induction"], "seq": 10, "t0": 10},
            {"type": "claim", "id": "c-w", "author": "server", "kind": "exercise", "short": "chair-exercise", "section": 1, "level": "easy",
             "prose": "Show that $1 \\le n$ for every natural number $n > 0$.", "strokeIds": ["s-5"], "buttons": ["check", "hint"], "seq": 11, "t0": 11},
            {"type": "claim", "id": "c-n", "author": "server", "kind": "note", "short": "chair-note", "prose": "Answer to w1: n = m + 1, and 1 ≤ m + 1.",
             "about": ["w1"], "strokeIds": ["s-6"], "seq": 12, "t0": 12}]


STATEMENT = {"type": "statement", "id": "st-1", "claimId": "c-w", "author": "formaliser", "name": "ChairExercise", "theorem": "w_one",
             "lean": LEAN, "readback": "For every natural number n > 0, 1 ≤ n.", "seq": 20, "t0": 20}


def cert(i="ce-1", sid="st-1", ok=True):
    return {"type": "certificate", "id": i, "claimId": "c-w", "statementId": sid, "author": "kernel", "accepted": ok,
            "steps": [{"name": "comparator", "ok": ok}], "axioms": ["propext"], "seconds": {"comparator": 3.0},
            "env": {"toolchain": "leanprover/lean4:v4.34.1", "mathlib": "abc"}, "solution": "theorem w_one … := by omega", "seq": 30, "t0": 30}


def reading(agree=True, sid="st-1", seq=21):
    return {"type": "check", "id": f"ck-s-{seq}", "claimId": "c-w", "author": "critic", "stage": "statement", "statementId": sid,
            "agree": agree, "why": "the same statement" if agree else "it drops n > 0", "seq": seq, "t0": seq}


def comparison(items, seq=31, cid="ce-1"):
    return {"type": "check", "id": f"ck-c-{seq}", "claimId": "c-w", "author": "critic", "stage": "comparison", "certificateId": cid,
            "items": items, "seq": seq, "t0": seq}


def w(events):
    return next(c for c in fold(events)["claims"] if c["kind"] == "exercise")


# ---- the mark ----

NIT = [{"label": "nitpick", "text": "say why m exists", "improve": "n ≠ 0 gives m"}]
GAP = [{"label": "gap", "text": "1 ≤ m + 1 is not argued", "improve": "use Nat.succ_le"}]


@pytest.mark.parametrize("extra, mark, says", [
    ([], ["open"], "Answer this exercise by writing a note for this row, then Check answer"),
    ([STATEMENT, reading(), cert(), comparison([])], ["answered"], "your answer holds"),
    ([STATEMENT, reading(), cert(), comparison(NIT)], ["answered"], "1 remark"),                     # a nitpick never withholds it
    ([STATEMENT, reading(), cert(), comparison(GAP)], ["open"], "a gap in your answer"),
    ([STATEMENT, reading(), cert(), comparison(GAP), comparison([], seq=32)], ["answered"], "holds"),   # the newest comparison stands
    ([STATEMENT, reading(), cert()], ["open"], "comparison with your answer is missing"),
    ([STATEMENT, reading(False), cert(), comparison([])], ["open"], "refused"),                       # the Critic's reading withholds it
    ([STATEMENT, reading(), reading(False, seq=22), cert(), comparison([])], ["open"], "refused"),    # its newest reading stands
    ([STATEMENT, cert(), comparison([])], ["open"], ""),                                              # no reading, no signature in its place
    ([STATEMENT, reading(), cert(ok=False), comparison([])], ["open"], ""),                            # the kernel's word, re-derived
])
def test_answered_is_the_rule_and_nothing_else(extra, mark, says):
    c = w(base() + extra)
    assert c["marks"] == mark, c["smallPrint"]
    assert says in c["smallPrint"]


def test_no_event_may_carry_answered():
    assert "mark" in validate({"type": "check", "id": "x", "claimId": "c-w", "stage": "comparison", "certificateId": "ce",
                               "items": [], "marks": ["answered"]})


def test_an_exercise_takes_check_and_hint_and_nothing_else():
    ex, q, y = {"kind": "exercise"}, {"kind": "question"}, {"kind": "syllabus"}
    assert marks.worked(ex, "check") and marks.worked(ex, "hint")
    assert not any(marks.worked(ex, v) for v in ("ideas", "answer", "formalise", "prove", "attack", "literature"))
    assert not marks.worked(q, "check") and not marks.worked(y, "ideas")
    assert marks.lane_of("check") == "exercise" and marks.lane_of("hint") == "genius"


# ---- Check answer ----

class Bus:
    page, board = "2", "t"

    def __init__(self, events):
        self.log = list(events)

    async def events(self):
        return list(self.log)

    async def state(self):
        return fold(self.log)

    async def append(self, ev):
        ev = dict(ev, seq=len(self.log) + 100, t0=ev.get("t0") or 1000 + len(self.log), ts=10_000 + len(self.log))
        assert validate(ev) is None, validate(ev)
        self.log.append(ev)
        return ev


def ctx(bus, verifier, seen):
    async def fake_formalise(bus_, llm, kernel, claim, claims, **kw):
        seen["formalised"] = claim
        return await bus_.append({**STATEMENT, "seq": None})

    async def fake_search(bus_, llm, kernel, ledger, claim, statement, **kw):
        seen["notes"] = kw.get("notes")
        seen["searched"] = statement["id"]
        return await bus_.append({**cert(), "seq": None})
    return {"bus": bus, "llm_for": lambda role: verifier if role == "verifier" else FakeLLM([], Ledger()), "kernel": None,
            "log": lambda *a: None, "budgets": {}, "ledger": type("L", (), {"max_turns_per_claim": 4})()}, fake_formalise, fake_search


def test_check_answer_states_reads_proves_and_compares(monkeypatch):
    seen: dict = {}
    verifier = FakeLLM([{"tag": "critic.exercise-statement", "match": "", "reply": '{"agree": true, "why": "the same"}'},
                        {"tag": "critic.exercise-compare", "match": "", "reply": '{"items": [{"label": "nitpick", "text": "say why m exists"}]}'}],
                       Ledger())
    bus = Bus(base())
    c, fake_formalise, fake_search = ctx(bus, verifier, seen)
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr(search, "search", fake_search)
    status = asyncio.run(exercise.check(c, {"id": "c-w"}))
    assert status == "answered"
    assert seen["formalised"]["kind"] == "claim" and seen["formalised"]["record"]["brief"] == []      # the answer kept out of the statement
    assert "n = m + 1" in seen["notes"]                                                                 # and given to the prover
    assert w(bus.log)["marks"] == ["answered"]
    # a second Check answer reuses the statement the Critic agreed with
    seen.clear()
    assert asyncio.run(exercise.check(c, {"id": "c-w"})) == "answered" and "formalised" not in seen


def test_a_refused_statement_ends_the_check_before_any_proof(monkeypatch):
    seen: dict = {}
    verifier = FakeLLM([{"tag": "critic.exercise-statement", "match": "", "reply": '{"agree": false, "why": "it drops n > 0"}'}], Ledger())
    bus = Bus(base())
    c, fake_formalise, fake_search = ctx(bus, verifier, seen)
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr(search, "search", fake_search)
    assert asyncio.run(exercise.check(c, {"id": "c-w"})) == "statement refused"
    assert "searched" not in seen and [e["agree"] for e in bus.log if e["type"] == "check"] == [False]
    # the driver closes the lane's note when the job ends (driver.closing_notes); then the row says why
    asyncio.run(bus.append({"type": "progress", "id": "pg-end", "claimId": "c-w", "author": "driver", "agent": "Formaliser", "lane": "exercise",
                            "text": "statement refused", "done": True}))
    assert w(bus.log)["marks"] == ["open"] and "drops n > 0" in w(bus.log)["smallPrint"]


def test_a_check_without_an_answer_says_so():
    events = [e for e in base() if e.get("id") != "c-n"]
    c, _, _ = ctx(Bus(events), FakeLLM([], Ledger()), {})
    assert asyncio.run(exercise.check(c, {"id": "c-w"})) == "no answer"


def test_a_hint_sees_the_answer_and_the_hints_given():
    genius = FakeLLM([{"tag": "genius.hint", "match": "", "reply": "Every n > 0 is a successor."}], Ledger())
    bus = Bus(base() + [{"type": "hint", "id": "h0", "claimId": "c-w", "author": "genius", "text": "What is n if n ≠ 0?", "n": 1, "seq": 40}])
    c = {"bus": bus, "llm_for": lambda role: genius}
    assert asyncio.run(exercise.hint(c, {"id": "c-w"})) == "hint written"
    prompt = genius.prompts[-1]
    assert "n = m + 1" in prompt and "What is n if n ≠ 0?" in prompt and "Never the solution" in prompt.replace("never the solution", "Never the solution")
    assert [h["n"] for h in w(bus.log)["record"]["hints"]] == [1, 2]


# ---- the learning report ----

def test_a_tutor_page_is_written_up_as_a_learning_report():
    events = base() + [STATEMENT, reading(), cert(), comparison(NIT)]
    p = rt.Page("t", "2", events)
    bib = rt.bibliography(p, {})
    prose = rt.default_prose(p, bib)
    assert tuple(prose) == rt.LEARNING_SECTIONS and rt.facts_section(p) == "exercises"
    for sec, text in prose.items():          # code's own prose may set a mark; a writer's may not
        assert [w for w in rt.check_prose(text, p, bib, sec) if "stevinmark" not in w] == [], sec
    assert "Peano" in prose["why"] and r"\syllabus{y1}" in prose["covered"] and r"\exercise{w1}" in prose["exercises"]
    tex = rt.document(p, rt.complete(prose, p, bib), title="t", author="a", date="d", commit="c", bib=bib, files={}, figure_files={},
                      listing=[], how="")
    assert "What the exercises showed" in tex and r"\stevinmark{answered}" in tex and "The exercises in Lean" in tex
    assert "say why m exists" in tex and "Introduction" not in tex


def test_the_gates_know_the_learning_macros():
    p = rt.Page("t", "2", base())
    assert rt.check_prose(r"\exercise{y1}", p, {}, "exercises") == [r"\exercise{y1}: y1 is not an exercise"]
    assert rt.check_prose(r"\textsf{answered}", p, {}, "exercises")


def test_a_research_report_names_the_tutor_page():
    events = [{"type": "page", "id": "pg-1-to-2", "author": "server", "tutorPage": {"page": "2", "subject": "natural numbers"}, "seq": 1}]
    p = rt.Page("t", "1", events)
    bib = rt.bibliography(p, {})
    tex = rt.document(p, rt.default_prose(p, bib), title="t", author="a", date="d", commit="c", bib=bib, files={}, figure_files={},
                      listing=[], how="")
    assert "Background studied on a tutor page of this board: page 2 (natural numbers)" in tex


# ---- in the driver's loop: the tutor writes the syllabus and an exercise; no Genius on it; Hints and Check reach their jobs ----

async def test_in_the_loop_an_exercise_takes_its_two_taps_and_no_genius(monkeypatch):
    import time
    from agents import driver
    from tests.test_chair_task import LoopBus, call, until

    ran: list[str] = []

    async def no_genius(ctx, claim, **kw):
        ran.append(f"genius {claim.get('kind')} {kw.get('verb')}")
        return "answered"

    async def fake_check(ctx, claim, **kw):
        ran.append(f"check {claim['id']}")
        return "answered"

    async def fake_hint(ctx, claim, **kw):
        ran.append(f"hint {claim['id']}")
        return "hint written"
    monkeypatch.setattr(driver, "work_genius", no_genius)
    monkeypatch.setattr(exercise, "check", fake_check)
    monkeypatch.setattr(exercise, "hint", fake_hint)
    llm = FakeLLM([call("page.syllabus", sections=["Order", "Induction"]),
                   call("page.write", kind="exercise", text="Show that $1 \\le n$ for every $n > 0$.", section="1", level="easy"),
                   {"tag": "chair", "match": "", "reply": "Here is the syllabus, and a first exercise: w1."}], Ledger())
    bus = LoopBus()
    now = int(time.time() * 1000)
    bus.log.insert(0, {"type": "page", "id": "pg-1", "author": "server", "kind": "tutor", "subject": "natural numbers", "seq": 0, "ts": 0,
                       "board": "t", "page": "1"})
    bus.log.append({"type": "say", "id": "sy-1", "author": "w", "text": "Teach me natural numbers.", "source": "button", "opens": "tutor",
                    "seq": len(bus.log) + 1, "ts": now, "board": "t", "page": "1"})
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}, "tutor": {}}, "llm_for": lambda role: llm}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await until(lambda: any(e["type"] == "chair" for e in bus.log), "the tutor's reply")
        st = fold(bus.log)
        y = next(c for c in st["claims"] if c["kind"] == "syllabus")
        ex = next(c for c in st["claims"] if c["kind"] == "exercise")
        assert y["ref"] == "y1" and y["sections"] == ["Order", "Induction"] and ex["ref"] == "w1"
        assert ex["section"] == 1 and ex["level"] == "easy" and ex["buttons"] == ["check", "hint"]
        bus._put({"type": "request", "id": "rq-h", "claimId": ex["id"], "verb": "hint", "author": "w"})
        bus._put({"type": "request", "id": "rq-c", "claimId": ex["id"], "verb": "check", "author": "w"})
        await until(lambda: len(ran) >= 2, "the two jobs")
        await asyncio.sleep(0.3)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    # the harness's own question is answered unasked, as every question is; the exercise, written since, is not
    assert sorted(r for r in ran if not r.startswith("genius question")) == sorted([f"hint {ex['id']}", f"check {ex['id']}"])
    assert not any(r.startswith("genius exercise") for r in ran)
    told = [e for e in bus.log if e["type"] == "told" and e.get("claimId") == ex["id"]]
    assert {t["lane"] for t in told} == {"genius", "exercise"}


def test_a_lasso_that_names_an_exercise_is_its_answer():
    """An answer written to w2 is not marked as a claim. The rows of a lasso that names an exercise
    are notes on it, whatever kind the Conjecturer gave them; a question stays a question."""
    from agents import conjecturer
    page = [{"ref": "w2", "kind": "exercise", "short": "ex"}, {"ref": "c4", "kind": "claim", "short": "c"}]
    parsed = {"reading": "Answer to w2: $72 = 2^3 \\cdot 3^2$. So $v_2(72) = 3$.",
              "claims": [{"prose": "Answer to w2: $72 = 2^3 \\cdot 3^2$", "kind": "claim"}, {"prose": "$v_2(72) = 3$", "kind": "claim"}]}
    assert conjecturer.answers_to(parsed, page) == ["w2"]
    assert conjecturer.answers_to({**parsed, "reading": "see c4", "claims": [{"prose": "c4 holds", "kind": "claim"}]}, page) == []
    assert conjecturer.answers_to(parsed, [{"ref": "c4", "kind": "claim"}]) == []           # no exercise on the page: as ever

    class B:
        def __init__(self): self.log = []
        async def append(self, ev): self.log.append(ev); return ev
    bus = B()
    parsed["claims"] = [{"short": "a", "prose": "Answer to w2: $72 = 2^3 \\cdot 3^2$", "kind": "claim", "symbols": {}, "dependsOn": [], "buttons": ["formalise"]},
                        {"short": "b", "prose": "Is $v_2$ additive?", "kind": "question", "symbols": {}, "dependsOn": [], "buttons": []}]
    asyncio.run(conjecturer._write_rows(bus, {"id": "r-1", "strokeIds": ["s-1"]}, parsed, page, {"seconds": 1.0}, lambda *a: None))
    assert [(e["kind"], e.get("about")) for e in bus.log] == [("note", ["w2"]), ("question", None)]
    assert bus.log[0]["buttons"] == [] and validate({**bus.log[0], "type": "claim", "id": "c-x"}) is None


# ---- Check answer when the prover does not close: the Critic still compares, the mark never moves ----

def unproved(items, seq=31, sid="st-1"):
    return {"type": "check", "id": f"ck-u-{seq}", "claimId": "c-w", "author": "critic", "stage": "comparison", "statementId": sid,
            "unproved": True, "items": items, "seq": seq, "t0": seq}


@pytest.mark.parametrize("extra, says", [
    ([STATEMENT, reading(), unproved([])], "no gap found in your answer"),
    ([STATEMENT, reading(), unproved(NIT)], "1 remark"),
    ([STATEMENT, reading(), unproved(GAP)], "a gap in your answer"),
])
def test_a_comparison_without_a_proof_never_makes_answered(extra, says):
    c = w(base() + extra)
    assert c["marks"] == ["open"], c["smallPrint"]
    assert says in c["smallPrint"] and "not backed by a Lean proof" in c["smallPrint"]


def test_a_comparison_names_a_certificate_or_says_it_is_unproved():
    assert validate(unproved([])) is None
    assert validate({**unproved([]), "unproved": False}) is not None          # neither a certificate nor unproved
    assert validate({k: v for k, v in unproved([]).items() if k != "statementId"}) is not None
    assert validate({**unproved([]), "certificateId": "ce-1"}) is not None    # not both


def test_check_answer_compares_even_when_the_proof_does_not_close(monkeypatch):
    seen: dict = {}
    verifier = FakeLLM([{"tag": "critic.exercise-statement", "match": "", "reply": '{"agree": true, "why": "the same"}'},
                        {"tag": "critic.exercise-compare", "match": "",
                         "reply": '{"items": [{"label": "gap", "where": "1 ≤ m + 1", "text": "not argued", "step": "Nat.succ_le"}]}'}],
                       Ledger())
    bus = Bus(base())
    c, fake_formalise, _ = ctx(bus, verifier, seen)

    async def no_proof(bus_, llm, kernel, ledger, claim, statement, **kw):
        return None
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr(search, "search", no_proof)
    status = asyncio.run(exercise.check(c, {"id": "c-w"}))
    assert status == "a gap in the answer (1), unproved"
    comps = [e for e in bus.log if e["type"] == "check" and e["stage"] == "comparison"]
    assert len(comps) == 1 and comps[0]["unproved"] is True and "certificateId" not in comps[0] and comps[0]["statementId"] == "st-1"
    asyncio.run(bus.append({"type": "progress", "id": "pg-end", "claimId": "c-w", "author": "driver", "agent": "Critic", "lane": "exercise",
                            "text": status, "done": True}))
    assert w(bus.log)["marks"] == ["open"] and "not backed by a Lean proof" in w(bus.log)["smallPrint"]
    assert "a gap in your answer" in w(bus.log)["smallPrint"]
    assert "the proof did not close from your answer" not in w(bus.log)["smallPrint"]


def test_the_unproved_comparison_prompt_says_there_is_no_proof():
    with_proof = exercise.compare_prompt("E", "A", {"lean": "L"}, {"solution": "S"})
    without = exercise.compare_prompt("E", "A", {"lean": "L"}, None)
    assert "the kernel accepted" in with_proof and "S" in with_proof
    assert "no Lean proof" in without and "is no evidence against the answer" in without
