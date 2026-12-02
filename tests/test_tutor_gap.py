"""Check answer locates a gap in the learner's own words and keeps its solution until asked (R-227): every step of
the answer judged and quoted, "trivial" only within reason, the place kept only where a note holds it, a gap's missing
step held back from every reader (the row's detail, the small print, the Chair, its copy of the records, the report, the hint)
until the mathematician's reveal, which changes no mark.

The answers are a recorded exercise's, the Critic's replies canned in the new shape."""

import asyncio
import json

from agents import exercise
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.prompts import EXERCISE_COMPARE
from agents.records_copy import files
from server import report_tex as rt
from server import tutor
from server.app import reveal_refusal
from server.store import fold, validate

EXERCISE = ("Let $R$ be a commutative ring with $1$, and let $x, y \\in R$ be nilpotent. Show that $x + y$ is nilpotent and "
            "that $xy$ is nilpotent, and conclude that $\\mathfrak{N}(R)$ is an ideal of $R$.")
THIRD = ("Proof of w3. Let $x, y \\in R$ be nilpotent, so that $x^n = 0$ and $y^m = 0$ for some $n, m \\geq 1$. For $x + y$ "
         "consider $(x+y)^n = 0$. Also $(xy)^n = x^n y^n = 0$, $(-x)^n = (-1)^n x^n = 0$, and $(x - y)^n = (x + (-y))^n = 0$ "
         "since $-y$ is also nilpotent.")
STEP = "Expand $(x+y)^{n+m-1}$ by the binomial theorem; in each term either $k \\ge n$ or $n+m-1-k \\ge m$."
IMPROVE = "Choose the exponent from both $n$ and $m$."
IDEAL_STEP = "For $r \\in R$, $(rx)^n = r^n x^n = 0$."


def stroke(i):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "37", "author": "a", "t0": 1000 + i, "seq": i,
            "points": [[1.0 * i, 2.0, 0.5, 0, 0, 0], [3.0 * i, 4.0, 0.6, 0, 0, 16]]}


def base(answer=THIRD):
    return [{"type": "page", "id": "pg-37", "author": "server", "kind": "tutor", "subject": "rings", "origin": {"page": "36"}, "seq": 1, "ts": 1},
            stroke(4), stroke(5),
            {"type": "claim", "id": "c-w", "author": "server", "kind": "exercise", "short": "chair-exercise", "section": 1, "level": "hard",
             "prose": EXERCISE, "strokeIds": ["s-4"], "buttons": ["check", "hint"], "seq": 11, "t0": 11},
            {"type": "claim", "id": "c-n", "author": "server", "kind": "note", "short": "chair-note", "prose": answer,
             "about": ["w1"], "strokeIds": ["s-5"], "seq": 12, "t0": 12}]


STATEMENT = {"type": "statement", "id": "st-1", "claimId": "c-w", "author": "formaliser", "name": "ChairExercise", "theorem": "w3",
             "lean": "theorem w3 : True := by sorry", "readback": "…", "seq": 20, "t0": 20}
READING = {"type": "check", "id": "ck-s", "claimId": "c-w", "author": "critic", "stage": "statement", "statementId": "st-1",
           "agree": True, "why": "the same", "seq": 21, "t0": 21}
CERT = {"type": "certificate", "id": "ce-1", "claimId": "c-w", "statementId": "st-1", "author": "kernel", "accepted": True,
        "steps": [{"name": "comparator", "ok": True}], "axioms": ["propext"], "seconds": {"comparator": 3.0},
        "env": {"toolchain": "leanprover/lean4:v4.34.1"}, "solution": "theorem w3 … := by simp", "seq": 30, "t0": 30}

ITEMS = [
    {"label": "holds", "where": "so that $x^n = 0$ and $y^m = 0$", "note": "n1", "text": ""},
    {"label": "gap", "where": "For $x + y$ consider $(x+y)^n = 0$", "note": "n1",
     "text": "The exponent does not follow from the hypotheses: $n$ was chosen for $x$ alone.",
     "counterexample": "In $\\mathbb{Z}/8$, $x = 4$, $y = 2$: $x^2 = 0$, but $(x+y)^2 = 4$.", "step": STEP, "improve": IMPROVE},
    {"label": "nitpick", "where": "Also $(xy)^n = x^n y^n = 0$", "note": "n1", "text": "Uses that $R$ is commutative, not said.",
     "improve": "Say so."},
    {"label": "gap", "where": "since $-y$ is also nilpotent.", "note": "n1",
     "text": "A condition of an ideal is not treated: multiplication by an arbitrary element of $R$.", "step": IDEAL_STEP, "improve": "Check it."},
]


