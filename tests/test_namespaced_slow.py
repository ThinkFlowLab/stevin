"""One file with a namespace per part, through the real kernel: two steps whose helpers share names (`aux`, `d`, an
anonymous instance) compile together, each step at `Page` with the type hash it has alone, and the file certifies."""
import time

import pytest

from agents import lean_read, leanfile
from agents.kernel_client import KernelClient
from agents.leanfile import Part
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready
from tests.test_namespaced import ROW, S1, S2, TK

pytestmark = pytest.mark.slow


class Client(KernelClient):
    """The kernel client against the test's own kernel service."""
    def __init__(self, c):
        self.c, self.url = c, ""

    async def _post(self, path, body):
        r = await self.c.post(path, json=body)
        return r.status, (await r.json()) if r.content_type == "application/json" else await r.text()

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


async def test_a_namespaced_file_compiles_keeps_each_step_s_hash_and_certifies(aiohttp_client):
    k = Client(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))
    parts = [Part("", TK), Part("c_s1", S1), Part("c_s2", S2), Part("c", ROW)]
    await lean_read.outlines(k, [d.text for p in parts for d in p.decls], log=lambda *_: None)
    text, _, inside = leanfile.render_namespaced(parts, {"c_s1", "c_s2", "c"}, lean_read.cached)
    c = await k.compile(text, ["c", "c_s1", "c_s2"], inspect=True)
    assert not [m for m in c["messages"] if m["severity"] == "error"], c["messages"]
    found = c["inspect"]
    assert {"c", "c_s1", "c_s2"} <= set(found) and not (inside & set(found)), "the helpers stay in their namespaces"
    for p, name in ((Part("c_s1", S1), "c_s1"), (Part("c_s2", S2), "c_s2")):
        alone = leanfile.render(p.scope, p.decls, p.options)
        h = (await k.compile(alone, [name], inspect=True))["inspect"][name]["typeHash"]
        assert h == found[name]["typeHash"], name
    tag = f"Ns{int(time.time() * 1000) % 10**8}"
    stmt = "import Mathlib\n\nnamespace Page\n\ntheorem c : (1 : ℕ) + 1 = 2 ∧ (2 : ℕ) + 2 = 4 := by\n  sorry\n\nend Page\n"
    status, _ = await k.add_challenge(tag, stmt)
    assert status in (200, 201), status
    cert = await k.certify(tag, text, ["c"], challenge=stmt)
    assert cert["accepted"], cert.get("failure")
