import Mathlib

namespace Page

-- page definition IsOrthogonalScalingFunction
noncomputable section
/-- An orthogonal scaling function `φ : ℝ → ℝ` in multiresolution analysis is an integrable,
normalized function whose integer translates are orthonormal in `L²(ℝ)`, satisfying a two-scale
dilation equation with a summable scaling filter and a continuous periodization. -/
def IsOrthogonalScalingFunction (φ : ℝ → ℝ) : Prop :=
  MeasureTheory.Integrable φ ∧
  (∫ t : ℝ, φ t) = 1 ∧
  (∀ m n : ℤ, (∫ t : ℝ, φ (t - (m : ℝ)) * φ (t - (n : ℝ))) = if m = n then 1 else 0) ∧
  (∀ t : ℝ, Summable (fun n : ℤ => φ (t - (n : ℝ)))) ∧
  Continuous (fun t : ℝ => ∑' n : ℤ, φ (t - (n : ℝ))) ∧
  ∃ c : ℤ → ℝ, Summable c ∧ ∀ t : ℝ, φ t = ∑' k : ℤ, c k * φ (2 * t - (k : ℝ))
end

-- the statement
open MeasureTheory

theorem claim_partition_of_unity (φ : ℝ → ℝ) (h1 : IsOrthogonalScalingFunction φ) (t : ℝ) :
    (∑' n : ℤ, φ (t - (n : ℝ))) = 1 := by
  rcases h1.2.2.2.2.2 with ⟨c, hc, hφc⟩
  have hs1 := claim_partition_of_unity_s1 φ h1 c hc hφc
  have hs2 := claim_partition_of_unity_s2 c hc hs1
  have hs3 : ∀ s : ℝ, (∑' n : ℤ, φ (s - (n : ℝ))) = ∑' n : ℤ, φ (-(n : ℝ)) :=
    claim_partition_of_unity_s3 φ h1 c hc hφc hs2
  have hs4 := claim_partition_of_unity_s4 φ h1
  rw [hs3 t]
  have h_int : (∫ s in Set.Ico (0 : ℝ) 1, ∑' n : ℤ, φ (s - (n : ℝ))) = ∑' n : ℤ, φ (-(n : ℝ)) := by
    simp_rw [hs3]
    simp [MeasureTheory.integral_const]
  linarith

end Page
