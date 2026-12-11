"""Code's search for the routine steps of a proof (R-271): each `sorry` of a skeleton closed by a ladder of tactics,
tried by Lean, many at once.

A model knows which tactics a step needs far more often than it knows their exact order, the lemma's exact form or the
side goals they leave; finding those is trial and error, which costs a model turn (5 to 20 s and its tokens) where a
warm Lean answers in under a second (kernel/warm.py). So a skeleton's holes are closed here: every `sorry` is replaced
by `first | (rung₁; done) | (rung₂; done) | …` on one line, the file compiled once, and a hole Lean still reports an
error at is put back as `sorry` and compiled again, until what is left compiles. Each rung says which hole it closed,
so the file is written again with that rung alone. Lean decides every step (invariant 1); what stays open goes to the
prover.
"""
from __future__ import annotations

import re

# cheapest first; each rung must close its goal (`done`), the costly ones under a heartbeat limit of their own
DERIV = ("(apply HasDerivAt.congr_deriv; (focus (repeat' (first | exact hasDerivAt_const _ _ | exact hasDerivAt_id _ "
         "| exact hasDerivAt_id' _ | exact Real.hasDerivAt_exp _ | assumption | apply HasDerivAt.pow | apply HasDerivAt.div_const "
         "| apply HasDerivAt.const_mul | apply HasDerivAt.mul_const | apply HasDerivAt.mul | apply HasDerivAt.exp "
         "| apply HasDerivAt.neg | apply HasDerivAt.add | apply HasDerivAt.sub | apply HasDerivAt.log | apply HasDerivAt.sin "
         "| apply HasDerivAt.cos | apply HasDerivAt.div | apply_assumption))); "
         "first | ring | (norm_num <;> ring) | (push_cast <;> ring) | (field_simp <;> ring) | (simp <;> ring))")
LADDER = (
    "rfl",
    "norm_num",
    "simp",
    "(simp [mul_assoc, ← Real.exp_add])",
    "ring",
    "(field_simp; ring)",
    "positivity",
    "fun_prop",
    "(apply Continuous.intervalIntegrable; fun_prop)",
    DERIV,
    "(apply HasDerivAt.deriv; " + DERIV + ")",        # a `deriv f x = v` goal, through the derivative tactic
    "linarith",
    "(set_option maxHeartbeats 100000 in nlinarith)",
    "(set_option maxHeartbeats 100000 in grind)",
    "(set_option maxHeartbeats 100000 in aesop)",
    "(set_option maxHeartbeats 200000 in exact?)",
)

SORRY = re.compile(r"\bsorry\b")
COMMENT = re.compile(r'--[^\n]*|/-.*?-/|"(?:[^"\\]|\\.)*"', re.S)        # and string literals


def holes(text: str) -> list[tuple[int, int]]:
    """The spans of every `sorry` outside comments and strings. A string rule (R-237): Lean reports one "declaration
    uses 'sorry'" per declaration, not where each `sorry` is, so the holes are found in the text; what is made of them
    is compiled by Lean before anything rests on it (tests/test_cas_route.py has a comment, a string and a term
    position)."""
    blanked = COMMENT.sub(lambda m: " " * len(m.group()), text)
    return [m.span() for m in SORRY.finditer(blanked)]


def in_tactic(text: str, at: int) -> bool:
    """A `sorry` where Lean expects a tactic (after `by`, a bullet, `;`, `=>`, or alone on its line) and not a term. A
    string rule (R-237), for the reason `holes` gives; a wrong guess makes a file Lean refuses, and the hole stays open."""
    before = text[:at].rstrip(" \t")
    if not before or before.endswith("\n"):
        return True
    return bool(re.search(r"(?:\bby|·|;|<;>|=>|\bthen|\belse)$", before)) or before.splitlines()[-1].strip() == ""


def hints(header: str) -> tuple[str, ...]:
    """Rungs made from the statement: `nlinarith` given the squares of its real variables, their differences and sums
    (at most four variables), which closes the usual two- and three-variable inequalities."""
    names: list[str] = []
    for group in re.findall(r"\(([^():]+):\s*ℝ\)", header):
        names += [n for n in group.split() if re.fullmatch(r"[^\W\d]\w*'?", n) and n not in names]
    names = names[:4]
    if not names:
        return ()
    sq = [f"sq_nonneg {n}" for n in names] + [f"sq_nonneg ({a} {op} {b})" for i, a in enumerate(names) for b in names[i + 1:] for op in "-+"]
    return (f"(set_option maxHeartbeats 100000 in nlinarith [{', '.join(sq)}])",)


