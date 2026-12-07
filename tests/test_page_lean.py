"""agents/page_lean.py: a page's namespaced files parsed; put together from their Parts (agents/assemble.py)."""


def _read(*items):
    """Each (text, theorem) read by Lean as a Part, as the driver has them read before it joins them (recorded outlines)."""
    import asyncio
    from agents import well_formed
    asyncio.run(well_formed.read_parts(None, [well_formed.item(t, th) for t, th in items], log=lambda *a: None))


def test_a_helper_before_the_statement_marker_and_a_set_option_before_the_namespace_survive_the_join():
    """A helper between `namespace Page` and "-- the statement" in a file with no definition of its own is kept, and so
    is a `set_option maxHeartbeats` before the namespace, without which the proof times out."""
    from agents import page_lean as pl
    s5 = ("import Mathlib\n\nnamespace Page\n\nlemma c_s5_aux : True := trivial\n\n-- the statement\n"
          "theorem c_s5 : True := c_s5_aux\n\nend Page\n")
    assert "lemma c_s5_aux" in pl.parse(s5)["body"]
    s7 = "import Mathlib\n\nset_option maxHeartbeats 4000000\n\nnamespace Page\n\ntheorem c_s7 : True := trivial\n\nend Page\n"
    from agents import assemble
    _read((s5, "c_s5"), (s7, "c_s7"))
    whole = assemble.assemble([s5], s7)
    assert whole.index("set_option maxHeartbeats 4000000") < whole.index("namespace Page")
    assert whole.index("lemma c_s5_aux") < whole.index("theorem c_s5 ") and whole.count("namespace Page") == 1


from pathlib import Path

GLUE = Path(__file__).parent / "fixtures" / "glue"


def _statement(theorem_header: str, defs: bool = True) -> str:
    from agents import page_lean as pl
    secs = [{"names": ["IsOrthogonalScalingFunction"], "decl": pl.parse((GLUE / "wavelets1-s4-nested.lean").read_text())["sections"][0]["decl"]}] if defs else []
    return pl.page_file(secs, theorem_header + " := by\n  sorry")


def test_a_provers_own_namespace_page_is_dropped_and_said():
    """A prover's second `namespace Page` above its theorem is dropped and said: kept, the theorem would be
    `Page.Page.claim_partition_of_unity_s4`, and the assembled proof would be refused."""
    from agents import page_lean as pl
    s4 = (GLUE / "wavelets1-s4-nested.lean").read_text()
    assert pl.scope_lines(s4) == ["namespace Page"]
    st = _statement("theorem claim_partition_of_unity_s4 (φ : ℝ → ℝ) (h1 : IsOrthogonalScalingFunction φ) :\n"
                    "    (∫ t in Set.Ico (0 : ℝ) 1, ∑' n : ℤ, φ (t - (n : ℝ))) = 1")
    fixed, changed = pl.restore_page(s4, st)
    assert changed and fixed.count("namespace Page") == 1 and fixed.count("end Page") == 1
    assert fixed.rstrip().endswith("end Page") and pl.scope_lines(fixed) == []
    assert "theorem claim_partition_of_unity_s4" in fixed and "lemma claim_partition_of_unity_s4_preimage_Ico" in fixed


def test_the_stored_nested_file_assembles_with_one_namespace():
    """The stored s4 file (seq 519) put together with c2's conditional proof (seq 347), as `assembled_certificate` does: one
    `namespace Page`, so the theorem is `Page.claim_partition_of_unity_s4` and a Prove tap on c2 certifies a new file."""
    from agents import assemble
    s4 = (GLUE / "wavelets1-s4-nested.lean").read_text()
    c2 = (GLUE / "wavelets1-c2-conditional.lean").read_text()
    _read((s4, "claim_partition_of_unity_s4"), (c2, "claim_partition_of_unity"))
    whole = assemble.assemble([s4], c2)
    assert whole.count("namespace Page") == 1 and whole.count("end Page") == 1
    assert whole.index("theorem claim_partition_of_unity_s4 ") < whole.index("theorem claim_partition_of_unity ")


def test_a_page_without_definitions_still_drops_the_provers_scope_lines():
    """`restore_page` left a file alone when the statement had no definition rows, nested namespace and all."""
    from agents import page_lean as pl
    st = _statement("theorem c1_s2 : True", defs=False)
    cand = ("import Mathlib\n\nnamespace Page\n\nlemma c1_s2_aux : True := trivial\n\nnamespace Page\n\n"
            "theorem c1_s2 : True := c1_s2_aux\n\nend Page\n")
    fixed, changed = pl.restore_page(cand, st)
    assert changed and fixed.count("namespace Page") == 1 and pl.scope_lines(fixed) == []
    cand2 = "import Mathlib\n\nnamespace Page\n\ntheorem Page.c1_s2 : True := trivial\n\nend Page\n"
    assert pl.scope_lines(cand2) == ["Page.c1_s2"]
    fixed2, _ = pl.restore_page(cand2, st)
    assert "theorem c1_s2 : True" in fixed2


def test_a_file_that_already_is_well_formed_is_left_as_it_stands():
    from agents import page_lean as pl
    st = _statement("theorem c1_s2 : True", defs=False)
    cand = "import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem c1_s2 : True := trivial\n\nend Page\n"
    assert pl.restore_page(cand, st) == (cand, False)


def test_a_file_code_wrote_without_its_frame_is_its_options_its_definitions_and_its_statement():
    """What a model is shown of a file code wrote: no `import`, `namespace Page`, marker or `end Page`; what the file
    sets above the namespace, the signed definitions' texts (unless left out), then the statement's part. A file from
    before the namespace as it stands."""
    from agents import page_lean as pl
    lean = pl.page_file([{"names": ["c_M"], "decl": "open Real in\ndef c_M : ℝ := π"}], "theorem c_t : 0 < c_M := by\n  sorry")
    lean = lean.replace("namespace Page", "set_option maxHeartbeats 400000\n\nnamespace Page", 1)
    got = pl.unframed(lean)
    assert got == ("set_option maxHeartbeats 400000\n\nopen Real in\ndef c_M : ℝ := π\n\ntheorem c_t : 0 < c_M := by\n  sorry\n")
    assert pl.unframed(lean, definitions=False) == "set_option maxHeartbeats 400000\n\ntheorem c_t : 0 < c_M := by\n  sorry\n"
    old = "import Mathlib\n\ntheorem c_t : True := by\n  sorry\n"
    assert pl.unframed(old) == old
