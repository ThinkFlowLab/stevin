"""The planning stage of a stuck proof search (agents/planner.py, R-115): the skeleton and its gates, what a
compile of it means, the triage as a status only, a whole stage against a scripted model and a fake kernel, and the
helper claims the server writes. Fast."""

import asyncio
import json

from agents import planner
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server.store import fold, validate

STMT = {"id": "st", "name": "CQ", "theorem": "claim_q",
        "lean": "import Mathlib\n\nopen Real\n\ntheorem claim_q (x : ℝ) (h : 0 < x) : 0 < x ^ 2 + x := by\n  sorry\n"}
LEMMAS = [{"name": "claim_q_sq", "statement": "lemma claim_q_sq (x : ℝ) : 0 ≤ x ^ 2"},
          {"name": "claim_q_add", "statement": "theorem claim_q_add (a b : ℝ) (ha : 0 ≤ a) (hb : 0 < b) : 0 < a + b := by simp"}]
PROOF = "exact claim_q_add _ _ (claim_q_sq x) h"


def test_the_skeleton_keeps_the_preamble_and_the_frozen_header_and_leaves_each_lemma_sorry():
    file, main = planner.skeleton(STMT, LEMMAS, PROOF)
    assert file.startswith("import Mathlib\n\nopen Real\n")
    assert "theorem claim_q_sq (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry" in file
    assert "theorem claim_q_add (a b : ℝ) (ha : 0 ≤ a) (hb : 0 < b) : 0 < a + b := by\n  sorry" in file, "a body the planner wrote is dropped"
    assert main == "theorem claim_q (x : ℝ) (h : 0 < x) : 0 < x ^ 2 + x := by\n  exact claim_q_add _ _ (claim_q_sq x) h\n"
    assert planner.gates(STMT, LEMMAS, file) is None
    _, main2 = planner.skeleton(STMT, LEMMAS, "by\n  have := claim_q_sq x\n  linarith")
    assert main2.endswith(":= by\n  have := claim_q_sq x\n  linarith\n")


def test_the_gates_refuse_other_names_declarations_and_sorry_in_a_statement():
    file, _ = planner.skeleton(STMT, LEMMAS, PROOF)
    assert "named claim_q_" in planner.gates(STMT, [{"name": "aux", "statement": "lemma aux : True"}], file)
    holed = [{"name": "claim_q_a", "statement": "lemma claim_q_a : (sorry : Prop)"}]
    assert "sorry" in planner.gates(STMT, holed, planner.skeleton(STMT, holed, PROOF)[0])
    bad = file.replace("theorem claim_q_sq", "instance : Fact True := ⟨trivial⟩\n\ntheorem claim_q_sq")
    assert "instance" in planner.gates(STMT, LEMMAS, bad)
    assert planner.gates(STMT, [], file) == "the skeleton has no lemmas"


def test_a_compile_is_a_skeleton_only_when_the_theorem_rests_on_sorry_and_the_permitted_axioms():
    ok = {"messages": [], "axioms": {"claim_q": ["propext", "sorryAx"]}}
    assert planner.verdict(ok, STMT, LEMMAS)[0] == "skeleton"
    assert planner.verdict({"messages": [], "axioms": {"claim_q": ["propext"]}}, STMT, LEMMAS)[0] == "proved"
    assert planner.verdict({"messages": [], "axioms": {"claim_q": ["sorryAx", "ofReduceBool"]}}, STMT, LEMMAS)[0] == "fails"
    assert planner.verdict({"messages": [{"severity": "error", "line": 7, "text": "unknown identifier"}], "axioms": {}}, STMT, LEMMAS)[0] == "fails"
    assert planner.verdict({"messages": [], "axioms": {}}, STMT, LEMMAS)[0] == "fails"


