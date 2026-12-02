"""The Lemma retriever's index (kernel/mathlib_index.py) on a tiny fake checkout: two modules with their .ilean files,
Mathlib's name lists, a manifest. No Lean, no network."""

import json

from kernel import mathlib_index as mi

LEAN = '''import Mathlib.Init

/-- Lagrange's **Mean Value Theorem**, `deriv` version. -/
@[simp]
theorem exists_deriv_eq_slope (hab : a < b) :
    ∃ c ∈ Ioo a b, deriv f c = (f b - f a) / (b - a) := by
  sorry

namespace Foo
structure Bar where
  x : Nat
lemma Bar.pos_of_ne (b : Bar) (h : b.x ≠ 0) : 0 < b.x :=
  Nat.pos_of_ne_zero h
end Foo
'''


def checkout(tmp_path, rev="abc123"):
    project = tmp_path / "project"
    root = project / ".lake" / "packages" / "mathlib"
    (root / "Mathlib" / "Analysis").mkdir(parents=True)
    (root / "docs").mkdir()
    lib = root / ".lake" / "build" / "lib" / "lean" / "Mathlib" / "Analysis"
    lib.mkdir(parents=True)
    (root / "Mathlib" / "Analysis" / "MeanValue.lean").write_text(LEAN)
    (lib / "MeanValue.ilean").write_text(json.dumps({"module": "Mathlib.Analysis.MeanValue", "version": 5, "decls": {
        "exists_deriv_eq_slope": [2, 0, 6, 7, 4, 8, 4, 29],
        "Foo.Bar": [9, 0, 10, 9, 9, 10, 9, 13],
        "Foo.Bar.x": [9, 0, 10, 9, 10, 2, 10, 3],                      # a projection: the compiler's, with its parent's range
        "Foo.Bar.rec": [9, 0, 10, 9, 9, 10, 9, 13],                    # generated: its own name is not written there
        "Foo.Bar.pos_of_ne": [11, 0, 12, 22, 11, 6, 11, 19],
        "bad name; #eval 1": [2, 0, 6, 7, 4, 8, 4, 29]}}))
    (root / "docs" / "1000.yaml").write_text("Q189136:\n  title: Mean value theorem\n  decls:\n    - exists_deriv_eq_slope\n    - a_name_that_moved_on\n")
    (project / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "mathlib", "rev": rev}]}))
    return project


def test_every_row_is_a_name_that_exists_with_its_statement_and_docstring(tmp_path):
    project, db = checkout(tmp_path), tmp_path / "m.sqlite"
    built = mi.build(project, db, log=lambda *_: None)
    assert built == {"declarations": 3, "named": 1, "rev": "abc123", "generated": 0} and mi.status(db)["complete"].startswith("no")
    d = mi.get("exists_deriv_eq_slope", db)
    assert d["kind"] == "theorem" and d["module"] == "Mathlib.Analysis.MeanValue" and d["line"] == 5
    assert d["statement"] == "theorem exists_deriv_eq_slope (hab : a < b) : ∃ c ∈ Ioo a b, deriv f c = (f b - f a) / (b - a)"     # up to `:=`, on one line
    assert d["doc"] == "Lagrange's **Mean Value Theorem**, `deriv` version."
    assert mi.get("Foo.Bar", db)["kind"] == "structure" and mi.get("Foo.Bar.pos_of_ne", db)["statement"].endswith("0 < b.x")
    assert not mi.exists("Foo.Bar.rec", db) and not mi.exists("bad name; #eval 1", db) and not mi.exists("exists_deriv_eq_slope\n#eval 1", db)
    for name, ok in (("Nat.succ_le_iff", True), ("exists_deriv_eq_slope'", True), ("x; #eval 1", False), ("a b", False), ("Foo.bar\n", False), ("", False)):
        assert bool(mi.DECL_NAME.match(name)) is ok, name


