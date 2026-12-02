"""The frozen header read by the real Lean (agents/search.py `theorem_parts`, `restore_header`): a signed statement
whose theorem names its universes (`claim_….{u, v, w}`), which a pattern cannot read as a header,
framed for the planner and compiled; a prover's file that keeps the header in a comment and changes the real one gets
the frozen header back."""
import pytest

from agents import lean_read, planner, search
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready
from tests.test_lean_try_slow import Client

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

T = "claim_axiom_of_choice_mltt"
LEAN = ("import Mathlib\n\nnamespace Page\n\n-- the statement\n"
        f"theorem {T}.{{u, v, w}} (A : Type u) (B : Type v) (R : A → B → Type w)\n"
        "    (h4 : Nonempty ((x : A) → Σ y : B, R x y)) :\n    Nonempty (Σ f : A → B, (x : A) → R x (f x)) := by sorry\n\n"
        "end Page\n")


@pytest.fixture
async def kernel(aiohttp_client):
    return Client(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


async def test_lagranges_statement_is_framed_and_its_skeleton_compiles(kernel):
    await lean_read.outlines(kernel, [LEAN], log=lambda *_: None)
    file, main = planner.skeleton_file({"lean": LEAN, "theorem": T},
                                       "exact h4.elim fun h => ⟨⟨fun x => (h x).1, fun x => (h x).2⟩⟩")
    assert main.startswith(f"theorem {T}.{{u, v, w}}")
    c = await kernel.compile(file, [T])
    assert c["ok"] and c["axioms"][T] == [], c["messages"]


async def test_a_header_kept_in_a_comment_is_no_header(kernel):
    await lean_read.outlines(kernel, [LEAN], log=lambda *_: None)
    cand = LEAN.replace("-- the statement\n", f"-- theorem {T}.{{u, v, w}} (A : Type u) …\n").replace(
        "(h4 : Nonempty", "(bad : False) (h4 : Nonempty").replace("by sorry", "by\n  exact bad.elim")
    fixed, modified = await search.restore_header(kernel, cand, LEAN, T)
    assert modified and "(bad : False) (h4" not in fixed and "exact bad.elim" in fixed
    c = await kernel.compile(fixed, [T])
    assert not c["ok"], "the frozen statement has no `bad` to prove it from"
