"""Definition rows with signed Lean, the four gates and the page's namespace (R-155).
Fast: a fake kernel that reads declarations from their words (tests/fake_agents.fake_inspect)."""

import asyncio
import json

import pytest

from agents import assemble, definitions, formaliser, page_lean as pl
from agents.ledger import Ledger
from agents.llm import FakeLLM
from kernel import decls, leanid
from server import defs as page_defs
from server.marks import mark_of, worked
from server.negation import negation
from server.store import fold, reading_order, validate
from tests.fake_agents import fake_inspect


class Kernel:
    """Compiles clean unless a file says BAD; reads declarations as kernel/decls.py does (by their words here)."""

    def __init__(self):
        self.sources = []

    async def compile(self, source, names=None, timeout_s=None, inspect=False, **kw):
        self.sources.append(source)
        lines = source.splitlines()
        copy = next((i for i, l in enumerate(lines, 1) if "_trivial" in l and l.lstrip().startswith("theorem")), None)
        own = "\n".join(lines[:copy - 1] if copy else lines)
        msgs = [{"severity": "error", "line": 5, "col": 0, "text": "unknown identifier BAD"}] if "BAD" in own else []
        if copy:
            msgs.append({"severity": "error", "line": copy + 2, "col": 0, "text": "Tactic `assumption` failed"})
        return {"messages": msgs, "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1,
                **({"inspect": fake_inspect(source)} if inspect else {})}

    async def add_challenge(self, name, lean):
        return 200, {"built": True}


class Bus:
    page = "1"

    def __init__(self, state=None):
        self.events = []
        self._state = state or {"claims": [], "definitions": []}

    async def append(self, ev):
        self.events.append(ev)
        return ev

    async def state(self):
        return self._state


R_DECL = "def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n"
Z_DECL = "noncomputable def z (c : ℝ) (n : ℕ) : ℝ := (fun w => w ^ 2 + c)^[n] 0"


def row_def(cid, ref, decl, *, signed=True, uses=None):
    names = [".".join(leanid.components(n)) for n in pl.declared(decl)]
    view = {"statementId": f"st-{cid}", "decl": decl, "decls": names, "hashes": {n: f"h:{n}:{len(decl)}" for n in names},
            "uses": {n: list(uses or []) for n in names}, "readback": f"the definition of {names[0]}"}
    return {"claimId": cid, "ref": ref, "name": names[0], "signed": view if signed else None, "latest": view}


def page(*rows, prose=()):
    return {"table": list(rows), "prose": list(prose)}


def run(coro):
    return asyncio.run(coro)


def check(lean, theorem, defs, kind="claim"):
    token = definitions.PAGE_DEFS.set(defs)
    try:
        return run(formaliser.check_statement(Kernel(), lean, {}, theorem, kind))
    finally:
        definitions.PAGE_DEFS.reset(token)


# ---- the naming rule ----

@pytest.mark.parametrize("prose, lean", [("r", "r"), ("$\\rho$", "ρ"), ("Z_n", "Zₙ"), ("fractal dimension", "fractalDimension"),
                                         ("Fractal Dimension", "fractalDimension"), ("π", "π"), ("fun", "fun"), ("x'", "x'"),
                                         ("$r(n)$", "r"), ("$d(x, y)$", "d"), ("Z_n(x)", "Zₙ")])
def test_the_lean_name_comes_from_the_prose_by_rule(prose, lean):
    assert leanid.lean_name(prose) == lean
    assert leanid.decl_name(lean) == f"«{lean}»" and leanid.same(f"«{lean}»", lean)


def test_identifiers_are_lean_s_not_ascii():
    for n in ("ρ", "Zₙ", "x'", "«fractal dimension»", "Page.claim_c19", "Page.«fun»"):
        assert leanid.valid(n), n
    assert not leanid.valid("1x") and not leanid.valid("λ")
    from tests.fake_agents import declared
    assert declared("def ρ (n : ℕ) : ℕ := n\nclass Foo (α : Type) where\n  x : α") == ["ρ", "Foo"]


def test_the_kernel_is_asked_for_page_names_qualified_and_answers_bare():
    src = pl.page_file([], "theorem claim_t : True := by\n  sorry")
    sent, back = leanid.qualified(src, ["claim_t", "claim_t_neg"])
    assert sent == ["Page.claim_t", "Page.claim_t_neg"]
    assert leanid.unqualified({"Page.claim_t": ["propext"]}, back) == {"claim_t": ["propext"]}
    assert leanid.qualified("import Mathlib\n\ntheorem claim_t : True := by\n  sorry\n", ["claim_t"]) == (["claim_t"], {})


# ---- the file code puts together ----

def test_the_assembled_file_reads_back_by_its_sections():
    lean = pl.page_file([{"names": ["r"], "decl": R_DECL}, {"names": ["z"], "decl": Z_DECL}],
                        "open Real\n\ntheorem claim_t (n : ℕ) : r n := by\n  sorry")
    p = pl.parse(lean)
    assert [s["names"] for s in p["sections"]] == [["r"], ["z"]] and p["sections"][1]["decl"] == Z_DECL
    assert p["body"].startswith("open Real") and p["body"].rstrip().endswith("sorry")
    assert lean.rstrip().endswith("end Page") and "page definition" in lean and "c-" not in lean     # nothing page-specific
    seen = fake_inspect(lean)
    assert pl.attribute(seen, lean) == {0: ["r"], 1: ["z"], None: ["claim_t"]}
    assert pl.sha(lean) == pl.sha(pl.page_file([{"names": ["r"], "decl": R_DECL}, {"names": ["z"], "decl": Z_DECL}],
                                               "open Real\n\ntheorem claim_t (n : ℕ) : r n := by\n  sorry"))


def test_the_negation_keeps_the_namespace():
    lean = pl.page_file([{"names": ["r"], "decl": R_DECL}], "theorem claim_t : r 4 := by\n  sorry")
    neg = negation(lean, "claim_t")
    assert neg and "def r" in neg and "theorem claim_t_neg : ¬ (type_of% @claim_t)" in neg and neg.rstrip().endswith("end Page")


def test_the_dependency_order_is_fixed_and_ties_go_by_name():
    rows = [{"key": "b", "names": ["z"], "uses": ["r"]}, {"key": "a", "names": ["r"], "uses": []}, {"key": "c", "names": ["M"], "uses": []}]
    assert [r["key"] for r in pl.order(rows)] == ["c", "a", "b"]


def test_a_model_s_file_splits_into_its_theorem_its_opens_and_what_it_proposes():
    lean = ("import Mathlib\n\nopen Real\n\nnoncomputable section\n\n/-- the escape radius -/\ndef r (n : ℕ) : ℕ := n\n\n"
            "inductive Name | a | b\n\ninstance : Inhabited Name := ⟨Name.a⟩\n\ntheorem claim_t : r 1 = 1 := by\n  sorry\n\nend\n")
    parts = pl.split_model(lean, "claim_t")
    assert parts["opens"] == ["open Real"] and parts["theorem"].startswith("theorem claim_t") and not parts["other"]
    assert [n for n, _ in parts["proposed"]] == ["r", "Name"] and "instance" in parts["proposed"][1][1]
    assert parts["proposed"][0][1].startswith("/-- the escape radius -/")
    assert pl.split_model(lean.replace("open Real", "variable (x : ℕ)"), "claim_t")["other"]


# ---- gate 2: a statement declares nothing of its own ----

def test_a_statement_on_a_page_without_definitions_is_its_theorem_in_the_page_namespace():
    st, problem = check("import Mathlib\n\ntheorem claim_t (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  sorry\n", "claim_t", page())
    assert problem is None and leanid.namespaced(st["lean"]) and st["defs"] == [] and st["proposed"] == []
    assert st["preamble"] == [] and formaliser.statement_part(st["lean"]).startswith("theorem claim_t")


