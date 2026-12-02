"""A signed statement that is false: its negation derived in code, the refuted mark from a
certificate of exactly that negation, and the search on it beside a proof search that gets nowhere. Fast."""

import asyncio

from agents import driver
from server.marks import mark_of
from server.negation import derivations, negation, negation_v1, split_header
from server.store import validate

C1 = ("import Mathlib\n\ntheorem claim_s1 {n : ℕ} {a : ℕ → ℕ} {c : ℕ}\n    (hprop : ∀ i, i ∈ Set.Icc 1 n → a i = c * i)\n"
      "    (hmono : StrictMonoOn a (Set.Icc 1 n))\n    (hn : 1 ≤ n) :\n    c = a 1 ∧ 0 < c := by\n  sorry\n")
OK = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]


def test_the_negation_quantifies_the_binders_and_negates_the_whole():
    assert split_header(C1, "claim_s1")[1] == "c = a 1 ∧ 0 < c"
    neg = negation_v1(C1, "claim_s1")
    assert "theorem claim_s1_neg : ¬ (∀ {n : ℕ} {a : ℕ → ℕ} {c : ℕ} (hprop : ∀ i, i ∈ Set.Icc 1 n → a i = c * i) " \
           "(hmono : StrictMonoOn a (Set.Icc 1 n)) (hn : 1 ≤ n), c = a 1 ∧ 0 < c) := by\n  sorry" in neg
    assert negation_v1("import Mathlib\n\ntheorem t : ∀ x : ℕ, x ≤ x := by\n  sorry\n", "t").count("¬ (∀ x : ℕ, x ≤ x)") == 1
    assert negation_v1("import Mathlib\n\ntheorem t (f : ℕ → ℕ) (h : f = fun x : ℕ => x) : f 1 = 1 := by\n  sorry\n", "t") \
        .count("¬ (∀ (f : ℕ → ℕ) (h : f = fun x : ℕ => x), f 1 = 1)") == 1
    assert negation_v1(C1, "other") is None and negation_v1("theorem t : True", "t") is None


def events(neg_lean):
    return [{"type": "claim", "id": "c1", "short": "s1", "prose": "p"},
            {"type": "statement", "id": "st1", "claimId": "c1", "lean": C1, "theorem": "claim_s1", "readback": "r", "name": "CS1V1"},
            {"type": "signature", "claimId": "c1", "statementId": "st1"},
            {"type": "negation", "id": "ng1", "claimId": "c1", "negationOf": "st1", "name": "CS1V1Neg", "theorem": "claim_s1_neg", "lean": neg_lean},
            {"type": "certificate", "id": "ce1", "claimId": "c1", "statementId": "ng1", "steps": OK, "axioms": ["propext"],
             "seconds": {"comparator": 20.0, "leanchecker": 4.0}}]


def by(evs):
    out = {}
    for e in evs:
        out.setdefault(e["type"], []).append(e)
    return out


def test_a_certificate_of_the_derived_negation_refutes_and_nothing_else_does():
    evs = events(negation(C1, "claim_s1"))
    m = mark_of(evs[0], by(evs))
    assert m.marks == ["refuted"] and m.small_print.startswith("counterexample · kernel 24.0 s") and not m.complete
    m = mark_of(evs[0], by(evs + [{"type": "breakdown", "id": "b", "claimId": "c1", "certificateId": "ce1", "text": "n = 1, c = 0"}]))
    assert m.marks == ["refuted"] and m.complete
    weaker = negation(C1, "claim_s1").replace("(hn : 1 ≤ n)", "(hn : 0 ≤ n)")
    assert mark_of(evs[0], by(events(weaker))).marks == ["open"], "a negation other than the derived one refutes nothing"
    unsigned = [e for e in events(negation(C1, "claim_s1")) if e["type"] != "signature"]
    assert mark_of(unsigned[0], by(unsigned)).marks == ["open"], "nothing is refuted of a statement nobody signed"


