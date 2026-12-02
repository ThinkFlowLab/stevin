"""The shapes a prover's file takes, put through the glue: each mutation of a real
accepted file either assembles to a well-formed file or is refused with a reason, never a malformed file.

The base is a recorded step s4 (its stored file, restored) and c2's conditional proof that rests on it. `glue` is the
path a prover's file takes, from acceptance to the row's assembled proof: Lean's outline (recorded in
`fixtures/glue/outlines.json` by `make_outlines.py`), a Part, joined with c2's. Shapes that a text-based glue gets
wrong: `section Foo`, `namespace Foo`, `variable` and `attribute` not refused, and a helper named as the row's theorem
having the row's own theorem renamed. Every glue failure found live becomes a mutation here, as every exploit route is a
fixture."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from agents import glue_corpus, leanfile, page_lean
from agents.search import frozen_header, restore_header

GLUE = Path(__file__).parent / "fixtures" / "glue"
S4 = (GLUE / "wavelets1-s4-nested.lean").read_text()
C2 = (GLUE / "wavelets1-c2-conditional.lean").read_text()
THM = "claim_partition_of_unity_s4"
ROW = "claim_partition_of_unity"
STATEMENT = page_lean.page_file([{"names": s["names"], "decl": s["decl"]} for s in page_lean.parse(C2)["sections"]],
                                f"theorem {THM} (φ : ℝ → ℝ) (h1 : IsOrthogonalScalingFunction φ) :\n"
                                "    (∫ t in Set.Ico (0 : ℝ) 1, ∑' n : ℤ, φ (t - (n : ℝ))) = 1 := by\n  sorry")
BASE, _ = page_lean.restore_page(S4, STATEMENT)          # the file as acceptance keeps it today
DEF = page_lean.parse(STATEMENT)["sections"][0]


OUTLINES = GLUE / "outlines.json"


def accepted(part: str) -> str:
    """What acceptance compiles and keeps of a prover's file: the frozen header and the signed definitions restored."""
    import asyncio
    kept, _ = asyncio.run(restore_header(None, part, STATEMENT, THM))      # Lean's outlines, recorded (tests/conftest.py)
    kept, _ = page_lean.restore_page(kept, STATEMENT)
    return kept


def outline_of(text: str) -> list[dict]:
    """Lean's outline of a text, recorded by tests/fixtures/glue/make_outlines.py (the fast suite runs no Lean)."""
    import json
    got = json.loads(OUTLINES.read_text()).get(leanfile.sha(text))
    assert got is not None, "no recorded outline: run `uv run python tests/fixtures/glue/make_outlines.py` on the worker"
    return got


def glue(part: str) -> str:
    """The path a prover's file takes: acceptance, Lean's outline, a Part, joined with c2's Part, rendered."""
    kept = accepted(part)
    mine = leanfile.normalise(kept, outline_of(kept), theorem=THM, statement=STATEMENT)
    row = leanfile.normalise(C2, outline_of(C2), theorem=ROW, statement=C2, stubs={THM})
    return leanfile.render_part(leanfile.join_part([mine, row]))


def before_theorem(text: str, insert: str) -> str:
    i = re.search(rf"open MeasureTheory in\s*\ntheorem {THM}\b", text).start()
    return text[:i] + insert + text[i:]


def helpers(text: str, wrap) -> str:
    """The first helper lemma wrapped (`wrap(lemma_text) -> text`)."""
    m = re.search(r"open MeasureTheory in\s*\nlemma claim_partition_of_unity_s4_preimage_Ico.*?\n\n", text, re.S)
    return text[:m.start()] + wrap(m.group(0)) + text[m.end():]


MUTATIONS = {
    "as kept": (lambda t: t, "ok"),
    "a second namespace Page": (lambda t: before_theorem(t, "namespace Page\n\n"), "ok"),
    "an early end Page, the theorem after it": (lambda t: before_theorem(t, "end Page\n\n"), "ok"),
    "the statement marker dropped": (lambda t: t.replace("-- the statement\n", ""), "ok"),
    "the statement marker doubled": (lambda t: before_theorem(t, "-- the statement\n"), "ok"),
    "the definition's marker dropped": (lambda t: re.sub(r"-- page definition .*\n", "", t), "ok"),
    "the page's definition copied in, as written, without its section": (
        lambda t: re.sub(r"-- page definition .*?\nend\n", "noncomputable " + DEF["decl"].split("-/\n", 1)[-1] + "\n", t, count=1, flags=re.S), "ok"),
    "the page's definition reworded": (lambda t: t.replace("MeasureTheory.Integrable φ ∧", "MeasureTheory.Integrable φ  ∧"), "ok"),
    "a helper under the row's theorem's name": (
        lambda t: before_theorem(t, f"lemma {ROW} : (1 : ℝ) = 1 := rfl\n\n"), "ok"),
    "set_option inside the namespace": (lambda t: before_theorem(t, "set_option maxHeartbeats 400000 in\n"), "ok"),
    "a bare open at the top of the namespace": (lambda t: t.replace("namespace Page\n", "namespace Page\n\nopen MeasureTheory\n", 1), "ok"),
    "a docstring on the theorem": (lambda t: t.replace(f"theorem {THM} ", f"/-- s4, as proved. -/\ntheorem {THM} "), "ok"),
    "lemma for theorem": (lambda t: t.replace(f"theorem {THM} ", f"lemma {THM} "), "ok"),
    "a block comment holding end Page": (lambda t: before_theorem(t, "/-\nend Page\n-/\n\n"), "ok"),
    "a block comment holding namespace Page": (lambda t: before_theorem(t, "/-\nnamespace Page\n-/\n\n"), "ok"),
    "section Foo around a helper": (lambda t: helpers(t, lambda h: f"section Foo\n\n{h}end Foo\n\n"), "ok"),
    "namespace Foo around a helper": (lambda t: helpers(t, lambda h: f"namespace Foo\n\n{h}end Foo\n\n"), "refused"),
    "variable before the theorem": (lambda t: before_theorem(t, "variable (ψ : ℝ → ℝ)\n\n"), "refused"),
    "attribute [simp] on a helper": (lambda t: before_theorem(t, "attribute [simp] claim_partition_of_unity_s4_preimage_Ico\n\n"), "refused"),
}