def test_a_statement_uses_the_page_s_signed_definitions_and_only_those_it_reaches():
    defs = page(row_def("cd1", "d1", R_DECL), row_def("cd2", "d2", Z_DECL), row_def("cd3", "d3", "def r2 (n : ℕ) : Prop := r n ∧ n > 0",
                                                                                         uses=["r"]))
    st, problem = check("import Mathlib\n\ntheorem claim_t (n : ℕ) (h : r2 n) : r n := by\n  sorry\n", "claim_t", defs)
    assert problem is None
    assert [d["claimId"] for d in st["defs"]] == ["cd1", "cd3"] and "def z" not in st["lean"]        # z is not reached
    assert st["lean"].index("def r ") < st["lean"].index("def r2")
    assert st["uses"] == ["r", "r2"] and st["reach"] == ["r", "r2"]


def test_a_definition_the_model_restates_is_the_page_s_not_a_proposal():
    defs = page(row_def("cd1", "d1", R_DECL))
    st, problem = check(f"import Mathlib\n\n{R_DECL.replace('a : ℕ', 'a: ℕ')}\n\ntheorem claim_t : r 4 := by\n  sorry\n", "claim_t", defs)
    assert problem is None and st["proposed"] == [] and st["defs"] == [{"claimId": "cd1", "statementId": "st-cd1", "ref": "d1"}]
    assert st["lean"].count("def r ") == 1


def test_the_statement_stage_may_not_propose_a_clashing_definition():
    defs = page(row_def("cd1", "d1", R_DECL))
    st, problem = check("import Mathlib\n\ndef r (n : ℕ) : Prop := n = 4\n\ntheorem claim_t : r 4 := by\n  sorry\n", "claim_t", defs)
    assert st is None and "d1 on the page already defines `r`" in problem and R_DECL in problem


def test_a_new_notion_is_proposed_as_a_definition_row_and_a_prose_row_of_that_name_gets_it():
    defs = page(row_def("cd1", "d1", R_DECL), prose=[{"claimId": "cd9", "ref": "d9", "name": "M", "prose": "M is the set …"}])
    lean = ("import Mathlib\n\ndef M (c : ℝ) : Prop := c ≤ 2\n\ndef escape (n : ℕ) : Prop := r n\n\n"
            "theorem claim_t (c : ℝ) (h : M c) : escape 4 := by\n  sorry\n")
    st, problem = check(lean, "claim_t", defs)
    assert problem is None
    props = {p["defines"]: p for p in st["proposed"]}
    assert set(props) == {"M", "escape"} and props["M"]["rowId"] == "cd9" and props["escape"]["rowId"] is None
    assert props["escape"]["uses"] == {"escape": ["r"]} and "def r " in props["escape"]["lean"] and "def M" not in props["escape"]["lean"]
    assert [d.get("proposed") or d["claimId"] for d in st["defs"]] == ["M", "cd1", "escape"]


def test_an_error_in_a_page_definition_says_it_is_not_the_model_s_text():
    defs = page(row_def("cd1", "d1", "def r (n : ℕ) : Prop := BAD"))
    st, problem = check("import Mathlib\n\ntheorem claim_t : r 4 := by\n  sorry\n", "claim_t", defs)
    assert st is None and "in the page's definition of r (not your text)" in problem


def test_formalise_writes_the_proposed_rows_and_the_statement_names_them():
    claim = {"id": "cc", "ref": "c1", "short": "esc", "kind": "claim", "prose": "4 escapes", "strokeIds": ["s1"]}
    state = {"claims": [claim], "definitions": [row_def("cd1", "d1", R_DECL)], "page": {"kind": "research"}}
    reply = {"lean": "import Mathlib\n\ndef escape (n : ℕ) : Prop := r n\n\ntheorem claim_esc : escape 4 := by\n  sorry\n",
             "audit": [], "gaps": []}
    llm = FakeLLM([{"tag": "formaliser", "match": "", "reply": json.dumps(reply)},
                   {"tag": "readback", "match": "", "reply": "We say n escapes when r n."}], Ledger())
    bus = Bus(state)

    async def go():
        return await formaliser.formalise(bus, llm, Kernel(), claim, state["claims"], log=lambda *a: None)
    ev = run(go())
    row, dst, st = bus.events
    assert row["type"] == "claim" and row["kind"] == "definition" and row["proposedWith"] == "cc" and row["defines"] == "escape"
    assert row["strokeIds"] == ["s1"] and validate({**row, "seq": 1}) is None
    assert dst["definition"] is True and dst["claimId"] == row["id"] and dst["decls"] == ["escape"] and validate(dst) is None
    assert st is ev and st["defs"] == [{"claimId": "cd1", "statementId": "st-cd1"}, {"claimId": row["id"], "statementId": dst["id"]}]
    assert "Uses the page's definitions: `escape`." in st["readback"] and validate(st) is None


# ---- a definition row's own Lean (gate 4) ----

@pytest.mark.parametrize("text, want, why", [
    ("theorem t : True := trivial", "t", "nothing that needs a proof"),
    ("namespace X\ndef r := 1\nend X", "r", "no namespace"),
    ("def r' (n : ℕ) : ℕ := n", "r", "the row defines `r`"),
])
def test_a_definition_holds_declarations_only_under_the_name_its_prose_defines(text, want, why):
    assert why in (definitions.definition_gate(text, want) or "")


def test_a_sorry_inside_a_definition_is_the_compiles_to_refuse():
    """Inside a declaration is the compile's (`own`): a definition that rests on `sorry` is refused there."""
    class Holed:
        async def compile(self, source, names=None, timeout_s=None, inspect=False, own=False, **kw):
            return {"messages": [], "axioms": {}, "inspect": {"r": {"kind": "def", "hash": "h", "uses": [], "line": 1}},
                    "own": {"Page.r": {"kind": "def", "axioms": ["sorryAx"], "line": 1}} if own else None}
    text = "def r (n : ℕ) : ℕ := sorry"
    assert definitions.definition_gate(text, "r") is None
    got, why, _ = asyncio.run(definitions.compile_definition(Holed(), text, []))
    assert got is None and "remove sorry" in why


def test_a_definition_compiles_after_the_page_rows_it_uses():
    rows = definitions.available([row_def("cd1", "d1", R_DECL), row_def("cd2", "d2", Z_DECL)])
    got, problem, c = run(definitions.compile_definition(Kernel(), "def escape (n : ℕ) : Prop := r n", rows))
    assert problem is None and got["decls"] == ["escape"] and got["uses"] == {"escape": ["r"]} and got["usesRows"] == ["cd1"]
    assert "def z" not in got["lean"] and got["lean"].index("def r ") < got["lean"].index("def escape")


def test_formalise_on_a_definition_row_writes_its_definition_statement():
    claim = {"id": "cd5", "ref": "d5", "short": "radius", "kind": "definition", "prose": "Let $r$ be the escape radius 2.",
             "leanName": "r", "strokeIds": ["s"]}
    state = {"claims": [claim], "definitions": []}
    llm = FakeLLM([{"tag": "formaliser", "match": "", "reply": json.dumps({"defines": "$r$", "lean": "def r : ℝ := 2", "audit": []})},
                   {"tag": "readback", "match": "", "reply": "Let $r = 2$."}], Ledger())
    bus = Bus(state)
    ev = run(formaliser.formalise_definition(bus, llm, Kernel(), claim, state, log=lambda *a: None))
    assert ev["definition"] and ev["decl"] == "def r : ℝ := 2" and ev["decls"] == ["r"] and ev["readback"] == "Let $r = 2$."
    assert validate(ev) is None and ev["theorem"] == "" and "sorry" not in ev["lean"]