def rungs(extra: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The ladder with the statement's own rungs after the cheap ones, before the costly ones."""
    at = LADDER.index("linarith")
    return (*LADDER[:at], *extra, *LADDER[at:])


def closer(extra: tuple[str, ...] = (), hole: int | None = None, ladder: tuple[str, ...] | None = None) -> str:
    """The ladder as one tactic; with `hole`, each rung says it closed that hole (`⟦hole:rung⟧`, an information
    message), so that the file Lean accepted can be written again with that rung alone."""
    tag = (lambda i: f'; trace "⟦{hole}:{i}⟧"') if hole is not None else (lambda i: "")
    # last, a hole no rung closed shows its goal (an information message on its line) and fails
    last = f' | (trace_state; fail "⟦{hole}:open⟧")' if hole is not None else ""
    return "first " + " ".join(f"| ({r}; done{tag(i)})" for i, r in enumerate(ladder or rungs(extra))) + last


def goals(messages: list[dict], lines: list[int], holes_open: set[int]) -> dict[int, str]:
    """By open hole, the goal Lean showed for it (the ladder's last alternative), from Lean's own messages."""
    out: dict[int, str] = {}
    for i in sorted(holes_open):
        for m in messages:
            t = (m.get("text") or "").strip()
            if m.get("severity") == "information" and int(m.get("line") or 0) == lines[i] and "⊢" in t \
                    and not TRACE.fullmatch(t) and not SUGGESTION.search(t):
                out[i] = t[:1500]
                break
    return out


TRACE = re.compile(r"⟦(\d+):(\d+)⟧")
SUGGESTION = re.compile(r"Try this:\s*(?:\[apply\]\s*)?(exact[^\n]+)")


def fill(text: str, which: set[int], extra: tuple[str, ...] = (), chosen: dict[int, str] | None = None,
         ladder: tuple[str, ...] | None = None) -> str:
    """The text with the holes numbered in `which` (by order) given the ladder (`ladder`, or the whole one with `extra`),
    or the one tactic `chosen` for them; the others stay `sorry`."""
    out, last = [], 0
    for i, (a, b) in enumerate(holes(text)):
        out.append(text[last:a])
        tac = paren(chosen[i]) if chosen and i in chosen else closer(extra, i, ladder) if i in which else None
        out.append("sorry" if tac is None else tac if in_tactic(text, a) else f"(by {tac})")
        last = b
    out.append(text[last:])
    return "".join(out)


def paren(tac: str) -> str:
    """One tactic in parentheses, unless it is one already."""
    depth = 0
    for k, ch in enumerate(tac):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and k < len(tac) - 1:
            return f"({tac})"
    return tac if tac.startswith("(") else f"({tac})"


def chosen(messages: list[dict], extra: tuple[str, ...] = (), ladder: tuple[str, ...] | None = None) -> dict[int, str]:
    """By hole, the rung that closed it, from the ladder's own messages; `exact?` as the term Lean suggested."""
    ladder = ladder or rungs(extra)
    got: dict[int, str] = {}
    for m in messages:
        if m.get("severity") == "information" and (t := TRACE.fullmatch((m.get("text") or "").strip())):
            got[int(t[1])] = ladder[int(t[2])]
    lines = {int(m.get("line") or 0): m for m in messages if m.get("severity") == "information" and SUGGESTION.search(m.get("text") or "")}
    for m in messages:
        if (t := TRACE.fullmatch((m.get("text") or "").strip())) and "exact?" in got.get(int(t[1]), ""):
            s = lines.get(int(m.get("line") or 0))
            if s:
                got[int(t[1])] = SUGGESTION.search(s["text"])[1].strip()
    return got


def hole_lines(text: str, offset_lines: int = 0) -> list[int]:
    """Each hole's line in the compiled file (1-based), the file's text starting `offset_lines` lines in."""
    return [text.count("\n", 0, a) + 1 + offset_lines for a, _ in holes(text)]


def failed(errors: list[dict], lines: list[int], which: set[int]) -> set[int]:
    """The holes of `which` an error stands on (by line: the ladder is one line); an error elsewhere is the skeleton's."""
    at = {int(e.get("line") or 0) for e in errors}
    return {i for i in which if lines[i] in at}


TERM_PROOF = re.compile(r"^(\s*(?:·\s*)?(?:have|show|obtain|let)\b.*?:=)\s*(?!by\b)\S.*$")


def _indent(line: str) -> int:
    """Where a line's tactic starts: its spaces, and a leading bullet's two characters."""
    stripped = line.lstrip(" ")
    pad = len(line) - len(stripped)
    return pad + 2 if stripped.startswith("·") else pad


def stub_failing(text: str, errors: list[dict], first: int) -> tuple[str, list[int]] | None:
    """A skeleton whose steps Lean refused, each such step made a `sorry` for the ladder: (the text, the skeleton's lines
    stubbed, 1-based), or None when no error is on a line code can stub. A string rule (R-237): Lean names the line of a
    failed tactic, not the extent of its block, so the block is read by indentation, as the skeleton's lines are written
    one tactic a line; what comes of it is compiled again, and a stub that does not compile leaves the error to the
    model (tests/test_cas_route.py).
    - a tactic that failed: it and the rest of its block (the lines after it indented as far or further, up to the next
      bullet at its own level) become one `sorry`, which faces the goal the tactic was given;
    - `have … := term` refused: the term becomes `by sorry`;
    - "unsolved goals" at a `… := by` or a bullet: a `sorry` is added at the end of its block."""
    lines = text.split("\n")
    at = sorted({int(e.get("line") or 0) - first for e in errors if 0 <= int(e.get("line") or 0) - first < len(lines)},
                reverse=True)
    unsolved = {int(e.get("line") or 0) - first for e in errors if str(e.get("text") or "").startswith("unsolved goals")}
    done: list[int] = []
    for i in at:
        line = lines[i]
        if not line.strip() or SORRY.search(COMMENT.sub("", line)):
            continue
        pad = _indent(line)
        end = i + 1
        while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > pad
                                    or (_indent(lines[end]) == pad and not lines[end].lstrip().startswith("·"))):
            end += 1
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        if i in unsolved and (line.rstrip().endswith("by") or line.lstrip().startswith("·")):
            if not line.lstrip().startswith("·"):       # a `:= by` block: the lines indented further than it
                end = i + 1
                while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > pad):
                    end += 1
                while end > i + 1 and not lines[end - 1].strip():
                    end -= 1
            inner = next((_indent(x) for x in lines[i + 1:end] if x.strip()), pad if line.lstrip().startswith("·") else pad + 2)
            lines.insert(end, " " * inner + "sorry")
        elif (m := TERM_PROOF.match(line)) and not line.lstrip().startswith(("exact", "refine", "apply")):
            lines[i] = m.group(1) + " by sorry"
        else:
            head = line[:len(line) - len(line.lstrip(" "))] + ("· " if line.lstrip().startswith("·") else "")
            lines[i:end] = [head + "sorry"]
        done.append(i + 1)
    return ("\n".join(lines), sorted(done)) if done else None


