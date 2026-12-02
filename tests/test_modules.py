"""A turn's stubs as modules, and the Critic's reading of a proof certified as modules before every proof was one file
with a namespace per part (R-252): such certificates stay on record, archived and checked again as modules."""
import json
from pathlib import Path

RECORDED = json.loads((Path(__file__).parent / "fixtures" / "modules-certificate.json").read_text())


def test_the_critic_reads_a_proof_certified_as_modules_part_by_part():
    """The breakdown is asked from the plan's parts in order, each with what it proves and the
    parts it uses, its helpers as Lean's parser listed them; a proof certified as one file is read as before."""
    from agents import critic
    mods, sol, plan = RECORDED["modules"], RECORDED["solutionModule"], RECORDED["structure"]
    body, helpers = critic.structured({"structure": plan, "modules": mods, "solutionModule": sol})
    assert body.index("Part 2: step 1") < body.index("Part 3: step 2") < body.index("Part 4: the row's conditional proof")
    assert "Part 4: the row's conditional proof — proves `main`; uses the plan's toolkit, step 1, step 2." in body
    assert "Part 1: the plan's toolkit — a toolkit" in body and sorted(helpers) == ["aux", "aux_2", "helper_tac"]
    assert critic.structured({"solution": "theorem t : True := trivial"}) is None


def test_a_search_turn_imports_its_definitions_and_stubs_and_keeps_the_provers_line_numbers():
    """The signed definitions and the statement's notions in Defs, the other steps' theorems in
    Stubs (not one the prover's file declares), the prover's body imported into, every line mapped back."""
    from agents import assemble, page_lean
    sec = [{"names": ["f"], "decl": "def f (n : ℕ) : ℕ := n + 1"}]
    s1 = page_lean.page_file(sec, "theorem s1 (n : ℕ) : f n = n + 1 := by\n  sorry")
    s3 = page_lean.page_file(sec, "theorem s3 : f 0 = 1 := by\n  sorry")
    statement = page_lean.page_file(sec, "theorem s2 : f 2 = 3 := by\n  sorry")
    cand = page_lean.page_file(sec, "lemma helper : (2 : ℕ) + 1 = 3 := rfl\n\ntheorem s2 : f 2 = 3 := by\n  simpa using s1 2\n\n"
                                    "theorem s3 : f 0 = 1 := rfl")
    file, mods, lmap = assemble.compose_modules(cand, [{"theorem": "s1", "lean": s1}, {"theorem": "s3", "lean": s3}], statement, "K1")
    assert file.splitlines()[:3] == ["import Mathlib", "import Parts.K1.Defs", "import Parts.K1.Stubs"]
    assert "def f (n : ℕ) : ℕ := n + 1" in mods["Parts.K1.Defs"] and "def f" not in file
    assert "theorem s1" in mods["Parts.K1.Stubs"] and "theorem s3" not in mods["Parts.K1.Stubs"]     # the prover states s3
    i = next(k for k, l in enumerate(file.splitlines()) if l.startswith("theorem s2"))
    assert cand.splitlines()[lmap[i] - 1] == file.splitlines()[i]
    errs = assemble.map_errors([{"line": i + 1, "text": "x"}, {"line": 2, "text": "y"}], lmap)
    assert errs[0]["line"] == lmap[i] and errs[1]["line"] == 0 and "in the stubs" in errs[1]["text"]
    assert assemble.compose_modules("import Mathlib\ntheorem t : True := trivial", [{"theorem": "s1", "lean": s1}],
                                    "import Mathlib\ntheorem t : True := by\n  sorry", "K1") is None   # no page namespace


def test_a_stubs_declaration_outside_its_signed_sections_goes_with_it_into_the_stubs():
    """What a stub's file declares between `namespace Page` and its statement, or after a signed section's `end`, is
    the stub's (as `page_lean.parse` reads its body): taken into Stubs, never dropped with the signed sections."""
    from agents import assemble, page_lean
    sec = [{"names": ["f"], "decl": "def f (n : ℕ) : ℕ := n + 1"}]
    s1 = page_lean.page_file(sec, "theorem s1 (n : ℕ) : P n := by\n  sorry").replace(
        "-- the statement\n", "opaque P : ℕ → Prop\n\n-- the statement\n")
    statement = page_lean.page_file(sec, "theorem s2 : f 2 = 3 := by\n  sorry")
    cand = page_lean.page_file(sec, "theorem s2 : f 2 = 3 := by\n  rfl")
    file, mods, _ = assemble.compose_modules(cand, [{"theorem": "s1", "lean": s1}], statement, "K2")
    assert "opaque P" in mods["Parts.K2.Stubs"] and "theorem s1" in mods["Parts.K2.Stubs"]
    assert "def f" in mods["Parts.K2.Defs"] and "def f" not in mods["Parts.K2.Stubs"] and "def f" not in file