def test_a_negation_event_is_validated():
    ev = {"type": "negation", "id": "ng", "board": "b", "page": "1", "author": "formaliser", "t0": 1, "claimId": "c1",
          "negationOf": "st1", "name": "CS1V1Neg", "theorem": "claim_s1_neg", "lean": negation(C1, "claim_s1")}
    assert validate(ev) is None
    assert "negationOf" in validate({**ev, "negationOf": None})


def run_race(proof_result, refute_result, turn_at=30, proof_delay=0.05, refute_delay=0.01, declined=False):
    started, cancelled = [], []

    async def fake_refute(ctx, claim, statement, *, turns):
        started.append(turns)
        try:
            await asyncio.sleep(refute_delay)
        except asyncio.CancelledError:
            cancelled.append("refute")
            raise
        return refute_result

    async def run_search(on_turn):
        try:
            await on_turn(turn_at, declined=declined)
            await asyncio.sleep(proof_delay)
        except asyncio.CancelledError:
            cancelled.append("proof")
            raise
        return proof_result

    orig = driver.refute
    driver.refute = fake_refute
    try:
        ctx = {"budgets": {"formal": {"refute_after_turns": 30, "refute_turns": 20}}}
        return asyncio.run(driver.prove_or_refute(ctx, {"id": "c1"}, {"id": "st1"}, run_search)), started, cancelled
    finally:
        driver.refute = orig


def test_the_negation_starts_at_turn_30_and_its_certificate_ends_the_proof_search():
    refuted = {"type": "certificate", "accepted": True, "statementId": "ng1"}
    out, started, cancelled = run_race(None, refuted)
    assert out == refuted and started == [20] and cancelled == ["proof"]


def test_a_proof_ends_the_negations_search_and_before_turn_30_none_starts():
    proved = {"type": "certificate", "accepted": True, "statementId": "st1"}
    out, started, cancelled = run_race(proved, None, refute_delay=1.0, proof_delay=0.01)
    assert out == proved and cancelled == ["refute"]
    out, started, _ = run_race(proved, None, turn_at=29)
    assert out == proved and started == []


def test_when_the_proof_search_gives_up_the_negation_has_its_turns_to_the_end():
    refuted = {"type": "certificate", "accepted": True, "statementId": "ng1"}
    out, _, cancelled = run_race(None, refuted, proof_delay=0.01, refute_delay=0.1)
    assert out == refuted and cancelled == []
    out, _, _ = run_race(None, None, proof_delay=0.01, refute_delay=0.05)
    assert out is None


# ---- what a refuted statement may no longer do ----

import json  # noqa: E402

from agents import formaliser  # noqa: E402
from agents.ledger import Ledger  # noqa: E402
from agents.llm import FakeLLM  # noqa: E402

V6 = ("import Mathlib\n\ntheorem claim_s1 {n : ℕ} {a : ℕ → ℕ} {c : ℕ}\n    (hn : 1 ≤ n) (hc : ∀ i, i ∈ Set.Icc 1 n → a i = c * i)\n"
      "    (hmono : StrictMonoOn a (Set.Icc 1 n)) :\n    c = a 1 ∧ 0 < c := by\n  sorry\n")
FIXED = V6.replace("(hn : 1 ≤ n)", "(hn : 1 ≤ n) (ha : 0 < a 1)")
PROOF = "theorem claim_s1_neg : ¬ (...) := by\n  intro h\n  have := h (n := 1) (a := fun _ => 0) (c := 0)"


def test_the_same_statement_is_the_same_elaborated_type(monkeypatch):
    """Lean's `typeHash`, blind to binder names; the order of the hypotheses counts."""
    renamed = C1.replace("(h1 :", "(hn :")
    hashes = {C1: "h1", renamed: "h1", V6: "h6", FIXED: "hf"}

    async def statement_hash(kernel, lean):
        return hashes.get(lean)
    monkeypatch.setattr(formaliser, "statement_hash", statement_hash)
    same = lambda a, b: asyncio.run(formaliser.same_statement(None, a, b))  # noqa: E731
    assert same(C1, C1) and same(C1, renamed)
    assert not same(C1, V6), "version 6 of c1 reordered version 1's hypotheses: another elaborated type"
    assert not same(C1, FIXED) and not same(C1, C1.replace("1 ≤ n", "2 ≤ n"))


