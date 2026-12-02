"""agents/context.py's `theorem_part`: a node's statement as a prompt shows it (R-237, a rule on text)."""


def test_a_nodes_theorem_is_shown_from_its_keyword_without_its_sorry_or_the_closing_namespace():
    from agents import page_lean
    from agents.context import theorem_part
    lean = page_lean.page_file([], "noncomputable def D (n : ℕ) : ℕ := n\n\ntheorem t_s1 (n : ℕ) :\n    D n = n := by\n  sorry")
    assert theorem_part(lean) == "theorem t_s1 (n : ℕ) :\n      D n = n"
    assert theorem_part("theorem u : True := sorry") == "theorem u : True"