def test_triage_is_a_status_and_names_the_proof_lean_found():
    closed = {"messages": [{"severity": "information", "text": "Try this: exact sq_nonneg x"}], "axioms": {"claim_q_sq": ["propext"]}}
    assert planner.triage_status(closed, "claim_q_sq") == {"status": "closes by automation", "suggestion": "exact sq_nonneg x"}
    left = {"messages": [{"severity": "information", "text": "a b : ℝ\n⊢ 0 < a + b"}], "axioms": {"claim_q_add": ["sorryAx"]}}
    assert planner.triage_status(left, "claim_q_add") == {"status": "open", "goal": "a b : ℝ\n⊢ 0 < a + b"}
    assert "first | exact? | (aesop; done)" in planner.triage_file(STMT, LEMMAS[0])
    assert planner.rename_refs("exact claim_q_add _ _ (claim_q_sq x) h", {"claim_q_sq": "claim_q_h1", "claim_q_add": "claim_q_h2"}) \
        == "exact claim_q_h2 _ _ (claim_q_h1 x) h"


class Kernel:
    """The skeleton compiles resting on sorry; claim_q_sq closes by automation, claim_q_add does not."""

    def __init__(self):
        self.files = []

    async def compile(self, source, names=None, timeout_s=None, inspect=False, **kw):
        self.files.append(source)
        if "first | exact?" in source:
            closed = "claim_q_sq" in names
            return {"messages": [{"severity": "information", "text": "Try this: exact sq_nonneg x"}] if closed else [],
                    "axioms": {n: ["propext"] + ([] if closed else ["sorryAx"]) for n in names}}
        from tests.test_hidden_subgoals import fake_inspect      # Lean's `uses`, stood in for
        return {"messages": [], "axioms": {n: ["propext", "sorryAx"] for n in names},
                **({"inspect": fake_inspect(source)} if inspect else {})}


def test_a_planning_stage_retries_a_refused_skeleton_then_returns_its_lemmas_with_their_triage():
    # refused for two lemmas of one name (a name of its own is code's to give: R-252)
    first = json.dumps({"lemmas": [{"name": "aux", "statement": "lemma aux : True"}, {"name": "aux", "statement": "lemma aux : 1 = 1"}],
                        "proof": "trivial"})
    good = json.dumps({"lemmas": LEMMAS, "proof": PROOF})
    llm = FakeLLM([{"tag": "planner", "match": "was refused", "reply": good}, {"tag": "planner", "match": "", "reply": first}], Ledger())
    k = Kernel()
    out = asyncio.run(planner.plan(llm, k, STMT, tools=[], context="The proof search stopped.", log=lambda *_: None))
    assert out["turns"] == 2 and [l["status"] for l in out["lemmas"]] == ["closes by automation", "open"]
    assert out["lemmas"][0]["suggestion"] == "exact sq_nonneg x"
    assert k.files[0].count(":= by\n  sorry") == 2 and "exact claim_q_add" in k.files[0], "the skeleton was compiled, then each lemma"
    assert len(k.files) == 3  # the skeleton, then each lemma's automation
    gap = FakeLLM([{"tag": "planner", "match": "", "reply": json.dumps({"gap": "Mathlib has no tangent-chord converse"})}], Ledger())
    assert asyncio.run(planner.plan(gap, k, STMT, tools=[], context="", log=lambda *_: None))["gap"].startswith("Mathlib has no")


