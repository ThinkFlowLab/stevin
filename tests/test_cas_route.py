"""The computed proof (agents/cas_route.py, agents/close_search.py, R-271) against a scripted model, sandbox and kernel:
the skeleton's holes closed by code's ladder, the values only from the sandbox, the certificate as the only way to
`proved`, a lead for the search when a step stays open, and one attempt per statement."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from agents import cas_route, close_search as cs
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server.store import validate

B = {"board": "t", "page": "1", "t0": 1}
STATEMENT = {"id": "st-1", "claimId": "c1", "name": "CIntV1", "theorem": "claim_int",
             "lean": "import Mathlib\n\ntheorem claim_int (y : ℝ) :\n    ∫ x in (0 : ℝ)..y, x ^ 2 = y ^ 3 / 3 := by\n  sorry\n"}
CLAIM = {"id": "c1", "short": "int", "kind": "claim", "prose": "$\\int_0^y x^2 = y^3/3$", "symbols": {}}
SKELETON = ("rw [intervalIntegral.integral_eq_sub_of_hasDerivAt (f := fun x => ⟪F⟫)]\n"
            "· sorry\n· intro x _\n  sorry\n· sorry")
FRAG = {"F": "x = symbols('x'); result = integrate(x**2, x); check = diff(result, x) - x**2"}


class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = {**B, **ev}
        assert validate(ev) is None, validate(ev)
        self.events.append(ev)
        return ev


class Sandbox:
    """Answers the harness's program as the sandbox would, from canned values by fragment name (`answers`), and keeps
    what it was given. The harness itself runs in the sandbox's own Python (the tests below)."""

    def __init__(self, answers=None):
        self.ran, self.answers = [], answers or {"F": {"sympy": "x**3/3", "lean": "x ^ 3/3", "check": True}}

    async def run(self, code, *, language="python", wall_s=None, files=None):
        self.ran.append(code)
        frags = json.loads(json.loads(re.search(r"main\(json\.loads\((.*)\)\)\s*$", code).group(1)))
        out = {k: self.answers.get(k, {"error": "NameError"}) for k in frags}
        return {"exit": 0, "stdout": json.dumps(out) + "\n", "stderr": ""}


SANDBOX_PY = Path(__file__).resolve().parent.parent / "sandbox" / ".venv" / "bin" / "python"


