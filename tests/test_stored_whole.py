"""What a model writes is stored whole: no field of an event a model's reply fills is cut; a name too long for its
field is refused and the model told, never cut (R-111)."""
import asyncio
import json

import pytest

from agents import chair, conjecturer, librarian
from agents.genius import Spent
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import name_too_long, parse_claims, parse_genius
from server import papers
from server.store import NAME_MAX, validate
from stevin_ink import Context, Reading

CLAIM = {"type": "claim", "id": "c-1", "board": "t", "page": "1", "author": "conjecturer", "t0": 1, "strokeIds": ["s1"],
         "short": "x", "prose": "p", "kind": "definition"}


def test_a_name_too_long_is_refused_and_the_reason_says_so():
    long = "the set of all integers whose fractional part " * 3
    with pytest.raises(ValueError, match="at most 80 characters"):
        parse_claims(json.dumps({"reading": "r", "claims": [{"short": "b", "prose": "p", "kind": "definition", "defines": long}]}))
    assert name_too_long("defines", "B_theta") is None and "at most 40" in name_too_long("fixes", "x" * 41)
    assert validate({**CLAIM, "defines": "x" * (NAME_MAX["defines"] + 1)}) is not None, "the server refuses one too"


def test_lists_a_model_gives_are_kept_whole():
    got = parse_claims(json.dumps({"reading": "r", "claims": [
        {"short": "a", "prose": "Assume that x > 0.", "kind": "assumption", "fixes": [f"x{i}" for i in range(15)]},
        {"short": "n", "prose": "Use c1 here.", "kind": "note", "about": [f"c{i}" for i in range(1, 16)]}]}))
    assert len(got["claims"][0]["fixes"]) == 15 and len(got["claims"][1]["about"]) == 15
    assert validate({**CLAIM, "kind": "assumption", "fixes": [f"x{i}" for i in range(15)]}) is None
    steps = [{"label": "derived", "text": f"step {i}", "hypotheses": [f"h{k}" for k in range(10)],
              "uses": [f"s{k}" for k in range(1, 16)] if i == 16 else []} for i in range(1, 17)]
    g = parse_genius(json.dumps({"restated": "r", "outcome": "answered", "short": "s", "steps": steps, "further": []}))
    assert len(g["steps"][0]["hypotheses"]) == 10 and len(g["steps"][15]["uses"]) == 15


def test_the_conjecturer_is_told_why_its_reply_was_refused():
    long = "x" * 120
    bad = json.dumps({"reading": "r", "claims": [{"short": "b", "prose": "p", "kind": "definition", "defines": long}]})
    good = json.dumps({"reading": "r", "claims": [{"short": "b", "prose": "p", "kind": "definition", "defines": "B"}]})
    llm = FakeLLM([{"tag": "conjecturer", "match": "", "once": True, "reply": bad}, {"tag": "conjecturer", "match": "", "reply": good}], Ledger())
    r, parsed = asyncio.run(conjecturer._ask(llm, Reading(kind="group", text="read"), Context(), "conjecturer", lambda *a: None))
    assert parsed["claims"][0]["defines"] == "B" and "at most 80 characters" in llm.calls[1]["last"]


def test_the_chair_keeps_every_proposal_and_the_critic_every_objection():
    acts = [{"propose": "task", "text": f"task {i}"} for i in range(11)]
    text, jobs, props, dropped = chair.actions("ok\n```actions\n" + json.dumps(acts) + "\n```", [])
    assert [p["id"] for p in props] == [f"p{i}" for i in range(1, 12)]
    ev = {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props,
          "board": "t", "page": "1", "t0": 1, "checked": {"verdict": "objects", "objections": [{"text": f"o{i}"} for i in range(15)]}}
    assert validate(ev) is None
    reading = json.dumps({"verdict": "objects", "objections": [{"text": f"objection {i}", "severity": "gap"} for i in range(15)]})
    llm = FakeLLM([{"tag": "tutor.critic", "match": "", "reply": reading}], Ledger())
    got = asyncio.run(chair.tutor_check(llm, "a reply", {"page": {"subject": "s"}}, Spent()))
    assert len(got["objections"]) == 15


def test_the_librarian_s_reason_is_kept_whole():
    why = "the same work: the record's title is the English one, " + "and its year is the translation's " * 15
    llm = FakeLLM([{"tag": t, "match": "", "reply": json.dumps({"record": 1, "why": why})} for t in ("librarian.work", "verifier.work")], Ledger())
    rec, t = asyncio.run(librarian.same_work_reading(llm, llm, {"title": "Über", "authors": ["A"], "year": 1930},
                                                     [{"title": "On"}], log=lambda *a: None))
    assert len(why) > 300 and t["why"] == why.strip() and rec == {"title": "On"}


def test_a_paper_s_notation_is_kept_whole_and_its_names_refused_when_too_long():
    base = {"type": "paperState", "id": "ps-1", "paperId": "pa-0001", "board": "t", "page": "1", "author": "librarian", "t0": 1}
    notation = [f"$x_{i}$ is the {i}-th coordinate of the point under the map, " * 16 for i in range(80)]
    ok = papers.validate_state({**base, "outline": {"results": [], "notation": notation}})
    assert ok is None and len(json.dumps(notation)) > 60_000
    assert papers.validate_state({**base, "title": "t" * (papers.TITLE_MAX + 1)}) is not None