def test_the_same_term_under_another_name_is_found_by_code():
    rows = definitions.available([row_def("cd1", "d1", R_DECL)])
    rows[0]["hashes"] = {"r": "v4:7"}
    assert definitions.duplicates(rows, {"hashes": {"sq": "v4:7"}}) == [{"ref": "d1", "claimId": "cd1", "name": "r", "as": "sq",
                                                                         "how": "the same term"}]
    assert definitions.duplicates(rows, {"hashes": {"sq": "v5:7"}}) == []          # another toolchain's hash says nothing


# ---- the server: the fold's table, gates 1 and 3 ----

def ev(**kw):
    return {"board": "b", "page": "1", "t0": kw.pop("t0", 0), **kw}


INK = {"type": "stroke", "id": "s", "seq": 0, "points": [[0, 0, 0.5, 0, 0, 0], [5, 5, 0.5, 0, 0, 8]]}


def drow(cid, short, defines, seq):
    return ev(type="claim", id=cid, seq=seq, strokeIds=["s"], short=short, prose=f"Let {defines} …", kind="definition", defines=defines)


def dstate(cid, sid, decl, seq):
    names = pl.declared(decl)
    return ev(type="statement", id=sid, claimId=cid, seq=seq, name="DRV1", theorem="", definition=True, decl=decl, decls=names,
              hashes={n: f"h{len(decl)}" for n in names}, uses={n: [] for n in names}, lean=pl.page_file([{"names": names, "decl": decl}], ""),
              readback="…")


def test_the_fold_lists_the_page_s_definitions_signed_and_latest():
    evs = [INK, drow("cd1", "radius", "$r$", 1), dstate("cd1", "st1", R_DECL, 2), ev(type="signature", id="sg1", claimId="cd1", statementId="st1", signer="w", seq=3),
           dstate("cd1", "st2", "def r (n : ℕ) : Prop := n = 2", 4)]
    s = fold(evs)
    d = s["definitions"][0]
    assert d["claimId"] == "cd1" and d["name"] == "r" and d["signed"]["statementId"] == "st1" and d["latest"]["statementId"] == "st2"
    c = s["claims"][0]
    assert c["leanName"] == "r" and c["record"]["definition"]["signed"]["decl"] == R_DECL
    assert c["smallPrint"] == "definition · version awaits signature · replaces the signed one"
    assert c["marks"] == ["open"]


def test_gate_1_one_name_one_signed_definition_row():
    # the same Lean under the same name is a duplicate, not a change: it is never signed beside the first
    evs = [INK, drow("cd1", "radius", "$r$", 1), dstate("cd1", "st1", R_DECL, 2), ev(type="signature", id="sg1", claimId="cd1", statementId="st1", signer="w", seq=3),
           drow("cd2", "radius-2", "$r$", 4), dstate("cd2", "st2", R_DECL, 5)]
    s = fold(evs)
    assert s["pending"] is None
    sts = {e["id"]: e for e in evs if e["type"] == "statement"}
    why = page_defs.sign_refusal(s, ev(type="signature", id="sg2", claimId="cd2", statementId="st2", signer="w"), sts)
    assert why and "d1 already defines r" in why
    # other Lean under the name is a clash: the page is pending, and the new row is signed in the review only
    from server import review
    evs[-1] = dstate("cd2", "st2", "def r (n : ℕ) : Prop := n = 2", 5)
    s = fold(evs)
    assert s["pending"]["names"] == ["r"] and page_defs.sign_refusal(s, ev(type="signature", id="sg2", claimId="cd2", statementId="st2", signer="w"), {}) is None
    assert "signed in the review" in review.held(s["pending"], ev(type="signature", id="sg2", claimId="cd2", statementId="st2"))


def test_gate_3_a_statement_is_signed_only_on_signed_definitions():
    evs = [INK, drow("cd1", "radius", "$r$", 1), dstate("cd1", "st1", R_DECL, 2),
           ev(type="claim", id="cc", seq=3, strokeIds=["s"], short="four", prose="r 4", kind="claim"),
           ev(type="statement", id="stc", claimId="cc", seq=4, name="CFourV1", theorem="claim_four", readback="…",
              lean=pl.page_file([{"names": ["r"], "decl": R_DECL}], "theorem claim_four : r 4 := by\n  sorry"),
              defs=[{"claimId": "cd1", "statementId": "st1"}])]
    sts = {e["id"]: e for e in evs if e["type"] == "statement"}
    sign = ev(type="signature", id="sg", claimId="cc", statementId="stc", signer="w")
    assert "waits for the signature of d1" in page_defs.sign_refusal(fold(evs), sign, sts)
    evs.append(ev(type="signature", id="sg1", claimId="cd1", statementId="st1", signer="w", seq=5))
    assert page_defs.sign_refusal(fold(evs), sign, sts) is None
    # an old statement's own `def r` does not count for gate 1
    assert page_defs.sign_refusal(fold(evs), ev(type="signature", id="x", claimId="cd1", statementId="st1", signer="w"), sts) is None


def test_a_definition_is_formalised_never_proved_and_its_small_print_says_what_it_is():
    d = {"id": "cd1", "kind": "definition"}
    assert worked(d, "formalise") and worked(d, "reformalise") and not worked(d, "prove") and not worked(d, "attack")
    st = ev(type="statement", id="st1", claimId="cd1", definition=True, decls=["r"], seq=2)
    by = {"statement": [st]}
    assert mark_of(d, by).small_print == "definition · r · awaits signature"
    by["signature"] = [ev(type="signature", id="sg", claimId="cd1", statementId="st1", seq=3)]
    assert mark_of(d, by).small_print == "definition · r · signed" and mark_of(d, by).marks == ["open"]


def test_a_proposed_definition_stands_above_its_claim():
    rows = [{"id": "c1", "strokeIds": []}, {"id": "cc", "strokeIds": []}, {"id": "dp", "strokeIds": [], "proposedWith": "cc"}]
    assert [r["id"] for r in reading_order(rows, {}, [])] == ["c1", "dp", "cc"]


def test_the_ink_decides_and_a_proposed_definition_goes_first_only_on_a_tie():
    """A definition proposed with c2 carries c2's ink; sorted by ink it would stand below c2. The ink stays the order;
    on a tie the definition comes before the claim it was proposed with, and a row above in the ink
    stays above."""
    strokes = {"s1": {"points": [[0, 10]]}, "s2": {"points": [[0, 50]]}, "s3": {"points": [[0, 90]]}}
    c2 = {"id": "c2", "strokeIds": ["s2"]}
    d7 = {"id": "d7", "strokeIds": ["s2"], "proposedWith": "c2"}
    above = {"id": "q", "strokeIds": ["s1"]}
    far = {"id": "dfar", "strokeIds": ["s3"], "proposedWith": "c2"}          # its own ink below: the ink decides
    assert [r["id"] for r in reading_order([above, c2, d7, far], strokes, [])] == ["q", "d7", "c2", "dfar"]
    assert [r["id"] for r in reading_order([above, c2, d7], strokes, ["c2"])] == ["c2", "q", "d7"]   # the mathematician's order first


def test_the_definition_s_statement_event_is_validated():
    good = dstate("cd1", "st1", R_DECL, 1)
    assert validate(good) is None
    assert "decls" in validate({**good, "decls": []})
    assert "declarations" in validate({**good, "decl": ""})


# ---- stubs and assembly inside the page's namespace ----

def _read(*items):
    """Each (text, theorem) read by Lean as a Part, as the driver has them read before it joins them (recorded outlines)."""
    from agents import well_formed
    asyncio.run(well_formed.read_parts(None, [well_formed.item(t, th) for t, th in items], log=lambda *a: None))


