"""Slow: the plan compiled as one file against the real kernel (R-194, `planner.plan_file`). The
steps with `sorry`, a notion of the plan's own stated by several of them put once, then the signed claim with the plan's
proof: the graph is checked by the compile, so a step that states the claim again on its own is caught, and the steps
together are checked to give the claim."""

import pytest

from agents import page_lean as pl, planner
from kernel.service import load_config, make_app
from server import bearer
from tests.test_assumptions_slow import Kernel
from tests.test_kernel_service import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


@pytest.fixture
async def kernel(aiohttp_client):
    return Kernel(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


CLAIM = {"theorem": "claim_g", "lean": pl.page_file([], "theorem claim_g (p : ℕ) : p ∣ p ^ 3 := by\n  sorry")}
D = "noncomputable def claim_g_D (p : ℕ) : ℕ := p ^ 2\n"


def step(item, header):
    return {"claimId": item, "ref": item, "theorem": f"claim_g_{item}", "lean": pl.page_file([], D + f"theorem claim_g_{item} {header} := by sorry")}


S1 = step("s1", "(p : ℕ) : p ∣ claim_g_D p")
S2 = step("s2", "(p : ℕ) (h : p ∣ claim_g_D p) : p ∣ p ^ 3")      # uses s1: its conclusion as a hypothesis
S3 = step("s3", "(p : ℕ) : p ∣ p")                                  # nothing uses it


async def test_a_graph_plan_compiles_with_its_shared_notion_once_and_names_the_steps_it_rests_on(kernel):
    got = await planner.plan_file(kernel, CLAIM, [S1, S2, S3], [], "exact claim_g_s2 p (claim_g_s1 p)")
    assert got.get("why") is None, got
    assert got["uses"] == ["s1", "s2"], "s3 is not used: it is not searched"


async def test_a_step_without_the_hypothesis_the_plan_passes_fails_the_compile(kernel):
    s2 = step("s2", "(p : ℕ) : p ∣ p ^ 3")
    got = await planner.plan_file(kernel, CLAIM, [S1, s2], [], "exact claim_g_s2 p (claim_g_s1 p)")
    assert "line" in got["why"]


async def test_a_cycle_cannot_be_put_together(kernel):
    s1 = step("s1", "(p : ℕ) (h : p ∣ p ^ 3) : p ∣ claim_g_D p")
    got = await planner.plan_file(kernel, CLAIM, [s1, S2], [], "exact claim_g_s2 p (claim_g_s1 p (claim_g_s2 p _))")
    assert got.get("why"), got


async def test_a_skeleton_with_sorry_is_refused_and_one_that_needs_no_step_is_a_proof(kernel):
    got = await planner.plan_file(kernel, CLAIM, [S1, S2], [], "exact claim_g_s2 p sorry")
    assert "sorry" in got["why"]
    got = await planner.plan_file(kernel, CLAIM, [S1, S2], [], "exact Dvd.intro (p ^ 2) (by ring)")
    assert "proved" in got


async def test_a_lemma_stated_again_must_still_fit_its_parents_proof(kernel):
    """A step stated again with other hypotheses: a proof that calls the old statement no longer assembles ("Invalid
    field `imp`"), so it is compiled against the new one."""
    lem = lambda body: pl.page_file([], f"theorem claim_g_s1_a {body} := by\n  sorry")
    parent = {"node": "nd-p", "theorem": "claim_g_s1",
              "main": pl.page_file([], "theorem claim_g_s1 (p : ℕ) : p + 0 = p := by\n  exact claim_g_s1_a p")}
    same = [{"node": "nd-a", "theorem": "claim_g_s1_a", "lean": lem("(n : ℕ) : n + 0 = n")}]
    assert await planner.fits_parent(kernel, parent, same) is None
    other = [{"node": "nd-a", "theorem": "claim_g_s1_a", "lean": lem("(n m : ℕ) (h : n = m) : n + 0 = m")}]
    why = await planner.fits_parent(kernel, parent, other)
    assert why and "line" in why, why
