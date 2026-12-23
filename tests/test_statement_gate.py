"""What a statement may not wrap its theorem in: a `namespace` renames it and a `variable`
adds hypotheses its declaration does not show, so both are refused in code, for Sage and the Formaliser alike; a
`noncomputable section` is allowed. The theorem must be found by its name at the top
level; the trivial copy sits beside the theorem, inside its section; a statement the Critic agreed with is reused only
while it passes; and the prover stops when the kernel cannot find the theorem by its name, an error no file mends."""

import asyncio
from pathlib import Path

import pytest

from agents import exercise, faults, formaliser
from agents.formaliser import NAMESPACE, TRIVIAL, TRIVIAL_TACTICS, VARIABLE, check_statement, gate, split_messages, with_trivial_copy
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.search import search

LEAN = Path(__file__).parent / "fixtures" / "lean"


def fixture(name: str) -> str:
    """A fixture's Lean without the comment that says why it is kept."""
    return "".join(l for l in (LEAN / name).read_text(encoding="utf-8").splitlines(True) if not l.startswith("--"))


C4 = fixture("statement_namespace.lean")
CALCULUS = fixture("statement_noncomputable_section.lean")


@pytest.mark.parametrize("lean, theorem, why", [
    (C4, "claim_chair_claim_4", NAMESPACE.format(ns="Chair", theorem="claim_chair_claim_4")),
    (fixture("statement_section_variable.lean"), "claim_section_variable", VARIABLE),
    (C4.replace("namespace Chair\n", "").replace("end Chair\n", ""), "claim_chair_claim_4", "a hypothesis of type `True` says nothing"),
    ("import Mathlib\n\ntheorem claim_x (n : ℕ) : n = n := by\n  sorry\n\nend\n", "claim_x", "`end` closes no section"),
    ("import Mathlib\n\nsection A\n\ntheorem claim_x (n : ℕ) : n = n := by\n  sorry\n\nend B\n", "claim_x", "`end B` closes no section"),
    (fixture("statement_sorry_in_signature.lean"), "claim_chair_claim_2", "exactly one `sorry`, as the theorem's body"),
])
def test_the_gate_refuses_what_renames_or_reshapes_the_theorem(lean, theorem, why):
    assert why in (gate(lean, theorem) or ""), gate(lean, theorem)


@pytest.mark.parametrize("lean", [
    CALCULUS,                                                        # closed by a bare `end`
    CALCULUS.replace("\nend\n", "\n"),                               # left open to the end of the file, as the first version
    "import Mathlib\n\nsection Real\n\ntheorem claim_div_of_cross_product (x : ℝ) : x = x := by\n  sorry\n\nend Real\n",
    "import Mathlib\n\nopen Real in\ntheorem claim_div_of_cross_product (h : ∀ x : ℝ, True → x = x) : True := by\n  sorry\n",
])
def test_a_noncomputable_section_and_its_end_stay_allowed(lean):
    assert gate(lean, "claim_div_of_cross_product") is None


def test_the_trivial_copy_states_lean_s_type_and_carries_no_scope():
    """The copy is `type_of% @claim_x`: it reads nothing of the statement, so it may stand after the section's `end`."""
    src = "import Mathlib\n\nnoncomputable section\n\ntheorem claim_x (r : ℝ) :\n    r = r := by\n  sorry\n\nend\n"
    full, (lo, hi) = with_trivial_copy(src, "claim_x")
    lines = full.splitlines()
    assert lines[lo - 1] == "theorem claim_x_trivial : type_of% @claim_x := by" and lines[hi - 1].strip() == TRIVIAL_TACTICS[-1]
    assert full.count("\nend") == 1, "the copy carries no `end` of its own"
    msgs = [{"severity": "error", "line": lo + 1, "text": "copy"}, {"severity": "error", "line": len(lines) + 2, "text": "Unknown constant"}]
    assert split_messages(msgs, (lo, hi)) == ([msgs[1]], [msgs[0]]), "an error past the copy is the statement's"


class Kernel:
    """Compiles clean; the trivial copy fails; `#print axioms` finds the theorem only when it is at the top level."""

    def __init__(self):
        self.sources = []

    async def compile(self, source, names=None, **kw):
        self.sources.append(source)
        lines = source.splitlines()
        copy = next((i for i, l in enumerate(lines, 1) if "_trivial" in l), None)
        top = "namespace Chair" not in source          # the page's own namespace is the kernel client's to qualify
        return {"messages": [{"severity": "error", "line": copy + 1, "col": 0, "text": "no"}] if copy else [],
                "axioms": {n: ["propext"] for n in names or [] if top}, "seconds": 0.1}