def test_a_plan_s_proofs_are_joined_by_their_sections():
    a = pl.page_file([{"names": ["r"], "decl": R_DECL}], "theorem claim_a : r 4 := by\n  exact ⟨2, rfl⟩")
    b = pl.page_file([{"names": ["r"], "decl": R_DECL}], "theorem claim_b : r 4 ∧ r 4 := by\n  exact ⟨claim_a, claim_a⟩")
    _read((a, "claim_a"), (b, "claim_b"))
    whole = assemble.assemble([a], b)
    assert whole.count("def r ") == 1 and whole.count("namespace Page") == 1 and whole.index("claim_a :") < whole.index("claim_b :")
    assert whole.rstrip().endswith("end Page")


def test_the_reach_is_a_walk_over_uses():
    seen = {"t": {"uses": ["d7"]}, "d7": {"uses": ["r", "Name"]}, "r": {"uses": []}, "Name": {"uses": []}}
    assert decls.reach(seen, "t") == ["Name", "d7", "r"]


# ---- the tutor and the same notion under two names ----

class EventsBus(Bus):
    def __init__(self, state=None):
        super().__init__(state)
        del self.events                         # the method, not Bus's list
        self.log = []

    async def append(self, ev):
        self.log.append(ev)
        return ev

    async def events(self):
        return self.log


def test_on_a_tutor_page_the_critic_reads_a_definition_in_place_of_a_signature():
    from agents import exercise
    row = {"id": "cd1", "ref": "d1", "kind": "definition", "prose": "A square is …"}
    dst = {"type": "statement", "id": "st1", "claimId": "cd1", "definition": True, "decl": R_DECL, "readback": "…"}
    bus = EventsBus({"claims": [row]})
    bus.log.append(dst)
    llm = FakeLLM([{"tag": "critic.tutor-definition", "match": "", "reply": json.dumps({"agree": True, "why": "the same"})}], Ledger())
    ctx = {"bus": bus, "llm_for": lambda role: llm}
    assert run(exercise.read_definitions(ctx, {"defs": [{"claimId": "cd1", "statementId": "st1"}]})) is None
    check = bus.log[-1]
    assert check["type"] == "check" and check["stage"] == "definition" and check["agree"] is True and validate({**check, "board": "b"}) is None
    # read once: a second statement using it asks nothing
    calls = len(llm.calls)
    assert run(exercise.read_definitions(ctx, {"defs": [{"claimId": "cd1", "statementId": "st1"}]})) is None and len(llm.calls) == calls
    # and the fold counts the reading as the row's signature (gate 3 on a tutor page)
    evs = [INK, drow("cd1", "sq", "$r$", 1), dstate("cd1", "st1", R_DECL, 2),
           ev(type="check", id="ck", claimId="cd1", stage="definition", statementId="st1", agree=True, why="", seq=3)]
    d = fold(evs)["definitions"][0]
    assert d["signed"]["statementId"] == "st1" and d["readByCritic"]
    row = fold(evs)["claims"][0]
    assert row["smallPrint"].endswith("Critic agrees with self-signed tutor definition") and "suspect" not in row
    evs[-1] = {**evs[-1], "agree": False, "why": "n = 0 is left out"}
    row = fold(evs)["claims"][0]
    assert row["smallPrint"].endswith("Critic rejects self-signed tutor definition.") and row["suspect"]


def test_a_refused_reading_ends_the_check():
    from agents import exercise
    bus = EventsBus({"claims": [{"id": "cd1", "ref": "d1", "kind": "definition", "prose": "…"}]})
    bus.log.append({"type": "statement", "id": "st1", "claimId": "cd1", "definition": True, "decl": R_DECL})
    llm = FakeLLM([{"tag": "critic.tutor-definition", "match": "", "reply": json.dumps({"agree": False, "why": "n = 0 is left out"})}], Ledger())
    why = run(exercise.read_definitions({"bus": bus, "llm_for": lambda r: llm}, {"defs": [{"claimId": "cd1", "statementId": "st1"}]}))
    assert why and "refused d1" in why and "n = 0" in why


def test_the_critic_s_same_notion_is_checked_by_the_kernel_and_only_warns():
    rows = definitions.available([row_def("cd1", "d1", "def nr (G : Type) (r : ℕ) : ℕ := r")])
    llm = FakeLLM([{"tag": "critic.same-notion", "match": "", "reply": json.dumps({"same": "d1", "why": "arguments swapped",
                                                                                   "proposition": "∀ G r, np r G = nr G r"})}], Ledger())
    k = Kernel()
    got = run(definitions.same_notion(llm, k, "def np (r : ℕ) (G : Type) : ℕ := r", ["np"], rows, log=lambda *a: None))
    assert got and got[0]["ref"] == "d1" and got[0]["how"].startswith("the kernel checked") and "example : ∀ G r" in k.sources[-1]
    bad = FakeLLM([{"tag": "critic.same-notion", "match": "", "reply": json.dumps({"same": "d1", "proposition": "BAD"})}], Ledger())
    got = run(definitions.same_notion(bad, Kernel(), "def np (r : ℕ) (G : Type) : ℕ := r", ["np"], rows, log=lambda *a: None))
    assert got[0]["how"] == "the Critic says so; not checked"
    none = FakeLLM([{"tag": "critic.same-notion", "match": "", "reply": json.dumps({"same": None})}], Ledger())
    assert run(definitions.same_notion(none, Kernel(), "def q := 1", ["q"], rows)) == []
    assert run(definitions.same_notion(none, Kernel(), "def q := 1", ["q"], [])) == []      # nothing signed: no call


def test_a_model_s_copy_of_the_page_namespace_is_dropped_not_refused():
    defs = page(row_def("cd1", "d1", R_DECL))
    copied = pl.page_file([{"names": ["r"], "decl": R_DECL}], "theorem claim_t : r 4 := by\n  sorry")
    st, problem = check(copied, "claim_t", defs)
    assert problem is None and st["proposed"] == [] and st["lean"].count("namespace Page") == 1


def test_a_definition_of_a_signed_name_is_told_it_may_replace_it_not_to_copy_it():
    claim = {"id": "cd2", "ref": "d2", "short": "sq-pos", "kind": "definition", "prose": "r(n): n a perfect square and n > 0",
             "leanName": "r", "strokeIds": ["s"]}
    state = {"claims": [claim], "definitions": [row_def("cd1", "d1", R_DECL)]}
    llm = FakeLLM([{"tag": "formaliser", "match": "", "reply": json.dumps({"lean": "def r (n : ℕ) : Prop := (∃ a : ℕ, a * a = n) ∧ 0 < n"})},
                   {"tag": "readback", "match": "", "reply": "…"}], Ledger())
    run(formaliser.formalise_definition(Bus(state), llm, Kernel(), claim, state, log=lambda *a: None))
    told = llm.calls[0]["last"]
    assert "This row defines `r` anew" in told and "not a copy of d1" in told and "(signed)" not in told


def test_a_page_qualified_declaration_is_the_page_s_own_name():
    """A model's `def Page.M` is d1's `M`, not a new row d2 beside it."""
    defs = page(row_def("cd1", "d1", R_DECL))
    st, problem = check(f"import Mathlib\n\n{R_DECL.replace('def r', 'def Page.r')}\n\ntheorem claim_t : Page.r 4 := by\n  sorry\n", "claim_t", defs)
    assert problem is None and st["proposed"] == [] and st["defs"][0]["claimId"] == "cd1" and "Page.r" not in st["lean"]


