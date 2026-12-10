"""A plan formalised in one call (R-90): agents/formaliser.formalise_chain and the driver's plan helpers,
against a scripted model and a stub kernel. Fast."""

import asyncio
import json
import pytest

from agents import driver, formaliser, page_lean
from agents.ledger import Ledger
from agents.llm import FakeLLM


def P(body: str) -> str:
    """A statement as code writes it today: the page's file, its theorem in `namespace Page` (a statement from before
    the page's namespace is formalised again before a plan's steps are searched)."""
    from agents import page_lean
    return page_lean.page_file([], body)


class Kernel:
    """Compiles clean unless the statement says BAD; the Formaliser's trivial copy never proves anything here."""

    def __init__(self):
        self.challenges = []

    async def compile(self, source, names, **kw):
        lines = source.splitlines()
        copy = next((i for i, l in enumerate(lines, 1) if "_trivial" in l), None)
        own = "\n".join(lines[:copy - 1] if copy else lines)
        msgs = [{"severity": "error", "line": 3, "col": 0, "text": "unknown identifier BAD"}] if "BAD" in own else []
        if copy:
            msgs.append({"severity": "error", "line": copy + 2, "col": 0, "text": "Tactic `assumption` failed"})
        return {"messages": msgs, "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}

    async def add_challenge(self, name, lean):
        self.challenges.append(name)
        return 200, {"built": True}


class Bus:
    page = "1"

    def __init__(self):
        self.events = []

    async def append(self, ev):
        self.events.append(ev)
        return ev


def stmt(theorem, body="(x : ℝ) : x ^ 2 ≥ 0"):
    return f"import Mathlib\n\ntheorem {theorem} {body} := by\n  sorry\n"


ROWS = [{"id": "c-rp-s2", "ref": "c2", "short": "amgm-s2", "kind": "claim", "prose": "d^2 >= 0", "replyId": "rp", "item": "s2",
         "sketch": {"hypotheses": ["x y real"], "argument": "1. let d = x - y\n2. d^2 >= 0\n3. x^2+y^2-2xy = d^2"}},
        {"id": "c-rp-s3", "ref": "c3", "short": "amgm-s3", "kind": "claim", "prose": "x^2+y^2-2xy = d^2", "replyId": "rp", "item": "s3"},
        {"id": "cc", "ref": "c1", "short": "amgm", "kind": "claim", "prose": "x^2+y^2 >= 2xy"}]


def test_a_plan_is_stated_in_one_call_and_a_failed_item_is_asked_for_again_alone_beside_the_others():
    chain = {"statements": [{"ref": "c2", "lean": stmt("claim_amgm_s2"), "audit": [{"notion": "pow", "meaning": "power"}], "gaps": []},
                            {"ref": "c3", "lean": stmt("claim_amgm_s3", "(x y : ℝ) : BAD"), "audit": [], "gaps": []},
                            {"ref": "c1", "lean": stmt("claim_amgm", "(x y : ℝ) : x ^ 2 + y ^ 2 ≥ 2 * x * y"), "audit": [], "gaps": []}]}
    fixed = json.dumps({"lean": stmt("claim_amgm_s3", "(x y : ℝ) : x ^ 2 + y ^ 2 - 2 * x * y = (x - y) ^ 2"), "audit": [], "gaps": []})
    llm = FakeLLM([{"tag": "formaliser", "match": "other statements of this plan", "reply": fixed},
                   {"tag": "formaliser", "match": "State these items", "reply": json.dumps(chain)},
                   {"tag": "readback", "match": "readback", "reply": "for every real x, x squared is non-negative"}], Ledger())
    bus, kernel = Bus(), Kernel()
    out = asyncio.run(formaliser.formalise_chain(bus, llm, kernel, ROWS[2], ROWS, ROWS, argument=ROWS[0]["sketch"]["argument"],
                                                 versions={"cc": 2}, log=lambda *a: None))
    assert [out[c["id"]]["type"] for c in ROWS] == ["statement"] * 3
    assert [e["claimId"] for e in bus.events] == ["c-rp-s2", "c-rp-s3", "cc"] and all(e["plan"] == "cc" for e in bus.events)
    assert "(x - y) ^ 2" in out["c-rp-s3"]["lean"], "the item that failed was asked for again alone"
    assert out["cc"]["version"] == 2 and kernel.challenges == ["CAmgmS2V1", "CAmgmS3V1", "CAmgmV2"]
    calls = [c for c in llm.calls if c["tag"] == "formaliser"]
    assert len(calls) == 2, "one call for the plan, one for the item that failed"
    first, again = calls[0]["last"], calls[1]["last"]
    assert "claim_amgm_s2" in again
    assert "1. ref c2 · theorem claim_amgm_s2 · kind claim: d^2 >= 0 (hypotheses: x y real)" in first
    assert "3. ref c1 · theorem claim_amgm · kind claim · the claim the plan proves" in first and "1. let d = x - y" in first
    assert "claim_amgm (x y : ℝ) : x ^ 2 + y ^ 2 ≥ 2 * x * y" in again, "the accepted siblings go with the second ask"


def test_a_gap_in_the_plan_is_that_items_answer_and_nothing_is_published_for_it():
    chain = {"statements": [{"ref": "c2", "lean": stmt("claim_amgm_s2")}, {"ref": "c3", "gap": "a notion of d"},
                            {"ref": "c1", "lean": stmt("claim_amgm", "(x y : ℝ) : x ^ 2 + y ^ 2 ≥ 2 * x * y")}]}
    llm = FakeLLM([{"tag": "formaliser", "match": "State these items", "reply": json.dumps(chain)},
                   {"tag": "readback", "match": "readback", "reply": "r"}], Ledger())
    bus = Bus()
    out = asyncio.run(formaliser.formalise_chain(bus, llm, Kernel(), ROWS[2], ROWS, ROWS, log=lambda *a: None))
    assert out["c-rp-s3"] == {"gap": "a notion of d", "model": "fake"}
    assert [e["claimId"] for e in bus.events] == ["c-rp-s2", "cc"]


def test_the_rows_of_a_plan_are_its_claim_steps_in_order_then_the_row_when_it_is_a_claim():
    claims = [{"id": "q", "kind": "question"}, {"id": "a3", "replyId": "rp", "item": "s3", "kind": "claim"},
              {"id": "d1", "replyId": "rp", "item": "s1", "kind": "definition"}, {"id": "a2", "replyId": "rp", "item": "s2"},
              {"id": "x", "replyId": "other", "item": "s1", "kind": "claim"}]
    assert [c["id"] for c in driver.plan_of(claims, "rp", claims[0])] == ["a2", "a3"]
    assert [c["id"] for c in driver.plan_of(claims, "rp", {"id": "p", "kind": "claim"})] == ["a2", "a3", "p"]


def test_a_plan_request_is_done_when_its_job_left_its_record():
    req = {"id": "rq", "verb": "formalise plan", "t0": 5, "replyId": "rp"}
    assert not driver.request_done(req, {"statement": {"t0": 9}})
    assert driver.request_done(req, {"told": [{"requestId": "rq"}]})


# ---- R-91: the steps at once, from the earlier steps' statements; put together afterwards ----

from agents import assemble, search  # noqa: E402

S1 = {"claimId": "a1", "ref": "c2", "theorem": "claim_s1", "lean": P("theorem claim_s1 (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry")}
S2 = {"claimId": "a2", "ref": "c3", "theorem": "claim_s2", "lean": P("theorem claim_s2 (x : ℝ) : 0 ≤ x ^ 2 + 1 := by\n  sorry")}


def test_a_stub_whose_definitions_are_worded_otherwise_than_the_rows_is_left_out():
    """One row signed with `((fun w …)^[n]) 0`, another with `(fun w …)^[n] 0`: the same `def z`, else every compile
    of the second, and its plan's proof, fails on "`z` has already been declared". Layout aside, one wording is one."""
    z = [{"names": ["z"], "decl": "def z (n : ℕ) : ℕ := n + 1"}]
    z2 = [{"names": ["z"], "decl": "def z (n : ℕ) : ℕ := (n + 1)"}]
    own = P("theorem claim_p : 0 < z 0 := by\n  sorry").replace("namespace Page\n", "namespace Page\n\n" + page_lean.section(["z"], z[0]["decl"]) + "\n", 1)
    same = {**S1, "lean": page_lean.page_file([{"names": ["z"], "decl": "def z (n : ℕ) : ℕ :=  n + 1"}], "theorem claim_s1 : 0 < z 1 := by\n  sorry")}
    other = {**S2, "lean": page_lean.page_file(z2, "theorem claim_s2 : 0 < z 2 := by\n  sorry")}
    plain = {**S1, "theorem": "claim_s3", "lean": S1["lean"].replace("claim_s1", "claim_s3")}
    kept, out = assemble.compatible([same, other, plain], own)
    assert [s["theorem"] for s in kept] == ["claim_s1", "claim_s3"] and out == [{**other, "names": ["z"]}]
    assert assemble.compatible([other, same], P("theorem claim_p : True := by\n  sorry")) == ([other], [{**same, "names": ["z"]}]), \
        "the first stub's wording stands when the row defines nothing"


def test_a_search_records_the_stubs_left_out_and_the_row_says_so():
    """A stub left out is said on the page, not only in the driver's log."""
    from agents.ledger import Ledger as L
    from server.marks import left_print, mark_of
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": P("theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry")}
    left = [{"ref": "c21", "names": ["z", "r"]}]
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\nimport Mathlib\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry\n```"}], L())
    bus = Bus()
    asyncio.run(search.search(bus, llm, StubKernel(), L(), {"id": "p", "short": "p"}, stmt, max_turns=2, log=lambda *a: None, left_out=left))
    records = [e for e in bus.events if e["type"] == "search"]
    assert records and all(e["leftOut"] == left for e in records)
    events = [{"type": "claim", "id": "p", "short": "p", "prose": "p"}, {"type": "statement", "id": "st", "claimId": "p", **stmt},
              {"type": "signature", "claimId": "p", "statementId": "st"}, records[-1]]
    by = {}
    for e in events:
        by.setdefault(e["type"], []).append(e)
    m = mark_of(events[0], by)
    assert m.marks == ["open"] and m.small_print.endswith(" · c21 not used: its z, r are worded otherwise than this row's"), m.small_print
    assert left_print([{"ref": "c21", "names": ["z"]}]) == "c21 not used: its z is worded otherwise than this row's"
    three = [{"ref": f"c{i}", "names": ["z"]} for i in (21, 23, 24)]
    assert left_print(three) == "c21 (z), c23 (z), c24 (z) not used: their definitions are worded otherwise than this row's"
    five = three + [{"ref": "c25", "names": ["r"]}, {"ref": "c26", "names": ["r"]}]
    assert left_print(five) == "c21 (z), c23 (z), c24 (z) and 2 more not used: their definitions are worded otherwise than this row's"


def test_a_plans_prover_names_its_helpers_as_it_likes_and_never_restates_a_stub():
    ok = "import Mathlib\n\nlemma claim_p_aux : True := trivial\n\ntheorem claim_p : True := by\n  trivial\n"
    assert assemble.name_problems(ok, "claim_p", [S1]) is None
    assert "do not restate claim_s1" in assemble.name_problems(S1["lean"].replace("sorry", "positivity") + ok, "claim_p", [S1])
    assert assemble.name_problems(ok.replace("claim_p_aux", "aux"), "claim_p", [S1]) is None, "a helper named as the prover likes (R-252)"


class StubKernel:
    """Compiles clean; a file that names a stub gets `sorryAx` among the theorem's axioms, as Lean reports it."""

    def __init__(self):
        self.sources, self.imported = [], []

    async def compile(self, source, names, inspect=False, **kw):
        self.sources.append(source)
        self.imported.append("\n".join((kw.get("modules") or {}).values()))
        uses = any(f"{s['theorem']} x" in source for s in (S1, S2))
        from tests.test_hidden_subgoals import fake_inspect      # Lean's `uses`, stood in for
        return {"messages": [], "axioms": {n: ["propext"] + (["sorryAx"] if uses else []) for n in names}, "seconds": 0.1,
                **({"inspect": fake_inspect(source, kw.get("modules"))} if inspect else {})}

    async def certify(self, *a, **k):
        raise AssertionError("a conditional proof is never certified as it stands")


def test_a_proof_from_the_stubs_is_conditional_names_what_it_used_and_is_not_certified():
    from agents.ledger import Ledger as L
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": P("theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry")}
    proof = "```lean\nimport Mathlib\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  have := claim_s2 x\n  linarith\n```"
    restate = "```lean\nimport Mathlib\n\n" + S2["lean"].split("\n", 2)[2].replace("sorry", "positivity") + "\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry\n```"
    llm = FakeLLM([{"tag": "prover", "match": "do not restate", "reply": proof}, {"tag": "prover", "match": "", "reply": restate}], L())
    bus, kernel = Bus(), StubKernel()
    out = asyncio.run(search.search(bus, llm, kernel, L(), {"id": "p", "short": "p"}, stmt, max_turns=4, log=lambda *a: None,
                                    stubs=[S1, S2]))
    assert out["type"] == "search" and out["status"] == "conditional" and out["assumes"] == ["a2"]
    assert "have := claim_s2 x" in out["solution"] and "claim_s1" not in out["solution"], "the prover's own text, without the stubs"
    assert "theorem claim_s1 (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry" in kernel.imported[0], "the stubs were imported in the compile"
    assert "theorem claim_s1" not in kernel.sources[0], "never pasted into the prover's file"
    assert len(kernel.sources) == 3, ("the restated stub was refused before compiling; then the turn, its acceptance as a "
                                      "part with the stubs as modules, and Lean's reading of the uses")
    assert "namespace Page" in kernel.sources[1], "a file from before the namespace is read inside it"
    assert "The signed statements of the earlier steps of this plan" in llm.calls[0]["last"]


def test_a_proved_row_too_long_to_paste_goes_by_statement_and_a_proof_from_it_is_put_together_next():
    """A long accepted file (44 573 characters) is never dropped from another row's search without a word."""
    from agents.ledger import Ledger as L
    big = {"short": "big", "claimId": "a2", "ref": "c17", "theorem": "claim_s2", "lean": S2["lean"],
           "solution": S2["lean"].replace("sorry", "positivity" + "\n  -- long" * 9000), "t0": 2}
    small = {"short": "small", "claimId": "a1", "ref": "c3", "theorem": "claim_s1", "lean": S1["lean"],
             "solution": S1["lean"].replace("sorry", "positivity"), "t0": 1}
    pasted, by_statement, left = search.split_proved([big, small])
    assert [d["ref"] for d in pasted] == ["c3"] and left == [] \
        and by_statement == [{"claimId": "a2", "ref": "c17", "theorem": "claim_s2", "lean": S2["lean"], "proved": True}]
    note = search.stubs_note(by_statement, "claim_p")
    assert "already proved on this page" in note and "earlier steps of this plan" not in note and "theorem claim_s2" in note
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": P("theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry")}
    proof = "```lean\nimport Mathlib\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  have := claim_s2 x\n  linarith\n```"
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": proof}], L())
    out = asyncio.run(search.search(Bus(), llm, StubKernel(), L(), {"id": "p", "short": "p"}, stmt, max_turns=4, log=lambda *a: None,
                                    stubs=by_statement))
    assert out["status"] == "conditional" and out["assumes"] == ["a2"] and "put together with their proofs next" in out["lastMessage"]
    assert "already proved on this page" in llm.calls[0]["last"]


def test_every_proved_row_reaches_the_prover_the_named_first_as_proofs_while_they_fit_the_rest_as_statements():
    # the prover sees nothing cut, so no proved row is left out, none merely named in one line
    from agents.context import named_rows
    row = lambda i, sol, st: {"short": f"s{i}", "claimId": f"a{i}", "ref": f"c{i}", "theorem": f"claim_{i}",
                              "lean": "import Mathlib\n\n" + st, "solution": "import Mathlib\n\n" + sol, "t0": i}
    rows = [row(i, "x" * 3000, "y" * 800) for i in range(1, 30)]          # newest is c29
    pasted, stubs, left = search.split_proved(rows, named=["a3"], total=8000, chars=6000)
    assert [d["ref"] for d in pasted] == ["c3", "c29"], "the named row first, then the newest, while proofs fit their share"
    assert [s["ref"] for s in stubs][:2] == ["c28", "c27"] and len(stubs) == 27 and left == [], "the rest as statements, none left out"
    assert search.left_line(rows[:2]).startswith("2 more proved rows of this page not shown here")      # a row with no statement
    claims = [{"id": "x1", "ref": "c2", "prose": "use c17 here", "dependsOn": ["x9"], "record": {"brief": [{"id": "n", "ref": "n14"}]}},
              {"id": "n", "ref": "n14", "prose": "Reuse proved c17 and c13", "kind": "note"},
              {"id": "x17", "ref": "c17"}, {"id": "x13", "ref": "c13"}, {"id": "x9", "ref": "c9"}]
    assert named_rows(claims[0], claims) == ["x17", "x13", "x9"]


def test_the_stubs_of_a_step_are_the_plans_earlier_signed_unproved_steps():
    st = {"s1": {"id": "s1", "theorem": "claim_a1", "lean": "L1"}, "s2": {"id": "s2", "theorem": "claim_a2", "lean": "L2"},
          "s3": {"id": "s3", "theorem": "claim_a3", "lean": "L3"}}
    claims = [{"id": "p", "kind": "claim", "record": {"requests": [{"verb": "formalise plan", "replyId": "rp"}]}},
              {"id": "a1", "ref": "c2", "replyId": "rp", "item": "s1", "statementId": "s1", "signedStatementId": "s1", "marks": ["open"]},
              {"id": "a2", "ref": "c3", "replyId": "rp", "item": "s2", "statementId": "s2", "signedStatementId": "s2", "marks": ["proved"]},
              {"id": "a3", "ref": "c4", "replyId": "rp", "item": "s3", "statementId": "s3", "signedStatementId": None, "marks": ["open"]},
              {"id": "lone", "kind": "claim", "record": {}}]
    stubs, in_plan = driver.plan_stubs(claims, claims[3], st)
    assert in_plan and [s["claimId"] for s in stubs] == ["a1"], "a proved step goes as its proof, an unsigned one not at all"
    assert [s["claimId"] for s in driver.plan_stubs(claims, claims[0], st)[0]] == ["a1"]
    assert driver.plan_stubs(claims, claims[1], st) == ([], True)
    assert driver.plan_stubs(claims, claims[4], st) == ([], False)


def test_a_conditional_row_is_ready_once_every_row_it_used_is_proved():
    # the row's newest conditional proof on its signed statement, whatever search came after it
    row = {"id": "p", "marks": ["open"], "signedStatementId": "st",
           "record": {"search": {"status": "stopped"}, "conditional": {"statementId": "st", "assumes": ["a1", "a2"]}}}
    claims = [row, {"id": "a1", "marks": ["proved"]}, {"id": "a2", "marks": ["open"]}]
    assert not driver.conditional_ready(row, claims)
    claims[2]["marks"] = ["proved"]
    assert driver.conditional_ready(row, claims)
    assert not driver.conditional_ready({**row, "marks": ["proved"]}, claims)


def test_an_outdated_row_is_not_put_together_or_kept_as_conditional_by_itself():
    # after an Accept a row's proved mark is outdated though every step is still proved; the driver must not assemble
    # it, at every driver start; a certificate of the old statement cannot restore the mark
    row = {"id": "p", "marks": ["open"], "signedStatementId": "st",
           "outdated": {"mark": "proved", "under": [{"ref": "d6", "why": "replaced by d8"}], "statementId": "st"},
           "record": {"conditional": {"statementId": "st", "assumes": ["a1"]}}}
    claims = [row, {"id": "a1", "marks": ["proved"]}]
    assert not driver.conditional_ready(row, claims)
    assert driver.conditional_ready({k: v for k, v in row.items() if k != "outdated"}, claims)
    assert not driver.plan_signed(row, claims)


def test_a_formalise_tap_on_a_signed_row_is_answered_by_its_skipped_search_and_a_re_formalization_only_by_a_statement():
    """A restarted driver does not work old formalise taps again, and a Re-formalize tapped meanwhile does not become an
    undo of that job and get lost."""
    record = {"statement": {"t0": 1}, "search": {"t0": 5, "status": "skipped"}}
    assert driver.request_done({"id": "a", "verb": "formalise", "t0": 3}, record)
    assert not driver.request_done({"id": "b", "verb": "reformalise", "t0": 3}, record)
    assert driver.request_done({"id": "b", "verb": "reformalise", "t0": 3}, {**record, "statement": {"t0": 4}})


def test_a_request_whose_job_left_its_told_is_done_whatever_came_of_it():
    """A Re-formalize that ends without a statement does not leave the row "being formalised again" for good, its
    button greyed, and a restarted driver does not work it again."""
    assert driver.request_done({"id": "b", "verb": "reformalise", "t0": 3, "ended": True}, {"statement": {"t0": 1}})


def test_a_search_whose_prover_writes_sorry_five_turns_in_a_row_stops_and_says_it_gave_up():
    """A prover that writes `sorry` turn after turn is stopped and said to have given up, not run to its last turn."""
    from agents.ledger import Ledger as L
    stmt = {"id": "st", "name": "CQ", "theorem": "claim_q", "lean": P("theorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry")}
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\nimport Mathlib\n\ntheorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry\n```"}], L())
    bus = Bus()
    out = asyncio.run(search.search(bus, llm, StubKernel(), L(), {"id": "q", "short": "q"}, stmt, max_turns=40, log=lambda *a: None,
                                    route="The argument behind this statement, in words: square is nonnegative."))
    assert out is None and len(llm.calls) == search.GAVE_UP
    last = [e for e in bus.events if e.get("type") == "search"][-1]
    assert last["status"] == "stopped" and "the prover gave up: 5 turns in a row it wrote no proof" in last["note"]
    partial = ("import Mathlib\n\nlemma claim_q_aux : True := trivial\n\ntheorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry\n")
    from agents import lean_read
    cmds = asyncio.run(lean_read.outlines(None, [partial]))[0]
    assert "it left claim_q unproved (sorry); 1 helper lemma around it" in search.gave_up_note(cmds, "claim_q", 5, ["sorry"])
    assert "The argument behind this statement" in llm.calls[0]["last"]                     # the route reaches the prover


def test_the_route_holds_the_rows_text_and_the_answers_it_came_from_or_cites_cut_by_whole_steps():
    from agents.context import route_block
    q = {"id": "q", "ref": "q4", "kind": "question", "prose": "why?",
         "record": {"replies": {"answer": {"id": "rp-1", "outcome": "answered", "short": "Because circles.",
                                           "steps": [{"item": f"s{i}", "label": "derived", "text": f"step {i} " + "x" * 300} for i in range(1, 6)]}}}}
    c = {"id": "c", "ref": "c12", "prose": "Rewrite of c6, from q4's argument.", "record": {}}
    adopted = {"id": "a", "ref": "c20", "prose": "A step.", "replyId": "rp-1", "item": "s2", "record": {}}
    alone = {"id": "z", "ref": "c21", "prose": "Nothing cited.", "record": {}}
    claims = [q, c, adopted, alone]
    r = route_block(c, claims)
    assert "The row c12: Rewrite of c6" in r and "From q4's answer (answered), which this row cites: Because circles." in r
    assert "s1 [derived] step 1" in r and "s5 [derived] step 5" in r and "[cut:" not in r
    assert "the answer on q4 this row was adopted from (as step s2)" in route_block(adopted, claims)
    assert route_block(alone, claims) == ""
    small = route_block(c, claims, room=1100)
    assert "s1 [derived]" in small and "s5 [derived]" not in small and "[cut: 3 steps of the route left out, at 1100 characters]" in small


class SorryKernel:
    """Lean as it reports a file with `sorry`: no error, and `sorryAx` among the axioms of what rests on one."""

    def __init__(self):
        self.sources, self.names = [], []

    async def compile(self, source, names, **kw):
        import re
        self.sources.append(source)
        self.names.append(list(names))
        self.own = kw.get("own")
        # the file's own declarations as Lean would list them with `own` (a test double: one per block)
        declared = [m.group(1) for m in re.finditer(r"^(?:lemma|theorem) (\S+)", source, re.M)] if self.own else []
        asked = list(dict.fromkeys([*names, *declared]))
        blocks = {n: b for b in source.split("\n\n") for n in asked if f" {n} " in b.split(":=")[0] + " "}
        ax = {n: ["propext"] + (["sorryAx"] if "sorry" in blocks.get(n, "") or (n == names[0] and "uses_bad" in source) else []) for n in asked}
        return {"messages": [], "axioms": ax, "seconds": 0.1}

    async def certify(self, *a, **k):
        raise AssertionError("a file with sorry is never certified")


def test_a_file_with_sorry_is_compiled_its_complete_helpers_cached_and_never_certified():
    """A clean helper beside one with `sorry` is cached alone, and
    a theorem proved from the `sorry`-ed helper is neither certified nor, with a plan's stubs above it, conditional."""
    from agents import search
    from agents.ledger import Ledger as L
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": P("theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry")}
    f = ("```lean\nimport Mathlib\n\nlemma claim_p_good (x : ℝ) : 0 ≤ x ^ 2 := by\n  positivity\n\n"
         "lemma claim_p_bad (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry\n\n"
         "theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  exact claim_p_bad x -- uses_bad\n```")
    for stubs in (None, [S1]):
        llm = FakeLLM([{"tag": "prover", "match": "", "reply": f}], L())
        bus, kernel = Bus(), SorryKernel()
        out = asyncio.run(search.search(bus, llm, kernel, L(), {"id": "p", "short": "p"}, stmt, max_turns=40, log=lambda *a: None, stubs=stubs))
        assert out is None, "neither certified nor conditional"
        assert kernel.names[0] == ["claim_p"] and kernel.own, "the theorem by its name, every helper as Lean reads the file"
        notes = [e["note"] for e in bus.events if e.get("type") == "search"]
        # the same file each turn: compiled once (`search.Once`), and the search stops as before: the first turn cached a
        # helper (progress), then five without
        assert len(kernel.sources) == 1 and len(notes) == search.GAVE_UP + 1, notes
        assert "1 helper(s) cached" in notes[0], notes[0]
        assert not any(e.get("status") == "conditional" for e in bus.events if e.get("type") == "search")
        assert "claim_p_bad, claim_p rest on sorry" in [e for e in bus.events if e.get("type") == "search"][0]["lastMessage"]
    from agents import lean_read
    src = f.strip("`").removeprefix("lean\n")
    cmds = asyncio.run(lean_read.outlines(None, [src]))[0]
    assert search.compiled_helpers(src, "claim_p", [], {"claim_p_good": ["propext"], "claim_p_bad": ["sorryAx"]}, cmds=cmds) \
        == {"claim_p_good": "lemma claim_p_good (x : ℝ) : 0 ≤ x ^ 2 := by\n  positivity"}


def test_the_signed_preambles_names_are_not_the_provers_helpers():
    """The signed defs repeated in a prover's file are not refused with "rename gam, om"."""
    lean = "import Mathlib\n\ndef gam : ℕ := 1\n\ndef om : ℕ := 2\n\ntheorem claim_p : gam < om := by\n  sorry\n"
    signed = assemble.signed_names(lean, "claim_p")
    assert signed == {"gam", "om"}
    cand = lean.replace("sorry", "decide")
    assert assemble.name_problems(cand, "claim_p", [], signed) is None
    assert assemble.name_problems(cand.replace("theorem claim_p", "lemma aux : True := trivial\n\ntheorem claim_p"),
                                  "claim_p", [], signed) is None


class LiveBus(Bus):
    """A page on which some of the plan's rows have been forgotten."""

    def __init__(self, live):
        super().__init__()
        self.live = live

    async def state(self):
        return {"claims": [{"id": i} for i in self.live]}


def test_a_forgotten_step_gets_no_statement(monkeypatch):
    """Steps of a plan forgotten soon after the tap are not formalised by the plan's job. A step forgotten while its
    statement is written is not published; the others are."""
    chain = {"statements": [{"ref": "c2", "lean": stmt("claim_amgm_s2"), "audit": [], "gaps": []},
                            {"ref": "c3", "lean": stmt("claim_amgm_s3", "(x y : ℝ) : x ^ 2 + y ^ 2 - 2 * x * y = (x - y) ^ 2"), "audit": [], "gaps": []},
                            {"ref": "c1", "lean": stmt("claim_amgm", "(x y : ℝ) : x ^ 2 + y ^ 2 ≥ 2 * x * y"), "audit": [], "gaps": []}]}
    llm = FakeLLM([{"tag": "formaliser", "match": "State these items", "reply": json.dumps(chain)},
                   {"tag": "readback", "match": "readback", "reply": "read back"}], Ledger())
    bus = LiveBus(["c-rp-s2", "cc"])
    out = asyncio.run(formaliser.formalise_chain(bus, llm, Kernel(), ROWS[2], ROWS, ROWS, log=lambda *a: None))
    assert [e["claimId"] for e in bus.events] == ["c-rp-s2", "cc"] and out["c-rp-s3"] is None


def test_a_forget_cancels_that_steps_own_statement_while_it_is_written(monkeypatch):
    """The step's own Sage or Formaliser run is a task the driver's forget cancels (`row_tasks`); the others go on."""
    chain = {"statements": [{"ref": "c2", "lean": stmt("claim_amgm_s2"), "audit": [], "gaps": []},
                            {"ref": "c3", "lean": stmt("claim_amgm_s3", "(x y : ℝ) : BAD"), "audit": [], "gaps": []},
                            {"ref": "c1", "lean": stmt("claim_amgm", "(x y : ℝ) : x ^ 2 + y ^ 2 ≥ 2 * x * y"), "audit": [], "gaps": []}]}
    llm = FakeLLM([{"tag": "formaliser", "match": "State these items", "reply": json.dumps(chain)},
                   {"tag": "readback", "match": "readback", "reply": "read back"}], Ledger())

    async def slow(*a, **kw):
        await asyncio.sleep(30)
    monkeypatch.setattr(formaliser, "_one_statement", slow)
    row_tasks = {}

    async def go():
        bus = Bus()
        job = asyncio.create_task(formaliser.formalise_chain(bus, llm, Kernel(), ROWS[2], ROWS, ROWS, log=lambda *a: None, row_tasks=row_tasks))
        while "c-rp-s3" not in row_tasks:
            await asyncio.sleep(0.01)
        row_tasks["c-rp-s3"].cancel()                  # what the driver does on a forget of c3
        return bus, await asyncio.wait_for(job, 5)
    bus, out = asyncio.run(go())
    assert out["c-rp-s3"] is None and [e["claimId"] for e in bus.events] == ["c-rp-s2", "cc"] and row_tasks == {}


def test_a_stop_of_the_plan_job_stops_every_steps_statement(monkeypatch):
    """A Stop on a plan is not taken for a forget of the step being awaited, which leaves the job going on with the
    others while the driver's undo waits on it and no Stop writes a cancel. A cancel of the job ends it and every
    step's task."""
    chain = {"statements": [{"ref": "c2", "lean": stmt("claim_amgm_s2", "(x y : ℝ) : BAD"), "audit": [], "gaps": []},
                            {"ref": "c3", "lean": stmt("claim_amgm_s3", "(x y : ℝ) : BAD"), "audit": [], "gaps": []},
                            {"ref": "c1", "lean": stmt("claim_amgm", "(x y : ℝ) : BAD"), "audit": [], "gaps": []}]}
    llm = FakeLLM([{"tag": "formaliser", "match": "State these items", "reply": json.dumps(chain)},
                   {"tag": "readback", "match": "readback", "reply": "read back"}], Ledger())

    async def slow(*a, **kw):
        await asyncio.sleep(30)
    monkeypatch.setattr(formaliser, "_one_statement", slow)
    row_tasks = {}

    async def go():
        job = asyncio.create_task(formaliser.formalise_chain(Bus(), llm, Kernel(), ROWS[2], ROWS, ROWS, log=lambda *a: None, row_tasks=row_tasks))
        while len(row_tasks) < 3:
            await asyncio.sleep(0.01)
        steps = list(row_tasks.values())
        job.cancel()                                   # what the driver's undo does on a Stop
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(job, 5)
        await asyncio.sleep(0)
        return steps
    steps = asyncio.run(go())
    assert all(t.cancelled() for t in steps) and row_tasks == {}


class UndeclaredStatementKernel:
    """Compiles clean; every certification refused: the challenge does not declare the
    theorem (its signed Lean put it inside `namespace ClaimClaim1`), so no proof can ever be certified."""

    def __init__(self):
        self.certified = []

    async def compile(self, source, names, **kw):
        return {"messages": [], "axioms": {n: ["propext"] for n in names}, "seconds": 0.1}

    async def certify(self, name, solution, theorems, challenge=None, timeout_s=None):
        self.certified.append(solution)
        msg = "the signed statement does not declare claim_q (its Lean puts it under another name)"
        return {"accepted": False, "failure": {"kind": "statement", "site": "dumpConstant", "message": msg},
                "steps": [{"name": "build_solution", "ok": True}, {"name": "statement_match", "ok": False, "detail": msg}],
                "seconds": {}, "machine": "test", "env": {}, "log": "PANIC at dumpConstant …"}


def test_a_statement_the_challenge_does_not_declare_stops_the_search_at_its_first_certification():
    """Certifications each refused because the signed statement puts its theorem under another name cost the whole
    search. A refusal of the statement, not of the file: the search stops at the first."""
    from agents.ledger import Ledger as L
    stmt = {"id": "st", "name": "CQ", "theorem": "claim_q", "lean": P("theorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry")}
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\nimport Mathlib\n\ntheorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  positivity\n```"}], L())
    bus, kernel = Bus(), UndeclaredStatementKernel()
    out = asyncio.run(search.search(bus, llm, kernel, L(), {"id": "q", "short": "q"}, stmt, max_turns=40, log=lambda *a: None))
    assert out is None
    assert len(kernel.certified) == 1 and len(llm.calls) == 1
    cert = next(e for e in bus.events if e.get("type") == "certificate")
    assert cert["failure"]["kind"] == "statement"
    last = [e for e in bus.events if e.get("type") == "search"][-1]
    assert last["status"] == "stopped" and "the signed statement does not declare claim_q" in last["note"]


class FirstTurnFailsKernel:
    """The first compile has an error (so there is a next turn and its feedback); then clean and certified."""

    def __init__(self):
        self.compiled = []

    async def compile(self, source, names, **kw):
        self.compiled.append(source)
        if len(self.compiled) == 1:
            return {"messages": [{"severity": "error", "line": 9, "col": 2, "text": "linarith failed"}], "axioms": {}, "seconds": 0.1}
        return {"messages": [], "axioms": {n: ["propext"] for n in names}, "seconds": 0.1}

    async def certify(self, name, solution, theorems, challenge=None, timeout_s=None):
        return {"accepted": True, "steps": [{"name": "build_solution", "ok": True}], "seconds": {}, "machine": "test", "env": {}}


def test_a_provers_own_namespace_page_is_dropped_before_the_compile_and_the_prover_is_told():
    """What a prover writes of the page's scope is
    dropped by code before the compile, and the next turn's feedback says so, so that the model stops writing it."""
    from agents import page_lean as pl
    from agents.ledger import Ledger as L
    lean = pl.page_file([], "theorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry")
    stmt = {"id": "st", "name": "CQ", "theorem": "claim_q", "lean": lean}
    nested = ("```lean\nimport Mathlib\n\nnamespace Page\n\nlemma claim_q_aux (x : ℝ) : 0 ≤ x ^ 2 := sq_nonneg x\n\nnamespace Page\n\n"
              "theorem claim_q (x : ℝ) : 0 ≤ x ^ 2 := by\n  exact claim_q_aux x\n\nend Page\n```")
    # a second file, since the same file is compiled once a search (`search.Once`)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": nested, "once": True},
                   {"tag": "prover", "match": "", "reply": nested.replace("sq_nonneg x", "sq_nonneg _")}], L())
    bus, kernel = Bus(), FirstTurnFailsKernel()
    out = asyncio.run(search.search(bus, llm, kernel, L(), {"id": "q", "short": "q"}, stmt, max_turns=5, log=lambda *a: None))
    assert out is not None and out.get("accepted")
    assert all(s.count("namespace Page") == 1 for s in kernel.compiled)
    assert "Code writes `namespace Page`" in llm.calls[1]["last"] and "`namespace Page`)" in llm.calls[1]["last"]