def judge(name: str) -> None:
    mutate, expect = MUTATIONS[name]
    part = mutate(BASE)
    try:
        whole = glue(part)
    except leanfile.Refused as e:
        assert expect == "refused", f"refused, but a well-formed file was expected: {e}"
        return
    assert expect == "ok", "assembled, but the shape should have been refused with a reason"
    bad = glue_corpus.structure(whole, ROW, statement=STATEMENT)
    names = glue_corpus.declared_theorems(whole)
    if names.count(THM) != 1:
        bad.append(f"{THM} declared {names.count(THM)} times")
    # each theorem still states what it was accepted for, under its own name (by code here; by Lean's type hash in the
    # driver)
    for th, src in ((ROW, C2), (THM, STATEMENT)):
        if " ".join(frozen_header(src, th).split()) not in " ".join(whole.split()):
            bad.append(f"{th} no longer states what it was accepted for")
    assert not bad, bad


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_a_shape_a_prover_writes_assembles_well_formed_or_is_refused_with_a_reason(name):
    judge(name)


async def test_acceptance_checks_a_rendered_part_with_its_stubs_as_modules(monkeypatch):
    """tests/fixtures/glue/found/: stubs pasted as text go after a rendered Part's theorem, which sits inside
    `noncomputable section … end`, and the step is refused for an unknown identifier. They are modules
    the file imports, as everywhere code compiles with them."""
    from agents import leanfile as lf, well_formed
    from kernel import outline as ol
    stmt = ("import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem c_s4 (b : ℕ) : b = b := by\n  sorry\n\nend Page\n")
    rendered = ("import Mathlib\n\nnamespace Page\n\n-- the statement\nnoncomputable section\n\n"
                "theorem c_s4 (b : ℕ) : b = b := by\n  exact c_tk_s4 b\n\nend\n\nend Page\n")
    tk = {"claimId": "toolkit", "ref": "the plan's toolkit", "theorem": "c_tk_s4", "names": ["c_tk_s4"], "proved": True, "toolkit": True,
          "lean": "import Mathlib\n\nnamespace Page\n\ntheorem c_tk_s4 (b : ℕ) : b = b := rfl\n\nend Page\n"}
    monkeypatch.setattr(ol, "parse", lambda msgs: {0: []})
    import types
    monkeypatch.setattr(lf, "normalise", lambda *a, **k: types.SimpleNamespace(options={}))
    monkeypatch.setattr(lf, "render_part", lambda p: rendered)
    monkeypatch.setattr(lf, "remember", lambda *a: None)
    monkeypatch.setattr(well_formed, "_store", lambda *a: None)
    calls = []

    class K:
        async def compile(self, source, names=None, timeout_s=None, *, inspect=False, modules=None, key=None):
            calls.append((source, modules, key))
            return {"messages": [], "axioms": {n: ["propext"] for n in names or []}}
    part, text, why = await well_formed.accept(K(), rendered, {"lean": stmt, "theorem": "c_s4"}, "c_s4", stubs=[tk],
                                               module=("TABC", "skey"))
    assert part is not None and why is None
    source, modules, key = calls[-1]
    assert key == "skey" and modules and "import Parts.TABC.Stubs" in source
    assert "theorem c_tk_s4" in modules["Parts.TABC.Stubs"] and "theorem c_tk_s4" not in source, "the stub is imported, not pasted"


