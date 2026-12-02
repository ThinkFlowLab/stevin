"""Slow: the comparison by code against the real kernel, on a recorded tree's own pairs. Rows
adopted after the tree must not be proved again from nothing; each follows from a node the tree had closed, stated
otherwise: s2 says 1/f through a page definition where the node says `(f x)⁻¹`, s4 says
`∀ q : ℚ, 0 < q → …` with one hypothesis more where the node has binders. The bridge unfolds and introduces, and the
kernel decides; a conjunction the node gives only one part of does not follow."""

import json
from pathlib import Path

import pytest

from agents import driver
from kernel.service import load_config, make_app
from server import bearer
from tests.test_assumptions_slow import Kernel
from tests.test_kernel_service import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

PAIRS = json.loads((Path(__file__).parent / "fixtures" / "page29_pairs.json").read_text())


class InspectKernel(Kernel):
    async def compile(self, source, names=None, timeout_s=None, inspect=False, own=False, modules=None, key=None):
        r = await self.client.post("/compile", json={"source": source, "names": names or [], **({"inspect": True} if inspect else {}),
                                                      **({"own": True} if own else {}), **({"modules": modules, "key": key} if modules else {})})
        return await r.json()


@pytest.fixture
async def kernel(aiohttp_client):
    return InspectKernel(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


def fact(name):
    n = PAIRS["nodes"][name]
    return {"key": name, "kind": "node", "ref": name, **n}


async def test_s2_follows_from_the_closed_inv_add_through_the_page_definition(kernel):
    row = PAIRS["rows"]["s2"]
    whole = await driver.bridged(kernel, row["lean"], row["theorem"], fact("inv_add"), ["noncontinuous_cauchy_que_s1"])
    assert whole and "theorem claim_noncontinuous_cauchy_que_answer_inv_add" in whole


async def test_s4_follows_from_the_closed_rat_hom_with_a_hypothesis_more_and_the_forall_form(kernel):
    row = PAIRS["rows"]["s4"]
    whole = await driver.bridged(kernel, row["lean"], row["theorem"], fact("rat_hom"), [])
    assert whole and "theorem claim_noncontinuous_cauchy_que_answer_rat_hom" in whole


async def test_a_conjunction_does_not_follow_from_one_of_its_parts(kernel):
    row = PAIRS["rows"]["s3"]
    assert await driver.bridged(kernel, row["lean"], row["theorem"], fact("strict"), []) is None


async def test_the_type_hash_is_the_same_for_two_wordings_of_one_fact(kernel):
    a = ("import Mathlib\n\nnamespace Page\n\ntheorem a1 (g : ℝ → ℝ) (h : ∀ x > 0, 0 < g x) : ∀ q : ℚ, 0 < q → g q = q * g 1 := by\n"
         "  sorry\n\nend Page\n")
    b = a.replace("a1 (g", "a2 (f").replace("(h : ∀ x > 0, 0 < g x)", "(hpos : ∀ y > 0, 0 < f y)").replace(
        ": ∀ q : ℚ, 0 < q → g q = q * g 1", "(r : ℚ) (hr : 0 < r) : f r = r * f 1")
    ctx = {"kernel": kernel, "log": print}
    ha, hb = await driver.type_hash(ctx, a, "a1"), await driver.type_hash(ctx, b, "a2")
    assert ha and ha == hb
