"""Lean as a scratchpad and Mathlib as a library (agents/lean_tools.py): the file as compiled, the reply as the
model reads it, the source and uses from a checkout, the tools against a fake kernel and a fake search, and the Lean
tools' own cap in the shared loop. Fast: no Lean, no box."""

import asyncio
import json

import pytest

from agents import lean_tools as lt
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.tools import NO_LEAN_LEFT, Tool, run_with_tools
from agents.views import Out


def test_trace_state_goes_before_each_sorry_in_code_and_nowhere_else():
    src = ("theorem a (x : ℕ) : x = x := by\n  sorry\n\n"
           "theorem b : True := sorry\n\n"
           "example : 1 = 1 ∧ 2 = 2 := ⟨sorry, rfl⟩\n\n"
           "-- a sorry in a comment\n/- and sorry here -/\n"
           "lemma c : True := by sorry\n")
    text = lt.prepared(src)
    assert text.startswith("import Mathlib\n")
    assert "by\n  (trace_state; sorry)" in text                     # a tactic on its own line
    assert "theorem b : True := by trace_state; sorry" in text       # a term after :=
    assert "⟨sorry, rfl⟩" in text                                   # inside a term: left alone
    assert "-- a sorry in a comment" in text and "/- and sorry here -/" in text
    assert "lemma c : True := by (trace_state; sorry)" in text


def test_an_import_of_the_file_is_kept_and_only_mathlib_may_be_imported():
    text = lt.prepared("import Mathlib.Geometry.Euclidean.Basic\n\n#check 1")
    assert text.count("import") == 1 and lt.imports_ok(text) is None
    assert "Solutions" in lt.imports_ok("import Solutions.CProveX\n")
    assert "Archive" in lt.imports_ok("import Archive.Imo.Imo2001Q2\n")


def test_the_reply_gives_goals_try_this_and_which_declarations_rest_on_sorry():
    text = "import Mathlib\n\ntheorem a : True := by\n  (trace_state; sorry)\n\ntheorem b : 1 = 1 := by\n  exact?\n"
    res = {"ok": True, "seconds": 3.1, "machine": "box", "axioms": {"a": ["sorryAx"], "b": ["propext"]},
           "messages": [{"line": 4, "severity": "information", "text": "⊢ True"},
                        {"line": 4, "severity": "warning", "text": "declaration uses 'sorry'"},
                        {"line": 7, "severity": "information", "text": "Try this: exact rfl"},
                        {"line": 9, "severity": "information", "text": "'a' depends on axioms: [sorryAx]"}]}
    out = lt.report(res, text, ["a", "b"])
    assert out.startswith("It compiled (3.1 s on box). This proves nothing on the page.")
    assert "line 4 goal:  ⟵ (trace_state; sorry)\n⊢ True" in out
    assert "Try this: exact rfl" in out and "depends on axioms" not in out
    assert "- a: rests on sorry" in out and "- b: complete (axioms: propext)" in out
    assert lt.suggestions(res) == ["exact rfl"]
    bad = lt.report({"ok": False, "messages": [{"line": 3, "severity": "error", "text": "unknown identifier"}], "axioms": {}}, text, ["a"])
    assert bad.startswith("It did not compile: 1 error(s)") and "- a: not checked" in bad


def test_the_declarations_reported_are_the_ones_lean_read_whatever_their_shape():
    # a universe list on the name, a letter outside ASCII, `open … in`, an indented one: a pattern misread each
    own = {"Page.claim_t": {"line": 3, "axioms": ["sorryAx"]}, "Page.compl_mem_iUnion_σ": {"line": 5, "axioms": ["propext"]},
           "top": {"line": 9, "axioms": []}, "Page.h": {"line": 4, "axioms": ["sorryAx"]}}
    names = lt.declared({"own": own})
    assert names == ["claim_t", "h", "compl_mem_iUnion_σ", "top"]
    res = {"ok": True, "messages": [], "axioms": {n.removeprefix("Page."): d["axioms"] for n, d in own.items()}}
    out = lt.report(res, "x", names)
    assert "- compl_mem_iUnion_σ: complete (axioms: propext)" in out and "- claim_t: rests on sorry" in out
    assert lt.declared({}) == []