HYP = re.compile(r"^(\S+) : (.+)$")
CONSTANT = re.compile(r"∀ \((\w+) : ℝ\), HasDerivAt .+ 0 \1")
POINTWISE = re.compile(r"∀ \((\w+) : ℝ\), ([^\W\d][\w']*) \1 = .+")


def targeted(goal: str) -> tuple[str, ...]:
    """Rungs written for one open step from the hypotheses its goal shows, by name: Lean cannot pick "a hypothesis of
    this shape" whose function it does not know, code can. A string rule (R-237): the goal is Lean's own printing of
    the hypotheses, one a line; a rung that does not fit fails inside the ladder and closes nothing
    (tests/test_cas_route.py).
    - `h : ∀ (x : ℝ), HasDerivAt g 0 x`: g is constant (`is_const_of_deriv_eq_zero`), then the goal by `simpa`;
    - `h : ∀ (x : ℝ), f x = e`, f a variable: f replaced by `fun x => e` everywhere, then the derivative tactic or
      `simp`."""
    out: list[str] = []
    for line in goal.splitlines():
        m = HYP.match(line.strip())
        if not m or " " in m[1]:
            continue
        h, ty = m[1], m[2].strip()
        if CONSTANT.fullmatch(ty):
            out.append(f"(have hc := is_const_of_deriv_eq_zero (fun y => ({h} y).differentiableAt) (fun y => ({h} y).deriv); "
                       "first | (simpa using hc _ 0) | (simpa using (hc _ _).symm) | (simp at hc ⊢; linarith [hc _ 0]))")
        elif (p := POINTWISE.fullmatch(ty)):
            out.append(f"(simp only [show {p[2]} = _ from funext {h}]; first | (apply HasDerivAt.deriv; {DERIV}) | {DERIV} "
                       "| (simp <;> ring) | (field_simp <;> ring))")
    return tuple(dict.fromkeys(out))
