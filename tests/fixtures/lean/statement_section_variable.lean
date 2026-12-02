-- A section with a variable (2026-10-16, the review of the namespace fix): the variable is a hypothesis of the theorem
-- that its declaration does not show, so the frozen header, the read-back and the negation leave it out. Refused.
import Mathlib

section

variable (k : ℕ) (hk : 0 < k)

theorem claim_section_variable (n : ℕ) : n < n + k := by
  sorry

end