def test_found_by_its_everyday_name_by_words_and_by_pieces_of_its_name(tmp_path):
    project, db = checkout(tmp_path), tmp_path / "m.sqlite"
    mi.build(project, db, log=lambda *_: None)
    assert [d["name"] for d in mi.by_title("the Mean Value Theorem", db)] == ["exists_deriv_eq_slope"]        # the list's other name does not exist: left out
    assert mi.search("Lagrange mean value", db=db)[0]["name"] == "exists_deriv_eq_slope"                       # the docstring
    assert mi.search("deriv slope", db=db)[0]["name"] == "exists_deriv_eq_slope"                               # the name's own words
    assert mi.search("of ne", db=db) == [] and mi.search("positive when nonzero pos_of_ne", db=db)[0]["name"] == "Foo.Bar.pos_of_ne"
    assert mi.search("Bar", kinds=None, db=db)[0]["name"].startswith("Foo.Bar") and mi.search("", db=db) == [] and mi.search("?? !!", db=db) == []
    assert mi.name_words("MeasureTheory.integral_add_compl") == "measuretheory integral add compl measure theory"


def test_the_index_knows_when_the_checkout_moved_on(tmp_path):
    project, db = checkout(tmp_path), tmp_path / "m.sqlite"
    assert mi.status(db) == {"built": None} and mi.search("anything", db=db) == [] and mi.get("x", db) is None
    mi.build(project, db, log=lambda *_: None)
    assert mi.status(db)["rev"] == "abc123" and not mi.stale(project, db)
    (project / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "mathlib", "rev": "def456"}]}))
    assert mi.stale(project, db)


def test_leans_own_list_adds_what_lean_generated_and_gives_every_statement_its_hypotheses(tmp_path):
    """`add_comm` is in the index. `@[to_additive]` writes no source, so the sources do not show it; the
    dump does. It also knows the hypotheses that a `variable` line hides from a slice of the source."""
    import gzip
    project, db = checkout(tmp_path), tmp_path / "m.sqlite"
    dump = tmp_path / "constants.jsonl.gz"
    with gzip.open(dump, "wt", encoding="utf-8") as f:
        for c in ({"name": "add_comm", "kind": "theorem", "module": "Mathlib.Algebra.Group.Defs", "doc": "", "sig": "add_comm.{u} {G : Type u} [AddCommMagma G] (a b : G) : a + b = b + a"},
                  {"name": "exists_deriv_eq_slope", "kind": "theorem", "module": "Mathlib.Analysis.MeanValue", "doc": "",
                   "sig": "exists_deriv_eq_slope (f : ℝ → ℝ) {a b : ℝ} (hab : a < b) (hfc : ContinuousOn f (Set.Icc a b)) : ∃ c ∈ Set.Ioo a b, deriv f c = (f b - f a) / (b - a)"},
                  {"name": "Foo.Bar.rec", "kind": "rec", "module": "M", "doc": "", "sig": "…"}, {"name": "bad name; #eval 1", "kind": "theorem", "module": "M", "doc": "", "sig": "…"}):
            f.write(json.dumps(c) + "\n")
    built = mi.build(project, db, log=lambda *_: None, dump=dump)
    assert built["generated"] == 1 and built["declarations"] == 4 and mi.status(db)["complete"] == "yes"
    assert mi.get("add_comm", db)["statement"].startswith("theorem add_comm.{u} {G : Type u} [AddCommMagma G]") and mi.get("add_comm", db)["line"] == 0
    full = mi.get("exists_deriv_eq_slope", db)
    assert "hfc : ContinuousOn f (Set.Icc a b)" in full["statement"] and full["line"] == 5 and full["doc"].startswith("Lagrange")     # Lean's signature, the source's line and docstring
    assert mi.search("add comm", db=db)[0]["name"] == "add_comm" and not mi.exists("Foo.Bar.rec", db) and not mi.exists("bad name; #eval 1", db)
