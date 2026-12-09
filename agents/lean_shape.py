"""The shape of a Lean file, as Lean read it: what the gates ask before a compile (the outline, `kernel/outline.py`) and
after it (the compile's `own` and `refs`, `kernel/decls.py`). Pure: every function takes what Lean answered.

The top level (which commands a file has, of which kind and keyword, under which names, with which modifiers and
attributes, the syntax category of a macro and its keywords) is the outline's. What is inside a declaration (a
`sorry`, `admit`, `native_decide`, an axiom, a reference to `IO.Process`) is the compile's: the axioms each declaration
rests on and the constants its code refers to. No pattern reads the text for either."""

from __future__ import annotations

from kernel import outline
from kernel.certificate import PERMITTED_AXIOM_SET as PERMITTED

DECLARATIONS = ("declaration", "lemma", "in")


def declarations(cmds: list[dict]) -> list[dict]:
    """The commands that declare something (behind `open … in` too), in order."""
    return [c for c in cmds if c.get("kind") in DECLARATIONS and c.get("keyword")]


def theorems(cmds: list[dict]) -> list[dict]:
    """The declarations by `theorem` or `lemma` (Mathlib's `lemma` is a `theorem`)."""
    return [c for c in declarations(cmds) if c.get("keyword") in ("theorem", "lemma")]


def word(c: dict) -> str:
    """How a command is named to a model: its keyword (`lemma`, `instance`), else its kind (`variable`, `namespace`)."""
    w = c.get("keyword") or c.get("kind") or "?"
    return "def" if w == "definition" else w


def atoms(c: dict) -> list[str]:
    """The keywords a `macro`, `syntax` or `elab` adds, or the ones a `macro_rules` matches, without their quotes."""
    return [a[1:-1] if a.startswith('"') and a.endswith('"') else a for a in c.get("atoms") or []]


def attributes(text: str, c: dict) -> list[str]:
    """Each attribute of a declaration as written (`simp`, `local simp`)."""
    return [" ".join(outline.text_of(text, s).split()) for s in c.get("attributes") or []]


def replace_spans(text: str, edits: list[tuple[list[int], str]]) -> str:
    """`text` with each byte span Lean reported replaced: the template's writes at the places Lean read (a keyword, a
    name); what they produce is compiled before anything rests on it."""
    b = text.encode()
    for (a, e), new in sorted(edits, key=lambda x: -x[0][0]):
        b = b[:a] + new.encode() + b[e:]
    return b.decode()


def renamed(text: str, c: dict, new: str) -> str:
    """`text` with declaration `c` named `new`: its name replaced where Lean read it, a universe list kept."""
    a = c["id"][0]
    return replace_spans(text, [([a, a + len(c["name"].encode())], new)])


def as_theorem(text: str, cmds: list[dict]) -> str:
    """`text` with every `lemma` written `theorem` (the same declaration to Lean), at the keyword Lean read."""
    return replace_spans(text, [(c["kw"], "theorem") for c in declarations(cmds) if c.get("keyword") == "lemma" and c.get("kw")])


def noncomputable(text: str, cmds: list[dict]) -> str:
    """`text` with each `def` not marked `noncomputable` marked so, before its keyword (a step's polynomial or real
    function fails to compile without it), as the page's definitions are."""
    return replace_spans(text, [([c["kw"][0], c["kw"][0]], "noncomputable ") for c in declarations(cmds)
                                if c.get("keyword") == "definition" and c.get("kw") and "noncomputable" not in (c.get("modifiers") or [])])


def axiom_word(a: str) -> str:
    """An axiom as a model would name what it wrote: `native_decide` for the axiom it leaves, `sorry` for `sorryAx`."""
    if "native_decide" in a or a in ("Lean.ofReduceBool", "Lean.ofReduceNat"):
        return "native_decide"
    return "sorry" if a == "sorryAx" else a


def own_name(full: str) -> str:
    return full.removeprefix("Page.")


def resting(own: dict | None, allowed: set[str]) -> dict[str, list[str]]:
    """{declaration: the axioms it rests on beyond `allowed`}, from the compile's `own`."""
    out = {}
    for n, d in (own or {}).items():
        extra = sorted(set(d.get("axioms") or []) - allowed)
        if extra:
            out[own_name(n)] = extra
    return out


BANNED_REFS = ("IO.Process", "IO.FS", "Lean.Kernel", "Lean.addDecl", "Lean.Environment.addDecl", "Lean.addAndCompile",
               "Lean.Elab.evalDecl", "Lean.Environment.evalConst", "Lean.ofReduceBool", "Lean.ofReduceNat",
               "Lean.Elab.Command.elabCommand")


def banned(refs: list[dict] | None, lines: tuple[int, int] | None = None) -> list[str]:
    """The constants the file's code refers to (the compile's `refs`) that a toolkit may not: what runs outside the
    kernel or adds declarations past it; only the declarations on `lines` (first, last) when given, and those Lean
    keeps no line for."""
    out = set()
    for d in refs or []:
        if lines and d["line"] and not (lines[0] <= d["line"] <= lines[1]):
            continue
        out |= {r for r in d["refs"] if any(r == b or r.startswith(b + ".") for b in BANNED_REFS)}
    return sorted(out)
