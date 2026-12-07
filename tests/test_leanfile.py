"""agents/leanfile.py: a model's file made a Part from Lean's outline, Parts joined, Lean written by `render` alone.
The outlines are Lean's own, recorded in tests/fixtures/glue/outlines.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents import assemble, leanfile, page_lean

GLUE = Path(__file__).parent / "fixtures" / "glue"
S4 = (GLUE / "wavelets1-s4-nested.lean").read_text()
C2 = (GLUE / "wavelets1-c2-conditional.lean").read_text()
OUT = json.loads((GLUE / "outlines.json").read_text())


def test_the_nested_file_as_stored_becomes_a_part_with_its_scope_lines_dropped():
    """A recorded step s4 as it was accepted: Lean's outline has the second `namespace Page` as a command of its
    own, code drops it, and the file written again has one namespace and the theorem by its plain name."""
    p = leanfile.normalise(S4, OUT[leanfile.sha(S4)], theorem="claim_partition_of_unity_s4", statement=C2)
    assert p.theorem == "claim_partition_of_unity_s4" and p.dropped.count("namespace Page") == 2
    assert "its copy of IsOrthogonalScalingFunction" in p.dropped
    names = [d.name for d in p.decls]
    assert names[-1] == "claim_partition_of_unity_s4" and len(names) == 5
    text = leanfile.render_part(p)
    assert text.count("namespace Page") == 1 and text.rstrip().endswith("end Page")
    assert page_lean.section(["IsOrthogonalScalingFunction"], page_lean.parse(C2)["sections"][0]["decl"]) in text
    # each declaration's `open MeasureTheory in` is its own `open`, written back in a section of its own (`render`)
    assert all(d.opens == ["MeasureTheory"] and not d.text.startswith("open ") for d in p.decls)
    assert text.count("section\nopen MeasureTheory\n") == len(p.decls)


def test_a_part_survives_the_record_as_data():
    p = leanfile.normalise(S4, OUT[leanfile.sha(S4)], theorem="claim_partition_of_unity_s4", statement=C2)
    assert leanfile.Part.from_dict(json.loads(json.dumps(p.as_dict()))) == p


def test_the_assembly_joins_parts_by_name_once_lean_has_read_every_text():
    """`assemble.assemble` joins the texts' Parts once Lean has read every text, and never a text Lean has not read:
    that ends on `NotRead`, which says how many and why (there is no join by text)."""
    from agents import well_formed
    leanfile.CACHE.clear()
    with pytest.raises(assemble.NotRead, match=r"2 of the 2 files of this proof were not read by Lean as parts") as e:
        assemble.assemble([S4], C2)
    assert e.value.texts == [S4, C2]
    well_formed.UNREAD[leanfile.sha(S4)] = "`variable (x : ℝ)`: binders"
    with pytest.raises(assemble.NotRead, match=r"binders"):
        assemble.assemble([S4], C2)
    del well_formed.UNREAD[leanfile.sha(S4)]
    leanfile.remember(S4, leanfile.normalise(S4, OUT[leanfile.sha(S4)], theorem="claim_partition_of_unity_s4", statement=C2))
    leanfile.remember(C2, leanfile.normalise(C2, OUT[leanfile.sha(C2)], theorem="claim_partition_of_unity", statement=C2,
                                             stubs={"claim_partition_of_unity_s4"}))
    whole = assemble.assemble([S4], C2)
    assert whole.count("namespace Page") == 1 and whole.index("theorem claim_partition_of_unity_s4 ") < whole.index("theorem claim_partition_of_unity ")
    assert leanfile.known(whole).theorem == "claim_partition_of_unity", "an assembly is a Part too: a node's file joins again"
    leanfile.CACHE.clear()


@pytest.mark.parametrize("kind,head,why", [
    ("variable", "variable (x : ℝ)", "binders"), ("namespace", "namespace Foo", "page's namespace"),
    ("attribute", "attribute [simp] foo", "attribute"),
    ("check", "#check foo", "#check"), ("end", "end Foo", "only the page's namespace and the file's own sections"),
])
def test_what_code_cannot_carry_is_refused_with_a_reason(kind, head, why):
    text = f"import Mathlib\n\nnamespace Page\n\n{head}\n\ntheorem t : True := trivial\n\nend Page\n"
    outline = [{"kind": "namespace", "name": "", "from": [3, 0], "to": [3, 14], "error": False},
               {"kind": kind, "name": "", "from": [5, 0], "to": [5, len(head)], "error": False},
               {"kind": "declaration", "name": "t", "from": [7, 0], "to": [7, 28], "error": False},
               {"kind": "end", "name": "", "from": [9, 0], "to": [9, 8], "error": False}]
    with pytest.raises(leanfile.Refused, match=why):
        leanfile.normalise(text, outline, theorem="t")


def test_a_file_without_its_theorem_or_with_a_parse_error_is_refused():
    text = "import Mathlib\n\nnamespace Page\n\ntheorem u : True := trivial\n\nend Page\n"
    o = [{"kind": "declaration", "name": "u", "from": [5, 0], "to": [5, 28], "error": False}]
    with pytest.raises(leanfile.Refused, match="does not declare t"):
        leanfile.normalise(text, o, theorem="t")
    with pytest.raises(leanfile.Refused, match="could not parse"):
        leanfile.normalise(text, [{**o[0], "error": True}], theorem="u")


def test_a_bare_open_goes_with_each_declaration_after_it_and_options_keep_their_largest_budget():
    text = ("import Mathlib\n\nset_option maxHeartbeats 400000\n\nnamespace Page\n\nopen Real\n\n"
            "lemma a : π > 0 := Real.pi_pos\n\nset_option maxHeartbeats 1000000\n\ntheorem t : True := trivial\n\nend Page\n")
    o = [{"kind": "set_option", "name": "", "from": [3, 0], "to": [3, 31]},
         {"kind": "namespace", "name": "", "from": [5, 0], "to": [5, 14]},
         {"kind": "open", "name": "", "from": [7, 0], "to": [7, 9]},
         {"kind": "lemma", "name": "a", "from": [9, 0], "to": [9, 30]},
         {"kind": "set_option", "name": "", "from": [11, 0], "to": [11, 32]},
         {"kind": "declaration", "name": "t", "from": [13, 0], "to": [13, 28]},
         {"kind": "end", "name": "", "from": [15, 0], "to": [15, 8]}]
    p = leanfile.normalise(text, o, theorem="t")
    assert [d.opens for d in p.decls] == [["Real"], ["Real"]] and p.options == {"maxHeartbeats": "1000000"}
    text2 = leanfile.render_part(p)
    assert "section\nopen Real\nlemma a" in text2 and text2.index("set_option maxHeartbeats 1000000") < text2.index("namespace Page")


def test_two_bare_opens_stay_two_commands():
    """`open Matrix Real` and `open scoped Topology` are not written as one line, `open Matrix Real scoped Topology`,
    which Lean does not parse."""
    p = leanfile.Part("t", [leanfile.Decl("t", "declaration", "theorem t : True := trivial", ["Matrix Real", "scoped Topology"])])
    assert "section\nopen Matrix Real\nopen scoped Topology\ntheorem t" in leanfile.render_part(p)


def test_a_named_section_is_dropped_and_its_opens_end_with_it():
    """A prover's `section helpers` around its lemmas, harmless, is read, not refused."""
    text = ("import Mathlib\n\nnamespace Page\n\nsection helpers\nopen Real\nlemma a : π > 0 := Real.pi_pos\nend helpers\n\n"
            "theorem t : True := trivial\n\nend Page\n")
    o = [{"kind": "namespace", "name": "", "from": [3, 0], "to": [3, 14]},
         {"kind": "section", "name": "", "from": [5, 0], "to": [5, 15]},
         {"kind": "open", "name": "", "from": [6, 0], "to": [6, 9]},
         {"kind": "lemma", "name": "a", "from": [7, 0], "to": [7, 30]},
         {"kind": "end", "name": "", "from": [8, 0], "to": [8, 11]},
         {"kind": "declaration", "name": "t", "from": [10, 0], "to": [10, 28]},
         {"kind": "end", "name": "", "from": [12, 0], "to": [12, 8]}]
    p = leanfile.normalise(text, o, theorem="t")
    assert [d.opens for d in p.decls] == [["Real"], []] and "section helpers" in p.dropped


