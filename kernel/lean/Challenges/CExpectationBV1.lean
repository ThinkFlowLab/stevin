import Mathlib

theorem claim_expectation_b (A : Finset ℝ) (n : ℕ) (hA : A.card = n) :
    ∫ θ in Set.Icc (0 : ℝ) 1, ((A.filter (fun a => a * θ - ⌊a * θ⌋ ∈ Set.Ioo (1/3 : ℝ) (2/3))).card : ℝ) = n / 3 := by
  sorry
