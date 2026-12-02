"""Slow: the page's namespace and what a file declares in it, through the real kernel. Needs the built Lean project and
comparator, as tests/test_kernel_service.py."""

import uuid

import pytest

from kernel.service import load_config, make_app
from server import bearer
from server.negation import negation
from tests.test_kernel_service import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(make_app(), headers=bearer.headers(load_config()))


DEFS = """import Mathlib

namespace Page
open Real

def «r» (n : ℕ) : Prop := ∃ a : ℕ, a * a = n
def «r₂» (n : ℕ) : Prop := ∃ b : ℕ, (b * b) = n
noncomputable def zIter (c : ℝ) (n : ℕ) : ℝ := (fun w => w ^ 2 + c)^[n] 0
noncomputable def zRec (c : ℝ) (n : ℕ) : ℝ := Nat.rec 0 (fun _ w => w ^ 2 + c) n
inductive Name | a | b | c deriving DecidableEq
inductive Crew | x | y | z
structure Post where
  x : ℕ
  y : ℕ
def «Prime» (n : ℕ) : Prop := n = 2
def «π» : ℕ := 3
def d7 (n : ℕ) : Prop := r n ∧ Name.a = Name.a
"""


async def _compile(client, source, names=(), inspect=True):
    r = await client.post("/compile", json={"source": source, "names": list(names), "inspect": inspect})
    assert r.status == 200
    return await r.json()


async def test_what_a_file_declares_in_the_page(client):
    d = await _compile(client, DEFS + "\ntheorem claim_t (n : ℕ) (h : d7 n) : r₂ n := by sorry\n\nend Page\n", ["claim_t"])
    got = d["inspect"]
    assert {"r", "r₂", "zIter", "Name", "Post", "Prime", "π", "d7", "claim_t", "instDecidableEqName"} <= set(got)
    assert got["r"]["hash"] == got["r₂"]["hash"]              # ∃ a against ∃ b, parentheses: the same term
    assert got["zIter"]["hash"] != got["zRec"]["hash"]        # c28 against c22: another term
    assert got["Name"]["hash"] != got["Crew"]["hash"]         # constructors are part of an inductive's hash
    assert got["Name"]["kind"] == "inductive" and got["Post"]["kind"] == "structure"
    assert got["instDecidableEqName"]["kind"] == "instance" and got["instDecidableEqName"]["uses"] == ["Name"]
    assert got["d7"]["uses"] == ["Name", "r"] and got["claim_t"]["uses"] == ["d7", "r₂"]
    assert got["Prime"]["shadows"] and not got["r"]["shadows"]
    assert got["π"]["token"] and not got["π"]["shadows"]     # under `open Real`, a bare π is still Real.pi
    assert d["axioms"] == {"claim_t": ["sorryAx"]}            # asked bare, printed as Page.claim_t, answered bare
    assert not any(m["text"].startswith("STEVIN-") for m in d["messages"])


async def test_a_root_declaration_named_as_lean_s_own_types_does_not_break_inspect(client):
    # signed statements from before the page's namespace may declare `inductive Name` at the root; the snippet, under
    # `open Lean`, would read `Name` as ambiguous and the file fail to compile with an error not its own, its inspect
    # empty. Every name in the snippet is qualified.
    src = ("import Mathlib\n\ninductive Name : Type\n  | a\n\ndef Json : ℕ := 1\ndef toJson : ℕ := 2\ndef hash : ℕ := 3\n\n"
           "namespace Page\n\ntheorem claim_t : Name.a = Name.a := rfl\n\nend Page\n")
    d = await _compile(client, src, ["claim_t"])
    assert not [m for m in d["messages"] if m.get("severity") == "error"], d["messages"]
    assert d["inspect"]["claim_t"]["kind"] == "theorem"


async def test_the_same_definition_hashes_the_same_in_two_files(client):
    a = await _compile(client, DEFS + "\nend Page\n")
    b = await _compile(client, "import Mathlib\n\nnamespace Page\n\ndef r (k : ℕ) : Prop := ∃ m : ℕ, m * m = k\n\nend Page\n")
    assert a["inspect"]["r"]["hash"] == b["inspect"]["r"]["hash"]


async def test_a_bare_theorem_inside_the_page_is_unknown_without_qualifying(client):
    src = "import Mathlib\n\nnamespace Page\n\ntheorem claim_t : (1 : ℕ) + 1 = 2 := by norm_num\n\nend Page\n"
    d = await _compile(client, src, ["claim_t"], inspect=False)
    assert d["ok"], d["messages"]
    assert set(d["axioms"]["claim_t"]) <= {"propext", "Classical.choice", "Quot.sound"}


async def test_a_namespaced_statement_certified_and_its_negation_compiles(client):
    name = f"CPageT{uuid.uuid4().hex[:8].upper()}"
    stmt = ("import Mathlib\n\nnamespace Page\n\ndef r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n\n\n"
            "theorem claim_t : r 4 := by sorry\n\nend Page\n")
    r = await client.post("/challenges", json={"name": name, "source": stmt})
    assert (await r.json())["built"]
    proof = stmt.replace("by sorry", "⟨2, rfl⟩")
    r = await client.post("/certify", json={"name": name, "solution_source": proof, "theorem_names": ["claim_t"]})
    d = await r.json()
    assert d["accepted"], d["steps"]
    neg = negation(stmt, "claim_t")
    assert neg and neg.rstrip().endswith("end Page")
    d = await _compile(client, neg, ["claim_t_neg"], inspect=False)
    assert "claim_t_neg" in d["axioms"], d["messages"]