def test_the_server_writes_a_helper_claim_per_lemma_with_no_words_under_the_stuck_row():
    from server import app
    base = {"board": "t", "page": "1"}
    stuck = {**base, "type": "claim", "id": "c1", "t0": 1, "short": "angles", "prose": "OM = ON", "kind": "claim", "symbols": {}, "dependsOn": [],
             "strokeIds": ["s-1"], "buttons": ["prove"]}
    reply = {**base, "type": "reply", "id": "rp-p", "claimId": "c1", "author": "formaliser", "mode": "plan", "outcome": "answered", "statementId": "st",
             "restated": "A plan for c1", "short": "2 lemmas", "rounds": 1, "further": [], "objections": [],
             "steps": [{"kind": "claim", "text": "theorem claim_q_sq (x : ℝ) : 0 ≤ x ^ 2", "name": "claim_q_sq",
                        "lean": "import Mathlib\n\ntheorem claim_q_sq (x : ℝ) : 0 ≤ x ^ 2 := by\n  sorry\n", "status": "closes by automation"},
                       {"kind": "claim", "text": "theorem claim_q_add …", "name": "claim_q_add", "lean": "import Mathlib\n\ntheorem claim_q_add : True := by\n  sorry\n", "status": "open"}]}
    assert validate(reply) is None, "a plan's lemmas carry no label (2026-10-14)"
    assert "assumed" in validate({**reply, "mode": "answer", "steps": [{**reply["steps"][0]}]}), "an answer's steps keep one"
    from server.marks import provenance
    assert "assumed" not in provenance(reply, [], [], []) and "derived" not in provenance(reply, [], [], [])

    class Store:
        events = [stuck, reply]

        def state(self, branch="main"):
            return fold([{**base, "type": "stroke", "id": "s-1", "t0": 0, "points": [[0, 0, 0.5, 0], [10, 10, 0.5, 1]], "tool": "pen"}, stuck, reply])
    rows = app.helper_rows(Store(), reply)
    assert [r["short"] for r in rows] == ["angles-h1", "angles-h2"] and all(r["prose"] == "" and r["helper"] == "c1" for r in rows)
    assert all(validate(r) is None for r in rows), [validate(r) for r in rows]
    assert all("label" not in r for r in rows)
    assert validate({**rows[0], "author": "agents"}) == "claim without prose", "only the server writes a claim with no words"
    state = fold([{**base, "type": "stroke", "id": "s-1", "t0": 0, "points": [[0, 0, 0.5, 0], [10, 10, 0.5, 1]], "tool": "pen"}, stuck, reply,
                  *[{**r, "t0": 5 + i} for i, r in enumerate(rows)]])
    c1 = next(c for c in state["claims"] if c["id"] == "c1")
    view = c1["record"]["replies"]["plan"]
    assert view["statementId"] == "st" and view["steps"][0]["status"] == "closes by automation" and view["steps"][1]["name"] == "claim_q_add"
    from agents import driver
    assert [r["id"] for r in driver.plan_of(state["claims"], "rp-p", None)] == [rows[0]["id"], rows[1]["id"]]


def test_a_helper_claim_is_searched_by_its_read_back_or_its_lean_never_by_its_empty_prose():
    from agents import retriever
    helper = {"id": "h", "prose": "", "helper": "c1", "lean": "import Mathlib\n\ntheorem h1 : True := by\n  sorry\n"}
    assert retriever.query_text(helper) == helper["lean"].strip()
    assert retriever.query_text(helper, {"readback": "For every x, x is x.", "lean": "…"}) == "For every x, x is x."
    assert retriever.query_text({**helper, "record": {"statement": {"readback": "R"}}}) == "R"
    assert retriever.query_text({"prose": "OM = ON"}, {"readback": "R"}) == "OM = ON"
    assert retriever.query_text({"prose": ""}) == ""


# A signed statement that declares `def gam` and `def om`, a listed preamble: the planner's gate must not count them as
# its own, or every skeleton is refused ("the skeleton declares def").
DEFS = {"id": "st-d", "name": "CArcV3", "theorem": "claim_arc",
        "lean": "import Mathlib\n\nnoncomputable def gam (t : ℝ) : ℝ × ℝ := (t, 2 * t ^ 2)\n\ndef om (x : ℝ) : ℝ := x\n\n"
                "theorem claim_arc : om 1 = 1 := by\n  sorry\n"}
ARC = [{"name": "claim_arc_one", "statement": "lemma claim_arc_one : om 1 = 1"}]


def test_a_signed_preamble_with_defs_passes_the_gates_and_a_def_of_the_planners_own_does_not():
    file, _ = planner.skeleton(DEFS, ARC, "exact claim_arc_one")
    assert "def gam" in file and planner.gates(DEFS, ARC, file) is None
    own = file.replace("theorem claim_arc_one", "def extra : ℕ := 1\n\ntheorem claim_arc_one")
    assert "declares def" in planner.gates(DEFS, ARC, own)