def test_a_theorem_not_found_by_its_name_is_sent_back_even_past_the_static_gate(monkeypatch):
    monkeypatch.setattr(formaliser, "gate", lambda lean, theorem, cmds=None: None)          # the static check missed it
    st, problem = asyncio.run(check_statement(Kernel(), C4, {}, "claim_chair_claim_4", "claim"))
    assert st is None and "namespace Chair" in problem          # code assembles the file, and refuses it there
    st, problem = asyncio.run(check_statement(Kernel(), CALCULUS, {}, "claim_div_of_cross_product", "claim"))
    # its definitions in a `noncomputable section` are proposed definition rows; the theorem is the statement
    assert problem is None and "theorem claim_div_of_cross_product" in formaliser.statement_part(st["lean"])
    assert st["proposed"] and all(p["decl"] in st["lean"] for p in st["proposed"])


def test_a_trivial_statement_inside_a_section_is_refused_as_trivial():
    class Proves:                       # the copy proves it: no error inside the copy
        async def compile(self, source, names=None, **kw):
            return {"messages": [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}
    lean = "import Mathlib\n\nnoncomputable section\n\ntheorem claim_x (r : ℝ) : r = r := by\n  sorry\n\nend\n"
    assert asyncio.run(check_statement(Proves(), lean, {}, "claim_x", "claim")) == (None, TRIVIAL)


# ---- the prover ----

class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = dict(ev, seq=len(self.events) + 1)
        self.events.append(ev)
        return ev


def test_the_prover_stops_on_the_warning_sign_when_the_kernel_cannot_find_its_theorem():
    """A correct proof is not resubmitted turn after turn against an error past the file."""
    class Harness:
        calls = 0

        async def compile(self, source, names=None, **kw):
            Harness.calls += 1
            past = len(source.rstrip().splitlines())
            return {"messages": [{"severity": "error", "line": past + 2, "col": 0, "text": f"Unknown constant `{names[0]}`"}],
                    "axioms": {}, "seconds": 0.1}
    stmt = "import Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  sorry\n"
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\n" + stmt.replace("sorry", "positivity") + "```"}], Ledger())
    failed = faults.collect()
    bus = Bus()
    out = asyncio.run(search(bus, llm, Harness(), Ledger(max_turns_per_claim=10), {"id": "c-1", "short": "arc"},
                             {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": stmt}, max_turns=10, log=lambda *a: None))
    assert out is None and Harness.calls == 1, "stopped at the first such turn"
    last = bus.events[-1]
    assert last["status"] == "stopped" and "could not check the theorem by its name" in last["note"]
    assert any("Unknown constant `claim_arc`" in f["text"] for f in failed), failed


# ---- a statement reused ----

def test_an_agreed_statement_that_fails_the_gate_is_stated_again(monkeypatch):
    from tests.test_tutor_results import Bus as PageBus, tools
    bus = PageBus()
    asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": "gcd and inverses", "label": "derived"}))
    from server.store import fold
    row = fold(bus.log)["claims"][-1]
    bus._put({"type": "statement", "id": "st-old", "claimId": row["id"], "author": "formaliser", "name": "C", "theorem": "claim_chair_claim_4",
              "lean": C4, "readback": "…", "preambleDecls": 1})
    bus._put({"type": "check", "id": "ck-old", "claimId": row["id"], "author": "critic", "stage": "statement", "statementId": "st-old",
              "agree": True, "why": "the same"})
    seen = {}

    async def fake_formalise(bus_, llm, kernel, claim, claims, **kw):
        seen.update(kw)
        return None
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    ctx = {"bus": bus, "llm_for": lambda role: FakeLLM([], Ledger()), "kernel": None, "log": lambda *a: None, "budgets": {},
           "ledger": type("L", (), {"max_turns_per_claim": 4})()}
    assert asyncio.run(exercise.verify(ctx, row)) == "no statement"
    assert seen["rejected"] == [C4] and "cannot be used: no `namespace`" in seen["reason"]


# ---- the trivial step (R-293) ----

class CopyCloses:
    """A kernel whose trivial copy closes the statement (no error in it), or not (an error on the copy's own line)."""
    def __init__(self, closes: bool):
        self.closes = closes

    async def compile(self, source, names=None, **kw):
        lines = source.splitlines()
        at = next((i + 1 for i, l in enumerate(lines) if "_trivial :" in l), None)
        msgs = [] if self.closes or at is None else [{"severity": "error", "line": at + 1, "col": 2, "text": "linarith failed"}]
        return {"messages": msgs, "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}


TWO = "import Mathlib\n\ntheorem claim_two_plus_two : 2 + 2 = 4 := by\n  sorry\n"


def test_a_statement_said_to_be_trivial_must_be_closed_by_its_copy():
    """The gate turned round: the copy must prove it, with the step's tactics, `decide` and `norm_num` among them."""
    got, problem = asyncio.run(check_statement(CopyCloses(True), TWO, {}, "claim_two_plus_two", "claim", trivial=True))
    assert problem is None and got and "2 + 2 = 4" in got["lean"]
    assert asyncio.run(check_statement(CopyCloses(False), TWO, {}, "claim_two_plus_two", "claim", trivial=True)) == (None, formaliser.NOT_TRIVIAL)
    # and without the step the gate refuses it as before
    assert asyncio.run(check_statement(CopyCloses(True), TWO, {}, "claim_two_plus_two", "claim")) == (None, TRIVIAL)


def test_the_proving_copy_uses_the_step_s_tactics():
    full, span = formaliser.with_proving_copy(TWO, "claim_two_plus_two")
    copy = "\n".join(full.splitlines()[span[0] - 1:span[1]])
    assert "type_of% @claim_two_plus_two" in copy and "decide" in copy and "norm_num" in copy


def test_the_trivial_proof_replaces_the_sorry_under_the_frozen_header(monkeypatch):
    from agents import search as search_mod
    monkeypatch.setattr(search_mod, "theorem_parts", lambda lean, thm: ("import Mathlib\n\n", f"theorem {thm} : 2 + 2 = 4 := by", "\n\nend Page\n"))
    proof = formaliser.trivial_proof(TWO, "claim_two_plus_two")
    assert proof.startswith("import Mathlib\n\ntheorem claim_two_plus_two : 2 + 2 = 4 := by\n  intros\n") and "sorry" not in proof
    assert "  all_goals first | rfl | exact trivial | assumption | decide | norm_num\n" in proof and proof.endswith("\n\nend Page\n")


@pytest.mark.parametrize("reply, closes, trivial", [
    ('{"trivial": true, "why": "a sum of numerals", "lean": "' + TWO.replace("\n", "\\n") + '"}', True, True),
    ('{"trivial": false, "why": "it needs an induction"}', True, False),
    # the model says trivial, Lean does not agree: Sage states it as before
    ('{"trivial": true, "why": "obvious", "lean": "' + TWO.replace("\n", "\\n") + '"}', False, False),
    ("not JSON", True, False),
])
def test_the_trivial_step_asks_once_and_lean_decides(reply, closes, trivial):
    llm = FakeLLM([{"tag": "formaliser.trivial", "match": "", "reply": reply}], Ledger())
    said = []
    got = asyncio.run(formaliser.trivial_statement(llm, CopyCloses(closes), {"id": "c2", "short": "two-plus-two", "prose": "Prove that 2+2=4."},
                                                   "the claim: Prove that 2+2=4.", "claim_two_plus_two", log=said.append))
    assert bool(got) is trivial, said
    if trivial:
        assert got["trivial"] == {"why": "a sum of numerals"} and "2 + 2 = 4" in got["lean"]
    assert len([s for s in llm.sent if s["tag"] == "formaliser.trivial"]) == 1


def test_the_trivial_step_is_shown_the_claim_itself_before_the_page():
    """The page's context lists the other rows only; without the claim the model judged another row of the page."""
    llm = FakeLLM([{"tag": "formaliser.trivial", "match": "", "reply": '{"trivial": false, "why": "x"}'}], Ledger())
    asyncio.run(formaliser.trivial_statement(llm, CopyCloses(True), {"id": "c2", "short": "one-plus-one", "kind": "claim", "prose": "Prove that $1+1=2$."},
                                             "Other rows on the page: - c1 (claim) Cauchy-Schwarz", "claim_one_plus_one", log=lambda *a: None))
    asked = llm.sent[0]["messages"][-1]["content"]
    assert asked.startswith("Kind: claim\n\nClaim: Prove that $1+1=2$.") and asked.index("1+1=2") < asked.index("Cauchy")
    # the page's notes on the claim are part of what it means, as for any statement of it: never "for its notation only"
    assert "the mathematician's notes" in asked and "notation only" not in asked