def comparison(items=ITEMS, seq=31):
    return {"type": "check", "id": "ck-c", "claimId": "c-w", "author": "critic", "stage": "comparison", "certificateId": "ce-1",
            "items": items, "seq": seq, "t0": seq}


def reveal(item, seq=40, check="ck-c"):
    return {"type": "reveal", "id": f"rl-{seq}", "claimId": "c-w", "checkId": check, "item": item, "author": "w", "seq": seq, "t0": seq}


def checked(extra=()):
    return base() + [STATEMENT, READING, CERT, comparison(), *extra]


def w(events):
    return next(c for c in fold(events)["claims"] if c["kind"] == "exercise")


def comp(row):
    return next(k for k in row["record"]["checks"] if k["stage"] == "comparison")


# ---- where: kept only where a note holds it ----

def test_a_quote_is_found_in_its_note_whatever_its_dollars_spaces_and_case():
    notes = [("n1", "Proof of w3."), ("n2", THIRD)]
    assert exercise.locate("for x + y consider   (x+y)^n = 0", notes) == "n2"
    assert exercise.locate("For $x + y$ consider $(x+y)^n = 0$", notes) == "n2"
    assert exercise.locate("Proof of w3", notes) == "n1"
    assert exercise.locate("$(x+y)^{n+m-1}$ kills every term", notes) is None       # words the answer does not hold
    assert exercise.locate("", notes) is None


def test_the_comparison_names_each_note_and_keeps_a_place_only_where_one_holds_it():
    reply = {"items": [
        {"label": "holds", "where": "so that $x^n = 0$ and $y^m = 0$"},
        {"label": "gap", "where": "For $x + y$ consider $(x+y)^n = 0$", "text": "The exponent does not follow.",
         "counterexample": "Z/8, x = 4, y = 2", "step": STEP, "improve": IMPROVE},
        {"label": "gap", "where": "Then every cross-term vanishes", "text": "invented place", "step": "s"},
        {"label": "holds", "where": "words not in the answer"},          # a step that holds with no place is nothing
        {"label": "nitpick", "where": "Also $(xy)^n = x^n y^n = 0$", "text": "commutativity", "step": "not a gap's"},
        {"label": "praise", "text": "nice"}]}
    llm = FakeLLM([{"tag": "critic.exercise-compare", "match": "", "reply": json.dumps(reply)}], Ledger())
    got = asyncio.run(exercise.compare(llm, EXERCISE, [("n1", "Proof of w3."), ("n4", THIRD)], STATEMENT, CERT))
    sent = "\n".join(str(m.get("content")) for c in llm.sent for m in c["messages"])
    items = got["items"]
    assert [i["label"] for i in items] == ["holds", "gap", "gap", "nitpick"]
    assert items[0] == {"label": "holds", "text": "", "where": "so that $x^n = 0$ and $y^m = 0$", "note": "n4"}
    assert items[1]["note"] == "n4" and items[1]["step"] == STEP and items[1]["improve"] == IMPROVE and items[1]["counterexample"]
    assert items[2]["where"] == "" and items[2]["unplaced"] is True and "note" not in items[2]
    assert "step" not in items[3]                                         # a nitpick holds back nothing
    assert validate(comparison(items)) is None
    assert "(n4) Proof of w3. Let" in sent and "(n1) Proof of w3." in sent


def test_the_critic_is_told_to_judge_every_step_and_trivial_only_within_reason():
    from agents.exercise import compare_prompt
    for p in (compare_prompt("E", "A", {"lean": "L"}, {"solution": "P"}), compare_prompt("E", "A", {"lean": "L"}, None)):
        assert "For EACH step write one item" in p and '"holds"' in p
        assert "only within reason" in p and "Never for the step that carries the exercise" in p
        assert "never how to fix it" in p


# ---- the step held back until a reveal ----

def test_a_gap_s_step_is_in_no_record_until_it_is_revealed():
    row = w(checked())
    items = comp(row)["items"]
    assert [i.get("hidden", False) for i in items] == [False, True, False, True]
    assert all("step" not in i and "improve" not in i for i in items if i["label"] == "gap")
    assert items[2]["improve"] == "Say so."                               # a nitpick is shown whole
    assert items[1]["counterexample"] and items[1]["where"]               # the place, the fault and the instance are shown
    assert STEP not in json.dumps(row) and IMPROVE not in json.dumps(row)
    assert row["marks"] == ["open"]
    sp = row["smallPrint"]
    assert 'at "For $x + y$ consider $(x+y)^n = 0$" (n1)' in sp and "n$ was chosen for $x$ alone" in sp and "(and 1 more)" in sp
    assert "binomial" not in sp and "think again" in sp