def test_the_prover_s_file_gets_the_page_s_definitions_back_as_signed():
    """A prover copies the definitions without their markers, leaves them out, or keeps only some. Code puts the signed
    sections back each time; a file that has them word for word stands, so its line numbers do too."""
    st = pl.page_file([{"names": ["K"], "decl": "def K (n : ℕ) : Set ℂ := {c | ‖c‖ ≤ n}"},
                       {"names": ["r"], "decl": "def r (n : ℕ) : ℝ := n"}], "theorem claim_c5 : r 0 = 0 := by sorry")
    signed = pl.parse(st)["sections"]
    proof = "lemma h1 : r 0 = 0 := by simp [r]\n\ntheorem claim_c5 : r 0 = 0 := by\n  exact h1"
    copied = "import Mathlib\n\nnamespace Page\n\nnoncomputable section\ndef K (n : ℕ) : Set ℂ := {c | ‖c‖ ≤ n}\n\ndef r (n : ℕ) : ℝ := n\nend\n\n" + proof + "\n\nend Page\n"
    none = "import Mathlib\n\nnamespace Page\n\n-- the page definitions are supplied by the verifier\n\n" + proof + "\n\nend Page\n"
    some = "import Mathlib\n\nnamespace Page\n\nnoncomputable section\ndef r (n : ℕ) : ℝ := n + 1\nend\n\n" + proof + "\n\nend Page\n"
    for cand in (copied, none, some, proof):
        out, changed = pl.restore_page(cand, st)
        assert changed
        p = pl.parse(out)
        assert [(s["names"], s["decl"]) for s in p["sections"]] == [(s["names"], s["decl"]) for s in signed]
        assert "lemma h1" in p["body"] and "exact h1" in p["body"] and "n + 1" not in out
        assert ("supplied" in out) == (cand is none)
        assert out.count("namespace Page") == 1 and out.rstrip().endswith("end Page")
    again, changed = pl.restore_page(out, st)
    assert not changed and again == out
    early = out.replace("\n\ntheorem claim_c5", "\n\nend Page\n\ntheorem claim_c5", 1).rstrip().removesuffix("end Page")
    fixed, changed = pl.restore_page(early, st)          # the namespace closed above the theorem
    assert changed and fixed.count("end Page") == 1 and fixed.rstrip().endswith("end Page") and "exact h1" in fixed
    old = "import Mathlib\n\ntheorem claim_c1 : True := by trivial\n"            # a statement from before the namespace
    assert pl.restore_page("theorem claim_c1 : True := by\n  trivial", old) == ("theorem claim_c1 : True := by\n  trivial", False)


def test_a_row_that_defines_several_notions_names_each():
    """"p, K, F, F_n" must not become one name `pKFFₙ`, which gate 4 asks for and a Formaliser declares as
    `def pKFFₙ := (p, K, F, F_n)` to pass. Each notion is a name of its own, and each must be declared."""
    assert leanid.lean_names("$p$, $K$, $F$ and $F_n$") == ["p", "K", "F", "Fₙ"]
    assert leanid.lean_names("$d(x, y)$") == ["d"] and leanid.lean_names("fractal dimension") == ["fractalDimension"]
    four = "def p : ℕ → ℂ → ℂ\n  | 0, _ => 0\n  | k + 1, c => p k c ^ 2 + c\n\ndef K (n : ℕ) : Set ℂ := {c | ‖p n c‖ ≤ 2}\n\ndef F (a : ℝ) : ℝ := a\n\ndef Fₙ (n : ℕ) (a : ℝ) : ℝ := a"
    assert definitions.definition_gate(four, ["p", "K", "F", "Fₙ"]) is None
    why = definitions.definition_gate(four.replace("Fₙ", "F_n"), ["p", "K", "F", "Fₙ"])
    assert why and "`Fₙ`" in why and "bundles" in why
    row = {**drow("c-d3", "def-p", "p", 1), "defines": None}
    st = ev(type="statement", id="st-d3", seq=2, claimId="c-d3", definition=True, defines="p, K, F, F_n", decls=["p", "K", "F", "F_n"])
    c = next(c for c in fold([INK, row, st])["claims"] if c["id"] == "c-d3")
    assert c["leanName"] == "p" and c["leanNames"] == ["p", "K", "F", "Fₙ"]


# ---- proposals compared by meaning, offers of a replacement, a choice for the Chair ----
# a model that restates a signed definition is not refused by its text, which drives it to rename the notion.

def fake_hash(decl):
    names = [".".join(leanid.components(n)) for n in pl.declared(decl)]
    return {n: fake_inspect(pl.page_file([{"names": names, "decl": decl}], ""))[n]["hash"] for n in names}


R_SAME = "def r (m : ℕ) : Prop :=\n  ∃ b : ℕ, b * b = m"          # another text, the same term (as the kernel would say)


def with_hashes(row, decl):
    h = fake_hash(decl)
    return {**row, "signed": {**row["signed"], "hashes": h}, "latest": {**row["latest"], "hashes": h}}


def test_c_a_restatement_with_the_same_term_is_the_page_s_definition_whatever_its_text():
    defs = page(with_hashes(row_def("cd1", "d1", R_DECL), R_SAME))
    st, problem = check(f"import Mathlib\n\n{R_SAME}\n\ntheorem claim_t : r 4 := by\n  sorry\n", "claim_t", defs)
    assert problem is None and st["proposed"] == [] and st["offers"] == []
    assert st["defs"] == [{"claimId": "cd1", "statementId": "st-cd1", "ref": "d1"}] and R_SAME not in st["lean"]


def test_d_a_new_name_for_a_signed_term_is_refused_with_the_name_to_use():
    defs = page(with_hashes(row_def("cd1", "d1", R_DECL), R_DECL))
    copy = R_DECL.replace("def r ", "def soapR ")
    st, problem = check(f"import Mathlib\n\n{copy}\n\ntheorem claim_t : soapR 4 := by\n  sorry\n", "claim_t", defs)
    assert st is None and "`soapR` is d1 `r` under another name" in problem and "use `r`" in problem


def test_e_a_replacement_with_its_reason_is_an_offer_and_without_one_a_refusal_that_says_how():
    defs = page(row_def("cd1", "d1", R_DECL))
    new = "def r (n : ℕ) : Prop := ∃ a : ℕ, n = a ^ 2"
    lean = f"import Mathlib\n\n-- why: d1 counts a * a; the claim's lemmas are about squares a ^ 2\n{new}\n\ntheorem claim_t : r 4 := by\n  sorry\n"
    st, problem = check(lean, "claim_t", defs)
    assert problem is None and st["proposed"] == [] and st["defs"] == []
    [o] = st["offers"]
    assert o["name"] == "r" and o["why"].startswith("d1 counts") and o["replaces"] == {"claimId": "cd1", "statementId": "st-cd1", "ref": "d1"}
    assert o["hashes"]["r"] and new in st["lean"] and R_DECL not in st["lean"] and "-- why" not in st["lean"]
    st, problem = check(lean.replace("-- why: d1 counts a * a; the claim's lemmas are about squares a ^ 2\n", ""), "claim_t", defs)
    assert st is None and "d1 on the page already defines `r`" in problem and "propose a replacement under the same name" in problem
    assert "give your notion another name" not in problem


def offer_page(*more):
    new = "def r (n : ℕ) : Prop := ∃ a : ℕ, n = a ^ 2"
    offer = {"name": "r", "decl": new, "why": "squares", "decls": ["r"], "hashes": {"r": "hnew"}, "uses": {"r": []}, "kinds": {"r": "def"},
             "readback": "r n: n is a square", "replaces": {"claimId": "cd1", "statementId": "st1", "ref": "d1"}}
    evs = [INK, drow("cd1", "radius", "$r$", 1), dstate("cd1", "st1", R_DECL, 2),
           ev(type="signature", id="sg1", claimId="cd1", statementId="st1", signer="w", seq=3),
           ev(type="claim", id="cc", seq=4, strokeIds=["s"], short="four", prose="r 4", kind="claim"),
           ev(type="statement", id="stc", claimId="cc", seq=5, name="CFourV1", theorem="claim_four", readback="…", defs=[], offers=[offer],
              lean=pl.page_file([{"names": ["r"], "decl": new}], "theorem claim_four : r 4 := by\n  sorry"))]
    return evs + list(more), offer