def checkout(tmp_path):
    m = tmp_path / "Mathlib" / "Geometry"
    m.mkdir(parents=True)
    (m / "Sim.lean").write_text("namespace EuclideanGeometry\n\n/-- AA -/\ntheorem similar_of_angle_angle (h : P) :\n    Q := by\n  simp\n\n"
                                "theorem other : R := similar_of_angle_angle h\n")
    a = tmp_path / "Archive" / "Imo"
    a.mkdir(parents=True)
    (a / "Imo2001Q2.lean").write_text("example : S := by\n  have := similar_of_angle_angle h\n  exact this\n")
    return tmp_path


def test_source_is_cut_at_the_next_declaration_and_uses_put_archive_first(tmp_path):
    root = checkout(tmp_path)
    row = {"module": "Mathlib.Geometry.Sim", "line": 4}
    assert lt.source_of(row, root=root) == "theorem similar_of_angle_angle (h : P) :\n    Q := by\n  simp"
    assert lt.source_of({"module": "Mathlib.Geometry.Sim", "line": 0}, root=root) is None
    hits = lt.uses_of("EuclideanGeometry.similar_of_angle_angle", root=root)
    assert [h[0] for h in hits] == ["Archive/Imo/Imo2001Q2.lean", "Mathlib/Geometry/Sim.lean"]
    assert hits[1][1] == 8                                           # the use, not the definition at line 4
    assert lt.uses_of("rm -rf /", root=root) == []


class Kernel:
    def __init__(self):
        self.asked = []

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.asked.append((source, names, timeout_s, kw))
        own = {"Page.t": {"kind": "theorem", "axioms": ["sorryAx"], "line": 3}} if kw.get("own") else None
        return {"ok": True, "seconds": 1.0, "machine": "box", "messages": [], "axioms": {"t": ["sorryAx"]} if own else {},
                **({"own": own} if own else {})}


class Search:
    async def leansearch(self, query, *, expect_rev, k=8):
        return {"hits": [{"name": "EuclideanGeometry.similar_of_angle_angle"}, {"name": "Not.A.Real.Name"}]}

    async def loogle(self, query, *, expect_rev):
        return {"error": "Loogle is not answering (ClientError)"}


def test_the_tools_compile_never_certify_and_return_only_names_that_exist(monkeypatch):
    rows = {"EuclideanGeometry.similar_of_angle_angle": {"name": "EuclideanGeometry.similar_of_angle_angle", "kind": "theorem",
                                                         "module": "Mathlib.Geometry.Sim", "line": 0, "statement": "theorem similar_of_angle_angle …", "doc": ""}}
    monkeypatch.setattr(lt.mi, "get", lambda n, db=None: rows.get(n))
    monkeypatch.setattr(lt.mi, "exists", lambda n, db=None: n in rows)
    monkeypatch.setattr(lt.mi, "search", lambda q, k=8, **kw: [])
    monkeypatch.setattr(lt.mi, "by_title", lambda q, db=None: [])
    monkeypatch.setattr(lt.mi, "status", lambda db=None: {"rev": "985d97018f"})
    monkeypatch.setattr(lt.mi, "available", lambda db=None: True)
    k = Kernel()
    tools = {t.name: t for t in lt.lean_tools(k, search=Search(), log=lambda *_: None)}
    assert all(t.pool == "lean" for t in tools.values())
    out = asyncio.run(tools["lean.try"].handler({"source": "theorem t : True := by\n  sorry"}))
    assert isinstance(out, Out) and out.kind == "compiler" and "This proves nothing" in out.text
    src, names, wall, kw = k.asked[0]
    assert "(trace_state; sorry)" in src and names == [] and kw.get("own") and wall == lt.config()["wall_s"]
    assert "- t: rests on sorry" in out.text                       # the declarations are the ones Lean read
    with pytest.raises(ValueError):
        asyncio.run(tools["lean.try"].handler({"source": "import Challenges.X\ntheorem t : True := trivial"}))
    got = asyncio.run(tools["mathlib.get"].handler({"name": "EuclideanGeometry.similar_of_angle_angle"}))
    assert "No source: Lean generated this name" in got.text
    assert asyncio.run(tools["mathlib.get"].handler({"name": "Not.There"})).startswith("No declaration Not.There")
    found = asyncio.run(tools["mathlib.search"].handler({"query": "similar triangles", "pattern": "EuclideanGeometry.angle"}))
    assert "similar_of_angle_angle (leansearch" in found.text and "Not.A.Real.Name" not in found.text
    assert "Loogle: Loogle is not answering" in found.text


