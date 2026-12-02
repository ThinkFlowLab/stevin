-- Sage's statement of c4 on Algebra/4 (2026-10-16): inside a namespace the theorem is Chair.claim_chair_claim_4,
-- and the kernel looks for claim_chair_claim_4. Refused by the gate (agents/formaliser.scopes).
import Mathlib

namespace Chair

theorem claim_chair_claim_4 (n a : ℤ) (h1 : 1 ≤ n) (h2 : True) :
    Int.gcd a n = 1 ↔ ∃ u : ℤ, Int.ModEq n (a * u) 1 := by
  sorry

end Chair
