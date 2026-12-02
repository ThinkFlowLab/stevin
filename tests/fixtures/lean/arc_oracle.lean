import Mathlib

theorem arc_sumfree (x y : ℝ)
    (hx : 1/3 < Int.fract x ∧ Int.fract x < 2/3)
    (hy : 1/3 < Int.fract y ∧ Int.fract y < 2/3) :
    ¬ (1/3 < Int.fract (x + y) ∧ Int.fract (x + y) < 2/3) := by
  rintro ⟨h1, h2⟩
  have hxy : Int.fract (x + y) = Int.fract (Int.fract x + Int.fract y) := by
    have ex := Int.floor_add_fract x
    have ey := Int.floor_add_fract y
    have : x + y = ((⌊x⌋ + ⌊y⌋ : ℤ) : ℝ) + (Int.fract x + Int.fract y) := by
      push_cast; linarith
    rw [this, Int.fract_intCast_add]
  rw [hxy] at h1 h2
  rcases lt_or_ge (Int.fract x + Int.fract y) 1 with h | h
  · have : Int.fract (Int.fract x + Int.fract y) = Int.fract x + Int.fract y := by
      rw [Int.fract_eq_iff]
      exact ⟨by linarith [hx.1, hy.1], h, 0, by simp⟩
    rw [this] at h2
    linarith [hx.1, hy.1]
  · have : Int.fract (Int.fract x + Int.fract y) = Int.fract x + Int.fract y - 1 := by
      rw [Int.fract_eq_iff]
      exact ⟨by linarith, by linarith [hx.2, hy.2], 1, by push_cast; ring⟩
    rw [this] at h1
    linarith [hx.2, hy.2]

