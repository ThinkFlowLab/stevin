"""What a model writes is stored whole; a text longer than what it becomes may hold is refused and said, never cut.
The records: each test feeds a text past a cap the code once had (named in the comment)."""
import asyncio
import json

from agents import coverage, sheet, toolkit
from agents.chair import actions
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import (parse_attack, parse_genius, parse_pick, parse_quick_verdict, parse_refute, parse_verdict)
from agents.search import search
from server import reports, tutor
from server.store import validate
from server.typed import SOURCE_MAX
from tests.test_agents_pure import STMT, FakeBus, FakeKernel

LONG = "Let $x_i = \\frac{1}{i}$ for $i \\ge 1$; then $\\sum_i x_i^2 < 2$, as each term is below $\\frac{1}{i(i-1)}$. " * 30   # 3 000+


def no_marker(*texts):
    return all("[cut:" not in t and "left out" not in t for t in texts)


def test_the_genius_and_the_critic_are_stored_whole():
    # before: step 1 500, source 200, further 800, testable 600 / 300, witness 600, objections and suggestions 600,
    # the quick verdict's why 300, the plan to refute's experiment 1 500, the Librarian's restatement 1 500
    reply = {"restated": "q", "outcome": "answered", "short": "s",
             "steps": [{"label": "remembered", "text": LONG, "source": "Hardy, Littlewood and Pólya, Inequalities " * 10}],
             "further": [{"kind": "question", "text": LONG}], "testable": {"statement": LONG, "domain": LONG}}
    d = parse_genius(json.dumps(reply))
    assert d["steps"][0]["text"] == LONG.strip() and d["further"][0]["text"] == LONG.strip()
    assert d["steps"][0]["source"] == reply["steps"][0]["source"].strip()
    assert d["testable"] == {"statement": LONG.strip(), "domain": LONG}
    a = parse_attack(json.dumps({**reply, "outcome": "counterexample", "witness": LONG}))
    assert a["witness"] == " ".join(LONG.split())
    v = parse_verdict(json.dumps({"verdict": "objections", "objections": [{"text": LONG, "severity": "gap"}],
                                  "suggestions": [{"text": LONG}]}))
    assert v["objections"][0]["text"] == LONG.strip() and v["suggestions"][0]["text"] == LONG.strip()
    assert parse_quick_verdict(json.dumps({"verdict": "disagree", "why": LONG}))["why"] == LONG
    assert len(parse_quick_verdict('{"verdict": "agree", "why": "' + "a b " * 400 + '}')["why"]) > 300     # the broken-JSON branch
    assert parse_refute(json.dumps({"testable": True, "experiment": LONG}))["experiment"] == LONG.strip()
    assert parse_pick(json.dumps({"paragraph": 1, "quote": "q", "polarity": "states", "restated": LONG}))["restated"] == LONG.strip()


def test_the_tree_s_readings_are_stored_whole():
    # coverage why (300), a toolkit entry's use (160), the sheet (16 000, and 16 declarations)
    assert coverage.parse_call(json.dumps({"coverage": "near", "declarations": [], "why": LONG}))["why"] == LONG
    entries, _ = asyncio.run(toolkit.parse(json.dumps({"entries": [{"lean": "theorem claim_tk_a : True := trivial", "use": LONG}]}), "claim"))
    assert entries and entries[0]["use"] == " ".join(LONG.split())
    s = sheet.parse(json.dumps({"declarations": [{"name": f"Nat.lemma_{k}", "use": "u"} for k in range(30)], "sketch": LONG * 6}))
    assert len(s["declarations"]) == 30
    text = sheet.render(s, [], [])
    assert (LONG * 6).strip() in text and no_marker(text)


class LongErrors(FakeKernel):
    """Three errors, each longer than the 400 characters `lastMessage` once held with the first error alone."""

    async def compile(self, source, names=None, **kw):
        self.calls.append(("compile", source))
        return {"ok": False, "messages": [{"severity": "error", "line": 4, "col": 2, "text": f"error {k}: " + LONG} for k in range(3)],
                "axioms": {}, "seconds": 0.1}