def test_e_an_offer_holds_nothing_and_its_statement_is_signed_only_after_the_change():
    from server import review
    evs, offer = offer_page()
    assert validate(evs[-1]) is None
    s = fold(evs)
    assert s["pending"] is None                                   # nothing pending, nothing held (invariant 8)
    st = next(c for c in s["claims"] if c["id"] == "cc")["record"]["statement"]
    assert st["offers"][0]["state"] == "offered" and "state" not in evs[-1]["offers"][0]       # the fold does not write the log
    sts = {e["id"]: e for e in evs if e["type"] == "statement"}
    sign = ev(type="signature", id="sgc", claimId="cc", statementId="stc", signer="w")
    assert "proposed change of d1 `r`" in page_defs.sign_refusal(s, sign, sts)
    # the tap: the offered Lean on d1 itself, by the server, and the review opened; the fold reads a clash
    tap = ev(type="review", id="rv", action="offer", claimId="cc", statementId="stc", offer=0, author="w")
    assert review.validate(tap) is None and review.validate({**tap, "offer": "0"})
    made = review.offer_events(s, sts, tap)
    assert [e["type"] for e in made] == ["statement", "review"] and made[0]["claimId"] == "cd1" and made[0]["author"] == "server"
    assert made[0]["offerOf"] == {"claimId": "cc", "statementId": "stc", "offer": 0} and made[1]["action"] == "open"
    evs2 = evs + [ev(**made[0], seq=6), ev(**made[1], seq=7)]
    s2 = fold(evs2)
    assert s2["pending"]["names"] == ["r"] and s2["pending"]["review"]
    assert next(c for c in s2["claims"] if c["id"] == "cc")["record"]["statement"]["offers"][0]["state"] == "in review"
    assert isinstance(review.offer_events(s2, {e["id"]: e for e in evs2 if e["type"] == "statement"}, tap), str)     # not twice
    # accepted: d1's signed Lean is the offer, and the statement may be signed
    evs3 = evs2 + [ev(type="signature", id="sg9", claimId="cd1", statementId=made[0]["id"], signer="w", seq=8)]
    s3 = fold(evs3)
    assert next(c for c in s3["claims"] if c["id"] == "cc")["record"]["statement"]["offers"][0]["state"] == "accepted"
    assert page_defs.sign_refusal(s3, sign, {e["id"]: e for e in evs3 if e["type"] == "statement"}) is None


def test_e_an_offer_is_outdated_once_its_definition_is_signed_otherwise():
    from server import review
    evs, _ = offer_page(dstate("cd1", "st2", "def r (n : ℕ) : Prop := n = 4", 6),
                        ev(type="signature", id="sg2", claimId="cd1", statementId="st2", signer="w", seq=7))
    s = fold(evs)
    assert next(c for c in s["claims"] if c["id"] == "cc")["record"]["statement"]["offers"][0]["state"] == "outdated"
    tap = ev(type="review", id="rv", action="offer", claimId="cc", statementId="stc", offer=0)
    assert "outdated" in review.offer_events(s, {e["id"]: e for e in evs if e["type"] == "statement"}, tap)


def test_e_several_two_offers_of_different_terms_are_a_choice_and_one_alone_is_not():
    evs, offer = offer_page()
    assert fold(evs)["offerChoices"] == []
    other = {**offer, "decl": "def r (n : ℕ) : Prop := ∃ a : ℕ, n = a * a * 1", "hashes": {"r": "hother"}, "why": "other"}
    evs += [ev(type="claim", id="cc2", seq=6, strokeIds=["s"], short="nine", prose="r 9", kind="claim"),
            ev(type="statement", id="stc2", claimId="cc2", seq=7, name="CNineV1", theorem="claim_nine", readback="…", defs=[], offers=[other],
               lean=pl.page_file([{"names": ["r"], "decl": other["decl"]}], "theorem claim_nine : r 9 := by\n  sorry"))]
    [choice] = fold(evs)["offerChoices"]
    assert choice["key"] == "offers:stc,stc2" and choice["ref"] == "d1" and choice["name"] == "r"
    assert [o["statementId"] for o in choice["offers"]] == ["stc", "stc2"]
    # the same term twice is no choice
    evs[-1] = {**evs[-1], "offers": [{**other, "hashes": offer["hashes"]}]}
    assert fold(evs)["offerChoices"] == []


def test_e_several_the_chair_speaks_first_with_a_button_per_offer_and_one_to_keep():
    from agents import chair
    evs, offer = offer_page()
    other = {**offer, "decl": "def r (n : ℕ) : Prop := n = n", "hashes": {"r": "hother"}, "why": "simpler"}
    evs += [ev(type="claim", id="cc2", seq=6, strokeIds=["s"], short="nine", prose="r 9", kind="claim"),
            ev(type="statement", id="stc2", claimId="cc2", seq=7, name="CNineV1", theorem="claim_nine", readback="…", defs=[], offers=[other],
               lean=pl.page_file([{"names": ["r"], "decl": other["decl"]}], "theorem claim_nine : r 9 := by\n  sorry"))]
    state = fold(evs)
    [choice] = state["offerChoices"]

    class ChairBus:
        board, page = "b", "1"

        def __init__(self):
            self.out = []

        async def state(self):
            return state

        async def events(self):
            return evs + self.out

        async def append(self, e):
            self.out.append(e)
            return e
    bus = ChairBus()
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "Two statements offer to replace d1 `r` … I recommend the first. Happy to discuss: which do you choose?"}], Ledger())
    out = asyncio.run(chair.offer_choice(bus, llm, choice, log=lambda *_: None))
    assert out["situation"] == choice["key"] and out["opens"] is True and out["sayIds"] == []
    kinds = [(p["kind"], p.get("statementId")) for p in out["proposals"]]
    assert kinds[:2] == [("offer", "stc"), ("offer", "stc2")] and kinds[2][0] == "task" and "Keep d1 `r`" in out["proposals"][2]["text"]
    assert validate(ev(**out)) is None
    told = [e for e in bus.out if e["type"] == "told"]
    assert told and told[-1]["verb"] == "offers" and "squares" in json.dumps(told[-1]) and "simpler" in json.dumps(told[-1])


def test_g_a_statement_closed_by_simp_all_from_its_hypotheses_is_flagged_and_one_that_is_not_is_not():
    """A claim whose hypotheses give its conclusions by rewriting and `cosh ≥ 1`; `trivial_by` says so before
    signing (a warning, no gate). The kernel here fails the copies whose tactic is in `fails`."""
    class Tactics:
        def __init__(self, fails, broken=False):
            self.fails, self.broken, self.sources = fails, broken, []

        async def compile(self, source, names=None, timeout_s=None, inspect=False, **kw):
            self.sources.append(source)
            lines = source.splitlines()
            msgs = [{"severity": "error", "line": i, "col": 0, "text": f"{t} failed"}
                    for i, l in enumerate(lines, 1) for t in self.fails if l.strip() == t]
            if self.broken:
                msgs.append({"severity": "error", "line": 1, "col": 0, "text": "unknown"})
            return {"messages": msgs, "seconds": 0.1}
    lean = pl.page_file([], "theorem claim_c3 (a : ℝ) (h : a = 1) : a = 1 := by\n  sorry")
    k = Tactics(fails=["aesop"])
    assert run(formaliser.trivial_by(k, lean, "claim_c3")) == "simp_all"
    assert "theorem claim_c3_by_simp_all" in k.sources[0] and "theorem claim_c3_by_aesop" in k.sources[0] and len(k.sources) == 1
    assert run(formaliser.trivial_by(Tactics(fails=["simp_all"]), lean, "claim_c3")) == "aesop"
    assert run(formaliser.trivial_by(Tactics(fails=["simp_all", "aesop"]), lean, "claim_c3")) is None
    assert run(formaliser.trivial_by(Tactics(fails=[], broken=True), lean, "claim_c3")) is None      # the file itself: nothing said
    assert validate(ev(type="statement", id="st", claimId="c", name="CV1", theorem="t", readback="…", lean=lean, trivialBy="simp_all")) is None
    assert validate(ev(type="statement", id="st", claimId="c", name="CV1", theorem="t", readback="…", lean=lean, trivialBy="omega"))


