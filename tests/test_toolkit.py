"""The capable model's toolkit for a cheaper prover (agents/toolkit.py, R-197)."""

import json
import asyncio

import pytest

from agents import assemble, page_lean, toolkit
from agents.schemas import forbidden_tokens

PHI = ("theorem c_tk_phi_sq (φ : ℝ) (h : φ = (1 + Real.sqrt 5) / 2) : φ ^ 2 = φ + 1 := by\n"
       "  subst h; nlinarith [Real.sq_sqrt (show (0:ℝ) ≤ 5 by norm_num), Real.sqrt_nonneg 5]")
MAC = 'macro "c_tk_sqrt5" : tactic => `(tactic| nlinarith [Real.sq_sqrt (show (0:ℝ) ≤ 5 by norm_num), Real.sqrt_nonneg 5])'


def test_only_theorems_and_tactic_macros_named_after_the_row_pass_the_gate():
    mac = toolkit.gate(MAC, "c")[0]
    assert toolkit.gate(PHI, "c")[0]["kind"] == "theorem" and {k: mac[k] for k in ("kind", "name", "lean")} == {"kind": "macro", "name": "c_tk_sqrt5", "lean": MAC}
    assert mac["statement"] == 'macro "c_tk_sqrt5" : tactic'                 # what the prover is told, read by Lean
    refused = {
        'notation "√" => fun _ => (0 : ℝ)': "only theorems and tactic macros",
        'macro_rules | `(tactic| rfl) => `(tactic| sorry)': "only theorems and tactic macros",
        'macro "c_tk_zero" : term => `(0)': "a macro must be a tactic macro",
        'instance : Inhabited ℝ := ⟨0⟩': "only theorems and tactic macros",
        "theorem c_tk_bad : 1 = 1 := by sorry": "no sorry",
        "theorem other_name : 1 = 1 := rfl": "name it c_tk_",
        PHI + "\n\n" + MAC: "exactly one declaration",
    }
    for lean, why in refused.items():
        got, said = toolkit.gate(lean, "c")
        assert got is None and why in said, (lean, said)


def test_the_toolkit_is_not_cut_below_its_ceiling():
    """No bound on entries or length until it is measured how long a toolkit should be; only a
    ceiling far above any toolkit written so far."""
    e = {"kind": "theorem", "name": "c_tk_x", "lean": "x" * 100}
    kept, refused = toolkit.bounded([{**e, "name": f"c_tk_{i}"} for i in range(40)])
    assert len(kept) == 40 and refused == []
    kept, refused = toolkit.bounded([{**e, "lean": "x" * 30000}, {**e, "name": "c_tk_y", "lean": "y" * 30000}])
    assert len(kept) == 2 and refused == []
    kept, refused = toolkit.bounded([{**e, "lean": "x" * toolkit.CEILING_CHARS}, {**e, "name": "c_tk_y", "lean": "y"}])
    assert [k["name"] for k in kept] == ["c_tk_x"] and "ceiling" in refused[0]["why"]


def test_an_entry_that_fails_is_dropped_and_the_rest_kept():
    class K:
        def __init__(self):
            self.n = 0

        async def compile(self, source, names=None, **kw):
            self.n += 1
            if "c_tk_bad" in source:
                line = next(i + 1 for i, l in enumerate(source.splitlines()) if l.startswith("theorem c_tk_bad"))
                return {"messages": [{"severity": "error", "line": line + 1, "text": "linarith failed"}],
                        "axioms": {n: ["propext"] for n in names or []}}
            return {"messages": [], "axioms": {n: ["propext", "Classical.choice"] for n in names or []}}
    entries = [toolkit.gate(PHI, "c")[0], {"kind": "theorem", "name": "c_tk_bad", "lean": "theorem c_tk_bad : 2 = 3 := by\n  linarith"},
               toolkit.gate(MAC, "c")[0]]
    kept, dropped = asyncio.run(toolkit.check(K(), entries, [], "", frozenset({"propext", "Classical.choice", "Quot.sound"})))
    assert [e["name"] for e in kept] == ["c_tk_phi_sq", "c_tk_sqrt5"] and dropped[0]["name"] == "c_tk_bad"
    assert "linarith failed" in dropped[0]["why"]


