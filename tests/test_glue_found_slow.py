"""Glue failures found live, judged by the real kernel (tests/fixtures/glue/found/, as every exploit route is a fixture).

A step's file that uses its plan's toolkit or a proved row compiles in the search, and its acceptance
(`well_formed.accept`) must not refuse its own rendering for an unknown identifier: the stubs, pasted as text before the
first theorem at section depth 0, land after the rendered Part's theorem, which sits inside `noncomputable section …
end`. Two shapes; one fixture of each shape on each Lean, three in all. Each must come out a Part.

An assembly (`expect: assembly`): every step proved and the assembly refused because a step stated again kept its old
statement's type hash. The assembled file declares the step with the hash of the statement it was stated again to, which
the step now takes, and not with the stale one."""
import json
from pathlib import Path

import pytest

from agents import well_formed
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

FOUND = Path(__file__).parent / "fixtures" / "glue" / "found"
ALL = sorted(FOUND.glob("*.json"))
CASES = [p for p in ALL if json.loads(p.read_text()).get("expect") == "part"]
ASSEMBLIES = [p for p in ALL if json.loads(p.read_text()).get("expect") == "assembly"]


class Client:
    def __init__(self, c):
        self.c = c

    async def compile(self, source, names=(), timeout_s=None, inspect=False, modules=None, key=None, own=False):
        r = await self.c.post("/compile", json={"source": source, "names": list(names), "inspect": inspect, "own": own,
                                                **({"modules": modules, "key": key} if modules else {})})
        assert r.status == 200
        return await r.json()


@pytest.fixture
async def kernel(aiohttp_client):
    return Client(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


@pytest.mark.parametrize("path", CASES, ids=[p.stem for p in CASES])
async def test_a_found_case_is_accepted_as_a_part(kernel, path):
    case = json.loads(path.read_text())
    logs = []
    part, text, why = await well_formed.accept(kernel, case["file"], {"lean": case["statement"], "theorem": case["theorem"]},
                                               case["theorem"], stubs=case["stubs"], log=logs.append)
    assert why is None and part is not None, (case["found"], why, logs)


@pytest.mark.parametrize("path", ASSEMBLIES, ids=[p.stem for p in ASSEMBLIES])
async def test_a_found_assembly_passes_with_the_restated_step_s_own_hash(kernel, path):
    from agents import assemble
    case = json.loads(path.read_text())
    step = case["step"]
    whole = await kernel.compile(case["file"], [case["theorem"], step], inspect=True)
    assert not [m for m in whole["messages"] if m["severity"] == "error"], case["found"]
    restated = await kernel.compile(case["restated"], [step], inspect=True)
    own = restated["inspect"][step]["typeHash"]
    assert own != case["staleHash"], "the restatement states something else than the planner's lemma"
    assert assemble.postcondition(whole["inspect"], {case["theorem"]: None, step: own}) is None
    assert "type hash changed" in assemble.postcondition(whole["inspect"], {case["theorem"]: None, step: case["staleHash"]})