def refuted_row(cid="c1"):
    return {"id": cid, "ref": "c1", "short": "s1", "kind": "claim", "prose": "c = a1 > 0", "marks": ["refuted"], "statementId": "st6",
            "signedStatementId": "st6", "record": {"certificate": {"solution": PROOF}}}


def test_a_plan_never_follows_a_refuted_row_nor_states_it_again():
    st = {"st6": {"id": "st6", "lean": V6}, "st7": {"id": "st7", "lean": "L7"}}
    ok = {"id": "c6", "ref": "c6", "short": "s2", "statementId": "st7", "marks": ["open"], "record": {}}
    proved = {"id": "c5", "ref": "c5", "short": "s5", "marks": ["proved"], "record": {}}
    new = {"id": "c7", "ref": "c7", "short": "s3", "marks": ["open"], "record": {}}
    fixed, refuted, todo = driver.plan_split([ok, new, proved, refuted_row()], st)
    assert [c["id"] for c, _ in fixed] == ["c6"] and [r["row"]["id"] for r in refuted] == ["c1"] and refuted[0]["proof"] == PROOF
    assert [c["id"] for c in todo] == ["c7"], "a refuted row stays the record of what was refuted"


def test_the_plan_call_shows_the_refutation_and_a_refuted_statement_restated_as_before_is_refused():
    row = refuted_row()
    chain_reply = json.dumps({"statements": [{"ref": "c1", "lean": V6.replace("hn", "h1"), "audit": []}]})
    alone = json.dumps({"lean": FIXED, "audit": []})

    class K:
        async def compile(self, source, names, **kw):
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [], "axioms": {n: ["propext"] for n in names or [] if not n.endswith("_neg")}, "seconds": 0.1,
                    **({"inspect": {n: {"typeHash": __import__("tests.fake_agents", fromlist=["x"]).fake_type_hash(source, n)}
                                    for n in names or []}} if kw.get("inspect") else {})}

        async def add_challenge(self, name, lean):
            return 200, {"built": True}

    class Bus:
        page = "1"
        events = []

        async def append(self, ev):
            self.events.append(ev)
            return ev
    llm = FakeLLM([{"tag": "formaliser", "match": "State these items", "reply": chain_reply},
                   {"tag": "formaliser", "match": "", "reply": alone}, {"tag": "readback", "match": "readback", "reply": "r"}], Ledger())
    out = asyncio.run(formaliser.formalise_chain(Bus(), llm, K(), row, [row], [row], versions={"c1": 7},
                                                 refuted=[{"row": row, "lean": V6, "proof": PROOF}], log=lambda *a: None))
    assert "0 < a 1" in out["c1"]["lean"] and out["c1"]["version"] == 7
    calls = [c for c in llm.calls if c["tag"] == "formaliser"]
    assert "Refuted: the kernel proved the NEGATION" in calls[0]["last"] and "intro h" in calls[0]["last"]
    assert "What was wrong with the earlier statement" in calls[1]["last"] and calls[1]["last"].index("What was wrong") < calls[1]["last"].index("Symbols")


def test_a_re_formalization_is_told_the_notes_and_the_refutation_first():
    note = {"id": "n", "ref": "n2", "kind": "note", "prose": "only sequences with a1 > 0", "appliesTo": ["c1"]}
    row = {**refuted_row(), "record": {**refuted_row()["record"], "brief": [{"id": "n", "ref": "n2", "appliesTo": "c1"}]}}
    reason = driver.reformalise_reason(row, [row, note], [{"id": "st6", "lean": V6}])
    assert "n2: only sequences with a1 > 0" in reason and "proving its negation" in reason and "intro h" in reason


SOLUTION = ("import Mathlib\n\ntheorem claim_s1_neg : ¬ (∀ {n : ℕ}, 1 ≤ n → 2 ≤ n) := by\n  intro h\n  -- n = 1\n  have := h (n := 1) le_rfl\n  omega\n")


