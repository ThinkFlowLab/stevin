"""Each snippet elaborated by the real Lean on a small file, and each answer read by its reader (kernel/decls.py,
kernel/outline.py); when all answer, their texts are recorded (tests/snippets_record.py), which the fast suite then
holds them to."""
import pytest

from kernel import outline
from kernel.service import load_config, make_app
from server import bearer
from tests.snippets_record import record
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

FILE = """import Mathlib

namespace Page

open Real

def two : ℕ := 2

theorem claim_t (n : ℕ) : n + 0 = n := by simp

theorem claim_u : two = 2 := rfl

end Page
"""


async def test_every_snippet_answers_in_the_form_its_reader_parses(aiohttp_client):
    client = await aiohttp_client(make_app(), headers=bearer.headers(load_config()))
    r = await client.post("/compile", json={"source": FILE, "names": ["claim_t", "claim_u"], "inspect": True, "own": True})
    assert r.status == 200
    c = await r.json()
    assert c["ok"], c["messages"]
    assert {"claim_t", "claim_u", "two"} <= set(c["inspect"]), "inspect"
    assert c["inspect"]["claim_u"]["uses"] == ["two"] and c["inspect"]["claim_t"]["typeHash"]
    assert c["imported"] == {}, "imported"
    assert {"Page.claim_t", "Page.two"} <= set(c["own"]), "own"
    assert isinstance(c["refs"], list) and c["refs"], "refs"
    r = await client.post("/compile", json={"source": outline.program([FILE]), "names": []})
    got = outline.parse((await r.json())["messages"])
    assert [d.get("name") for d in got[0] if d.get("kind") == "declaration"] == ["two", "claim_t", "claim_u"], "outline"
    record()
