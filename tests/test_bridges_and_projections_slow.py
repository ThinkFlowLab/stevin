"""Slow: the joins of tests/test_bridges_and_projections.py compiled by the real kernel. A residue's proof and each
leaf's projection from it, read by Lean as Parts and joined, prove the leaf with nothing but the permitted axioms, in one
namespace (`tree.solution`) and with a namespace per part (the row's assembly, `well_formed.put_together` over
`tree.leaves`); a closed node's proof and the bridge to an adopted step stated otherwise prove the step (`on_closed`),
through a page definition too; a bridge that does not follow is refused by the kernel, not hidden by the join."""

import pytest

from agents import assemble, driver, leanfile, page_lean, search, tree, well_formed
from kernel.service import load_config, make_app
from server import bearer
from tests.test_assumptions_slow import Kernel
from tests.test_bridges_and_projections import DEF, LEAVES, NODE, NODE_SOL, PROOF, RESIDUE, ROW, leaf
from tests.test_kernel_service import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


@pytest.fixture
async def kernel(aiohttp_client):
    return Kernel(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


async def read(kernel, *items) -> None:
    await well_formed.read_parts(kernel, [well_formed.item(t, th, st) for t, th, st in items], log=print)


async def proves(kernel, whole: str, theorem: str) -> bool:
    c = await kernel.compile(whole, [theorem])
    errors = [m["text"] for m in c.get("messages") or [] if m.get("severity") == "error"]
    ax = (c.get("axioms") or {}).get(theorem)
    print(errors[:3])
    return not errors and ax is not None and set(ax) <= search.PERMITTED


async def test_the_residue_s_proof_itself_compiles(kernel):
    assert await proves(kernel, PROOF, "c_residue")


async def test_each_leaf_is_proved_by_its_projection_joined_with_the_residue_s_proof(kernel):
    projections = [tree.projection_of(leaf(k)) for k in range(3)]
    await read(kernel, (PROOF, "c_residue", RESIDUE), *((p, l["theorem"], l["lean"]) for p, l in zip(projections, LEAVES)))
    for k, l in enumerate(LEAVES):
        whole = tree.solution(l["node"], {l["node"]: leaf(k)}, {"c-res": PROOF})
        assert await proves(kernel, whole, l["theorem"]), whole


async def test_the_row_s_assembly_of_the_leaves_with_a_namespace_each_compiles(kernel):
    """As `assembled_certificate` writes a row resting on the three leaves: the residue's proof once, each projection,
    and the row's proof from the leaves."""
    projections = [tree.projection_of(leaf(k)) for k in range(3)]
    row_st = page_lean.page_file([DEF], "theorem c_row : (3 : ℕ) ∣ 3 ∧ c_f 2 = 3 := by\n  sorry")
    row = row_st.replace("  sorry", "  exact ⟨c_s1 3 (by norm_num), c_s3 2⟩")
    await read(kernel, (PROOF, "c_residue", RESIDUE), *((p, l["theorem"], l["lean"]) for p, l in zip(projections, LEAVES)))
    await well_formed.read_parts(kernel, [well_formed.item(row, "c_row", row_st, stubs={"c_s1", "c_s2", "c_s3"})], log=print)
    nodes = {l["node"]: leaf(k) for k, l in enumerate(LEAVES)}
    files = [f for l in LEAVES for f in tree.leaves(l["node"], nodes, {"c-res": [PROOF]})]
    together = await well_formed.put_together(kernel, [*files, row], {"c_s1", "c_s2", "c_s3", "c_f", "c_row"}, log=print)
    assert together, "the row's assembly written with a namespace per part"
    assert await proves(kernel, together[0], "c_row"), together[0]
    # the same Parts in one namespace, as when the writer refuses (R-256)
    joined = assemble.assemble(files, row)
    assert await proves(kernel, joined, "c_row"), joined


async def test_a_closed_node_s_proof_and_its_bridge_prove_the_adopted_step(kernel):
    await search.lean_read.outlines(kernel, [ROW], log=print)
    bridge = tree.bridge_file(ROW, "claim_parent_s2", "claim_parent_x")
    await read(kernel, (NODE_SOL, "claim_parent_x", NODE), (bridge, "claim_parent_s2", ROW))
    whole = assemble.assemble([NODE_SOL], bridge)
    assert leanfile.known(whole).theorem == "claim_parent_s2"
    assert await proves(kernel, whole, "claim_parent_s2"), whole


async def test_a_proved_fact_is_reused_through_a_page_definition(kernel):
    row = page_lean.page_file([DEF], "theorem c_row (n : ℕ) (hn : 0 < n) : c_f n = n + 1 := by\n  sorry")
    fact_st = page_lean.page_file([DEF], "theorem c_fact : ∀ n : ℕ, c_f n = n + 1 := by\n  sorry")
    fact = {"theorem": "c_fact", "lean": fact_st, "solution": fact_st.replace("  sorry", "  intro n\n  rfl")}
    whole = await driver.bridged(kernel, row, "c_row", fact, ["c_f"])
    assert whole and whole.count("def c_f") == 1


async def test_a_bridge_that_does_not_follow_is_refused_by_the_kernel_not_by_the_join(kernel):
    row = page_lean.page_file([], "theorem c_row (p : ℕ) : p + 1 ∣ p ^ 2 := by\n  sorry")       # false at p = 1
    fact = {"theorem": "claim_parent_x", "lean": NODE, "solution": NODE_SOL}
    assert await driver.bridged(kernel, row, "c_row", fact, []) is None
    # joined all the same: the two files are Parts, and the kernel says no
    bridge = tree.bridge_file(row, "c_row", "claim_parent_x")
    assert leanfile.known(bridge) and not await proves(kernel, assemble.assemble([NODE_SOL], bridge), "c_row")


TK3 = page_lean.page_file([], "theorem claim_p_tk_mod3 (p : ℕ) (h : ¬ 3 ∣ p) : p ^ 2 % 3 = 1 := by\n"
                              "  have hm : p % 3 = 1 ∨ p % 3 = 2 := by omega\n"
                              "  rcases hm with h1 | h1 <;> simp [pow_two, Nat.mul_mod, h1]")
S3 = page_lean.page_file([], "theorem claim_p_s3 (p : ℕ) (h : ¬ 3 ∣ p) : p ^ 2 % 3 = 1 := by\n  sorry")
S3_SOL = page_lean.page_file([], "theorem claim_p_s3 (p : ℕ) (h : ¬ 3 ∣ p) : p ^ 2 % 3 = 1 := by\n  apply claim_p_tk_mod3 p h")
ROW3 = page_lean.page_file([], "theorem claim_square_mod_three : ∀ p : ℕ, ¬ (3 ∣ p) → (p ^ 2) % 3 = 1 := by\n  sorry")


async def test_a_closed_step_that_uses_its_plan_s_toolkit_proves_a_row_stated_otherwise_with_the_toolkit(kernel):
    # a step whose proof is one line of its plan's toolkit, and a row that states it with ∀ and →
    fact = {"theorem": "claim_p_s3", "lean": S3, "solution": S3_SOL}
    assert await driver.bridged(kernel, ROW3, "claim_square_mod_three", fact, []) is None      # alone, the lemma is unknown
    whole = await driver.bridged(kernel, ROW3, "claim_square_mod_three", {**fact, "toolkit": [TK3], "preludes": [TK3]}, [])
    assert whole and await proves(kernel, whole, "claim_square_mod_three")
