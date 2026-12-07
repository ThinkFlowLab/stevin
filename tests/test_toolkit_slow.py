"""Slow: a plan's toolkit against the real kernel (agents/toolkit.py, R-197). The kind of work a tree
repeats in every step, arithmetic with φ = (1 + √5)/2, as a theorem and a tactic macro checked once; a step's
proof that uses them compiles above them, assembles, and a toolkit that would change the statements is refused first."""

import pytest

from agents import assemble, page_lean as pl, toolkit
from agents.search import PERMITTED
from kernel.service import load_config, make_app
from server import bearer
from tests.test_assumptions_slow import Kernel
from tests.test_kernel_service import _ready
from tests.test_toolkit import MAC, PHI

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


@pytest.fixture
async def kernel(aiohttp_client):
    return Kernel(await aiohttp_client(make_app(), headers=bearer.headers(load_config())))


async def test_a_phi_toolkit_compiles_and_a_step_closes_with_it(kernel):
    entries = [toolkit.gate(PHI, "c")[0], toolkit.gate(MAC, "c")[0],
               {"kind": "theorem", "name": "c_tk_wrong", "lean": "theorem c_tk_wrong : (2 : ℕ) = 3 := by\n  norm_num"}]
    kept, dropped = await toolkit.check(kernel, entries, [], "", frozenset(PERMITTED))
    assert [e["name"] for e in kept] == ["c_tk_phi_sq", "c_tk_sqrt5"] and dropped[0]["name"] == "c_tk_wrong"
    tk = {"entries": kept, "file": toolkit.file_of(kept, [])}
    step = pl.page_file([], "theorem c_s1 (φ : ℝ) (h : φ = (1 + Real.sqrt 5) / 2) : φ ^ 3 = 2 * φ + 1 := by\n"
                            "  have h2 := c_tk_phi_sq φ h\n  nlinarith [h2]")
    composed, extra, _ = await assemble.with_stubs(kernel, step, [toolkit.stub(tk)], step, "c_s1")
    c = await kernel.compile(composed, ["c_s1"], **extra)
    assert not [m for m in c["messages"] if m["severity"] == "error"], c["messages"]
    assert set(c["axioms"]["c_s1"]) <= PERMITTED, "no sorry: the toolkit is proved, not stubbed"
    macro_step = pl.page_file([], "theorem c_s2 : Real.sqrt 5 ^ 2 = 5 := by\n  c_tk_sqrt5")
    composed, extra, _ = await assemble.with_stubs(kernel, macro_step, [toolkit.stub(tk)], macro_step, "c_s2")
    c = await kernel.compile(composed, ["c_s2"], **extra)
    assert not [m for m in c["messages"] if m["severity"] == "error"], c["messages"]
    top = pl.page_file([], "theorem c : (1 : ℕ) = 1 := by\n  rfl")
    # each read by Lean as a Part before it is joined, the step's file after the toolkit whose macro it may use
    from agents import well_formed
    await well_formed.read_parts(kernel, [well_formed.item(tk["file"], ""), well_formed.item(step, "c_s1", preludes=[tk["file"]]),
                                          well_formed.item(top, "c")], log=print)
    whole = assemble.assemble([tk["file"], step], top)
    c = await kernel.compile(whole, ["c", "c_s1"])
    assert not [m for m in c["messages"] if m["severity"] == "error"], c["messages"]


