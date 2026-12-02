import Mathlib

theorem claim_fractional_map (A : Finset ℕ) (θ : ℝ) :
    ∃ f : ℕ → ℝ ⧸ AddSubgroup.zmultiples (1 : ℝ),
      ∀ a ∈ A, f a = (Int.fract ((a : ℝ) * θ) : ℝ) := by
  sorry