class _Via:
    """The kernel client's two calls, through the test's client of the real service."""

    def __init__(self, client):
        self.client = client

    async def compile(self, source, names=None, timeout_s=None, inspect=False, own=False, modules=None, key=None):
        r = await self.client.post("/compile", json={"source": source, "names": list(names or []), "inspect": inspect, "own": own,
                                                      **({"modules": modules, "key": key} if modules else {})})
        return await r.json()


async def test_a_statement_assembled_from_the_page_s_definitions_through_the_real_kernel(client):
    from agents import definitions, formaliser
    from agents import page_lean as pl
    r_decl = "def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n"
    rows = {"table": [{"claimId": "cd1", "ref": "d1", "name": "r", "latest": None,
                       "signed": {"statementId": "st1", "decl": r_decl, "decls": ["r"], "uses": {"r": []}, "hashes": {}}}],
            "prose": []}
    model = ("import Mathlib\n\ninductive Crew | x | y deriving DecidableEq\n\ndef escape (n : ℕ) : Prop := r n ∧ Crew.x ≠ Crew.y\n\n"
             "theorem claim_t : escape 4 := by\n  sorry\n")
    token = definitions.PAGE_DEFS.set(rows)
    try:
        st, problem = await formaliser.check_statement(_Via(client), model, {}, "claim_t", "claim")
    finally:
        definitions.PAGE_DEFS.reset(token)
    assert problem is None, problem
    props = {p["defines"]: p for p in st["proposed"]}
    assert set(props) == {"Crew", "escape"}
    assert set(props["Crew"]["decls"]) == {"Crew", "instDecidableEqCrew"}          # the derived instance is its row's
    assert props["escape"]["uses"]["escape"] == ["Crew", "r"] and \
        set(st["reach"]) >= {"Crew", "escape", "r"}
    assert [d.get("proposed") or d["claimId"] for d in st["defs"]] == ["Crew", "cd1", "escape"]
    # the assembled file compiles as it stands, and its sections read back
    again = await _compile(client, st["lean"], ["claim_t"])
    assert "claim_t" in again["axioms"] and [s["names"] for s in pl.parse(st["lean"])["sections"]][-1] == ["escape"]


class _Kernel(_Via):
    """The kernel client's calls a review uses, through the test's client of the real service."""

    async def add_challenge(self, name, source):
        r = await self.client.post("/challenges", json={"name": name, "source": source})
        return r.status, (await r.json() if r.status == 200 else {"error": await r.text()})      # 409: frozen already

    async def certify(self, name, solution, theorem_names, challenge=None):
        r = await self.client.post("/certify", json={"name": name, "solution_source": solution, "theorem_names": theorem_names})
        return await r.json()


async def test_old_and_new_side_by_side_rfl_and_an_equivalence_search_at_its_cap(client):
    import json as _json
    from agents import review
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    z_iter = "noncomputable def z (c : ℝ) (n : ℕ) : ℝ := (fun w => w ^ 2 + c)^[n] 0"
    z_iter2 = "noncomputable def z (c : ℝ) (k : ℕ) : ℝ := ((fun w => w ^ 2 + c)^[k]) 0"
    z_rec = "noncomputable def z (c : ℝ) (n : ℕ) : ℝ := Nat.rec 0 (fun _ w => w ^ 2 + c) n"
    old = {"claimId": "cd1", "names": ["z"], "decl": z_iter}
    k = _Kernel(client)
    same = await k.compile(review.old_file([old], [{"claimId": "cd2", "names": ["z"], "decl": z_iter2}], [],
                                           "example : @Old.z = @z := by rfl"), [])
    assert not [m for m in same["messages"] if m["severity"] == "error"], same["messages"]          # reworded: equal by rfl
    other = await k.compile(review.old_file([old], [{"claimId": "cd2", "names": ["z"], "decl": z_rec}], [],
                                            "example : @Old.z = @z := by rfl"), [])
    assert [m for m in other["messages"] if m["severity"] == "error"]                                 # c28 against c22: not by rfl

    class Bus:
        def __init__(self):
            self.out = []

        async def append(self, ev):
            self.out.append(ev)
            return ev

        async def state(self):
            return {"claims": []}

    llm = FakeLLM([{"tag": "critic.equivalence", "match": "", "reply": _json.dumps({"equivalent": True, "why": "both iterate",
                                                                                     "proposition": "@Old.z = @z"})},
                   {"tag": "formaliser", "match": "", "reply": "```lean\nimport Mathlib\n```"}], Ledger())
    bus = Bus()
    ctx = {"bus": bus, "kernel": k, "llm_for": lambda role: llm, "log": lambda *a: None, "budgets": {"review": {"equivalence_turns": 2}},
           "ledger": Ledger()}
    before = [{"claimId": "cd1", "ref": "d1", "names": ["z"], "decl": z_iter, "uses": [], "signed": True}]
    after = [{"claimId": "cd2", "ref": "d2", "names": ["z"], "decl": z_rec, "uses": [], "signed": True}]
    clash = {"claimId": "cd2", "ref": "d2", "name": "z", "statementId": "st-n", "signedClaimId": "cd1", "signedRef": "d1", "signedStatementId": "st-o"}

    async def note(*a, **kw):
        return None
    got = await review.equivalence(ctx, clash, {"st-o": {"kinds": {"z": "def"}}, "st-n": {"kinds": {"z": "def"}}}, before, after, note=note)
    assert got["tier"] == "failed" and "in 2 turns" in got["how"] and got["proposition"] == "@Old.z = @z"
    assert any(e["type"] == "statement" and e.get("equivalence") for e in bus.out)
