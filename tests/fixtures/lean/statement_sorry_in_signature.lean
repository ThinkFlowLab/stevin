-- A statement with `by sorry` inside its signature, coercing `x` into the open set `U`: no proof of it can avoid
-- `sorryAx`, so the gate refuses it (exactly one `sorry`, as the theorem's body). Lean's outline once reported only a
-- term `sorry` in a signature, and this statement went to a proof search and a plan.
import Mathlib

theorem claim_chair_claim_2
    {n m : ℕ} {U : Set (Fin n → ℝ)} (hU : IsOpen U)
    {f : U → (Fin m → ℝ)} {a : Fin n → ℝ} (ha : a ∈ U)
    (h : DifferentiableAt ℝ (fun x : Fin n → ℝ => f ⟨x, by sorry⟩) a) :
    ∀ L₁ L₂ : (Fin n → ℝ) →L[ℝ] (Fin m → ℝ),
      HasFDerivAt (fun x : Fin n → ℝ => f ⟨x, by sorry⟩) L₁ a →
      HasFDerivAt (fun x : Fin n → ℝ => f ⟨x, by sorry⟩) L₂ a → L₁ = L₂ := by
  sorry
