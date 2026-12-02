"""The negation of a signed statement, derived in code.

A signed statement can be false: the mathematician signs a read-back, and a missing case is easy to miss. When its
proof search gets nowhere, a second search tries the negation, and a kernel-accepted proof of it is `refuted`
(invariant 2: the same as `proved`, for the negation). The negation is not a new statement to sign: it is this
function of the signed text, and `server/marks.py` accepts a negation's certificate only when the negation's Lean is
exactly what this function makes of the signed Lean. Pure.

`negation` keeps the signed file whole and adds one theorem after the signed one, before the page's `end Page`:
`theorem <theorem>_neg : ¬ (type_of% @<theorem>) := by sorry`. Lean elaborates the signed statement's type and negates
it, so no part of the statement is read by code: a universe list on the name, an attribute, a `let` or a default
argument in the header, notation, a `variable` are what Lean makes of them. The signed theorem stays in the file with
its `sorry`; a proof of the negation that used it would rest on `sorryAx`, which the certificate check refuses, and a
solution that restated it would elaborate another negation, which the certificate check's statement match refuses.

`negation_v1` is the derivation before it (the theorem cut by a text rule into binders and conclusion), kept only so
that a `negation` event written with it still counts for the mark rules; nothing derives a new negation with it."""

from __future__ import annotations

import re
from server.lean_names import name_re

_OPEN, _CLOSE = "([{⦃⟨", ")]}⦄⟩"


def split_header(lean: str, theorem: str) -> tuple[str, str] | None:
    """(binders, conclusion) of `theorem <theorem> <binders> : <conclusion> := …`, split at the first colon outside every
    bracket; None when the text is not of that shape. The theorem's own `:=` is the one before its final `sorry` (a
    signed statement ends `:= by sorry`), so a `let x := …` in the conclusion is not taken for it (a negation cut at
    the `let` could never be `refuted`); a file without that ending keeps the first `:=`. A text rule on Lean, a deviation from reading Lean by Lean (R-237): the mark rules derive the negation again without Lean, so it stays a function of the text, and the
    agents have Lean confirm every negation they derive (`check_source`) before a search starts on it."""
    m = re.search(rf"(?m)^theorem\s+{name_re(theorem)}", lean)
    if not m:
        return None
    rest = lean[m.end():]
    nxt = re.compile(r"\n(?=\S)").search(rest)               # the next line in column 0 ends the theorem
    own = rest[:nxt.start()] if nxt else rest
    last = re.search(r":=\s*(?:by\s+)?sorry\s*$", own)
    end = last.start() if last else rest.find(":=")
    if end < 0:
        return None
    head, depth = rest[:end], 0
    for i, ch in enumerate(head):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == ":" and depth == 0:
            return head[:i].strip(), head[i + 1:].strip()
    return None


def negation_v1(lean: str, theorem: str) -> str | None:
    """The file stating ¬ (∀ binders, conclusion) as `<theorem>_neg`, with `sorry` for its proof; None when the signed
    statement is not of the shape split_header reads. The derivation of the negation events written before `negation`;
    kept for them alone.
    A rule on text (R-237) for the negation events written before `negation`, kept for them alone; Lean confirmed each
    when its challenge was built."""
    parts = split_header(lean, theorem)
    if not parts:
        return None
    binders, conclusion = parts
    body = f"∀ {' '.join(binders.split())}, {conclusion}" if binders else conclusion
    neg = f"theorem {theorem}_neg : ¬ ({body}) := by\n  sorry\n"
    m = re.search(rf"(?m)^theorem\s+{name_re(theorem)}", lean)
    above, rest = lean[:m.start()], lean[m.start():]
    after = re.compile(r"\n(?=\S)").search(rest, rest.find(":="))      # the next line in column 0 ends the theorem
    below = rest[after.end():] if after else ""
    if any(re.match(r"\s*variable\b", l) for l in (above + below).splitlines()):
        return None          # `variable (x : α)` makes it ∀ x, ¬ …, provable for an empty α while ∀ x, … holds (R-154)
    if all(not l.strip() or l.startswith("import ") for l in above.splitlines()):
        above = "import Mathlib\n\n"
    return above + neg + (f"\n{below.rstrip()}\n" if below.strip() else "")


def negation(lean: str, theorem: str) -> str | None:
    """The signed file with `<theorem>_neg : ¬ (type_of% @<theorem>)` after it, its proof `sorry`: before the file's last
    `end Page` when the file is the page's (the namespace code writes), else at its end. None for an empty statement.
    A function of the text, so the mark rules derive it again without Lean; Lean confirms it when its challenge is
    built (the driver), before any search on it.
    Its `end Page` is code's own format, read where code wrote it (R-235)."""
    if not lean.strip() or not theorem:
        return None
    # the bare name: inside the page's namespace Lean resolves it to the page's theorem, and it is what the glue keeps
    # of a prover's file (which writes `Page.` off every page name)
    neg = f"theorem {theorem}_neg : ¬ (type_of% @{theorem}) := by\n  sorry\n"
    k = lean.rfind("\nend Page")
    if k >= 0 and re.search(r"(?m)^namespace Page\s*$", lean):
        return lean[:k + 1] + neg + lean[k:]
    return lean.rstrip() + "\n\n" + neg


def derivations(lean: str, theorem: str) -> list[str]:
    """Every text the mark rules accept as the signed statement's negation: today's, and the one a `negation` event
    written before it carries."""
    return [x for x in (negation(lean, theorem), negation_v1(lean, theorem)) if x is not None]


def check_source(lean: str, theorem: str) -> str | None:
    """The file whose clean compile is Lean's confirmation of the derived negation: the negation itself, since
    `¬ (type_of% @theorem)` is Lean's own elaboration of the signed statement, negated. None when none is derived."""
    return negation(lean, theorem)