def test_a_helper_after_a_definition_and_a_file_with_no_marker_are_kept_in_the_join():
    # a helper lemma written after its definition's section stays out of the section, whose `end` would close the
    # namespace; a file with no "-- the statement" line keeps its theorem
    s2 = ("import Mathlib\n\nnamespace Page\n\n-- page definition r\nnoncomputable section\n" + R_DECL + "\nend\n\n"
          "lemma claim_a_help : True := trivial\n\n-- the statement\ntheorem claim_a : r 4 := by\n  exact ⟨2, rfl⟩\n\nend Page\n")
    s3 = "import Mathlib\n\nnamespace Page\n\ntheorem claim_b : 1 = 1 := by\n  rfl\n\nend Page\n"
    p = pl.parse(s2)
    assert p["sections"][0]["decl"] == R_DECL and p["body"].startswith("lemma claim_a_help")
    assert "theorem claim_b" in pl.parse(s3)["body"]
    top = "import Mathlib\n\nnamespace Page\n\ntheorem claim_c : r 4 := claim_a\n\nend Page\n"
    _read((s2, "claim_a"), (s3, "claim_b"), (top, "claim_c"))
    whole = assemble.assemble([s2, s3], top)
    assert [l.split()[1] for l in whole.splitlines() if l.startswith(("theorem", "lemma"))] == ["claim_a_help", "claim_a", "claim_b", "claim_c"]
    lines = [l.strip() for l in whole.splitlines()]
    assert lines.count("end") == lines.count("noncomputable section") and lines.count("end Page") == 1


def test_the_join_keeps_the_largest_heartbeats_and_renames_a_helper_another_part_names_otherwise():
    """A part's `set_option maxHeartbeats 4000000` is not undone by another part's 1000000 below it, and a part's own
    helper `…_s7_transfer` is not dropped for the tree's node of that name, or its proof calls the wrong lemma."""
    node = "import Mathlib\n\nnamespace Page\n\ntheorem claim_a_s7_transfer (n : ℕ) : n = n := rfl\n\nend Page\n"
    s7 = ("import Mathlib\n\nset_option maxHeartbeats 4000000\n\nnamespace Page\n\nlemma claim_a_s7_transfer : True := trivial\n\n"
          "theorem claim_a_s7 : True := claim_a_s7_transfer\n\nend Page\n")
    s2 = "import Mathlib\n\nset_option maxHeartbeats 1000000\n\nnamespace Page\n\ntheorem claim_a_s2 : True := trivial\n\nend Page\n"
    same = "import Mathlib\n\nnamespace Page\n\ntheorem claim_a_s7_transfer (n : ℕ) : n = n := rfl\n\nend Page\n"
    top = "import Mathlib\n\nnamespace Page\n\ntheorem claim_a : True := claim_a_s7\n\nend Page\n"
    _read((node, "claim_a_s7_transfer"), (s7, "claim_a_s7"), (s2, "claim_a_s2"), (same, "claim_a_s7_transfer"), (top, "claim_a"))
    whole = assemble.assemble([node, s7, s2, same], top)
    beats = [l for l in whole.splitlines() if "maxHeartbeats" in l]
    assert beats == ["set_option maxHeartbeats 4000000"]
    assert "theorem claim_a_s7_transfer (n : ℕ)" in whole and "lemma claim_a_s7_transfer_2 : True" in whole
    assert "claim_a_s7 : True := claim_a_s7_transfer_2" in whole
    assert whole.count("claim_a_s7_transfer (n : ℕ)") == 1           # the same declaration word for word, once


def test_a_statements_own_notions_are_put_back_as_the_prover_is_told():
    """Steps that state their notions in the body, with no definition rows, get them back: the prover is told it may
    leave them out."""
    st = pl.page_file([], "def c_s_M : ℕ := 3\n\ndef c_s_N : ℕ := c_s_M + 1\n\ntheorem c_s : c_s_N = 4 := by sorry")
    left_out = pl.page_file([], "theorem c_s_h : c_s_M = 3 := rfl\n\ntheorem c_s : c_s_N = 4 := by\n  rfl")
    out, changed = pl.restore_page(left_out, st)
    assert changed
    assert out.index("def c_s_M") < out.index("def c_s_N") < out.index("theorem c_s_h") < out.index("theorem c_s :")
    assert pl.restore_page(out, st) == (out, False), "a file that has them stands"
    changed_copy = pl.page_file([], "def c_s_M : ℕ := 5\n\ndef c_s_N : ℕ := c_s_M + 1\n\ntheorem c_s : c_s_N = 4 := by\n  rfl")
    out, _ = pl.restore_page(changed_copy, st)
    assert "def c_s_M : ℕ := 3" in out and ":= 5" not in out, "as signed, never the prover's wording"
    assert out.count("def c_s_N") == 1


# ---- the page keeps the mathematician's notation, Lean a plain name by rule ----

@pytest.mark.parametrize("notation, lean", [
    ("$A^{(M)}$", "A_M"), ("$a_{ij}^M$", "aᵢⱼ_M"), ("$x^*$", "xStar"), ("$X^\\top$", "XT"), ("$X^T$", "XT"),
    ("$f^{-1}$", "fInv"), ("$\\hat f$", "fHat"), ("$\\bar{x}$", "xBar"), ("$\\tilde{s}_i$", "sTildeᵢ"),
    ("$\\hat{\\theta}_n$", "θHatₙ"), ("$\\|x\\|_2$", "norm₂"), ("$|x|$", "abs"), ("$M_{\\text{causal}}$", "M_causal"),
    ("$A_{M_\\text{causal}}$", "A_M_causal"), ("$M_\\varepsilon$", "M_ε"), ("$f^{(n)}(x)$", "f_n"), ("$f'$", "f'"),
    ("$g^\\prime$", "g'"), ("partition of $[a,b]$", "partitionOfAB"), ("$\\mathbb{1}$", ""),
])
def test_decorated_notation_gets_a_plain_lean_name_one_can_expect(notation, lean):
    got = leanid.lean_name(notation)
    assert got == lean
    assert got == "" or leanid.page_name(got) == got          # plain: no guillemets needed, nothing lost when read again


def test_the_explicit_form_of_a_superscript_is_for_a_name_another_notation_owns():
    assert leanid.lean_name("$A^{(M)}$", sup="_sup_") == "A_sup_M" and leanid.lean_name("$A_M$", sup="_sup_") == "A_M"
    assert leanid.lean_names("$a_{ij}^M$, $b^*$", sup="_sup_") == ["aᵢⱼ_sup_M", "bStar"]


def test_every_recorded_notation_gives_a_plain_name_that_survives_the_page_s_round_trip():
    """Every recorded notation as a sweep: the rule's name, written in guillemets in the generated Lean, read back by
    the declared-names reader, kept as the page keeps it, and accepted by the server, without a character lost."""
    with open("tests/fixtures/notations.json", encoding="utf-8") as f:
        notations = json.load(f)["notations"]
    assert len(notations) > 50
    for notation in notations:
        for n in leanid.lean_names(notation) + leanid.lean_names(notation, sup="_sup_"):
            written = pl.declared(f"def {leanid.decl_name(n)} : ℕ := 1")
            assert written and leanid.page_name(written[0]) == n, (notation, n, written)
            assert page_defs.valid_names([n]) and leanid.components(n) == n.split("."), (notation, n)