def test_two_different_stubs_of_one_name_are_refused_when_composed_never_one_dropped():
    # two answers' s3 both named `…_s3`: keeping the first would compile the plan's file with one where the plan
    # meant two
    from agents import page_lean
    a = {"claimId": "n1", "theorem": "claim_x_s3", "lean": page_lean.page_file([], "theorem claim_x_s3 : 1 = 1 := by\n  sorry")}
    b = {"claimId": "n2", "theorem": "claim_x_s3", "lean": page_lean.page_file([], "theorem claim_x_s3 : 2 = 2 := by\n  sorry")}
    row = page_lean.page_file([], "theorem claim_x : True := trivial")
    with pytest.raises(assemble.StubClash, match="claim_x_s3"):
        assemble.compose_modules(row, [a, b], row, "X")
    same = {**a, "claimId": "n3", "lean": a["lean"].replace("1 = 1 :=", "1 = 1  :=")}
    assert assemble.compose_modules(row, [a, same], row, "X"), "two copies of one statement"


def test_a_turn_imports_its_stubs_and_the_proof_is_still_conditional(monkeypatch):
    """A namespaced statement's turn is sent with its stubs
    as modules (one key per search) and imports them; nothing of the stubs is pasted into the file; the proof that uses a
    stub is conditional as before."""
    from agents import page_lean
    from agents.ledger import Ledger as L
    sec = [{"names": ["g"], "decl": "def g (x : ℝ) : ℝ := x ^ 2"}]
    s1 = {"short": "s1", "claimId": "a1", "ref": "c1", "theorem": "claim_s1",
          "lean": page_lean.page_file(sec, "theorem claim_s1 (x : ℝ) : 0 ≤ g x := by\n  sorry")}
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p",
            "lean": page_lean.page_file(sec, "theorem claim_p (x : ℝ) : 0 < g x + 1 := by\n  sorry")}
    proof = "```lean\ntheorem claim_p (x : ℝ) : 0 < g x + 1 := by\n  have := claim_s1 x\n  linarith\n```"
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": proof}], L())
    sent = []

    class K(StubKernel):
        async def compile(self, source, names, inspect=False, **kw):
            sent.append((source, kw))
            from tests.test_hidden_subgoals import fake_inspect      # Lean's `uses`, stood in for
            return {"messages": [], "axioms": {n: ["propext", "sorryAx"] for n in names}, "seconds": 0.1,
                    **({"inspect": fake_inspect(source, kw.get("modules"))} if inspect else {})}
    out = asyncio.run(search.search(Bus(), llm, K(), L(), {"id": "p", "short": "p"}, stmt, max_turns=2, log=lambda *a: None, stubs=[s1]))
    src, kw = next((s, k) for s, k in sent if k.get("modules"))
    mod = search.turn_module({"id": "p"}, stmt)
    assert f"import Parts.{mod}.Stubs" in src and "sorry" not in src and "def g" not in src
    assert "theorem claim_s1" in kw["modules"][f"Parts.{mod}.Stubs"] and "def g" in kw["modules"][f"Parts.{mod}.Defs"]
    assert kw["key"] == search.module_key({"id": "p"}, stmt)
    assert out["type"] == "search" and out["status"] == "conditional" and out["assumes"] == ["a1"]


