-- Calculus/4's signed statement (st-1791981959345-cb7b): a noncomputable section closed by a bare `end`, which
-- changes neither the theorem's name nor its signature. Must keep passing the gate.
import Mathlib

open Matrix

noncomputable section

/-- Points of ℝ³. -/
abbrev Point : Type := Fin 3 → ℝ

/-- Vector fields on ℝ³. -/
abbrev VectorField : Type := Point → Point

/-- Divergence of a vector field: sum of partial derivatives of the components. -/
def div (F : VectorField) : Point → ℝ :=
  fun x => ∑ i, deriv (fun t => F (Function.update x i t) i) (x i)

/-- Curl of a vector field on ℝ³. -/
def curl (F : VectorField) : VectorField :=
  fun x =>
    ![ deriv (fun t => F (Function.update x 1 t) 2) (x 1)
         - deriv (fun t => F (Function.update x 2 t) 1) (x 2),
       deriv (fun t => F (Function.update x 2 t) 0) (x 2)
         - deriv (fun t => F (Function.update x 0 t) 2) (x 0),
       deriv (fun t => F (Function.update x 0 t) 1) (x 0)
         - deriv (fun t => F (Function.update x 1 t) 0) (x 1) ]

theorem claim_div_of_cross_product
    (F G : VectorField)
    (h1 : ContDiff ℝ 1 F)
    (h2 : ContDiff ℝ 1 G) :
    ∀ x : Point,
      div (fun y => crossProduct (F y) (G y)) x
        = dotProduct (G x) (curl F x) - dotProduct (F x) (curl G x) := by
  sorry

end