def test_the_counterexample_is_the_tactic_block_of_the_refuting_theorem():
    assert formaliser.refutation_body(SOLUTION) == "  intro h\n  -- n = 1\n  have := h (n := 1) le_rfl\n  omega\n"
    assert formaliser.refutation_body("theorem other : True := by\n  trivial\n") is None


def test_a_statement_the_old_counterexample_still_refutes_is_refused():
    """Shown a counterexample, a model may turn the conjunction round and keep the flaw."""
    compiled = []

    class K:
        async def compile(self, source, names, **kw):
            compiled.append(source)
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            if names and names[0].endswith("_neg"):              # the old counterexample on the new negation
                flawed = "(hn : 1 ≤ n)" in source and "0 < a 1" not in source
                return {"messages": [] if flawed else [{"severity": "error", "line": 5, "col": 0, "text": "no"}],
                        "axioms": {names[0]: ["propext"]}, "seconds": 0.1}
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}
    turned = V6.replace("c = a 1 ∧ 0 < c", "0 < c ∧ c = a 1")
    llm = FakeLLM([{"tag": "formaliser", "match": "refutes this statement too", "reply": json.dumps({"lean": FIXED, "audit": []})},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"lean": turned, "audit": []})}], Ledger())
    claim = {"id": "c11", "ref": "c11", "short": "s1", "kind": "claim", "prose": "c = a1 > 0", "symbols": {}}
    out = asyncio.run(formaliser._one_statement(llm, K(), claim, "(index)", "claim_s1", temperature=0.2, log=print,
                                                rejected=[V6], refuters=[formaliser.refutation_body(SOLUTION)]))
    assert out and "0 < a 1" in out["lean"] and out["attempts"] == 2
    assert any("claim_s1_neg" in s and "intro h" in s for s in compiled), "the kernel tried the old counterexample"


# ---- a refuted row says so, and its counterexample guards the whole page ----

from agents.context import row_text  # noqa: E402


def test_a_refuted_row_says_it_was_refuted_and_shows_the_proof_of_the_negation():
    """page.get never prints "kernel: accepted" under a refuted row's signed Lean: a row restating it would take over its
    flaw nearly every time."""
    row = {**refuted_row(), "record": {"certificate": {"solution": SOLUTION, "axioms": ["propext"]}}}
    text = row_text(row)
    assert "kernel: refuted — the signed statement above is false" in text and "have := h (n := 1) le_rfl" in text
    assert "kernel: accepted" not in text
    proved = {**row, "marks": ["proved"]}
    assert "kernel: accepted, axioms propext" in row_text(proved) and "refuted" not in row_text(proved).split("\n", 1)[1]


def test_every_refuted_row_of_the_page_lends_its_counterexample_named():
    st = {"st6": {"id": "st6", "lean": V6}, "st7": {"id": "st7", "lean": "L7"}}
    other = {**refuted_row("c7x"), "ref": "c7", "signedStatementId": "st7", "record": {"certificate": {"solution": SOLUTION}}}
    ok = {"id": "c2", "ref": "c2", "marks": ["proved"], "signedStatementId": "st7", "record": {"certificate": {"solution": SOLUTION}}}
    bodies = driver.page_refuters([{**refuted_row(), "record": {"certificate": {"solution": SOLUTION}}}, other, ok], st)
    assert len(bodies) == 2 and bodies[0].startswith("  -- the counterexample that refuted c1\n") and "c7" in bodies[1]


def test_a_new_row_with_no_link_to_the_refuted_one_is_refused_by_its_counterexample():
    """A row restating c1's claim, written again by hand: no `reformulates`, nothing rejected, only the page's refuters."""
    class K:
        async def compile(self, source, names, **kw):
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            if names and names[0].endswith("_neg"):
                flawed = "0 < a 1" not in source
                return {"messages": [] if flawed else [{"severity": "error", "line": 5, "col": 0, "text": "no"}],
                        "axioms": {names[0]: ["propext"]}, "seconds": 0.1}
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}
    llm = FakeLLM([{"tag": "formaliser", "match": "refutes this statement too", "reply": json.dumps({"lean": FIXED, "audit": []})},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"lean": V6, "audit": []})}], Ledger())
    claim = {"id": "c12", "ref": "c12", "short": "s1", "kind": "claim", "prose": "c = a1 > 0", "symbols": {}}
    out = asyncio.run(formaliser._one_statement(llm, K(), claim, "(index)", "claim_s1", temperature=0.2, log=print,
                                                refuters=[formaliser.labelled_body("c1", SOLUTION)]))
    assert out and "0 < a 1" in out["lean"] and out["attempts"] == 2
    second = [c for c in llm.calls if c["tag"] == "formaliser"][1]["last"]
    assert "the counterexample that refuted c1" in second and "rejected the earlier statement" not in second