def test_a_module_docstring_is_dropped_as_the_comment_it_is():
    """A `/-! … -/` at the top is dropped, not refused as an unknown command."""
    text = "import Mathlib\n\n/-! notes -/\n\nnamespace Page\n\ntheorem t : True := trivial\n\nend Page\n"
    o = [{"kind": "moduleDoc", "name": "", "from": [3, 0], "to": [3, 12]},
         {"kind": "namespace", "name": "", "from": [5, 0], "to": [5, 14]},
         {"kind": "declaration", "name": "t", "from": [7, 0], "to": [7, 28]},
         {"kind": "end", "name": "", "from": [9, 0], "to": [9, 8]}]
    assert "a module docstring" in leanfile.normalise(text, o, theorem="t").dropped


def test_a_leading_open_in_is_the_declarations_own_open_so_a_part_read_from_its_rendering_is_the_same_part():
    """A model's `open … in` before a declaration is the declaration's own `open`, never part of its text, and `render`
    writes it back so that the Part read again is the same (scripts/public-lean.py checks the round trip over
    Mathlib). A `set_option … in` before it keeps the run in the text, in order."""
    from agents import lean_read
    text = page_lean.page_file([], "open Nat in\n@[simp] lemma a (n : ℕ) : n + 0 = n := by simp\n\n"
                                    "open Nat in\nnotation \"ℕ⁺⁺\" => ℕ+\n\n"
                                    "set_option maxHeartbeats 400000 in\nopen Nat in\ntheorem t : True := trivial")
    p = leanfile.normalise(text, lean_read.cached(text), theorem="t")
    assert [(d.name, d.opens, d.text.split("\n")[0]) for d in p.decls] == [
        ("a", ["Nat"], "@[simp] lemma a (n : ℕ) : n + 0 = n := by simp"),
        ("", ["Nat"], 'notation "ℕ⁺⁺" => ℕ+'),
        ("t", [], "set_option maxHeartbeats 400000 in")]
    again = leanfile.render_part(p)
    p2 = leanfile.normalise(again, lean_read.cached(again), theorem="t")
    assert [(d.name, d.opens, d.text) for d in p2.decls] == [(d.name, d.opens, d.text) for d in p.decls]


def test_a_declaration_after_one_that_ends_in_a_term_keeps_its_open_and_the_file_parses():
    """`open Real` at the top of a model's file is every declaration's `open`. Written back as `open Real in` before each
    one, it stands after a proof that ends in a `calc` step, where Lean reads an `open` as more of that proof, and the file
    no longer parses (scripts/public-lean.py found it over model-written files). A declaration's `open`s are written in
    a `section` of its own, which no proof continues."""
    from agents import lean_read
    text = page_lean.page_file([], "open Real\n\nlemma a (x y : ℝ) (h : x = y) : x = y := by\n  calc x = y := by rw [h]\n\n"
                                    "theorem t : π > 0 := Real.pi_pos")
    assert not any(c.get("error") for c in lean_read.cached(text))
    p = leanfile.normalise(text, lean_read.cached(text), theorem="t")
    again = leanfile.render_part(p)
    assert "section\nopen Real\ntheorem t" in again and "open Real in" not in again
    assert not any(c.get("error") for c in lean_read.cached(again))
    p2 = leanfile.normalise(again, lean_read.cached(again), theorem="t")
    assert [(d.name, d.opens, d.text) for d in p2.decls] == [(d.name, d.opens, d.text) for d in p.decls]