def test_a_steps_own_notion_with_universes_is_the_statements_not_a_misnamed_helper():
    """A step whose statement declares a notion of the plan with a universe list on its name and on its theorem's: a
    pattern stopped at the `.` and found no notion, and refused the prover's file every turn for a helper named
    otherwise. As Lean's parser reads the statement, the notion is the statement's own."""
    st = P("noncomputable def claim_x_f.{u} (A : Type u) (a : A) : A := a\n\n"
           "theorem claim_x_s2.{u} (A : Type u) (a : A) : claim_x_f A a = a := by\n  sorry")
    assert assemble.signed_names(st, "claim_x_s2") == {"claim_x_f"}
    cand = st.replace("by\n  sorry", "rfl")
    assert assemble.name_problems(cand, "claim_x_s2", [], assemble.signed_names(st, "claim_x_s2")) is None
    helper = cand.replace("theorem claim_x_s2", "theorem other_name (n : ℕ) : n = n := rfl\n\ntheorem claim_x_s2")
    assert assemble.name_problems(helper, "claim_x_s2", [], {"claim_x_f"}) is None


def test_a_prover_file_lean_cannot_read_is_kept_and_costs_its_turn_and_a_kernel_out_of_reach_stops_the_step(monkeypatch):
    """A file Lean ran on and printed no outline for (a panic in a read once aborted Lean on one) is kept as the model
    wrote it, and costs its turn: the prover is told and writes it again, at most UNREAD_TURNS times in a row. A kernel
    that cannot be reached stops the step, the file kept first."""
    from agents import lean_read
    from agents.ledger import Ledger as L
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": P("theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry")}
    reply = "```lean\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  positivity\n```"
    real = search.restore_header

    def run(fails, kind, turns=4):
        calls = {"n": 0}

        async def header(*a, **k):
            calls["n"] += 1
            if calls["n"] <= fails:
                raise kind("Lean printed no outline for a file: ['Lean ended with exit code -11']")
            return await real(*a, **k)
        monkeypatch.setattr(search, "restore_header", header)
        llm = FakeLLM([{"tag": "prover", "match": "", "reply": reply, "repeat": True}], L())
        bus = Bus()
        try:
            got = asyncio.run(search.search(bus, llm, StubKernel(), L(), {"id": "p", "short": "p"}, stmt, max_turns=turns, certify=False,
                                            log=lambda *a: None))
        except lean_read.Unread as e:
            got = e
        kept = [e for e in bus.events if e["type"] == "output" and "Lean could not read it" in str(e.get("tool"))]
        return got, kept, llm, calls["n"]

    # Lean read nothing of the file once: the turn is spent, the prover told, and the next turn's file compiles
    got, kept, llm, n = run(1, lean_read.NoOutline)
    assert not isinstance(got, Exception) and got["status"] == "closed" and "positivity" in got["solution"]
    assert len(kept) == 1 and "positivity" in kept[0]["text"]
    assert any("Lean could not read that file" in str(m.get("content")) for c in llm.sent for m in c["messages"])
    # every turn unread: the search stops on the turn after UNREAD_TURNS turns told
    got, kept, _, n = run(99, lean_read.NoOutline, turns=6)
    assert isinstance(got, lean_read.NoOutline) and n == search.UNREAD_TURNS + 1 and len(kept) == n
    # the kernel out of reach: no turn's fault, the step stops at once, its file kept
    got, kept, _, n = run(99, lean_read.Unread)
    assert type(got) is lean_read.Unread and n == 1 and len(kept) == 1