def test_a_reply_in_prose_is_a_decline_and_ends_a_search_on_the_negation_at_once():
    """A negation search's prover that argues in prose, rightly, that the theorem holds has declined: the search ends at
    once instead of compiling the prose turn after turn."""
    import asyncio

    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    from agents.search import search

    prose = "No such counterexample exists: T - S is harmonic on D and vanishes on its boundary, so by the maximum principle it is 0."

    class Kernel:
        calls = 0

        async def compile(self, source, names=None, **kw):
            Kernel.calls += 1
            return {"ok": False, "messages": [], "axioms": {}}

    class Bus:
        def __init__(self):
            self.events = []

        async def append(self, ev):
            self.events.append(ev)
            return ev

    stmt = {"id": "ng-1", "name": "CNeg", "theorem": "claim_t_neg", "lean": "import Mathlib\n\ntheorem claim_t_neg : ¬ True := by\n  sorry\n"}
    ledger = Ledger(max_turns_per_claim=20)
    bus = Bus()
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": prose}], ledger)
    assert asyncio.run(search(bus, llm, Kernel(), ledger, {"id": "c-1", "short": "t"}, stmt, max_turns=20, log=lambda *a: None,
                              negation=True, turn_key="c-1#negation#se-1")) is None
    last = bus.events[-1]
    assert Kernel.calls == 0, "prose is never compiled"
    assert last["status"] == "stopped" and last["turn"] == 1 and last["note"].startswith("declined at turn 1: No such counterexample")
    assert last["declined"].startswith("No such counterexample") and last["file"]

    # the proof search keeps its five in a row
    bus2 = Bus()
    llm2 = FakeLLM([{"tag": "prover", "match": "", "reply": prose}], ledger)
    asyncio.run(search(bus2, llm2, Kernel(), ledger, {"id": "c-1", "short": "t"}, {**stmt, "id": "st-1"}, max_turns=20,
                       log=lambda *a: None, turn_key="c-1#se-2"))
    assert bus2.events[-1]["turn"] == 5 and Kernel.calls == 0


DEF = "import Mathlib\n\nnoncomputable def r (n : ℕ) : ℝ := 1 / (n + 1)\n\ntheorem c19 : ∀ n, r n ≤ 1 / 2 := by\n  sorry\n"


def test_the_negation_keeps_the_definitions_above_its_theorem():
    """The negation of a statement with a `def` of its own keeps the definitions above its theorem, else it names `r`
    undeclared and never compiles; most recorded statements declare something above their theorem."""
    assert negation_v1(DEF, "c19") == ("import Mathlib\n\nnoncomputable def r (n : ℕ) : ℝ := 1 / (n + 1)\n\n"
                                    "theorem c19_neg : ¬ (∀ n, r n ≤ 1 / 2) := by\n  sorry\n")
    opened = "import Mathlib\n\nopen Real\n\n-- the exponential\ntheorem t (x : ℝ) : 0 ≤ exp x := by\n  sorry\n"
    assert negation_v1(opened, "t") == "import Mathlib\n\nopen Real\n\n-- the exponential\ntheorem t_neg : ¬ (∀ (x : ℝ), 0 ≤ exp x) := by\n  sorry\n"


