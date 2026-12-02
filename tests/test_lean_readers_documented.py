"""Every function that reads Lean text by a regular expression says why (R-237): its docstring names the reason
(`R-237`), code's own format (`R-235`), or that it reads Lean's own output or no Lean at all. A new reader without one
fails here, so a string rule on Lean text is always a deviation someone wrote down (doc/spec/4-proof/assembly-and-reuse.md)."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# a pattern that holds Lean syntax
LEAN = re.compile(r"theorem|lemma|namespace|:=|sorry|\bdef\b|open\b|Page|section|\bend\b|import|@\\\[|«|axiom|instance|"
                  r"abbrev|set_option|\bby\b")
REASONS = ("R-237", "R-235", "Lean's own", "not Lean")


def undocumented() -> list[str]:
    out = []
    for f in sorted([*ROOT.glob("agents/*.py"), *ROOT.glob("server/*.py"), *ROOT.glob("kernel/*.py")]):
        src = f.read_text()
        tree = ast.parse(src)
        compiled = {}
        for n in ast.walk(tree):
            if (isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and getattr(n.value.func, "attr", "") == "compile"
                    and n.value.args and isinstance(n.value.args[0], (ast.Constant, ast.JoinedStr))):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        compiled[t.id] = ast.unparse(n.value.args[0])
        for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            body = ast.get_source_segment(src, fn) or ""
            pats = re.findall(r"re\.(?:search|match|sub|findall|finditer|fullmatch|split|compile)\(\s*(r?f?\"[^\"]*\"|r?f?'[^']*')", body)
            pats += [p for name, p in compiled.items()
                     if re.search(rf"\b{name}\.(?:search|match|sub|findall|finditer|fullmatch)\(", body)]
            if any(LEAN.search(p) for p in pats) and not any(r in (ast.get_docstring(fn) or "") for r in REASONS):
                out.append(f"{f.relative_to(ROOT)}:{fn.lineno} {fn.name}")
    return out


def test_every_regex_reader_of_lean_text_says_why():
    assert undocumented() == []
