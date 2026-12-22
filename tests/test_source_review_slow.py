"""Slow: the review of a Lean source against the real kernel (R-290), on a two-file repository of our own making. Lean's
header parser reads `module`, `public import` and `meta import`, and a file whose own commands it does not know; the
assembly a scripted prover writes is compiled, its first file's error reaching it as Lean says it; Lean's outline reads
the statement in the source and in the assembled file alike."""

import pytest

from agents import source_review
from kernel.service import load_config, make_app
from server import bearer
from tests.test_kernel_service import _ready
from tests.test_source_review import Prover, lean, reader

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


class Kernel:
    def __init__(self, client):
        self.client, self.compiled = client, 0

    async def compile(self, source, names=None, timeout_s=None, inspect=False, own=False, **kw):
        self.compiled += 1
        r = await self.client.post("/compile", json={"source": source, "names": names or [], "own": own,
                                                      **({"timeout_s": timeout_s} if timeout_s else {})})
        return await r.json()


@pytest.fixture
async def kernel(aiohttp_client):
    return Kernel(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


REPO = {
    "Fix/Defs.lean": "module\n\npublic import Mathlib.Algebra.Group.Even\n\nnamespace Fix\n\npublic def double (n : ℕ) : ℕ := 2 * n\n\nend Fix\n",
    "Fix/Main.lean": ("module\n\npublic import Fix.Defs\npublic meta import Fix.Problem\n\nnamespace Fix\n\n"
                      "theorem double_even (n : ℕ) : Even (double n) := ⟨n, by unfold double; ring⟩\n\nend Fix\n"),
    "Fix/Problem.lean": "import Lean\n\nsyntax \"problem \" ident : command\n",
}

GOOD = ("namespace Fix\n\ndef double (n : ℕ) : ℕ := 2 * n\n\n"
        "theorem double_even (n : ℕ) : Even (double n) := ⟨n, by unfold double; ring⟩\n\nend Fix")


async def test_lean_reads_the_headers_and_the_closure_is_the_theorems_file_after_what_it_imports(kernel):
    got = await source_review.headers(kernel, [REPO["Fix/Main.lean"], "problem foo\n", REPO["Fix/Problem.lean"]])
    assert got[0] == {"imports": ["Fix.Defs", "Fix.Problem"], "module": True, "error": False}
    assert got[1] == {"imports": [], "module": False, "error": False}, "only the header is parsed"
    assert got[2]["imports"] == ["Lean"]
    order, lines = await source_review.closure(kernel, reader(REPO), "Fix/Main.lean", list(REPO), 3000, single=False)
    assert order[-1] == "Fix/Main.lean" and set(order) == set(REPO) and lines == sum(t.count("\n") for t in REPO.values())


async def test_the_assembly_is_compiled_and_its_statement_is_the_sources_as_lean_reads_both(kernel):
    p = Prover([lean(GOOD.replace("by unfold double; ring", "by unfold double; rfl_nonexistent")), lean(GOOD)])
    files = [(f, REPO[f]) for f in ("Fix/Problem.lean", "Fix/Defs.lean", "Fix/Main.lean")]
    got = await source_review.assemble(p, kernel, "Fix.double_even", files, theirs="leanprover/lean4:v4.35.0", ours="leanprover/lean4:v4.35.0",
                                       mathlib=None, max_turns=4, max_dollars=1.0, timeout_s=300, log=lambda *_: None)
    assert got["turns"] == 2 and got["decl"] == "Fix.double_even" and not got["sorry"]
    assert set(got["axioms"]) <= {"propext", "Classical.choice", "Quot.sound"}
    assert "unknown tactic" in p.asked[1][1][-1], "Lean's error on the first file reached the prover"
    theirs, ours = await source_review.statements(kernel, [REPO["Fix/Main.lean"], got["file"]], "Fix.double_even")
    assert theirs == ours == "(n : ℕ) : Even (double n)"
    assert source_review.same(theirs, ours) is True