def test_the_search_record_holds_every_error_whole():
    ledger = Ledger(max_turns_per_claim=2)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\n" + STMT.replace("sorry", "linarith") + "```"}], ledger)
    bus = FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    asyncio.run(search(bus, llm, LongErrors(), ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=2, log=lambda *a: None))
    last = [e for e in bus.events if e["type"] == "search" and e.get("lastMessage", "").startswith("error 0")][-1]
    assert all(f"error {k}: " + LONG in last["lastMessage"] for k in range(3))


def test_the_chair_s_long_rows_are_refused_and_said_never_cut():
    # before: marked(text, SOURCE_MAX) made SOURCE_MAX plus a marker, which the server refused, and the turn ended
    claims = [{"id": "c-1", "ref": "c1", "kind": "claim", "prose": "p"}]
    long_row = "x" * (SOURCE_MAX + 500)
    block = "```actions\n" + json.dumps([{"ask": long_row}, {"write": "claim", "text": "A short claim."},
                                         {"propose": "lesson", "summary": "s", "body": "b" * 7000, "agent": "Chair", "kind": "bug"}]) + "\n```"
    shown, jobs, props, dropped = actions("Here.\n" + block, claims)
    assert [j["text"] for j in jobs] == ["A short claim."], "the long ask is not written cut"
    assert not props and len(dropped) == 2 and all("write a shorter one" in d for d in dropped)
    assert all(no_marker(j["text"]) for j in jobs)


def test_the_server_keeps_long_answers():
    # the hint (4 000), a statement check's why (2 000), a comparison's items (800), report questions (600) and
    # objections (2 000), the Chair's reply (20 000), a tutor reply's checked objections (2 000)
    assert tutor.validate_hint({"text": LONG * 3, "n": 1}) is None
    assert tutor.validate_check({"stage": "statement", "statementId": "st-1", "agree": False, "why": LONG}) is None
    assert tutor.validate_check({"stage": "comparison", "certificateId": "ce-1", "items": [{"label": tutor.CHECK_LABELS[0], "text": LONG, "improve": LONG}]}) is None
    base = {"type": "report", "id": "rs-1", "reportId": "rs-0", "status": "done"}
    assert reports.validate({**base, "objections": [{"section": "s", "text": LONG}]}) is None
    assert reports.validate({**base, "status": "asking", "questions": [LONG]}) is None
    chair = {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": [], "text": LONG * 10,
             "checked": {"verdict": "objects", "objections": [{"text": LONG}]}}
    assert validate(chair) is None


# ---- phase 2: the prover sees nothing cut ----

class NineErrors(FakeKernel):
    """Nine errors of over 2 000 characters each, and Lean's information messages, past the old caps
    of the first 5 errors and the first 8 messages, each cut at 1 500."""

    async def compile(self, source, names=None, **kw):
        self.calls.append(("compile", source))
        errs = [{"severity": "error", "line": 4, "col": 2, "text": f"error {k}: " + "unsolved goals ⊢ " + LONG[:2000]} for k in range(9)]
        info = [{"severity": "information", "line": 4, "col": 2, "text": f"info {k}: " + LONG[:2000]} for k in range(10)]
        return {"ok": False, "messages": errs + info, "axioms": {}, "seconds": 0.1}


def test_the_prover_reads_every_error_and_message_whole():
    ledger = Ledger(max_turns_per_claim=2)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\n" + STMT.replace("sorry", "  #check Nat\n  linarith") + "```"}], ledger)
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    asyncio.run(search(FakeBus(), llm, NineErrors(), ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=2, log=lambda *a: None))
    told = "\n".join(str(m.get("content")) for m in llm.sent[-1]["messages"])
    assert all(f"error {k}: unsolved goals ⊢ " + LONG[:2000] in told for k in range(9))
    assert no_marker(told) and "more error" not in told


def test_lean_s_information_is_whole():
    from agents.lean_tools import information
    msgs = [{"severity": "information", "line": 1, "col": 0, "text": f"info {k}: " + LONG} for k in range(12)]
    out = information(msgs, "example : True := by\n  " + "trivial " * 50)
    assert all(f"info {k}: " + LONG.strip() in out for k in range(12)) and no_marker(out) and "not shown" not in out