def test_the_planner_is_told_the_signed_names_and_a_statement_without_its_theorem_is_refused_before_any_call():
    assert "gam, om" in planner.signed_declarations(DEFS) and planner.signed_declarations(STMT) == ""
    assert planner.before(DEFS) is None
    broken = {**DEFS, "theorem": "claim_missing"}
    llm = FakeLLM([], Ledger())
    got = asyncio.run(planner.plan(llm, None, broken, tools=[], context=""))
    assert "no `theorem claim_missing`" in got["failed"] and not llm.calls, "refused before the model was called"


def test_a_planner_whose_skeletons_never_compile_says_whose_failure_it_is_never_that_the_step_is_false():
    """Attempts failing "in the stubs of the earlier steps" are not taken as the step being false and the step stated
    again: a failure with a class: the stubs' (the workspace's) or the planner's own."""
    good = json.dumps({"lemmas": LEMMAS, "proof": PROOF})
    from agents import page_lean
    stmt = {**STMT, "lean": page_lean.page_file([], "open Real in\ntheorem claim_q (x : ℝ) (h : 0 < x) : 0 < x ^ 2 + x := by\n  sorry")}
    stub = {"claimId": "c0", "ref": "c0", "theorem": "claim_q_s0", "lean": page_lean.page_file([], "theorem claim_q_s0 : True := by\n  sorry")}

    class Broken:
        """As the kernel answers: a module the file imports that does not build is "in the stubs"; else a line of
        the file."""
        def __init__(self, where):
            self.where = where

        async def compile(self, source, names=None, **kw):
            if self.where == "stubs":
                return {"messages": [{"severity": "error", "line": 0,
                                      "text": "in the stubs: error: Parts/X/Stubs.lean:7:0: Unknown identifier `claim_q_S0`"}], "axioms": {}}
            own = next(i + 1 for i, l in enumerate(source.splitlines()) if l.startswith("theorem claim_q "))   # the planner's text
            return {"messages": [{"severity": "error", "line": own, "text": "Unknown identifier `claim_q_S0`"}], "axioms": {}}
    for where, cls in (("stubs", "workspace"), ("own", "planner")):
        llm = FakeLLM([{"tag": "planner", "match": "", "reply": good}], Ledger())
        out = asyncio.run(planner.plan(llm, Broken(where), stmt, tools=[], context="", log=lambda *_: None, stubs=[stub]))
        assert out.get("cls") == cls and "gap" not in out, out


def test_the_planner_is_told_the_lemma_bound_code_enforces():
    """A skeleton that compiles is not refused by a bound PLANNER never stated; the prompt says what the gate
    checks."""
    from agents import planner
    from agents.prompts import PLANNER
    st = {"theorem": "claim_t", "lean": "import Mathlib\n\ntheorem claim_t : True := by\n  sorry\n"}
    lemmas = [{"name": f"claim_t_{i}", "statement": f"lemma claim_t_{i} : True"} for i in range(13)]
    assert "at most 12 lemmas" in planner.gates(st, lemmas, "")
    assert "At most 12 lemmas" in PLANNER


def test_code_names_the_planner_s_lemmas_and_every_reference_follows():
    """A lemma the planner named without the row's name gets it in front, unique against the plan's other lemmas and
    the row's other steps; its statement and the plan's proof follow (R-252: the model is given no naming rule)."""
    from agents import planner
    got = {"lemmas": [{"name": "bound", "title": "the bound", "statement": "lemma bound (n : ℕ) : n ≤ n + 1"},
                      {"name": "c_step", "title": "kept", "statement": "lemma c_step : bound = bound"},
                      {"name": "twice", "title": "twice", "statement": "lemma twice : True"}],
           "proof": "exact (bound 0).trans (le_refl _)\n  exact twice"}
    renamed = planner.named_by_code("c", got, taken={"c_twice"})
    assert renamed == {"bound": "c_bound", "twice": "c_twice_2"}
    assert [l["name"] for l in got["lemmas"]] == ["c_bound", "c_step", "c_twice_2"]
    assert got["lemmas"][0]["statement"] == "lemma c_bound (n : ℕ) : n ≤ n + 1" and "c_bound = c_bound" in got["lemmas"][1]["statement"]
    assert got["proof"] == "exact (c_bound 0).trans (le_refl _)\n  exact c_twice_2" and got["lemmas"][0]["title"] == "the bound"


