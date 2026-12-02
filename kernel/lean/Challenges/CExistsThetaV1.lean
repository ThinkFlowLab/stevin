import Mathlib

theorem claim_exists_theta (n : ℕ) (B : ℝ → Finset ℕ) (h : ∀ θ : ℝ, (B θ).card ≤ n) :
    ∃ θ : ℝ, 0 < θ ∧ θ < 1 ∧ n / 3 ≤ (B θ).card := by
  sorry
