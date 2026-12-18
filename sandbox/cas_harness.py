"""The computed proof's harness (agents/cas_route.py, R-271): run in the sandbox, never in the workspace.

The program the sandbox runs is this file followed by one line, `main(<json>)`, whose argument maps each computed hole
of a proof's skeleton to a SymPy fragment a model wrote: `{"c1": "x = symbols('x'); result = integrate(x**2, x)"}`.
Each fragment runs alone, in a namespace with SymPy's names, and must leave `result`; it may leave `check` (an
expression that should simplify to 0, or a bool), which is evidence only (R-7). The answer is one JSON line,
`{"c1": {"lean": "<a Lean 4 term>", "sympy": "<str>", "check": true | false | null}}`, or `{"c1": {"error": ...}}`.

The Lean is for Mathlib over ℝ: `Real.exp`, `Real.log`, `Real.sqrt`, `Real.sin`, `Real.cos`, `Real.pi`, numerals
written as reals, `^` with a natural exponent, `⁻¹` for a negative one. What it cannot write as Lean it refuses.
"""
import json
import signal

import sympy
from sympy.printing.str import StrPrinter

FUNCTIONS = {"exp": "Real.exp", "log": "Real.log", "sin": "Real.sin", "cos": "Real.cos", "tan": "Real.tan",
             "sinh": "Real.sinh", "cosh": "Real.cosh", "atan": "Real.arctan", "asin": "Real.arcsin",
             "acos": "Real.arccos", "Abs": "abs"}


class LeanPrinter(StrPrinter):
    """SymPy's expressions as Lean 4 terms over ℝ."""

    def _print_Function(self, e):
        name = type(e).__name__
        if name not in FUNCTIONS:
            raise ValueError(f"no Lean name for the function {name}")
        return f"{FUNCTIONS[name]} ({', '.join(self._print(a) for a in e.args)})" if len(e.args) == 1 else \
            f"{FUNCTIONS[name]} " + " ".join(f"({self._print(a)})" for a in e.args)

    def _print_Exp1(self, e):
        return "Real.exp 1"

    def _print_Pi(self, e):
        return "Real.pi"

    def _print_Integer(self, e):
        return f"({int(e)} : ℝ)" if e < 0 else str(int(e))

    def _print_Rational(self, e):
        return f"(({e.p} : ℝ) / {e.q})"

    def _print_Float(self, e):
        r = sympy.Rational(str(e))
        return self._print_Rational(r) if r.q != 1 else self._print_Integer(sympy.Integer(r.p))

    def _print_Pow(self, e, rational=False):
        b, x = e.args
        base = self.parenthesize(b, sympy.printing.precedence.PRECEDENCE["Pow"] + 1)
        if x == sympy.Rational(1, 2):
            return f"Real.sqrt ({self._print(b)})"
        if x.is_Integer and x >= 0:
            return f"{base} ^ {int(x)}"
        if x.is_Integer:
            return f"({base} ^ {-int(x)})⁻¹" if x != -1 else f"({self._print(b)})⁻¹"
        if x.is_Rational:
            return f"{base} ^ (({x.p} : ℝ) / {x.q})"
        return f"{base} ^ ({self._print(x)})"

    def _print_Symbol(self, e):
        return e.name

    def _print_Piecewise(self, e):
        raise ValueError("a piecewise result has no single Lean term here")


def lean(expr) -> str:
    return LeanPrinter().doprint(sympy.sympify(expr))


def _timeout(signum, frame):
    raise TimeoutError("the fragment ran past its time")


def run_one(code: str, seconds: int = 20) -> dict:
    space: dict = {}
    exec("from sympy import *", space)          # noqa: S102  (the sandbox is the wall: this is a model's program)
    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(seconds)
    try:
        exec(code, space)                       # noqa: S102
    except Exception as e:                      # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"[:400]}
    finally:
        signal.alarm(0)
    if "result" not in space:
        return {"error": "the fragment left no `result`"}
    out: dict = {"sympy": str(space["result"])[:2000]}
    try:
        out["lean"] = lean(space["result"])
    except Exception as e:                      # noqa: BLE001
        out["error"] = f"not written as Lean: {e}"[:400]
    c = space.get("check")
    if c is None:
        out["check"] = None
    else:
        try:
            out["check"] = bool(c) if isinstance(c, bool) else sympy.simplify(c) == 0
        except Exception:                       # noqa: BLE001
            out["check"] = None
    return out


def main(fragments: dict) -> None:
    print(json.dumps({k: run_one(v) for k, v in fragments.items()}))
