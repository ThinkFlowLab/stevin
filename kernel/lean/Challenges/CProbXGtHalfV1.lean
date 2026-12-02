import Mathlib

theorem claim_prob_x_gt_half (Ω : Type*) [MeasurableSpace Ω] (μ : MeasureTheory.Measure Ω)
    [MeasureTheory.IsProbabilityMeasure μ] (X : Ω → ℝ)
    (hX : MeasureTheory.Measure.map X μ = MeasureTheory.volume.restrict (Set.Icc 0 1)) :
    MeasureTheory.Measure.map X μ (Set.Ioi (1/2 : ℝ)) = 1/2 := by
  sorry