def test_the_prover_may_use_the_toolkit_above_its_file_and_is_told_it_without_the_proofs():
    entries = [{**toolkit.gate(PHI, "c")[0], "use": "φ² = φ + 1"}, toolkit.gate(MAC, "c")[0]]
    tk = {"entries": entries, "file": toolkit.file_of(entries, [], "noncomputable def c_D0 : ℕ := 3")}
    listing = toolkit.listing(entries)
    assert "`c_tk_phi_sq` (theorem) : (φ : ℝ) (h : φ = (1 + Real.sqrt 5) / 2) : φ ^ 2 = φ + 1 · φ² = φ + 1" in listing
    assert "nlinarith" not in listing.split("c_tk_sqrt5")[0], "no proofs in what the prover is told"
    cand = page_lean.page_file([], "noncomputable def c_D0 : ℕ := 3\n\ntheorem c_s1 (φ : ℝ) (h : φ = (1 + Real.sqrt 5) / 2) :\n"
                                   "    φ ^ 3 = 2 * φ + 1 := by\n  have := c_tk_phi_sq φ h\n  c_tk_sqrt5")
    assert not forbidden_tokens(cand)
    composed, extra, _ = asyncio.run(assemble.with_stubs(None, cand, [toolkit.stub(tk)], cand, "c_s1"))
    stubs = next(v for k, v in extra["modules"].items() if k.endswith(".Stubs"))
    assert "theorem c_tk_phi_sq" in stubs and "theorem c_tk_phi_sq" not in composed, "the toolkit is imported, not pasted"
    assert assemble.name_problems(cand, "c_s1", [toolkit.stub(tk)], {"c_D0"}) is None      # c_D0: the node statement's own
    restated = cand.replace("theorem c_s1", PHI + "\n\ntheorem c_s1")
    assert "do not restate c_tk_phi_sq" in assemble.name_problems(restated, "c_s1", [toolkit.stub(tk)], {"c_D0"})
    top = page_lean.page_file([], "theorem c : True := trivial")
    # each read by Lean as a Part before it is joined, as the row's assembly has them read (`driver.read_glue`): the
    # step's file after the toolkit, whose macro it uses
    from agents import well_formed
    asyncio.run(well_formed.read_parts(None, [well_formed.item(tk["file"], ""), well_formed.item(cand, "c_s1", preludes=[tk["file"]]),
                                              well_formed.item(top, "c")], log=lambda *a: None))
    whole = assemble.assemble([tk["file"], cand], top)
    assert whole.index("c_tk_phi_sq") < whole.index("theorem c_s1") and whole.count("macro \"c_tk_sqrt5\"") == 1


def test_an_entry_that_does_not_fit_a_step_is_left_out_of_that_step_only():
    """A step that words σ₀ its own way: the toolkit's `sigma0_apply` fails above it and is left out there, the rest kept."""
    class K:
        """As the kernel answers when a module the file imports does not build: one error, the module's line in it."""
        async def compile(self, source, names=None, **kw):
            mods = kw.get("modules") or {}
            stubs = next((v for k, v in mods.items() if k.endswith(".Stubs")), "")
            seen = "\n".join([source, *mods.values()])
            if "x * 2" in seen and "theorem c_tk_apply" in stubs:            # this step's σ₀: the toolkit's proof breaks
                line = next(i + 1 for i, l in enumerate(stubs.splitlines()) if l.startswith("theorem c_tk_apply"))
                return {"messages": [{"severity": "error", "line": 0,
                                      "text": f"in the stubs: error: Parts/A/Stubs.lean:{line + 1}:2: unsolved goals"}]}
            return {"messages": [{"severity": "warning", "line": 1, "text": "declaration uses 'sorry'"}]}
    entries = [toolkit.gate(PHI, "c")[0],
               {"kind": "theorem", "name": "c_tk_apply", "lean": "theorem c_tk_apply (x : ℕ) : c_sigma0 x = x + x := by\n  rfl"}]
    tk = {"entries": entries, "file": toolkit.file_of(entries, [], "noncomputable def c_sigma0 (x : ℕ) : ℕ := x + x")}
    mine = page_lean.page_file([], "noncomputable def c_sigma0 (x : ℕ) : ℕ := x + x\n\ntheorem c_s1 : c_sigma0 1 = 2 := by\n  sorry")
    got, out = asyncio.run(toolkit.fit(K(), tk, mine))
    assert [e["name"] for e in got["entries"]] == ["c_tk_phi_sq", "c_tk_apply"] and out == []
    other = mine.replace("x + x", "x * 2")
    got, out = asyncio.run(toolkit.fit(K(), tk, other))
    assert [e["name"] for e in got["entries"]] == ["c_tk_phi_sq"] and out[0]["name"] == "c_tk_apply"
    assert "theorem c_tk_apply" not in got["file"] and "theorem c_tk_phi_sq" in got["file"]