def test_the_toolkit_listing_route_and_tool_replies_reach_the_prover_whole():
    from agents.context import route_block
    from agents.tools import Tool, run_with_tools
    tk = [{"name": "claim_tk_a", "kind": "theorem", "lean": "theorem claim_tk_a (x : ℕ) : " + " + ".join(["x"] * 200) + " = 200 * x := by ring",
           "use": LONG}]
    listing = toolkit.listing(asyncio.run(toolkit.describe(None, tk)))       # what Lean read of it, recorded
    assert " + ".join(["x"] * 200) in listing and " ".join(LONG.split()) in listing
    c = {"id": "c-1", "ref": "c1", "kind": "claim", "prose": LONG * 2,
         "record": {"selected": "rp-1", "answers": [{"id": "rp-1", "outcome": "answered", "short": "s",
                                                      "steps": [{"label": "derived", "text": f"step {k}: " + LONG} for k in range(8)]}]}}
    route = route_block(c, [c])
    assert (" ".join((LONG * 2).split())) in route and all(f"step {k}: " + LONG in route for k in range(8)) and no_marker(route)

    # the briefing turn has no `more`: a long tool reply comes whole, not cut to a handle it cannot read
    async def big(_args):
        return "lemma " + LONG * 5

    llm = FakeLLM([{"tag": "prover", "match": "", "reply": '{"tool": "mathlib.get", "args": {"name": "Nat.x"}}', "once": True},
                   {"tag": "prover", "match": "", "reply": "done"}], Ledger())
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    asyncio.run(run_with_tools(llm, msgs, [Tool("mathlib.get", big, kind="search", pool="lean")], tag="prover", lean_calls=2, log=lambda *a: None))
    assert any(("lemma " + LONG * 5) in str(m.get("content")) for m in msgs) and no_marker(*[str(m.get("content")) for m in msgs])


# ---- phase 4: whole text to the calls without tools ----

def _sent(llm) -> str:
    return "\n".join(str(m.get("content")) for s in llm.sent for m in s["messages"])


def test_a_model_s_own_reply_goes_back_to_it_whole():
    # the Genius's unreadable reply was sent back cut at 4 000 characters, silently
    from agents.genius import Spent, _generate
    bad = "Not JSON yet: " + LONG * 2
    llm = FakeLLM([{"tag": "genius", "match": "", "reply": bad, "once": True},
                   {"tag": "genius", "match": "", "reply": json.dumps({"restated": "q", "outcome": "answered", "short": "s", "steps": []})}], Ledger())
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "q"}]
    asyncio.run(_generate(llm, msgs, [], Spent(), tag="genius", tool_calls=0, page_calls=0, used=[], log=lambda *a: None))
    assert any(m["role"] == "assistant" and m["content"] == bad for m in llm.sent[-1]["messages"])


def test_the_librarian_quotes_from_paragraphs_it_saw_whole():
    from agents.librarian import _pick
    para = "Theorem 2. " + LONG
    llm = FakeLLM([{"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": None})}], Ledger())
    asyncio.run(_pick(llm, "a claim", [{"paperId": "2101.00001", "page": 3, "text": para}], log=lambda *a: None))
    assert para in _sent(llm) and no_marker(_sent(llm)) and llm.unreadable == []


def test_the_exercise_comparison_reads_the_whole_proof():
    from agents.exercise import compare
    proof = "theorem t : True := by\n" + "  have h : 1 = 1 := rfl\n" * 3000          # over the old 30 000
    llm = FakeLLM([{"tag": "critic.exercise-compare", "match": "", "reply": json.dumps({"items": []})}], Ledger())
    asyncio.run(compare(llm, "Show it.", [("n1", "It is true.")], {"lean": "theorem t : True := sorry"}, {"solution": proof}))
    assert proof in _sent(llm)


def test_the_tutor_s_critic_the_corrector_and_the_report_writer_read_whole():
    from agents.chair import found_line, results_block
    from agents.report_writer import thread_text
    from agents.sage import _first_errors
    cite = {"verified": True, "passage": LONG, "label": "Hardy 1934", "sense": {"agreed": True}}
    assert LONG in found_line((cite, None))
    row = {"id": "c-1", "ref": "c1", "prose": LONG, "tutorResult": "assumed"}
    assert LONG in results_block([row], [], {})
    assert all(f"{k}: {LONG}" in thread_text([{"type": "say", "text": f"{k}: {LONG}"} for k in range(8)]) for k in range(8))
    # Sage's Corrector keeps the paper's first three errors (App. B.2), on purpose: the later ones mostly follow from the
    # first; the rest is counted
    problem = "compiler errors\n" + "\n".join(f"line {k}: error {k}" for k in range(12))
    assert "error 2" in _first_errors(problem) and "error 3" not in _first_errors(problem) and "and 9 more" in _first_errors(problem)
