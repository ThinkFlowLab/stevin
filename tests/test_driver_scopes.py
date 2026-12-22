"""The driver's loop keeps its state in variables of its own scope, each declared with its type (`asked: set[str] =
set()`), which the jobs and scans nested in it read and change. A nested function that assigns such a name makes it a
local of its own, so every use of the state in that function reads an unbound local instead (UnboundLocalError at
run time, on whatever branch uses it). No nested function may assign one, unless it declares it `nonlocal`."""

import ast
from pathlib import Path

DRIVER = Path(__file__).resolve().parent.parent / "agents" / "driver.py"


def assigned(fn: ast.AST) -> dict[str, int]:
    """The names a function's own body assigns (not its parameters, nor what functions nested in it assign), with the
    line of the first, leaving out those it declares nonlocal or global."""
    out: dict[str, int] = {}
    declared = {name for n in ast.walk(fn) if isinstance(n, (ast.Nonlocal, ast.Global)) for name in n.names}

    def visit(node):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.setdefault(ch.name, ch.lineno)
                continue
            if isinstance(ch, ast.Lambda):
                continue
            if isinstance(ch, ast.Name) and isinstance(ch.ctx, ast.Store):
                out.setdefault(ch.id, ch.lineno)
            visit(ch)
    visit(fn)
    return {k: v for k, v in out.items() if k not in declared}


def shadowed(src: str) -> list[str]:
    found = []
    for top in ast.parse(src).body:
        if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        state = {n.target.id for n in top.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
        for fn in ast.walk(top):
            if fn is not top and isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found += [f"{top.name}.{fn.name} line {line}: {name}" for name, line in assigned(fn).items() if name in state]
    return sorted(found)


def test_no_function_nested_in_the_driver_assigns_a_name_of_the_loop_s_state():
    assert shadowed(DRIVER.read_text()) == []


def test_the_check_finds_a_local_that_shadows_the_state():
    src = '''
async def loop():
    asked: set[str] = set()
    async def job(claim, stop=False):
        if claim:
            asked = next(iter([]), None)
        asked.discard(claim)
    def other():
        nonlocal asked
        asked = set()
'''
    assert shadowed(src) == ["loop.job line 6: asked"]
