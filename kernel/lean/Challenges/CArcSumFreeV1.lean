import Mathlib

theorem claim_arc_sum_free (x y : ℝ) (hx : x ∈ Set.Ioo (1/3 : ℝ) (2/3)) (hy : y ∈ Set.Ioo (1/3 : ℝ) (2/3)) :
    Int.fract (x + y) ∉ Set.Ioo (1/3 : ℝ) (2/3) := by
  sorry
