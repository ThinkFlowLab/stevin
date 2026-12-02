"""The work of a reviewed change (agents/review.py). Fast: a fake kernel
and canned model replies."""

import asyncio
import json

from agents import page_lean as pl
from agents import review
from agents.ledger import Ledger
from agents.llm import FakeLLM
from tests.fake_agents import fake_inspect

R_OLD = "def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n"
R_NEW = "def r (n : ℕ) : Prop := ∃ b : ℕ, n = b * b"


class Kernel:
    def __init__(self, rfl=True, accept=True):
        self.rfl, self.accept = rfl, accept
        self.sources, self.certified, self.challenges = [], [], []

    async def compile(self, source, names=None, timeout_s=None, inspect=False, **kw):
        self.sources.append(source)
        bad = "by rfl" in source and not self.rfl
        lines = source.splitlines()
        copy = next((i for i, l in enumerate(lines, 1) if "_trivial" in l and l.lstrip().startswith("theorem")), None)
        msgs = [{"severity": "error", "line": 9, "col": 0, "text": "The rfl tactic failed"}] if bad else []
        if copy:                                      # the Formaliser's trivial copy proves nothing here
            msgs.append({"severity": "error", "line": copy + 2, "col": 0, "text": "Tactic `assumption` failed"})
        return {"messages": msgs,
                "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1, **({"inspect": fake_inspect(source)} if inspect else {})}

    async def add_challenge(self, name, lean):
        self.challenges.append((name, lean))
        return 200, {"built": True}

    async def certify(self, name, solution, theorem_names, challenge=None):
        self.certified.append((name, solution))
        return {"accepted": self.accept, "steps": [], "seconds": {}, "env": {"toolchain": "v4.34.1", "mathlib": "x"}}


class Bus:
    def __init__(self, state, events):
        self._state, self._events, self.out = state, events, []

    async def state(self):
        return self._state

    async def events(self):
        return self._events + self.out

    async def append(self, ev):
        self.out.append(ev)
        return ev


def view(sid, decl, h):
    return {"statementId": sid, "decl": decl, "decls": ["r"], "uses": {"r": []}, "hashes": {"r": f"v4:{h}"}, "readback": "…"}


TABLE = [{"claimId": "cd1", "ref": "d1", "name": "r", "signed": view("st-o", R_OLD, 1), "latest": view("st-o", R_OLD, 1), "signedSeq": 3},
         {"claimId": "cd2", "ref": "d2", "name": "r", "signed": None, "latest": view("st-n", R_NEW, 2)}]
CLASH = {"claimId": "cd2", "ref": "d2", "name": "r", "statementId": "st-n", "signedClaimId": "cd1", "signedRef": "d1", "signedStatementId": "st-o"}
OLD_LEAN = pl.page_file([{"names": ["r"], "decl": R_OLD}], "theorem claim_four : r 4 := by\n  sorry")
OLD_PROOF = pl.page_file([{"names": ["r"], "decl": R_OLD}], "theorem claim_four : r 4 := by\n  exact ⟨2, rfl⟩")


def ctx(kernel, bus, llm=None):
    llm = llm or FakeLLM([{"tag": "readback", "match": "", "reply": "4 is r."}], Ledger())
    return {"bus": bus, "kernel": kernel, "llm_for": lambda role: llm, "log": lambda *a: None, "budgets": {}, "ledger": Ledger()}


def setup(kernel, llm=None):
    events = [{"type": "statement", "id": "st-o", "claimId": "cd1", "definition": True, "decl": R_OLD, "decls": ["r"], "kinds": {"r": "def"}, "seq": 2},
              {"type": "statement", "id": "st-n", "claimId": "cd2", "definition": True, "decl": R_NEW, "decls": ["r"], "kinds": {"r": "def"}, "seq": 9},
              {"type": "statement", "id": "st-c", "claimId": "c1", "name": "CFourV1", "theorem": "claim_four", "lean": OLD_LEAN,
               "defs": [{"claimId": "cd1", "statementId": "st-o"}], "reach": ["r"], "seq": 4},
              {"type": "certificate", "id": "ce-1", "claimId": "c1", "statementId": "st-c", "accepted": True, "solution": OLD_PROOF, "seq": 5},
              {"type": "breakdown", "id": "bd-1", "certificateId": "ce-1", "claimId": "c1", "text": "2 squared is 4", "seq": 6},
              {"type": "commit", "id": "k1", "auto": True, "clash": True, "upTo": 7, "seq": 10}]
    state = {"definitions": TABLE, "claims": [{"id": "c1", "ref": "c1", "short": "four", "kind": "claim", "prose": "4 is r"},
                                              {"id": "cd1", "kind": "definition"}, {"id": "cd2", "kind": "definition"}],
             "pending": {"clashes": [CLASH], "names": ["r"], "reach": ["c1"], "review": True, "equivalences": [], "commitId": "k1"}}
    bus = Bus(state, events)
    return ctx(kernel, bus, llm), bus


def test_the_change_s_table_puts_the_new_definition_in_place_of_the_old():
    after = review.changed_table(TABLE, [CLASH])
    assert [d["claimId"] for d in after] == ["cd2"] and after[0]["signed"]["statementId"] == "st-n"


def test_the_review_finds_rfl_states_the_row_again_and_certifies_its_old_proof():
    k = Kernel(rfl=True)
    c, bus = setup(k)
    assert asyncio.run(review.work(c, {"id": "cd2"})) == "reviewed"
    eq = next(e for e in bus.out if e["type"] == "equivalence")
    assert eq["tier"] == "rfl" and eq["old"] == "st-o" and eq["new"] == "st-n"
    assert "namespace Old" in k.sources[0] and "example : @Old.r = @r := by rfl" in k.sources[0]
    rfl = next(sol for name, sol in k.certified if name.startswith("R"))
    assert "@Old.r = @r := by\n  rfl" in rfl, "the rfl tier is the certificate check's, not the compile's"
    st = next(e for e in bus.out if e["type"] == "statement" and e.get("claimId") == "c1")
    assert st["review"] and R_NEW in st["lean"] and R_OLD not in st["lean"] and st["defs"] == [{"claimId": "cd2", "statementId": "st-n"}]
    cert = next(e for e in bus.out if e["type"] == "certificate")
    assert cert["statementId"] == st["id"] and cert["accepted"] and cert["recertified"] == "ce-1" and R_NEW in cert["solution"]
    assert "exact ⟨2, rfl⟩" in cert["solution"]
    bd = next(e for e in bus.out if e["type"] == "breakdown")
    assert bd["certificateId"] == cert["id"] and bd["carried"] == "bd-1"


def test_not_equivalent_skips_the_search():
    k = Kernel(rfl=False)
    llm = FakeLLM([{"tag": "critic.equivalence", "match": "", "reply": json.dumps({"equivalent": False, "why": "n = 0"})},
                   {"tag": "readback", "match": "", "reply": "…"}], Ledger())
    c, bus = setup(k, llm)
    asyncio.run(review.work(c, {"id": "cd2"}))
    eq = next(e for e in bus.out if e["type"] == "equivalence")
    assert eq["tier"] == "not equivalent" and "n = 0" in eq["how"]
    assert not any(e.get("equivalence") for e in bus.out if e["type"] == "statement")


def test_a_pair_already_compared_is_not_compared_again():
    k = Kernel()
    c, bus = setup(k)
    bus._state["pending"]["equivalences"] = [{"old": "st-o", "new": "st-n", "tier": "rfl"}]
    asyncio.run(review.work(c, {"id": "cd2"}))
    assert not any(e["type"] == "equivalence" for e in bus.out) and not any("namespace Old" in s for s in k.sources)


def test_a_proof_carried_through_a_proved_equation_is_built_by_code():
    eq_sol = review.old_file([{"names": ["r"], "decl": R_OLD}], [{"names": ["r"], "decl": R_NEW}], [],
                             "theorem review_eq_r_x : @Old.r = @r := by\n  funext n; simp [Old.r, r, eq_comm]")
    new_lean = pl.page_file([{"names": ["r"], "decl": R_NEW}], "theorem claim_four : r 4 := by\n  sorry")
    out = review.transport(OLD_PROOF, new_lean, eq_sol, "claim_four")
    assert out and "namespace Old" in out and "theorem claim_four : r 4 := by\n  exact ⟨2, rfl⟩" in out
    assert out.rstrip().endswith("end Page") and "rw [← review_eq_r_x]\n  exact Old.claim_four" in out


def test_bring_up_to_date_starts_the_prover_from_the_old_proof():
    from agents import driver
    new_lean = pl.page_file([{"names": ["r"], "decl": R_NEW}], "theorem claim_four : r 4 := by\n  sorry")

    class B:
        async def events(self):
            return [{"type": "certificate", "id": "ce-1", "solution": OLD_PROOF}, {"type": "statement", "id": "st-c", "theorem": "claim_four"}]
    cur = {"outdated": {"mark": "proved", "under": [], "statementId": "st-c", "certificateId": "ce-1"}}
    got = asyncio.run(driver.old_proof_start(B(), cur, {"lean": new_lean, "theorem": "claim_four"}))
    assert R_NEW in got and R_OLD not in got and "exact ⟨2, rfl⟩" in got
    assert asyncio.run(driver.old_proof_start(B(), {}, {"lean": new_lean})) is None


def test_a_job_started_in_an_open_review_assembles_against_the_change():
    """The Chair's Re-formalize of a row in the review compiles against the new `X` and `S`, not the old."""
    from agents import definitions
    st = {"definitions": TABLE, "claims": [], "pending": {"clashes": [CLASH], "review": False}}
    assert definitions.page_defs(st)["table"] == TABLE                   # pending, not in review: held anyway
    st["pending"]["review"] = True
    assert definitions.page_defs(st)["table"] == review.changed_table(TABLE, [CLASH])


def test_a_proposition_that_does_not_build_says_the_compiler_s_error_not_lake_s_trace():
    log = "✖ [8924/8924] Building Challenges.E1 (5.3s)\ntrace: .> LEAN_PATH=/srv/x lean E1.lean\nerror: E1.lean:7:3: Unknown identifier `Old.S`\nerror: Lean exited with code 1"
    got = review.build_errors({"built": False, "log": log})
    assert got.startswith("error: E1.lean:7:3: Unknown identifier `Old.S`") and "LEAN_PATH" not in got


def test_the_critic_s_reason_for_not_equivalent_is_kept_whole():
    why = "they differ at n = 0: " + "the old one counts the empty set and the new one does not " * 10
    k = Kernel(rfl=False)
    llm = FakeLLM([{"tag": "critic.equivalence", "match": "", "reply": json.dumps({"equivalent": False, "why": why})},
                   {"tag": "readback", "match": "", "reply": "…"}], Ledger())
    c, bus = setup(k, llm)
    asyncio.run(review.work(c, {"id": "cd2"}))
    eq = next(e for e in bus.out if e["type"] == "equivalence")
    assert len(why) > 300 and eq["how"] == f"the Critic: {why}"


def test_a_clean_compile_alone_does_not_carry_a_signature_over():
    """A file whose definitions a model wrote can stop Lean before its last line and compile without an error; the
    rfl tier, which carries a row's signature over to its restated Lean, needs the certificate check's word."""
    class Forged(Kernel):
        async def certify(self, name, solution, theorem_names, challenge=None):
            self.certified.append((name, solution))
            return {"accepted": not name.startswith("R"), "failure": {"message": "not equal"}, "steps": [], "seconds": {},
                    "env": {"toolchain": "v4.34.1", "mathlib": "x"}}
    k = Forged(rfl=True)
    llm = FakeLLM([{"tag": "critic.equivalence", "match": "", "reply": json.dumps({"equivalent": False, "why": "n = 0"})},
                   {"tag": "readback", "match": "", "reply": "…"}], Ledger())
    c, bus = setup(k, llm)
    asyncio.run(review.work(c, {"id": "cd2"}))
    eq = next(e for e in bus.out if e["type"] == "equivalence")
    from server.review import CARRY_TIERS
    assert eq["tier"] not in CARRY_TIERS, eq