def test_a_reveal_shows_that_gap_only_and_changes_no_mark():
    row = w(checked([reveal(1)]))
    items = comp(row)["items"]
    assert items[1]["step"] == STEP and items[1]["improve"] == IMPROVE and items[1]["revealed"] is True
    assert items[3].get("hidden") is True and "step" not in items[3]
    assert row["marks"] == ["open"] and row["smallPrint"] == w(checked())["smallPrint"]


def test_a_reveal_of_an_older_comparison_does_not_show_the_newer():
    newer = {**comparison(seq=50), "id": "ck-c2"}
    row = w(checked([reveal(1), newer]))
    by_id = {k["id"]: k for k in row["record"]["checks"]}
    assert by_id["ck-c"]["items"][1].get("revealed") and by_id["ck-c2"]["items"][1].get("hidden")


def test_a_gap_written_before_the_change_is_shown_as_it_was():
    old = [{"label": "gap", "text": "expand by the binomial theorem", "improve": "take n + m"}]
    row = w(base() + [STATEMENT, READING, CERT, comparison(old)])
    assert comp(row)["items"] == old
    assert "a gap in your answer: expand by the binomial theorem" in row["smallPrint"]


def test_steps_that_hold_are_no_remarks():
    holds = [ITEMS[0], {**ITEMS[0], "where": "Also $(xy)^n = x^n y^n = 0$"}]
    row = w(base() + [STATEMENT, READING, CERT, comparison(holds)])
    assert row["marks"] == ["answered"] and "remark" not in row["smallPrint"]
    row = w(base() + [STATEMENT, READING, CERT, comparison(holds + [ITEMS[2]])])
    assert row["marks"] == ["answered"] and "1 remark" in row["smallPrint"]


# ---- who may reveal what ----

def test_a_reveal_is_the_mathematician_s_on_a_gap_that_holds_a_step():
    ev = checked()
    assert validate(reveal(1)) is None
    assert validate({**reveal(1), "item": 99}) and validate({**reveal(1), "checkId": None}) and validate({**reveal(1), "item": True})
    assert reveal_refusal(ev, reveal(1), is_agent=False) is None
    assert "mathematician" in reveal_refusal(ev, reveal(1), is_agent=True)
    assert reveal_refusal(ev, reveal(0), is_agent=False)                # a step that holds has nothing to show
    assert reveal_refusal(ev, reveal(2), is_agent=False)                # nor a nitpick
    assert reveal_refusal(ev, reveal(9), is_agent=False)
    assert reveal_refusal(ev, reveal(1, check="ck-s"), is_agent=False)  # not a comparison
    assert reveal_refusal(ev, {**reveal(1), "claimId": "c-n"}, is_agent=False)


# ---- the other readers: the Chair's copy, the report, the hint ----

def test_the_chair_s_copy_of_the_records_holds_no_unrevealed_step():
    ev = checked()
    got = files(ev, fold(ev), board="t", page="37")
    log, folded = got["log.jsonl"].decode(), got["fold.json"].decode()       # JSON: look for words without a backslash
    assert "binomial" not in log and "binomial" not in folded and "r^n x^n" not in log
    ev = checked([reveal(1)])
    got = files(ev, fold(ev), board="t", page="37")
    assert "binomial" in got["log.jsonl"].decode() and "r^n x^n" not in got["log.jsonl"].decode()


def test_the_report_quotes_the_place_and_not_the_unrevealed_step():
    ev = checked()
    p = rt.Page("t", "37", ev)
    text = rt.exercise_tex(p, "w1")
    assert "consider" in text and "binomial" not in text and "1 further step of the answer hold" in text


class Bus:
    page, board = "37", "t"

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


def test_a_hint_is_aimed_at_the_place_and_never_sees_the_step():
    genius = FakeLLM([{"tag": "genius.hint", "match": "", "reply": "Which power of $x+y$ could you be sure of?"}], Ledger())
    bus = Bus(checked())
    ctx = {"bus": bus, "llm_for": lambda role: genius}
    assert asyncio.run(exercise.hint(ctx, {"id": "c-w"})) == "hint written"
    prompt = "\n".join(str(m.get("content")) for c in genius.sent for m in c["messages"])
    assert "For $x + y$ consider $(x+y)^n = 0$" in prompt and "chosen for $x$ alone" in prompt
    assert "binomial" not in prompt and "r^n x^n" not in prompt


def test_tutor_redacted_is_pure_and_keeps_indices():
    ck = comparison()
    out = tutor.redacted(ck, set())
    assert len(out["items"]) == len(ITEMS) and ck["items"][1]["step"] == STEP          # the event itself untouched
    assert tutor.redacted(READING, set()) is READING
