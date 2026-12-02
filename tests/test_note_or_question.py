"""A note asks for nothing; ink that asks for an answer is a question, even when it names a row. A question
read as a note steers every later job on its row and is never answered. And an ill-posed answer that finds a row at
fault shows on that row."""

import json

import pytest

from agents.schemas import parse_claims, parse_genius, settle_kind
from server.store import fold

# what one model wrote as notes on a recorded page (seq 2548 to 3600)
PAGE_18 = ["How do I repair c15?", "Question: How do I repair C15?", "How do I repair c16? Please propose a reformulation.",
           "Question: How do I repair $c_{16}$? Please propose a reformulation.", "Please propose a reformulation of $C_{16}$",
           "Please propose a reformulation of C16 using sets, predicates, or other first-order logic.",
           "Reformulate C17 using sets, predicates, or other first-order logic"]
NOTES = ["use induction on n", "this is c3 with p = 2", "see d1 on page 1", "ignore the earlier answer", "try the Cauchy-Schwarz route",
         "f2 with the labels larger", "Prefer a proof by contradiction for c4."]


@pytest.mark.parametrize("prose", PAGE_18)
def test_a_note_that_asks_is_a_question(prose):
    assert settle_kind("note", prose) == "question"


@pytest.mark.parametrize("prose", NOTES)
def test_a_note_that_asks_nothing_stays_a_note(prose):
    assert settle_kind("note", prose) == "note"


def test_the_rows_it_named_become_what_the_question_depends_on():
    reply = json.dumps({"reading": "How do I repair c16?", "agrees_with_record": True, "disagreement": None,
                        "claims": [{"short": "repair-c16", "prose": "How do I repair c16?", "kind": "note", "about": ["c16"], "depends_on": []}]})
    (row,) = parse_claims(reply)["claims"]
    assert row["kind"] == "question" and row["dependsOn"] == ["c16"] and "about" not in row
    assert row["buttons"] == ["ideas", "literature"]


def genius(**kw):
    d = {"restated": "r", "outcome": "ill-posed", "short": "d28 makes it false: the game can end with no entry above 1.",
         "steps": [{"kind": "definition", "label": "derived", "text": "Let every $a_i \\ge 2$ and not all equal.", "hypotheses": []}],
         "further": [], "testable": None, "blames": ["d28", "zz", "p1/d2"]}
    d.update(kw)
    return json.dumps(d)


def test_an_ill_posed_answer_keeps_the_rows_it_blames():
    assert parse_genius(genius())["blames"] == ["d28", "p1/d2"]
    assert "blames" not in parse_genius(genius(outcome="answered"))       # only an ill-posed answer blames


def test_the_blamed_row_carries_the_answer_and_the_repair_step():
    evs = [{"type": "stroke", "id": "s1", "points": [[0, 0, 0.5, 0, 0, 0], [1, 1, 0.5, 0, 0, 1]], "seq": 1},
           {"type": "stroke", "id": "s2", "points": [[0, 50, 0.5, 0, 0, 0], [1, 51, 0.5, 0, 0, 1]], "seq": 2},
           {"type": "claim", "id": "c-d", "strokeIds": ["s1"], "short": "d", "prose": "Let $a_i \\ge 1$", "kind": "definition", "seq": 3},
           {"type": "claim", "id": "c-q", "strokeIds": ["s2"], "short": "q", "prose": "How do I repair c1?", "kind": "question", "seq": 4}]
    st = fold(evs)
    d_ref = next(c["ref"] for c in st["claims"] if c["id"] == "c-d")
    q_ref = next(c["ref"] for c in st["claims"] if c["id"] == "c-q")
    reply = {"type": "reply", "id": "rp-1", "claimId": "c-q", "author": "genius", "mode": "answer", "stage": "full", "outcome": "ill-posed",
             "short": "the definition is too weak", "restated": "r", "blames": [d_ref], "further": [], "objections": [], "rounds": 1,
             "steps": [{"kind": "claim", "label": "derived", "text": "x"}, {"kind": "definition", "label": "derived", "text": "Let $a_i \\ge 2$"}], "seq": 5}
    st = fold(evs + [reply])
    d = next(c for c in st["claims"] if c["id"] == "c-d")
    assert d["record"]["blamed"] == [{"replyId": "rp-1", "claimId": "c-q", "ref": q_ref, "short": "the definition is too weak", "repairs": [2]}]
    assert d["marks"] == ["open"]                                           # not a mark
    q = next(c for c in st["claims"] if c["id"] == "c-q")
    assert "blamed" not in q["record"]