def test_a_statement_with_a_variable_has_no_negation_v1():
    """`variable (x : Empty)` above `theorem t : False` states ∀ x : Empty, False, which holds; kept above the
    negation it would state ∀ x : Empty, ¬ False, which the kernel proves: a true statement `refuted`. R-154 forbids a
    variable in a new statement; an older one with a variable cannot be refuted."""
    assert negation_v1("import Mathlib\n\nvariable (x : Empty)\n\ntheorem t : False := by\n  sorry\n", "t") is None
    assert negation_v1("import Mathlib\n\nopen Real\n  variable {n : ℕ}\n\ntheorem t : n = n := by\n  sorry\n", "t") is None


def test_the_negation_keeps_what_stands_after_its_theorem():
    """The page history wraps statements in a namespace (its review, finding 12): the `end` stays."""
    wrapped = "import Mathlib\n\nnamespace Page\n\ndef z : ℕ := 3\n\ntheorem t : z = 3 := by\n  sorry\n\nend Page\n"
    assert negation_v1(wrapped, "t") == ("import Mathlib\n\nnamespace Page\n\ndef z : ℕ := 3\n\n"
                                      "theorem t_neg : ¬ (z = 3) := by\n  sorry\n\nend Page\n")


def test_a_statement_with_only_imports_above_its_theorem_has_the_negation_it_always_had():
    """Byte for byte what server/negation.py once made: the two recorded negations the kernel accepted
    (and all six recorded) are of such statements, and their `refuted` marks rest on that text."""
    assert negation_v1(C1, "claim_s1") == (
        "import Mathlib\n\ntheorem claim_s1_neg : ¬ (∀ {n : ℕ} {a : ℕ → ℕ} {c : ℕ} (hprop : ∀ i, i ∈ Set.Icc 1 n → a i = c * i) "
        "(hmono : StrictMonoOn a (Set.Icc 1 n)) (hn : 1 ≤ n), c = a 1 ∧ 0 < c) := by\n  sorry\n")
    assert negation_v1("import Mathlib\nimport Mathlib.Tactic\n\n\ntheorem t:True:=by sorry", "t") \
        == "import Mathlib\n\ntheorem t_neg : ¬ (True) := by\n  sorry\n"


def test_a_certificate_of_the_negation_with_its_definitions_refutes():
    neg = negation_v1(DEF, "c19")
    evs = [{"type": "claim", "id": "c1", "short": "s", "prose": "p"},
           {"type": "statement", "id": "st1", "claimId": "c1", "lean": DEF, "theorem": "c19", "readback": "r", "name": "C19"},
           {"type": "signature", "claimId": "c1", "statementId": "st1"},
           {"type": "negation", "id": "ng1", "claimId": "c1", "negationOf": "st1", "name": "C19Neg", "theorem": "c19_neg", "lean": neg},
           {"type": "certificate", "id": "ce1", "claimId": "c1", "statementId": "ng1", "steps": OK, "axioms": ["propext"],
            "seconds": {"comparator": 20.0, "leanchecker": 4.0}}]
    assert mark_of(evs[0], by(evs)).marks == ["refuted"]
    stripped = [{**e, "lean": "import Mathlib\n\ntheorem c19_neg : ¬ (∀ n, r n ≤ 1 / 2) := by\n  sorry\n"} if e["type"] == "negation" else e for e in evs]
    assert mark_of(evs[0], by(stripped)).marks == ["open"], "the old text, without its definition, is no longer the negation"


def test_a_decline_starts_the_negation_and_so_does_a_search_that_ends_without_a_proof():
    """`def a : ℕ := 1`, `a = 0` signed: a prover that says it is false and gives up starts the negation, rather than
    waiting for a late turn that is never reached."""
    refuted = {"type": "certificate", "accepted": True, "statementId": "ng1"}
    out, started, cancelled = run_race(None, refuted, turn_at=2, declined=True)
    assert out == refuted and started == [20] and cancelled == ["proof"], "the first decline starts it"
    out, started, cancelled = run_race(None, refuted, turn_at=5, proof_delay=0.01, refute_delay=0.05)
    assert out == refuted and started == [20] and cancelled == [], "a search that ended before turn 30 without a proof"
    proved = {"type": "certificate", "accepted": True, "statementId": "st1"}
    out, started, _ = run_race(proved, None, turn_at=5)
    assert out == proved and started == [], "a proof found before turn 30 starts none"


