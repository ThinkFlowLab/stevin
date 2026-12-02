import Mathlib

-- Test-only challenge: it carries a helper definition so that exploit route 3 (rewriting the
-- task's helper def to False) can be exercised. The real pipeline forbids preamble
-- declarations beyond Mathlib (R-12); this file exists to prove the check catches them.

def InArc (t : ℝ) : Prop := 1/3 < Int.fract t ∧ Int.fract t < 2/3

theorem arc_sumfree' (x y : ℝ) (hx : InArc x) (hy : InArc y) : ¬ InArc (x + y) := by
  sorry