def harness(*calls: str) -> list:
    """Each expression evaluated after the harness's own text, in the sandbox's Python (where SymPy is)."""
    if not SANDBOX_PY.exists():
        pytest.skip("the sandbox's Python is not installed here (uv sync in sandbox/)")
    code = cas_route.HARNESS.read_text() + "\nprint(json.dumps([" + ", ".join(calls) + "]))\n"
    out = subprocess.run([str(SANDBOX_PY), "-I", "-c", code], capture_output=True, text=True, timeout=120, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


class Kernel:
    """A hole is closed when its ladder holds a rung listed in `closes` for it (by hole number); a `sorry` left is a
    warning; `broken` is an error the skeleton itself has, at that line of the file."""

    def __init__(self, closes=None, certify_ok=True, broken=None):
        self.closes, self.certify_ok, self.broken, self.compiled, self.certified = closes or {}, certify_ok, broken, [], []

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.compiled.append(source)
        msgs, n = [], 0
        for i, line in enumerate(source.splitlines(), 1):
            for m in re.finditer(r"first \|[^\n]*?⟧\"\)(?=\)|$|\n)|\bsorry\b", line):
                if m.group().startswith("first"):
                    won = next((t for t in re.findall(r'\| \((.*?); done; trace "(⟦\d+:\d+⟧)"\)', m.group())
                                if any(r in t[0] for r in self.closes.get(n, ()))), None)
                    msgs.append({"severity": "information", "line": i, "col": m.start(), "text": won[1]} if won else
                                {"severity": "error", "line": i, "col": m.start(), "text": "no rung closed the goal"})
                else:
                    msgs.append({"severity": "warning", "line": i, "col": m.start(), "text": "declaration uses 'sorry'"})
                n += 1
        if self.broken and len(self.compiled) <= 3:
            msgs.append({"severity": "error", "line": self.broken, "col": 0, "text": "unknown identifier 'foo'"})
        ok = not any(m["severity"] == "error" for m in msgs)
        return {"ok": ok and "sorry" not in source, "messages": msgs, "axioms": {names[0]: ["propext"]} if names else {}}

    async def certify(self, name, solution, theorems, challenge=None):
        self.certified.append(solution)
        return {"accepted": self.certify_ok, "steps": [{"name": "build_solution", "ok": self.certify_ok}], "seconds": {},
                "env": {"toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib": "fake"}}


def model(*answers):
    return FakeLLM([{"tag": "computed", "match": "", "once": True, "reply": json.dumps(a)} for a in answers], Ledger(max_turns_per_claim=2))


def test_holes_are_found_outside_comments_and_filled_in_their_place():
    text = "  constructor\n  · sorry -- not this sorry\n  · exact foo \"a sorry\"\n  · exact (foo (by sorry))\n  /- sorry -/\n  have h : 1 = 1 := sorry\n"
    assert len(cs.holes(text)) == 3
    assert [cs.in_tactic(text, a) for a, _ in cs.holes(text)] == [True, True, False]
    filled = cs.fill(text, {0, 2})
    assert filled.count("| (rfl; done; trace") == 2 and '(by first | (rfl; done; trace "⟦2:0⟧")' in filled and "(by sorry)" in filled
    assert "-- not this sorry" in filled and "/- sorry -/" in filled
    assert all(f"({r}; done)" in cs.closer() for r in cs.LADDER)
    assert cs.hole_lines(text, 10) == [12, 14, 16]
    assert cs.failed([{"line": 13}, {"line": 99}], [12, 13, 15], {0, 1, 2}) == {1}


def test_the_harness_writes_lean_and_refuses_what_it_cannot_write():
    got = harness('lean("C1*exp(k*x)")', 'lean("x**3/3")', 'lean("sqrt(x) + 1/(3*x**2)")', 'lean("-2*x + Rational(1, 2)")',
                  'run_one("x = symbols(\'x\'); result = integrate(x**2, x); check = diff(result, x) - x**2")',
                  'run_one("x = symbols(\'x\'); result = besselj(0, x)")', 'run_one("y = 1")')
    assert got[:3] == ["C1*Real.exp (k*x)", "x ^ 3/3", "Real.sqrt (x) + 1/(3*x ^ 2)"]
    assert "((1 : ℝ) / 2)" in got[3]
    assert got[4] == {"sympy": "x**3/3", "lean": "x ^ 3/3", "check": True}
    assert "error" in got[5] and got[6] == {"error": "the fragment left no `result`"}


def rec_rungs(bus):
    return next(e for e in bus.events if e["type"] == "computed")["rungs"]


def test_the_rung_that_closed_each_hole_is_read_from_lean_and_exact_takes_lean_s_term():
    ladder = cs.rungs()
    ring, search = ladder.index("ring"), next(i for i, r in enumerate(ladder) if "exact?" in r)
    msgs = [{"severity": "information", "line": 5, "text": f"⟦0:{ring}⟧"}, {"severity": "information", "line": 7, "text": f"⟦1:{search}⟧"},
            {"severity": "information", "line": 7, "text": "Try this:\n  [apply] exact foo_bar h"},
            {"severity": "warning", "line": 9, "text": "⟦2:0⟧"},
            {"severity": "information", "line": 11, "text": "x : ℝ\n⊢ 0 < x"}, {"severity": "error", "line": 11, "text": "⟦3:open⟧"}]
    assert cs.chosen(msgs) == {0: "ring", 1: "exact foo_bar h"}
    assert cs.goals(msgs, [5, 7, 9, 11], {3}) == {3: "x : ℝ\n⊢ 0 < x"}
    assert cs.closer(hole=3).endswith('| (trace_state; fail "⟦3:open⟧")') and "trace_state" not in cs.closer()
    assert cs.fill("  sorry\n  have h : 1 = 1 := sorry\n", {0, 1}, chosen={0: "ring", 1: "rfl"}) == "  (ring)\n  have h : 1 = 1 := (by (rfl))\n"


async def test_every_step_closed_is_certified_with_no_search_turn():
    bus, kernel, sandbox = Bus(), Kernel(closes={0: ("fun_prop",), 1: ("HasDerivAt.congr_deriv",), 2: ("norm_num",)}), Sandbox()
    llm = model({"route": "skeleton", "proof": SKELETON, "compute": FRAG})
    got = await cas_route.attempt(bus, llm, kernel, sandbox, CLAIM, STATEMENT, log=lambda *_: None)
    assert got["cert"] and got["cert"]["accepted"] and got["cert"]["turns"] == 0 and got["lead"] is None
    assert len(sandbox.ran) == 1 and sandbox.ran[0].startswith(cas_route.HARNESS.read_text())
    final = got["cert"]["solution"]
    assert "fun x => (x ^ 3/3)" in final and "⟪" not in final and "sorry" not in final and "trace" not in final
    assert "  · (fun_prop)\n" in final and "    " + cs.DERIV + "\n" in final and "  · (norm_num)" in final
    assert rec_rungs(bus) == ["fun_prop", cs.DERIV, "norm_num"]
    assert final.startswith("import Mathlib\n\ntheorem claim_int (y : ℝ) :") and kernel.certified == [final]
    rec = bus.events[-1]
    assert rec["type"] == "computed" and rec["closed"] is True and rec["holes"] == 3 and rec["values"] == {"F": "x**3/3"}
    assert cas_route.tried(bus.events, "st-1") and not cas_route.tried(bus.events, "st-2")


async def test_an_open_step_is_the_search_lead_and_nothing_is_certified():
    bus, kernel = Bus(), Kernel(closes={0: ("fun_prop",), 2: ("norm_num",)})
    llm = model({"route": "skeleton", "proof": SKELETON, "compute": FRAG})
    got = await cas_route.attempt(bus, llm, kernel, Sandbox(), CLAIM, STATEMENT, log=lambda *_: None)
    assert got["cert"] is None and kernel.certified == []
    lead = got["lead"]
    assert lead["file"].count("sorry") == 1 and "trace" not in lead["file"]
    assert "· (fun_prop)" in lead["file"] and "· (norm_num)" in lead["file"]
    assert "2 of the 3" in lead["note"] and "x**3/3" in lead["note"]
    assert len(kernel.compiled) == 1                                   # one compile tells closed from open
    assert bus.events[-1]["closed"] is False and bus.events[-1]["open"] == 1


async def test_an_open_step_is_asked_again_with_lean_s_goal_and_the_better_skeleton_kept():
    bus = Bus()
    kernel = Kernel()
    one_open = SKELETON.replace("· sorry\n· intro", "· sorry\n· sorry\n· intro")      # four steps, the second never closes
    kernel.closes = {0: ("fun_prop",), 2: ("HasDerivAt.congr_deriv",), 3: ("norm_num",)}
    llm = model({"route": "skeleton", "proof": one_open, "compute": FRAG}, {"route": "skeleton", "proof": SKELETON, "compute": FRAG})
    real = kernel.compile

    async def compile(source, names=None, **kw):
        c = await real(source, names, **kw)
        for m in c["messages"]:
            if m["severity"] == "error" and m["text"] == "no rung closed the goal":
                c["messages"].append({"severity": "information", "line": m["line"], "text": "y : ℝ\n⊢ IntervalIntegrable f volume 0 y"})
        return c
    kernel.compile = compile
    got = await cas_route.attempt(bus, llm, kernel, Sandbox(), CLAIM, STATEMENT, log=lambda *_: None)
    again = llm.sent[1]["messages"][-1]["content"]
    assert again.startswith(cas_route.OPEN[:30]) and "step 1 (line 3):" in again and "⊢ IntervalIntegrable f volume 0 y" in again
    # the second skeleton leaves its second step open too: the first, with as many closed, is kept as the search's lead
    assert bus.events[-1]["asks"] == 2 and got["lead"] and got["lead"]["file"].count("sorry") == 1
    assert "· sorry\n  · intro" in got["lead"]["file"] and got["lead"]["file"].count("· (fun_prop)") == 1


async def test_no_route_no_value_or_a_refusal_ends_it_without_a_proof():
    for answer, kernel, note in (
            ({"route": "none", "why": "a uniqueness argument"}, Kernel(), "uniqueness"),
            ({"route": "skeleton", "proof": "exact ⟪G⟫", "compute": {"G": "result = undefined_name"}}, Kernel(), "no value for G"),
            ({"route": "skeleton", "proof": "sorry"}, Kernel(closes={0: ("norm_num",)}, certify_ok=False), "refused"),
            ({"route": "skeleton", "proof": "native_decide"}, Kernel(), "native_decide")):
        bus = Bus()
        got = await cas_route.attempt(bus, model(answer), kernel, Sandbox(), CLAIM, STATEMENT, log=lambda *_: None)
        assert got["cert"] is None and got["lead"] is None, answer
        assert bus.events[-1]["type"] == "computed" and note in bus.events[-1]["note"], (answer, bus.events[-1])


async def test_a_skeleton_lean_refuses_is_sent_back_once_with_its_errors():
    bus = Bus()
    kernel = Kernel(closes={0: ("norm_num",)}, broken=5)
    llm = model({"route": "skeleton", "proof": "have h := foo\nsorry"}, {"route": "skeleton", "proof": "sorry"})
    got = await cas_route.attempt(bus, llm, kernel, Sandbox(), CLAIM, STATEMENT, log=lambda *_: None)
    assert "line 1: unknown identifier 'foo'" in llm.sent[1]["messages"][-1]["content"]
    assert got["cert"] is not None or bus.events[-1]["note"]


async def test_without_a_sandbox_the_fragments_never_run():
    bus = Bus()
    llm = model({"route": "skeleton", "proof": SKELETON, "compute": FRAG})
    got = await cas_route.attempt(bus, llm, Kernel(), None, CLAIM, STATEMENT, log=lambda *_: None)
    assert got == {"cert": None, "lead": None} and "no value for F" in bus.events[-1]["note"]
