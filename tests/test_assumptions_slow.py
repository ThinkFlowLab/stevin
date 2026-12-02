"""Slow: assumption rows against the real kernel (agents/assumptions.py). Lean says which binder is a
hypothesis, and the drift checks are closed or not by Lean's own tactics: `ContDiff ℝ 1 F` is stronger than
`Continuous F`, a step s3 does without `5 < p` and states `p.Prime` as a2 does."""

import pytest

from agents import assumptions as A, page_lean as pl
from kernel.service import load_config, make_app
from server import bearer
from tests.test_assumption_rows import row
from tests.test_kernel_service import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


class Kernel:
    """The kernel service in-process, as agents/kernel_client.KernelClient calls it."""

    def __init__(self, client):
        self.client = client

    async def compile(self, source, names=None, timeout_s=None, inspect=False, own=False, modules=None, key=None):
        r = await self.client.post("/compile", json={"source": source, "names": names or [], "inspect": inspect, "own": own,
                                                      **({"modules": modules, "key": key} if modules else {})})
        return await r.json()


@pytest.fixture
async def kernel(aiohttp_client):
    return Kernel(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


async def test_lean_reads_which_binder_is_a_hypothesis(kernel):
    a1 = row("ca1", "a1", "(a b : ℕ) (ha : 0 < a) (hb : 0 < b)")
    got, why = await A.compile_assumption(kernel, "(p : ℕ) (hp : p.Prime) (hp5 : 5 < p) (hab : b ≤ a)", [a1], [])
    assert why is None
    assert got["vars"] == [{"name": "p", "type": "ℕ"}]
    assert [h["name"] for h in got["hyps"]] == ["hp", "hp5", "hab"] and got["uses"] == ["a", "b"]
    got, why = await A.compile_assumption(kernel, "(p : ℕ) (hp : p.Prime) (hp5 : 5 < q)", [], [])
    assert got is None and "compiler errors" in why


async def test_the_kernel_finds_the_drift(kernel):
    rows = [row("cd1", "a1", "(F G : ℝ → ℝ) (hF : Continuous F) (hG : Continuous G)")]
    lean = pl.page_file([], "theorem claim_div\n    (F G : ℝ → ℝ) (hF : Continuous F) (hG : Continuous G)\n"
                            "    (h1 : ContDiff ℝ 1 F) : F = F := by\n  sorry")
    d = await A.drift(kernel, lean, "claim_div", rows, [], under_rows=rows)
    assert d["items"] == [{"what": "adds", "hyp": "ContDiff ℝ 1 F", "name": "h1", "stronger": ["a1: Continuous F"]}]
    rows = [row("ca2", "a2", "(p : ℕ) (hp : Nat.Prime p) (hp5 : 5 < p)")]
    lean = pl.page_file([], "theorem s3 (p k : ℕ) (h1 : p.Prime) (h3 : k ≤ p - 1) : p ∣ Nat.choose p k := by\n  sorry")
    d = await A.drift(kernel, lean, "s3", rows, [])
    assert [(i["what"], i["hyp"]) for i in d["items"]] == [("restates", "p.Prime"), ("leaves out", "5 < p")]
