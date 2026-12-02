import Mathlib

/-- The open arc (1/3, 2/3) of ℝ/ℤ is sum-free: the sum of two of its points, taken
modulo 1, lands outside it. Points are given by their fractional part. -/
theorem arc_sumfree (x y : ℝ)
    (hx : 1/3 < Int.fract x ∧ Int.fract x < 2/3)
    (hy : 1/3 < Int.fract y ∧ Int.fract y < 2/3) :
    ¬ (1/3 < Int.fract (x + y) ∧ Int.fract (x + y) < 2/3) := by
  sorry
