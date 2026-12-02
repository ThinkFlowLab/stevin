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

open MeasureTheory in
lemma claim_partition_of_unity_s4_preimage_Ico (n : ℤ) :
    (fun t : ℝ => t + -(n : ℝ)) ⁻¹' Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1) = Set.Ico (0 : ℝ) 1 := by
  ext t
  simp only [Set.mem_preimage, Set.mem_Ico]
  constructor <;> intro h <;> constructor <;> linarith

open MeasureTheory in
lemma claim_partition_of_unity_s4_disjoint_Ico :
    Pairwise (Function.onFun Disjoint fun n : ℤ => Set.Ico (n : ℝ) (n + 1)) := by
  intro i j hij
  rw [Function.onFun, Set.disjoint_left]
  intro x ⟨hi1, hi2⟩ ⟨hj1, hj2⟩
  apply hij
  have h1 : (i : ℝ) < (j : ℝ) + 1 := lt_of_le_of_lt hi1 hj2
  have h2 : (j : ℝ) < (i : ℝ) + 1 := lt_of_le_of_lt hj1 hi2
  have h1' : i < j + 1 := by exact_mod_cast h1
  have h2' : j < i + 1 := by exact_mod_cast h2
  omega

open MeasureTheory in
lemma claim_partition_of_unity_s4_shift_setIntegral (φ : ℝ → ℝ) (n : ℤ) :
    (∫ t in Set.Ico (0 : ℝ) 1, φ (t - (n : ℝ))) =
      ∫ u in Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1), φ u := by
  have hmp : MeasurePreserving (fun t : ℝ => t + -(n : ℝ)) volume volume :=
    measurePreserving_add_right volume (-(n : ℝ))
  have hemb : MeasurableEmbedding (fun t : ℝ => t + -(n : ℝ)) :=
    (MeasurableEquiv.addRight (-(n : ℝ))).measurableEmbedding
  have h := hmp.setIntegral_preimage_emb hemb φ (Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1))
  rw [claim_partition_of_unity_s4_preimage_Ico] at h
  simpa [sub_eq_add_neg] using h

open MeasureTheory in
lemma claim_partition_of_unity_s4_shift_setLIntegral (φ : ℝ → ℝ) (n : ℤ) :
    (∫⁻ t in Set.Ico (0 : ℝ) 1, ‖φ (t - (n : ℝ))‖ₑ) =
      ∫⁻ u in Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1), ‖φ u‖ₑ := by
  have hmp : MeasurePreserving (fun t : ℝ => t + -(n : ℝ)) volume volume :=
    measurePreserving_add_right volume (-(n : ℝ))
  have hemb : MeasurableEmbedding (fun t : ℝ => t + -(n : ℝ)) :=
    (MeasurableEquiv.addRight (-(n : ℝ))).measurableEmbedding
  have h := hmp.setLIntegral_comp_preimage_emb hemb (fun u => ‖φ u‖ₑ) (Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1))
  rw [claim_partition_of_unity_s4_preimage_Ico] at h
  simpa [sub_eq_add_neg] using h

namespace Page

open MeasureTheory in
theorem claim_partition_of_unity_s4 (φ : ℝ → ℝ) (h1 : IsOrthogonalScalingFunction φ) :
    (∫ t in Set.Ico (0 : ℝ) 1, ∑' n : ℤ, φ (t - (n : ℝ))) = 1 := by
  have hsum : (∑' n : ℤ, ∫⁻ t in Set.Ico (0 : ℝ) 1, ‖φ (t - (n : ℝ))‖ₑ) ≠ ⊤ := by
    have hr : ∀ n : ℤ, (∫⁻ t in Set.Ico (0 : ℝ) 1, ‖φ (t - (n : ℝ))‖ₑ) =
        ∫⁻ u in Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1), ‖φ u‖ₑ :=
      fun n => claim_partition_of_unity_s4_shift_setLIntegral φ n
    simp only [hr]
    have hneg := (Equiv.neg ℤ).tsum_eq
      (fun n : ℤ => ∫⁻ u in Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1), ‖φ u‖ₑ)
    simp only [Equiv.neg_apply, Int.cast_neg, neg_neg] at hneg
    rw [← hneg]
    rw [← MeasureTheory.lintegral_iUnion (fun n => measurableSet_Ico)
      claim_partition_of_unity_s4_disjoint_Ico]
    have hu : (⋃ n : ℤ, Set.Ico (n : ℝ) ((n : ℝ) + 1)) = Set.univ := iUnion_Ico_intCast ℝ
    rw [hu, Measure.restrict_univ]
    exact h1.1.2.ne
  have hmeas : ∀ n : ℤ, AEStronglyMeasurable (fun t : ℝ => φ (t - (n : ℝ)))
      (volume.restrict (Set.Ico (0 : ℝ) 1)) := fun n =>
    (h1.1.comp_sub_right (n : ℝ)).aestronglyMeasurable.restrict
  rw [MeasureTheory.integral_tsum hmeas hsum]
  simp only [claim_partition_of_unity_s4_shift_setIntegral φ]
  have hneg := (Equiv.neg ℤ).tsum_eq
    (fun n : ℤ => ∫ u in Set.Ico (-(n : ℝ)) (-(n : ℝ) + 1), φ u)
  simp only [Equiv.neg_apply, Int.cast_neg, neg_neg] at hneg
  rw [← hneg]
  have hdisj := claim_partition_of_unity_s4_disjoint_Ico
  have hI : (∑' n : ℤ, ∫ u in Set.Ico (n : ℝ) ((n : ℝ) + 1), φ u) =
      ∫ u in ⋃ n : ℤ, Set.Ico (n : ℝ) ((n : ℝ) + 1), φ u := by
    rw [MeasureTheory.integral_iUnion (fun n => measurableSet_Ico) hdisj
      h1.1.integrableOn]
  have hu : (⋃ n : ℤ, Set.Ico (n : ℝ) ((n : ℝ) + 1)) = Set.univ := iUnion_Ico_intCast ℝ
  rw [hI, hu, Measure.restrict_univ]
  exact h1.2.1

end Page