def test_a_file_s_options_survive_its_stubs_as_modules():
    """A rendered Part writes `set_option maxHeartbeats 4000000` above `namespace Page`; the file `compose_modules`
    builds keeps it, or acceptance hits the default 200000 heartbeats."""
    from agents import assemble
    stmt = "import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem c_s3 : True := by\n  sorry\n\nend Page\n"
    text = ("import Mathlib\n\nset_option maxHeartbeats 4000000\n\nnamespace Page\n\n-- the statement\nnoncomputable section\n\n"
            "theorem c_s3 : True := by\n  exact c_tk\n\nend\n\nend Page\n")
    tk = {"theorem": "c_tk", "lean": "import Mathlib\n\nnamespace Page\n\ntheorem c_tk : True := trivial\n\nend Page\n"}
    composed, _, lmap = assemble.compose_modules(text, [tk], stmt, "TOPT", options={"maxHeartbeats": "4000000"})
    lines = composed.splitlines()
    assert "set_option maxHeartbeats 4000000" in lines and lines.index("set_option maxHeartbeats 4000000") < lines.index("namespace Page")
    assert len(lmap) == len(composed.split("\n")), "a line map entry per line written, the option's a line code wrote"


async def test_a_turn_sets_again_the_options_its_file_sets_above_its_namespace():
    """A prover writes `set_option maxHeartbeats 400000` above `namespace Page`; its turn's file, built with the stubs
    as modules, must set it again there, as acceptance does (`render`), or the turn runs out of heartbeats the accepted
    file has. The options come from Lean's outline of the file."""
    from agents import assemble, lean_read, leanfile
    stmt = "import Mathlib\n\nnamespace Page\n\ntheorem c_s2 : True := by\n  sorry\n\nend Page\n"
    cand = "import Mathlib\n\nset_option maxHeartbeats 400000\n\nnamespace Page\n\ntheorem c_s2 : True := trivial\n\nend Page\n"
    stub = {"theorem": "c_s1", "lean": "import Mathlib\n\nnamespace Page\n\ntheorem c_s1 : True := by\n  sorry\n\nend Page\n"}
    cmds = (await lean_read.outlines(None, [cand]))[0]
    opts = leanfile.options_of(cand, cmds)
    assert opts == {"maxHeartbeats": "400000"}
    composed, _, _ = assemble.compose_modules(cand, [stub], stmt, "TOPT2", options=opts)
    lines = composed.splitlines()
    assert lines.index("set_option maxHeartbeats 400000") < lines.index("namespace Page")


# ---- markers only where code wrote them (R-235) ---------------------------------------------------------------------------

MARKED_SEC = [{"names": ["f"], "decl": "def f (n : ℕ) : ℕ := n + 1"}]
MARKED_STATEMENT = page_lean.page_file(MARKED_SEC, "theorem t : f 1 = 2 := by\n  sorry")


@pytest.mark.parametrize("shape,own", [
    ("a section the model marked itself", "-- page definition g\nnoncomputable section\ndef g : ℕ := 5\nend\n\n"),
    ("a marker after the statement's marker", "-- page definition g\ndef g : ℕ := 5\n\n"),
    ("a marker inside a docstring", "/-- a helper\n-- page definition g\n-/\ndef g : ℕ := 5\n\n"),
])
def test_a_marker_the_model_writes_is_never_read_as_codes(shape, own):
    """A prover's file with a line only code writes: `restore_page` drops it and the prover is told; the turn's
    modules never take the model's `g` as a signed definition, and `g` stays the prover's own declaration."""
    from agents import assemble
    cand = page_lean.page_file(MARKED_SEC, own + "theorem t : f 1 = 2 := by\n  rfl")
    assert page_lean.stray_markers(cand, MARKED_STATEMENT), shape
    assert any("page definition g" in l for l in page_lean.scope_lines(cand, MARKED_STATEMENT))
    fixed, changed = page_lean.restore_page(cand, MARKED_STATEMENT)
    assert changed and not page_lean.stray_markers(fixed, MARKED_STATEMENT)
    assert [s["names"] for s in page_lean.parse(fixed)["sections"]] == [["f"]] and "def g : ℕ := 5" in fixed
    # the turn's modules, even from the file as the model wrote it
    stub = {"theorem": "s", "lean": page_lean.page_file(MARKED_SEC, "theorem s : f 0 = 1 := by\n  sorry")}
    for text in (cand, fixed):
        file, mods, _ = assemble.compose_modules(text, [stub], MARKED_STATEMENT, "MK")
        assert "def g" not in mods["Parts.MK.Defs"] and "def g : ℕ := 5" in file, shape


def test_a_marker_in_a_declaration_a_toolkit_entry_or_a_plan_is_refused_where_it_enters():
    from agents import lean_read, planner, toolkit
    inside = page_lean.page_file(MARKED_SEC, "theorem t : f 1 = 2 := by\n-- page definition h\n  rfl")
    with pytest.raises(leanfile.Refused, match="only code writes"):
        leanfile.normalise(inside, lean_read.cached(inside), theorem="t")
    entry, why = toolkit.gate("theorem c_tk_a : True := by\n-- the statement\n  trivial", "c", cmds=[])
    assert entry is None and "only code writes" in why
    st = {"lean": MARKED_STATEMENT, "theorem": "t"}
    lemmas = [{"name": "t_s1", "statement": "theorem t_s1 :\n-- page definition k\n    f 0 = 1"}]
    file, _ = planner.skeleton(st, lemmas, "by\n  sorry")
    assert "only code writes" in (planner.gates(st, lemmas, file, cmds=[]) or "")