def test_the_negation_keeps_a_let_in_the_conclusion_and_lean_is_asked_to_confirm_it():
    # a negation cut at a `let … :=` in the conclusion (`letI := hK`) could never be `refuted`; the theorem's own `:=`
    # is the one before its final `sorry`
    from server import negation as neg
    from agents import page_lean
    lean = page_lean.page_file([], "theorem claim_interpolation_poly\n    (K : Type) (hK : Field K) (q : ℕ) (φ : K → K) :\n"
                                   "    letI := hK\n    ∃ f : Polynomial K, ∀ x : K, Polynomial.eval x f = φ x := by\n  sorry")
    binders, conclusion = neg.split_header(lean, "claim_interpolation_poly")
    assert binders.split() == "(K : Type) (hK : Field K) (q : ℕ) (φ : K → K)".split()
    assert conclusion.startswith("letI := hK") and conclusion.rstrip().endswith("Polynomial.eval x f = φ x")
    # today's negation reads no part of it: Lean's elaboration of the statement, negated, confirmed by its compile
    assert neg.check_source(lean, "claim_interpolation_poly") == neg.negation(lean, "claim_interpolation_poly")
    assert "theorem claim_interpolation_poly_neg : ¬ (type_of% @claim_interpolation_poly)" in neg.negation(lean, "claim_interpolation_poly")
    # a proof's text, without the final sorry, keeps the first `:=`
    assert neg.split_header("theorem t (n : ℕ) : n = n := rfl", "t") == ("(n : ℕ)", "n = n")


def test_a_negation_lean_does_not_confirm_is_never_searched(monkeypatch):
    """Lean confirms the negation by building its challenge (`…Neg2`); one it does not build is never searched."""
    from agents import driver

    class K:
        async def add_challenge(self, name, source):
            assert name == "CTNeg2" and "theorem t_neg : ¬ (type_of% @t)" in source
            return 200, {"built": False, "log": "Type mismatch"}
    logged = []
    st = {"name": "CT", "theorem": "t", "lean": "import Mathlib\n\ntheorem t (n : ℕ) : n = n := by\n  sorry\n"}
    got = asyncio.run(driver.refute_once({"bus": None, "kernel": K(), "ledger": None, "log": logged.append, "llm_for": None},
                                         {"id": "c", "short": "t"}, st, turns=2))
    assert got is None and any("was not built" in x for x in logged)


LAGRANGE = ("import Mathlib\n\nnamespace Page\n\n-- the statement\n"
            "theorem claim_axiom_of_choice_mltt.{u, v, w} (A : Type u) (B : Type v) (R : A → B → Type w)\n"
            "    (h4 : Nonempty ((x : A) → Σ y : B, R x y)) :\n    Nonempty (Σ f : A → B, (x : A) → R x (f x)) := by sorry\n\n"
            "end Page\n")


def test_the_negation_is_lean_s_own_type_negated_whatever_the_statement_s_shape():
    """A universe list on the name gives no negation by the text rule; `type_of%` reads nothing."""
    assert negation_v1(LAGRANGE, "claim_axiom_of_choice_mltt") is None
    neg = negation(LAGRANGE, "claim_axiom_of_choice_mltt")
    assert neg == LAGRANGE.replace("end Page\n", "theorem claim_axiom_of_choice_mltt_neg : ¬ (type_of% @claim_axiom_of_choice_mltt) "
                                                ":= by\n  sorry\n\nend Page\n")
    assert negation("import Mathlib\n\ntheorem t : True := by sorry\n", "t").endswith(
        "theorem t : True := by sorry\n\ntheorem t_neg : ¬ (type_of% @t) := by\n  sorry\n")
    assert negation("", "t") is None


def test_an_old_negation_event_still_counts_and_a_new_one_counts_too():
    old, new = negation_v1(C1, "claim_s1"), negation(C1, "claim_s1")
    assert old != new and set(derivations(C1, "claim_s1")) == {old, new}
    for lean in (old, new):
        evs = events(lean)
        assert mark_of(evs[0], by(evs)).marks == ["refuted"], lean[:80]
