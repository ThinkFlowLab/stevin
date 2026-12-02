"""What a proof uses, as Lean says it (R-235).

`inspect` (kernel/decls.py) reports, for every declaration a file puts in `Page`, the page's declarations its type and
value name (`uses`), from the elaborated terms: `s2.2.2`, `simp [s2]`, `(s2).mp`, `Page.s2`, a use hidden behind
notation or an `open`, never a name in a comment or a string. Which of the candidates (the steps a plan's proof may rest
on, a node's lemmas, the facts it was told) a theorem uses is what it reaches through `uses`, walked through the file's
own helpers and never through a candidate. The regexes on the text that decided it (`assemble.used`, `planner.mentions`)
did not read `have hs2 := …_s2.2.2` as a use of s2, and a step not read as used is never searched.

No fallback: when Lean cannot read the file, `LeanUnread` says why, and the job ends on the row's warning
sign."""

from __future__ import annotations


class LeanUnread(RuntimeError):
    """Lean could not say what a proof uses: the file did not compile, or did not declare the theorem."""


COMPILE_ERRORS = "the file did not compile: "


def compile_errors(e: LeanUnread) -> bool:
    """The file had errors: the prover's own mistake when the file is a prover's candidate, not Lean
    unreachable."""
    return str(e).startswith(COMPILE_ERRORS)


def reached(inspect: dict[str, dict], start: str, among: set[str] | frozenset) -> set[str]:
    """The names of `among` that `start` reaches through `uses`: through the file's own declarations, not through a name
    of `among` (a candidate is a statement with `sorry`; what it uses is not the proof's)."""
    out: set[str] = set()
    todo, seen = [start], {start}
    while todo:
        for u in (inspect.get(todo.pop()) or {}).get("uses") or []:
            if u in among:
                out.add(u)
            elif u not in seen:
                seen.add(u)
                todo.append(u)
    return out


def of(compiled: dict, theorem: str, candidates: list[dict], key: str = "theorem", *, lenient: bool = False) -> list[dict]:
    """The candidates (dicts whose `key` is a theorem's name) the compiled file's `theorem` uses, in their order; raises
    LeanUnread when the compile has errors or does not report the theorem. `lenient`: errors are no reason when Lean still
    reports the theorem (a prover's file with its own mistakes: what elaborated says what it uses)."""
    errors = [m for m in compiled.get("messages") or [] if m.get("severity") == "error"]
    ins = compiled.get("inspect") or {}
    if errors and not (lenient and theorem in ins):
        raise LeanUnread(f"{COMPILE_ERRORS}{str(errors[0].get('text'))[:200]}")
    if theorem not in ins:
        raise LeanUnread(f"Lean did not report {theorem} (no inspect, or not in the page's namespace)")
    hit = reached(ins, theorem, {c[key] for c in candidates if c.get(key)})
    return [c for c in candidates if c.get(key) in hit]


async def used(kernel, file: str, theorem: str, stubs: list[dict], *, context: list[dict] = (),
               statement_lean: str = "") -> list[dict]:
    """The stubs ({theorem, lean, …}) `theorem` uses in `file`, with them as the search compiles it: modules the file
    imports (`assemble.with_stubs`; `statement_lean`, the statement the file proves, gives their definitions). `context`:
    what the search puts above the file besides them (the plan's toolkit), there too and never a candidate (without the
    toolkit every file that used it fails here for an unknown `…_tk_…` name)."""
    from agents import assemble
    above = [*context, *stubs]
    composed, extra, _ = await assemble.with_stubs(kernel, file, above, statement_lean or file, f"uses {theorem}")
    compiled = await kernel.compile(composed, [theorem], inspect=True, **extra)
    return of(compiled, theorem, list(stubs), lenient=True)


async def readable(kernel, composed: str, names: list[str], compiled: dict) -> dict:
    """`compiled` when Lean's `inspect` read it, else the same file compiled again with `inspect` for the question of
    what it uses."""
    if compiled.get("inspect") is not None:
        return compiled
    return await kernel.compile(composed, list(names), inspect=True)
