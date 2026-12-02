"""Edits to a plan instead of the whole plan again: rewriting it whole is the most important cost factor. Asked
again whole after a refusal, the tree's plan as one file (`driver.plan_whole`) and the planner's skeleton
(`planner.plan`) write out the plan's proof and every lemma's statement once more for a one-line fix.

A plan is a set of named pieces as the model wrote them in its reply ("skeleton"; "proof" and "lemma <name>"), never the
file code makes of them (R-212: a model sees only what it wrote). `plan.edit` changes one piece by the `str_replace`
contract (agents/edits.py) and checks the whole plan at once, its answer naming the piece and the line of a message in the
model's own text; a line code added is said to be code's. The whole plan may still be sent again."""

from __future__ import annotations

import re

from agents import edits
from agents.responses_api import NOT_APPLIED
from agents.tools import Tool, params

DONE = '{"done": true}'
CODE_LINE = "a line code added (the page's definitions, the frozen header, a step's stub or a lemma's `sorry`)"


def own_lines(why: str, pieces: dict[str, str], compiled: str) -> str:
    """`why`'s "line N" (lines of `compiled`) as lines of the model's own pieces: "line M of <piece>", or a line code
    added, for one no piece has."""
    if not compiled:
        return why
    maps = {name: edits.line_map(text, compiled) for name, text in pieces.items()}

    def one(m: re.Match) -> str:
        n = int(m.group(1))
        for name, mp in maps.items():
            if mp.get(n):
                return f"line {mp[n]} of {name}"
        return CODE_LINE
    return re.sub(r"\bline (\d+)", one, why)


def edit_tool(pieces: dict[str, str], check, *, what: str = "the plan") -> Tool:
    """`plan.edit {path, old_str, new_str}`: one piece of `pieces` changed in place, then `check()` (async, returning the
    verdict as the model reads it) run at once. `pieces` is the caller's own dict, so it holds the plan as edited."""
    async def handler(args: dict):
        path = str(args.get("path") or "").strip()
        if path not in pieces:
            return f"{NOT_APPLIED} there is no piece {path or '(no path)'}; the pieces of {what} are: {', '.join(pieces)}."
        new, why = edits.str_replace(pieces[path], args.get("old_str") if isinstance(args.get("old_str"), str) else "",
                                     args.get("new_str") if isinstance(args.get("new_str"), str) else None)
        if new is None:
            return f"{NOT_APPLIED} {why}"
        pieces[path] = new
        return f"Applied to {path}. " + await check()
    names = ", ".join(pieces)
    return Tool("plan.edit", handler, pool="lean", kind="compiler",
                description=(f"Change one piece of {what} as you wrote it ({names}) and check the whole of {what} at once: "
                             "old_str must be text of that piece exactly as it stands, occurring once; new_str replaces it. "
                             "Send only what changes."),
                parameters=params(("path", "old_str", "new_str"), path=f"The piece: {names}.",
                                  old_str="Text of that piece, once.", new_str="What replaces it."))


def asked(why: str, pieces: dict[str, str], whole: str, llm=None) -> str:
    """The re-ask after a refusal: change the pieces with plan.edit, or send the whole again; only the whole for a model that
    may not edit (agents/llm.may_edit)."""
    from agents.llm import may_edit
    if llm is not None and not may_edit(llm):
        return f"{why}\n\nReply with ONLY {whole}, corrected."
    return (f"{why}\n\nChange it with plan.edit (path: {', '.join(pieces)}), sending only what changes: each edit is "
            f"checked at once. When it is right, reply with ONLY {DONE}. Or reply with ONLY {whole} to send it whole.")


def is_done(text: str) -> bool:
    return bool(re.fullmatch(r"\s*(```(json)?\s*)?\{\s*\"done\"\s*:\s*true\s*\}\s*(```)?\s*", text or ""))
