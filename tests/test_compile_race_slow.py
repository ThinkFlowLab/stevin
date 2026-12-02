"""Compiles with one key and different stub modules, at once, through the real kernel: each reads its own stubs,
each set of modules built in a project of its own."""
import asyncio

import pytest

from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


async def test_compiles_with_one_key_and_different_stubs_each_read_their_own(aiohttp_client):
    c = await aiohttp_client(make_app(), headers=bearer.headers(load_config()))

    async def one(i: int) -> dict:
        stubs = {"Parts.RaceT.Stubs": f"namespace Page\n\ntheorem race_s : {i} + 0 = {i} := rfl\n\nend Page\n"}
        source = f"import Parts.RaceT.Stubs\n\nnamespace Page\n\ntheorem race_t : {i} + 0 = {i} := race_s\n\nend Page\n"
        r = await c.post("/compile", json={"source": source, "names": ["race_t"], "modules": stubs, "key": "racekey"})
        assert r.status == 200
        return await r.json()
    got = await asyncio.gather(*[one(i) for i in (1, 2, 3, 4) for _ in range(2)])
    errors = [m["text"] for g in got for m in g["messages"] if m["severity"] == "error"]
    assert not errors and all(g["ok"] and "infra" not in g for g in got), errors[:3]