def test_the_metaprogramming_gate_takes_tactics_and_their_helpers_and_refuses_what_bypasses_the_kernel():
    """Some open steps are computations in ℚ(√5); a tactic can do them, a macro cannot. Every proof
    term goes through the kernel; what could change how a statement reads, or run outside the kernel, stays refused."""
    ok = ('open Lean Elab Tactic in\nelab "c_tk_q5" : tactic => do\n  evalTactic (← `(tactic| (ring_nf; norm_num)))\n\n'
          'theorem c_tk_phi : (2 : ℝ) = 2 := rfl')
    e, why = toolkit.gate_meta(ok, "c")
    assert e and e["kind"] == "tactic" and e["name"] == "c_tk_q5", why
    assert toolkit.gate_meta("partial def c_tk_go (n : ℕ) : ℕ := n\n\ntheorem c_tk_x : True := trivial", "c")[0]["kind"] == "theorem"
    refused = {
        'notation "√" => (0 : ℝ)': "not in a toolkit",
        "instance : Inhabited ℝ := ⟨0⟩": "not in a toolkit",
        "set_option maxHeartbeats 0": "not in a toolkit",
        '@[implemented_by c_tk_f] def c_tk_g : ℕ := 0': "implemented_by",
        "unsafe def c_tk_h : ℕ := 0": "unsafe",
        'elab "c_tk_t" : term => pure (Lean.mkNatLit 0)': "tactic category",
        'elab "q5" : tactic => pure ()': "name everything c_tk_",
        "@[instance] theorem c_tk_z : True := trivial": "no attribute",
        "#eval 1": "not in a toolkit",
    }
    for lean, why in refused.items():
        got, said = toolkit.gate_meta(lean, "c")
        assert got is None and why in said, (lean, said)
    assert toolkit.gate(ok, "c")[0] is None, "the workspace's own gate is unchanged"


def test_a_metaprogramming_entrys_helper_theorems_are_listed_and_known_by_name():
    """`tk_M_pow5`, a theorem inside an entry named after its tactic, is not dropped from a sheet as "not in Mathlib",
    and the prover's listing names it, not only the entry."""
    lean = ('theorem c_tk_M_pow5 : (2 : ℕ) ^ 5 = 32 := by norm_num\n\n'
            'open Lean Elab Tactic in\nelab "c_tk_q5" : tactic => do\n  evalTactic (← `(tactic| norm_num))')
    e, _ = toolkit.gate_meta(lean, "c")
    assert e["name"] == "c_tk_q5" and "c_tk_M_pow5" in toolkit.statements([e])
    assert "  - `c_tk_M_pow5` (theorem) : (2 : ℕ) ^ 5 = 32" in toolkit.listing([e]).splitlines()


async def test_a_toolkit_is_sent_back_once_with_what_was_dropped(monkeypatch):
    """The effort bench: high effort lost 8 of 11 entries to one stray backslash, and a toolkit had no send-back as a sheet has."""
    from agents import tools

    calls = []

    async def run(llm, messages, tool_list, **k):
        calls.append(messages)
        good = {"lean": "theorem c_tk_b : True := by\n  trivial", "use": "b"}
        first = {"entries": [{"lean": "theorem c_tk_a : True := by\n  trivial", "use": "a"}, {"name": "x", "lean": 'notation "x" => 0', "use": "refused"}]}
        return {"content": json.dumps(first if len(calls) == 1 else {"entries": [good]}), "cost": 0.1}, None

    async def check(kernel, entries, sections, defs, permitted):
        return entries, []
    monkeypatch.setattr(tools, "run_with_tools", run)
    monkeypatch.setattr(toolkit, "check", check)
    got = await toolkit.write(None, None, {"theorem": "c", "lean": "theorem c : True := by sorry"}, [], tools=[], sections=[], log=lambda *a: None)
    assert len(calls) == 2 and "only theorems" in calls[1][-1]["content"]
    assert [e["name"] for e in got["entries"]] == ["c_tk_a", "c_tk_b"] and got["cost"] == pytest.approx(0.2)


def test_a_toolkit_entry_s_line_is_read_in_both_of_the_kernel_s_forms():
    # the kernel says a stub module's error with its module and line (kernel/service.build_errors); one before that
    # passed lake's own line on
    from agents.toolkit import STUB_LINE
    for text in ("in the stubs (Parts.A.Stubs, line 7): unsolved goals", "in the stubs: error: Parts/A/Stubs.lean:7:2: unsolved goals"):
        m = STUB_LINE.search(text)
        assert int(m.group(1) or m.group(2)) == 7, text
    assert STUB_LINE.search("in the stubs (Parts.A.Defs, line 7): x") is None, "a definition's error is not an entry's"
