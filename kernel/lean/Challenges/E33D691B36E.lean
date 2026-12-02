import Mathlib

namespace Page

namespace Old

-- page definition z
noncomputable section
noncomputable def z (c : ℝ) (n : ℕ) : ℝ := (fun w => w ^ 2 + c)^[n] 0
end

end Old

-- page definition z
noncomputable section
noncomputable def z (c : ℝ) (n : ℕ) : ℝ := Nat.rec 0 (fun _ w => w ^ 2 + c) n
end

-- the statement
theorem review_eq_z_f2dcae : @Old.z = @z := by
  sorry

end Page