def test_a_name_that_needs_guillemets_is_no_page_name():
    for n in ("«A^»", "«aᵢⱼ^M»", "«fractal dimension»", "«A.B»", ""):
        assert leanid.page_name(n) is None, n
    assert leanid.page_name("«fun»") == "fun" and leanid.page_name("Page.«r»") == "Page.r" and leanid.page_name("x'") == "x'"


def test_a_definition_declaring_a_name_that_is_not_plain_is_refused_before_the_kernel():
    why = definitions.definition_gate("noncomputable def «A^» (x : ℕ) : ℕ := x", ["A^"])
    assert why and "not a plain Lean identifier" in why and "A_M" in why
    kernel = Kernel()
    got, problem, _ = run(definitions.compile_definition(kernel, "def «aᵢⱼ^M» : ℕ := 1", []))
    assert got is None and "not a plain Lean identifier" in problem


def test_attention_1_s_decls_as_recorded_are_refused_by_the_server():
    """A recorded statement d2: decls `A^` (the guillemets stripped) is no Lean name."""
    bad = dstate("cd2", "st9", "noncomputable def «A^» (x : ℕ) : ℕ := x", 1)
    bad["decls"] = ["A^"]
    assert validate(bad) == "a definition's statement lists the names it declares (decls)"
    assert validate(dstate("cd2", "st9", "noncomputable def «A_M» (x : ℕ) : ℕ := x", 1)) is None


def test_a_superscript_whose_short_name_another_notation_owns_takes_the_explicit_form():
    """d3 `$A_M$` beside d2 `$A^{(M)}$`; whichever came second keeps its notation and gets a name of its own."""
    s = fold([INK, drow("cd3", "masked", "$A_M$", 1), drow("cd2", "masked-sup", "$A^{(M)}$", 2)])
    names = {c["id"]: c["leanName"] for c in s["claims"]}
    assert names == {"cd3": "A_M", "cd2": "A_sup_M"}
    s = fold([INK, drow("cd2", "masked-sup", "$A^{(M)}$", 1), drow("cd3", "masked", "$A_M$", 2)])
    assert {c["id"]: c["leanName"] for c in s["claims"]}["cd2"] == "A_M"     # the first owns it; the second is refused as a clash


def test_a_row_with_lean_owns_its_name_wherever_it_stands():
    """d3 is the Chair's row (no notation of its own) with Lean `A_M`, below d2 `$A^{(M)}$`."""
    chair = ev(type="claim", id="cd3", seq=2, strokeIds=["s"], short="chair-p1", prose="Let $A_M = …$.", kind="definition")
    s = fold([INK, drow("cd2", "masked-sup", "$A^{(M)}$", 1), chair, {**dstate("cd3", "st3", "def A_M : ℕ := 1", 3), "defines": "A_M"}])
    assert {c["id"]: c["leanName"] for c in s["claims"]} == {"cd2": "A_sup_M", "cd3": "A_M"}


def test_a_row_keeps_the_names_its_lean_was_recorded_under_when_the_rule_changes():
    """`$\\hat{f}$` was `hatf` by an earlier rule; its signed Lean keeps it so after the rule changes."""
    s = fold([INK, drow("cd1", "ft", "$\\hat{f}$", 1), dstate("cd1", "st1", "def hatf : ℕ := 1", 2)])
    assert s["claims"][0]["leanName"] == "hatf"
    s = fold([INK, drow("cd1", "ft", "$\\hat{f}$", 1)])
    assert s["claims"][0]["leanName"] == "fHat"


def test_formalise_on_a_decorated_row_reaches_a_statement_the_server_accepts():
    """The row as the fold gives it to the Formaliser, the model naming it as told. A fold that says `A^` has the model
    declare `«A^»`, and the server refuses the statement after the compile and read-back."""
    claim = fold([INK, drow("cd2", "masked", "$A^{(M)}$", 1)])["claims"][0]
    state = {"claims": [claim], "definitions": []}
    told = claim["leanName"]
    llm = FakeLLM([{"tag": "formaliser", "match": "Rejected", "reply": json.dumps({"defines": "$A^{(M)}$", "lean": f"def {told} : ℕ := 2"})},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"defines": "$A^{(M)}$", "lean": "def «A^» : ℕ := 2"})},
                   {"tag": "readback", "match": "", "reply": "Let $A^{(M)} = 2$."}], Ledger())
    ev = run(formaliser.formalise_definition(Bus(state), llm, Kernel(), claim, state, log=lambda *a: None))
    assert told == "A_M" and validate(ev) is None and ev["decls"] == ["A_M"] and ev["attempts"] == 2


def test_the_agents_are_told_the_notation_and_its_lean_name():
    from agents.context import definition_line
    line = definition_line({"ref": "d2", "short": "masked", "prose": "Let $A^{(M)} = …$.", "defines": "$A^{(M)}$", "leanName": "A_sup_M"})
    assert "notation on the page: $A^{(M)}$; in Lean: `A_sup_M`" in line


def test_the_fold_pairs_each_notation_with_its_lean_name():
    s = fold([INK, drow("cd3", "masked", "$A_M$", 1), drow("cd2", "masked-sup", "$A^{(M)}$", 2),
              drow("cd9", "several", "$p$ and $x^*$", 3)])
    by = {c["id"]: c.get("notations") for c in s["claims"]}
    assert by == {"cd3": {"A_M": "$A_M$"}, "cd2": {"A_sup_M": "$A^{(M)}$"}, "cd9": {"xStar": "$x^*$"}}
    # the Chair's row names no notation: its statement's, in dollars (not \\text{A\\_M})
    chair = ev(type="claim", id="cd3", seq=1, strokeIds=["s"], short="chair-p1", prose="Let $A_M = …$.", kind="definition")
    s = fold([INK, chair, {**dstate("cd3", "st3", "def A_M : ℕ := 1", 2), "defines": "A_M"}, drow("cd1", "r", "$r$", 3)])
    assert {c["id"]: c.get("notations") for c in s["claims"]} == {"cd3": {"A_M": "$A_M$"}, "cd1": None}


def test_a_read_back_is_told_the_page_s_notation_for_its_own_and_its_used_names():
    """The read-back is textbook prose, so it writes $A^{(M)}$, not `A_sup_M`; told for the row's own names and for
    the page definitions its Lean uses."""
    row = {**row_def("cd3", "d3", "def M_causal : ℕ := 1"), "notations": {"M_causal": "$M_{\\text{causal}}$"}}
    token = definitions.PAGE_DEFS.set({"table": [row], "prose": []})
    try:
        table_row = definitions.available([row])[0]
        assert table_row["notations"] == {"M_causal": "$M_{\\text{causal}}$"}
        told = formaliser.used_readbacks(["M_causal"], own_notation={"A_sup_M": "$A^{(M)}$"})
        assert "`A_sup_M` is $A^{(M)}$" in told and "`M_causal` is $M_{\\text{causal}}$" in told
        llm = FakeLLM([{"tag": "readback", "match": "`A_sup_M` is $A^{(M)}$", "reply": "Let $A^{(M)} = M_{\\text{causal}}$."}], Ledger())
        rb = run(formaliser.definition_readback(llm, "def A_sup_M : ℕ := M_causal", {"A_sup_M": ["M_causal"]}, own=["A_sup_M"],
                                                notation={"A_sup_M": "$A^{(M)}$"}))
        assert rb == "Let $A^{(M)} = M_{\\text{causal}}$."
    finally:
        definitions.PAGE_DEFS.reset(token)
