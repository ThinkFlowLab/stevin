"""The computed proof's ladder (agents/close_search.py, R-271) on the real Lean: skeletons a model would write, for
statements of the kinds the route is for (an ODE in its ↔ form, derivatives, integrals by an antiderivative, sums by
induction, identities, inequalities), each closed by code's ladder alone, every step."""
import asyncio

import pytest

from agents import close_search as cs
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

ODE_IFF = """  constructor
  · intro h
    have hd : ∀ x, HasDerivAt (fun y => f y * Real.exp (-(k * y))) 0 x := by
      intro x
      sorry
    refine ⟨f 0, fun x => ?_⟩
    have hc : f x * Real.exp (-(k * x)) = f 0 * Real.exp (-(k * 0)) :=
      is_const_of_deriv_eq_zero (fun y => (hd y).differentiableAt) (fun y => (hd y).deriv) x 0
    have he : Real.exp (-(k * x)) * Real.exp (k * x) = 1 := by
      rw [← Real.exp_add]; sorry
    calc f x = f x * Real.exp (-(k * x)) * Real.exp (k * x) := by rw [mul_assoc, he, mul_one]
      _ = f 0 * Real.exp (k * x) := by rw [hc]; sorry
  · rintro ⟨C, hC⟩ x
    have : f = fun y => C * Real.exp (k * y) := funext hC
    subst this
    sorry
"""
FTC = """  rw [intervalIntegral.integral_eq_sub_of_hasDerivAt (f := fun x => {F})]
  · sorry
  · intro x _
    sorry
  · sorry
"""
INDUCTION = """  induction n with
  | zero => sorry
  | succ m ih =>
    rw [Finset.sum_range_succ, ih]
    sorry
"""
BENCH = [
    ("ode_iff", "(k : ℝ) (f : ℝ → ℝ) :\n    (∀ x : ℝ, HasDerivAt f (k * f x) x) ↔ ∃ C : ℝ, ∀ x : ℝ, f x = C * Real.exp (k * x)", ODE_IFF),
    ("ode_solves", "(C k : ℝ) (x : ℝ) :\n    HasDerivAt (fun y => C * Real.exp (k * y)) (k * (C * Real.exp (k * x))) x", "  sorry\n"),
    ("deriv_poly_exp", "(x : ℝ) :\n    HasDerivAt (fun y => (y ^ 2 - 2 * y + 2) * Real.exp y) (x ^ 2 * Real.exp x) x", "  sorry\n"),
    ("integral_sq", "(y : ℝ) :\n    ∫ x in (0 : ℝ)..y, x ^ 2 = y ^ 3 / 3", FTC.format(F="x ^ 3 / 3")),
    ("integral_x_exp", "(y : ℝ) :\n    ∫ x in (0 : ℝ)..y, x * Real.exp x = (y - 1) * Real.exp y + 1", FTC.format(F="(x - 1) * Real.exp x")),
    ("sum_id", "(n : ℕ) :\n    ∑ i ∈ Finset.range (n + 1), (i : ℚ) = n * (n + 1) / 2", INDUCTION),
    ("sum_sq", "(n : ℕ) :\n    ∑ i ∈ Finset.range (n + 1), (i : ℚ) ^ 2 = n * (n + 1) * (2 * n + 1) / 6", INDUCTION),
    ("am_gm2", "(a b : ℝ) :\n    a * b ≤ (a ^ 2 + b ^ 2) / 2", "  sorry\n"),
    ("trig", "(x : ℝ) :\n    Real.sin x ^ 2 + Real.cos x ^ 2 = 1", "  sorry\n"),
    ("quad_roots", "(x : ℝ) :\n    x ^ 2 - 5 * x + 6 = 0 ↔ x = 2 ∨ x = 3",
     "  constructor\n  · intro h\n    have h' : (x - 2) * (x - 3) = 0 := by sorry\n    rcases mul_eq_zero.mp h' with h2 | h3\n"
     "    · left; sorry\n    · right; sorry\n  · rintro (rfl | rfl) <;> sorry\n"),
    ("exp_pos_sum", "(x : ℝ) :\n    0 < Real.exp x + x ^ 2", "  sorry\n"),
    ("frac_identity", "(x : ℝ) (hx : x ≠ 0) (hx1 : x + 1 ≠ 0) :\n    1 / x - 1 / (x + 1) = 1 / (x * (x + 1))", "  sorry\n"),
]


