"""`lean.try` on the real Lean: the declarations it reports are the ones Lean read, whatever a pattern would have made
of them. A universe list on a theorem's name once made the kernel refuse the whole compile (HTTP 400) and a letter
outside ASCII cut a name short; each is reported by its own name."""
import asyncio

import pytest

from agents import lean_tools as lt
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

FILE = """import Mathlib

namespace Page

theorem claim_axiom_of_choice_mltt.{u, v, w} (A : Type u) (B : Type v) (R : A → B → Type w)
    (h4 : Nonempty ((x : A) → Σ y : B, R x y)) :
    Nonempty (Σ f : A → B, (x : A) → R x (f x)) :=
  h4.elim fun h => ⟨⟨fun x => (h x).1, fun x => (h x).2⟩⟩

theorem compl_mem_iUnion_σ (n : ℕ) : n + 0 = n := by
  sorry

open Real in
  theorem indented_pi : π = π := rfl

end Page
"""


class Client:
    def __init__(self, c):
        self.c = c

    async def compile(self, source, names=(), timeout_s=None, **kw):
        r = await self.c.post("/compile", json={"source": source, "names": list(names), **kw})
        assert r.status == 200, await r.text()
        return await r.json()


@pytest.fixture
async def kernel(aiohttp_client):
    return Client(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


async def test_lean_try_reports_the_declarations_lean_read(kernel):
    tools = {t.name: t for t in lt.lean_tools(kernel, log=lambda *_: None)}
    out = (await tools["lean.try"].handler({"source": FILE})).text
    assert "kernel service" not in out and "\nIt compiled" in out, out
    assert "- claim_axiom_of_choice_mltt: complete (axioms: none)" in out, out
    assert "- compl_mem_iUnion_σ: rests on sorry" in out, out
    assert "- indented_pi: complete" in out, out