def test_an_open_in_and_a_docstring_over_the_signed_theorem_stay_with_it_and_a_kept_proof_is_read_by_lean():
    """`open Real in` and a docstring over the signed theorem are the theorem's, as Lean's parser places them: the frozen
    header keeps both, and the theorem's `open` holds for the plan's lemmas too (they are written in its context), as a
    plain `open` in the preamble. A lemma's proof the planner wrote in a file it compiled is read from the outline of
    that file: a `sorry` in a comment is no hole, a real one is."""
    from agents import page_lean
    lean = page_lean.page_file([], "open Real in\n/-- π is positive. -/\ntheorem t : 0 < π := by\n  sorry")
    st = {"lean": lean, "theorem": "t"}
    pre = planner.preamble_of(st)
    assert "open Real in" not in pre and "π is positive" not in pre and pre.rstrip().endswith("-- the statement\nopen Real")
    lemmas = [{"name": "t_s1", "statement": "theorem t_s1 : (0 : ℝ) < 1"}]
    file, main = planner.skeleton(st, lemmas, "by\n  exact Real.pi_pos")
    assert main.startswith("open Real in") and file.index("theorem t_s1") < file.index("open Real in")
    good = pre + "\ntheorem t_s1 : (0 : ℝ) < 1 := by\n  -- no sorry here\n  norm_num\n" + planner.trailer_of(st)
    bad = pre + "\ntheorem t_s1 : (0 : ℝ) < 1 := by\n  sorry\n" + planner.trailer_of(st)
    asyncio.run(_read([good, bad]))
    assert planner.written_proofs([good], lemmas) == {"t_s1": " by\n  -- no sorry here\n  norm_num"}
    assert planner.written_proofs([bad], lemmas) == {}


async def _read(texts):
    from agents import lean_read
    await lean_read.outlines(None, texts)


def test_a_lemma_whose_type_holds_a_named_argument_keeps_its_whole_statement():
    """`(M := R)` in a lemma's type is no value: Lean places the header's end at the `:=` of the value, and the skeleton
    states the lemma whole (cut at its first `:=` by text, it lost the rest; scripts/public-lean.py checks
    it over Mathlib). Its body, when the planner wrote one, is dropped."""
    from agents import page_lean
    st = {"lean": page_lean.page_file([], "theorem t : True := by\n  sorry"), "theorem": "t"}
    lemmas = [{"name": "t_s1", "statement": "lemma t_s1 : (id (α := ℕ) 2) = 2"},
              {"name": "t_s2", "statement": "theorem t_s2 : (id (α := ℕ) 3) = 3 := by rfl"}]
    asyncio.run(planner.read_lemmas(None, st, lemmas))
    assert [planner.lemma_source(l) for l in lemmas] == ["theorem t_s1 : (id (α := ℕ) 2) = 2",
                                                         "theorem t_s2 : (id (α := ℕ) 3) = 3"]
    file, _ = planner.skeleton(st, lemmas, "by\n  trivial")
    assert "theorem t_s1 : (id (α := ℕ) 2) = 2 := by\n  sorry" in file


def test_a_lemma_with_notation_the_statement_opens_is_read_where_the_skeleton_puts_it():
    """`≫` parses only under the statement's `open CategoryTheory`, which a statement read as a prelude closes with its
    `end Page`: each lemma is read after the skeleton's preamble, so its header is Lean's, not a cut at `:=`."""
    from agents import page_lean
    st = {"lean": page_lean.page_file([], "open CategoryTheory\n\ntheorem t : True := by\n  sorry"), "theorem": "t"}
    lemmas = [{"name": "t_s1", "statement": "theorem t_s1 {C : Type} [Category C] {X Y Z : C} (f : X ⟶ Y) (g : Y ⟶ Z) "
                                            ": f ≫ g = f ≫ g := by rfl"}]
    asyncio.run(planner.read_lemmas(None, st, lemmas))
    assert lemmas[0].get("source") == ("theorem t_s1 {C : Type} [Category C] {X Y Z : C} (f : X ⟶ Y) (g : Y ⟶ Z) "
                                       ": f ≫ g = f ≫ g")