async def test_a_toolkit_on_the_plans_notions_compiles_below_a_steps_own_definitions(kernel):
    """The toolkit's S0 never above the node's own σ₀ and D₀ ("Unknown identifier `…_S0`"). Shaped like a recorded
    tree's nodes: an `open` and a docstring before the definitions; and a step wording σ₀ its own way keeps the rest."""
    defs = "def c_D0 : ℕ := 3\ndef c_sigma0 (x : ℕ) : ℕ := x + c_D0\ndef c_S0 : ℕ := c_sigma0 c_D0"
    entries = [{"kind": "theorem", "name": "c_tk_S0", "lean": "theorem c_tk_S0 : c_S0 = 6 := by\n  decide"},
               {"kind": "theorem", "name": "c_tk_apply", "lean": "theorem c_tk_apply (x : ℕ) : c_sigma0 x = x + 3 := by\n  rfl"}]
    kept, dropped = await toolkit.check(kernel, entries, [], defs, frozenset(PERMITTED))
    assert len(kept) == 2, dropped
    tk = {"entries": kept, "file": toolkit.file_of(kept, [], defs)}
    step = pl.page_file([], "open Nat\n\n/-- D₀ -/\n" + defs + "\n\n/-- the step -/\ntheorem c_s1 : c_S0 = 6 := by\n  exact c_tk_S0")
    composed, extra, _ = await assemble.with_stubs(kernel, step, [toolkit.stub(tk)], step, "c_s1 own")
    c = await kernel.compile(composed, ["c_s1"], **extra)
    assert not [m for m in c["messages"] if m["severity"] == "error"], c["messages"]
    other = pl.page_file([], defs.replace("x + c_D0", "c_D0 + x") + "\n\ntheorem c_s1 : c_S0 = 6 := by\n  sorry")
    got, out = await toolkit.fit(kernel, tk, other)
    assert [e["name"] for e in got["entries"]] == ["c_tk_S0"] and [d["name"] for d in out] == ["c_tk_apply"], out


async def test_what_is_inside_an_entry_is_refused_by_the_compile(kernel):
    """`native_decide` in a proof and a reference to `IO.Process` in a tactic's code pass the gate, which reads the
    top level, and are refused by the compile's axioms and references, which read what is inside."""
    nd = "theorem c_tk_nd : 2 + 2 = 4 := by native_decide"
    io = 'open Lean Elab Tactic in\nelab "c_tk_io" : tactic => do\n  let _ ← IO.Process.output { cmd := "ls" }\n  pure ()'
    from agents import lean_read
    await lean_read.outlines(kernel, [nd, io], log=lambda *_: None)
    entries = [toolkit.gate_meta(nd, "c")[0], toolkit.gate_meta(io, "c")[0], toolkit.gate(PHI, "c")[0]]
    assert all(entries), entries
    kept, dropped = await toolkit.check(kernel, entries, [], "", frozenset(PERMITTED))
    why = {d["name"]: d["why"] for d in dropped}
    assert [e["name"] for e in kept] == ["c_tk_phi_sq"], (kept, dropped)
    assert "native_decide" in why["c_tk_nd"] and "IO.Process" in why["c_tk_io"], why


async def test_a_provers_own_section_sees_the_toolkit(kernel):
    """A prover's file that opens a `noncomputable section` of its own, with helper lemmas in it that use the toolkit,
    and its theorem after the section's `end`: pasted as text, the toolkit landed below those lemmas ("Unknown
    identifier `…_tk_…`"); imported as a module, every line of the file sees it."""
    entries = [toolkit.gate(PHI, "c")[0]]
    kept, _ = await toolkit.check(kernel, entries, [], "", frozenset(PERMITTED))
    tk = {"entries": kept, "file": toolkit.file_of(kept, [])}
    step = pl.page_file([], "noncomputable section\n\ntheorem c_s3_helper (φ : ℝ) (h : φ = (1 + Real.sqrt 5) / 2) :\n"
                            "    φ ^ 2 = φ + 1 := c_tk_phi_sq φ h\n\nend\n\n"
                            "theorem c_s3 (φ : ℝ) (h : φ = (1 + Real.sqrt 5) / 2) : φ ^ 3 = 2 * φ + 1 := by\n"
                            "  have h2 := c_s3_helper φ h\n  nlinarith [h2]")
    composed, extra, _ = await assemble.with_stubs(kernel, step, [toolkit.stub(tk)], step, "c_s3")
    c = await kernel.compile(composed, ["c_s3"], **extra)
    assert not [m for m in c["messages"] if m["severity"] == "error"], c["messages"]