@pytest.fixture
async def kernel(aiohttp_client):
    return await aiohttp_client(make_app(), headers=bearer.headers(load_config()))


async def test_the_ladder_closes_every_step_of_the_bench_and_its_rungs_alone_compile(kernel):
    async def compile(name, source):
        r = await kernel.post("/compile", json={"source": source, "names": [f"t_{name}"]})
        assert r.status == 200, await r.text()
        c = await r.json()
        return c, [m["text"][:200] for m in c.get("messages") or [] if m.get("severity") == "error"]

    async def one(name, statement, body):
        head, extra, n = f"import Mathlib\n\ntheorem t_{name} {statement} := by\n", cs.hints(statement), len(cs.holes(body))
        c, errors = await compile(name, head + cs.fill(body, set(range(n)), extra))
        if errors or not c.get("ok"):
            return name, "ladder", errors
        picked = cs.chosen(c.get("messages") or [], extra)
        if len(picked) != n:
            return name, "rungs not reported", sorted(set(range(n)) - set(picked))
        c, errors = await compile(name, head + cs.fill(body, set(), extra, chosen=picked))
        return name, None if c.get("ok") and not errors else "rungs alone", errors
    got = await asyncio.gather(*(one(*b) for b in BENCH))
    assert [g for g in got if g[1]] == []


# a skeleton of the kind a model writes for the ↔ form, with the step models get wrong: a `rw` whose pattern is not in
# the goal (Lean refuses the skeleton), and two steps the ladder alone cannot close
REFUSED = """  constructor
  · intro h
    refine ⟨f 0, ?_⟩
    have hg : ∀ x : ℝ, HasDerivAt (fun y => f y * Real.exp (-(k * y))) 0 x := by
      intro x
      have hd : HasDerivAt f (k * f x) x := by
        have := (h2 x).hasDerivAt
        rw [h x] at this
        exact this
      have he : HasDerivAt (fun y => Real.exp (-(k * y))) (-(k * Real.exp (-(k * x)))) x := by
        sorry
      have := hd.mul he
      convert this using 1
      sorry
    have hconst : ∀ x : ℝ, f x * Real.exp (-(k * x)) = f 0 := by
      intro x
      sorry
    intro x
    have := hconst x
    calc f x = f x * Real.exp (-(k * x)) * Real.exp (k * x) := by sorry
      _ = f 0 * Real.exp (k * x) := by rw [this]
  · rintro ⟨C, hC⟩
    intro x
    have hd : HasDerivAt (fun y => C * Real.exp (k * y)) (C * (k * Real.exp (k * x))) x := by
      sorry
    have hderiv : deriv (fun y => C * Real.exp (k * y)) x = C * (k * Real.exp (k * x)) := hd.deriv
    rw [hC x]
    rw [← hderiv]
    sorry
"""
ODE = ("import Mathlib\n\ntheorem t_ode (k : ℝ) (f : ℝ → ℝ) (h2 : Differentiable ℝ f) :\n"
       "    (∀ x, deriv f x = k * f x) ↔ ∃ C : ℝ, ∀ x, f x = C * Real.exp (k * x) := by\n  sorry\n")


async def test_a_refused_skeleton_is_mended_by_code_and_closed_with_rungs_written_from_its_hypotheses(kernel):
    from agents import cas_route

    class K:
        async def compile(self, source, names=None, timeout_s=None, **kw):
            r = await kernel.post("/compile", json={"source": source, "names": names or []})
            assert r.status == 200, await r.text()
            return await r.json()

    async def say(_):
        pass
    from agents import lean_read
    await lean_read.outlines(K(), [ODE])           # the statement read by Lean, as the route's caller does
    record: dict = {}
    got = await cas_route.one_skeleton({"route": "skeleton", "proof": REFUSED}, {"lean": ODE, "theorem": "t_ode"}, K(), None,
                                       record, say, lambda *_: None)
    assert not got.get("errors") and got["which"] == set(range(got["n"])), (got.get("errors"), got.get("goals"))
    assert record["stubbed"] and record["aimed"] == 2
    final, _ = cas_route.assemble({"lean": ODE, "theorem": "t_ode"}, cs.fill(got["text"], got["which"], got["extra"], chosen=got["picked"]))
    c = await K().compile(final, ["t_ode"])
    assert c.get("ok") and set(c["axioms"]["t_ode"]) <= {"propext", "Classical.choice", "Quot.sound"}