def test_the_lean_tools_have_a_cap_of_their_own():
    ledger = Ledger()
    tried = json.dumps({"tool": "lean.try", "args": {"source": "#check 1"}})
    script = [{"tag": "t", "match": NO_LEAN_LEFT, "reply": "FINAL", "once": True}, {"tag": "t", "match": "", "reply": tried}]
    n = []

    async def handler(args):
        n.append(args)
        return "ok"
    r, why = asyncio.run(run_with_tools(FakeLLM(script, ledger), [{"role": "user", "content": "go"}],
                                        [Tool("lean.try", handler, pool="lean")], tag="t", tool_calls=0, lean_calls=3))
    assert why is None and r["content"] == "FINAL" and len(n) == 3       # three tries, though the job has no tool calls


def test_the_genius_gets_the_lean_tools_only_with_a_kernel():
    from agents import genius

    async def progress(*a, **k):
        pass
    kw = dict(reply_id="r", claim_id="c", bus=None, progress=progress, log=lambda *_: None, page=[])
    names = {t.name for t in genius.registry_for({"kernel": Kernel()}, **kw)}
    assert {"lean.try", "mathlib.get", "mathlib.uses", "mathlib.search", "experimenter.run"} <= names
    assert not {n for n in (t.name for t in genius.registry_for({}, **kw)) if n.startswith(("lean.", "mathlib."))}


def test_an_area_lists_its_modules_with_their_titles_and_documented_theorems(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "m.sqlite"
    with sqlite3.connect(db) as con:
        con.execute("create table decls(name text primary key, kind text, module text, line integer, statement text, doc text)")
        con.executemany("insert into decls values (?,?,?,?,?,?)", [
            ("S.power", "theorem", "Mathlib.Geometry.Euclidean.Sphere.Power", 10, "theorem S.power", "Intersecting chords."),
            ("S.aux", "theorem", "Mathlib.Geometry.Euclidean.Sphere.Power", 12, "theorem S.aux", ""),
            ("T.tan", "theorem", "Mathlib.Geometry.Euclidean.Sphere.Tangent", 5, "theorem T.tan", "Tangent at a point."),
            ("Other", "theorem", "Mathlib.Algebra.Group", 1, "theorem Other", "x")])
    monkeypatch.setattr(lt.mi, "DB", db)
    monkeypatch.setattr(lt.mi, "available", lambda db=None: True)
    src = tmp_path / "Mathlib" / "Geometry" / "Euclidean" / "Sphere"
    src.mkdir(parents=True)
    (src / "Power.lean").write_text("import Mathlib.X\n\n/-!\n# Power of a point (intersecting chords and secants)\n-/\n")
    got = lt.area("Mathlib/Geometry/Euclidean/Sphere", root=tmp_path)
    assert [(m["module"].split(".")[-1], m["count"], m["title"]) for m in got] == [("Power", 2, "Power of a point (intersecting chords and secants)"), ("Tangent", 1, "")]
    assert got[0]["theorems"] == [{"name": "S.power", "doc": "Intersecting chords."}]
    assert lt.area("rm -rf /") == [] and lt.area("Mathlib.Geometry'; drop table decls; --") == []


def test_without_the_mathlib_index_a_tool_says_so_and_never_that_a_name_does_not_exist(tmp_path, monkeypatch):
    """"No declaration X in the pinned Mathlib" from a machine without the index is false, and a model told so stops
    using a real lemma."""
    monkeypatch.setattr(lt.mi, "DB", tmp_path / "none.sqlite")
    tools = {t.name: t for t in lt.lean_tools(Kernel(), search=None, log=lambda *_: None)}
    for tool in ("mathlib.get", "mathlib.uses"):
        said = asyncio.run(tools[tool].handler({"name": "Nat.add_comm"}))
        assert "not on this machine" in said and "No declaration" not in said and "#check @Nat.add_comm" in said
    assert "not on this machine" in asyncio.run(tools["mathlib.search"].handler({"query": "commutative addition"}))
    assert lt.repair_names([{"text": "unknown identifier 'Nat.add_comn'"}]) == ("", [])
