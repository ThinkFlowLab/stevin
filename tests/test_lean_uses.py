"""What a proof uses, read by Lean, against the real kernel: the shapes a model writes, `.2.2`
among them."""
import pytest

from agents import lean_uses
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_page import _ready

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


class Client:
    def __init__(self, c):
        self.c = c

    async def compile(self, source, names=(), timeout_s=None, inspect=False, own=False, modules=None, key=None):
        r = await self.c.post("/compile", json={"source": source, "names": list(names), "inspect": inspect, "own": own,
                                                **({"modules": modules, "key": key} if modules else {})})
        assert r.status == 200
        return await r.json()


@pytest.fixture
async def kernel(aiohttp_client):
    return Client(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


STUBS = [{"theorem": f"t_s{k}", "lean": f"import Mathlib\n\nnamespace Page\n\n-- the statement\n{lean}\n\nend Page\n"} for k, lean in [
    (2, "theorem t_s2 : True ∧ True ∧ P 2 := by\n  sorry"), (3, "theorem t_s3 : P 3 := by\n  sorry"),
    (4, "theorem t_s4 : P 4 := by\n  sorry"), (5, "theorem t_s5 : P 5 := by\n  sorry"), (6, "theorem t_s6 : P 6 := by\n  sorry"),
    (7, "theorem t_s7 : P 7 := by\n  sorry")]]

PROOF = """import Mathlib

namespace Page

opaque P : ℕ → Prop

-- the statement
theorem t : P 2 ∧ P 3 ∧ P 4 ∧ P 5 ∧ P 6 := by
  have _s : String := "t_s7"     -- t_s7 named in a string and in this comment: not a use
  refine ⟨?_, ?_, ?_, ?_, ?_⟩
  · exact t_s2.2.2
  · simpa using t_s3
  · exact Page.t_s4
  · exact @t_s5
  · exact (t_s6)

end Page
"""


async def test_lean_says_which_steps_a_proof_uses_in_every_shape_a_model_writes(kernel):
    # the stubs need P above them: the proof file declares it, and compose puts the stubs after the imports
    stubs = [{**s, "lean": s["lean"].replace("-- the statement\n", "opaque P : ℕ → Prop\n\n-- the statement\n")} for s in STUBS]
    got = await lean_uses.used(kernel, PROOF.replace("opaque P : ℕ → Prop\n\n", ""), "t", stubs)
    assert [s["theorem"] for s in got] == ["t_s2", "t_s3", "t_s4", "t_s5", "t_s6"]


async def test_a_file_that_does_not_compile_is_never_read_by_text(kernel):
    """A file with errors is read for what elaborated, by Lean's `inspect` (a prover's own mistakes are
    its feedback): never by text, so a name only in a string or a comment is still no use, and a file Lean reports no
    theorem of still raises."""
    got = await lean_uses.used(kernel, PROOF.replace("exact t_s2.2.2", "exact t_s2.2.3"), "t", STUBS)
    assert "t_s7" not in {s["theorem"] for s in got}
    assert {s["theorem"] for s in got} <= {"t_s2", "t_s3", "t_s4", "t_s5", "t_s6"}
    with pytest.raises(lean_uses.LeanUnread):
        await lean_uses.used(kernel, PROOF.replace("theorem t :", "theorem u :"), "t", STUBS)