def test_a_reply_that_ran_on_past_a_proof_files_size_is_kept_never_compiled_and_costs_its_turn(monkeypatch):
    """A reply of megabytes (a model that ran on to its own limit) is no proof: nothing of it goes to Lean or into the
    next turn's context; it is kept whole, the prover is told, and after UNREAD_TURNS such turns in a row the search
    stops, with its reason on the row."""
    from agents.ledger import Ledger as L
    stmt = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": P("theorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry")}
    good = "```lean\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  positivity\n```"
    ran_on = "```lean\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n" + "  have : True := trivial\n" * 60000 + "```"
    assert len(ran_on.encode()) > search.FILE_MAX
    seen = {"headers": 0}
    real = search.restore_header

    async def header(kernel, cand, *a, **k):
        seen["headers"] += 1
        assert len(cand.encode()) <= search.FILE_MAX        # Lean is never asked to read the file that ran on
        return await real(kernel, cand, *a, **k)
    monkeypatch.setattr(search, "restore_header", header)

    def run(replies, turns=6):
        # the first match wins: the prover told of its reply's size answers with the second reply, where there is one
        llm = FakeLLM([{"tag": "prover", "match": "nothing of it was compiled", "reply": r} for r in replies[1:]]
                      + [{"tag": "prover", "match": "", "reply": replies[0], "repeat": True}], L())
        bus = Bus()
        got = asyncio.run(search.search(bus, llm, StubKernel(), L(), {"id": "p", "short": "p"}, stmt, max_turns=turns, certify=False,
                                        log=lambda *a: None))
        return got, bus, llm

    # once: the turn is spent, the reply kept whole, the prover told and not shown it again, and the next file compiles
    got, bus, llm = run([ran_on, good])
    assert got["status"] == "closed" and "positivity" in got["solution"]
    kept = [e for e in bus.events if e["type"] == "output" and "too large to compile" in str(e.get("tool"))]
    assert len(kept) == 1 and kept[0]["chars"] > search.FILE_MAX
    later = [m for m in llm.sent[-1]["messages"]]
    assert any("nothing of it was compiled" in str(m.get("content")) for m in later)
    assert all(len(str(m.get("content"))) < 100_000 for m in later)
    # every turn: the search stops after UNREAD_TURNS turns told, and says why
    seen["headers"] = 0
    got, bus, llm = run([ran_on])
    assert got is None and seen["headers"] == 0 and len(llm.sent) == search.UNREAD_TURNS + 1
    last = [e for e in bus.events if e["type"] == "search"][-1]
    assert last["status"] == "stopped" and "not compiled" in last["lastMessage"]
