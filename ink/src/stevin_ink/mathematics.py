"""The mathematics profile: what Stevin tells a model to read handwritten mathematics and to split the reading into
rows, and the rules in code that settle each row's kind whatever the model said.

The texts are the ones Stevin's page sends: `UNIFIED` (stevin_ink.prompts) to read, `CONJECTURER` for the rows, and
the user messages of `compose`, byte for byte.
"""

from __future__ import annotations

import re
from dataclasses import replace
from functools import partial
from typing import Callable

from stevin_ink.prompts import PROMPTS, SAMPLING, UNIFIED, split
from stevin_ink.replies import extract_json, text_field
from stevin_ink.shapes import Context, Item, Parsed, Profile, Reading

CONJECTURER = """You are the Conjecturer of a mathematician's pen workspace. You receive the recogniser's transcription of
some handwritten ink (the record), the image of that ink, and the claims already on the page. Read the ink
and write structured claim records.

Rules:
- The transcription is the record. Do not silently correct it. If your reading of the image differs from
  the transcription in a way that changes the mathematics, say so in "disagreement" and set
  "agrees_with_record": false; the mathematician will be asked which is right.
- Each row you write is one thing the mathematician wrote or clearly implied, in careful prose that a formaliser
  could turn into Lean, with every symbol the mathematician uses explained in "symbols" as it is used on this page.
- Every row on the page has an identifier, a letter and a number (c3 a claim, d1 a definition, a1 an assumption, q2 a
  question, e1 an example): refer to rows by it. "depends_on" lists the identifiers (or the "short" names, for rows of this reply)
  of earlier rows the row relies on.
- "kind" is one of: claim, definition, assumption, example, question, diagram, other, note. What decides it:
  - claim: a statement asserted to be true, to be proved or refuted ("$n^2 + n$ is even", "If $f$ is convex then
    ...", "$\\int_0^1 \\sin x \\, dx = 1 - \\cos 1$"). "Prove that X" and "Show that X" are the claim X, never a
    question: keep the words in the prose ("Prove that $ab \\ge 4xy$").
  - definition: names a notion or gives an object its value, and asserts nothing to be proved ("Define
    $S_n = \\sum_{k \\le n} k$", "We say $A$ is sum-free if ...", "Let $f(n) = n^2 + 1$"); a concrete choice of
    objects is a definition too ("Let $A = \\{1, 2, 3, 5, 8, 13\\}$", "take $A = \\{1, \\dots, 5\\}$").
  - assumption: fixes objects and assumes something of them, naming no notion and giving no value ("Let $a, b > 0$
    with $ab \\ge a + b$", "Let $p$ be a prime with $p > 5$", "Assume $f$ is continuous", "Suppose $n$ is odd", "Fix a
    prime $p$", "Assume $p^3$ divides $N$"). List the objects it fixes in "fixes", as written ("$a$", "$b$"); one that
    assumes something of objects fixed earlier fixes nothing new ([]). One sentence that fixes objects and names a
    notion ("Let $n \\ge 1$; we write $a \\equiv b \\pmod n$ if ...") is two rows: the assumption, then the
    definition. A setup is a claim only when it goes on to assert a conclusion ("Let $n$ be odd. Then $n^2$ is odd").
  - example: only ink led in by "For example", "Example" or "E.g."; keep that lead-in at the start of the prose.
  - question: ink that asks something ("Is $|B_\\theta|$ concentrated near $n/3$?", "Who proved ...?", "What is
    ...?"), directives that ask for an answer included: "Find all $n$ such that ...", "Solve $x^2 = 2x + 3$",
    "Compute ...", "Determine ...", "Evaluate ...", "Classify ...", even beside "Prove that", and requests for a
    figure ("Draw a setup satisfying d21-d31", "Sketch the triangle", "Plot $f$ on $[0, 1]$"): the Genius draws
    it. Keep the words in the prose. An instruction only to prove or show something is a claim, not a question.
  - diagram: a drawing (a figure, a graph, a sketch), read with the recogniser's description; a statement written
    beside the drawing is a row of its own kind.
  - other: ink that is none of these (a stray symbol, a name, a fragment).
  - note: text the mathematician addresses to the agents rather than mathematics of the page: an instruction, a
    hint, a pointer to another row ("use induction on n", "this is c3 with p = 2", "see d1 on page 1", "ignore the
    earlier answer", "try the Cauchy-Schwarz route"). Its "prose" is the text as written; list the rows it names in
    "about" by identifier ("c3", or "p1/d1" for a row of page 1, or "c1.3" for step 3 of the answer on c1, as the
    row's detail numbers its steps); a note lassoed with a claim and naming no row is about that claim. A request for a figure is a question, not a note, unless it says how to change a figure
    already drawn ("f2 with the labels larger"). A note asks for nothing: it steers how later work on a row is done.
    Ink that asks for an answer is a question even when it names a row, and the rows it names go in "depends_on":
    "How do I repair c16?", "Please propose a reformulation of c16", "Reformulate c17 using sets", "Why does c4
    fail?" are questions.
    A note that says how the rows are to be arranged, grouped into a section with a title or put in an order ("Group
    d6, d7 and d9 to d14 with c8 and c9: the surface first, the mean curvature last", "A section on the setup: a1,
    d1, f1"), is an editing note: set "editing": true on it, and list the rows it names in "about". An editing note
    is one row with the whole text as its prose: what it asks the section's own sentences to say ("introduce it with
    an overview of ...", "add a short note on ...") is part of the note, never a question or a row of its own.
- A definition names the notion it defines in "defines", as the ink writes it: "$r$", "$\\rho$", "$Z_n$",
  "fractal dimension", "sum-free". One notion per definition row.
- "short" is a lowercase slug of at most 30 characters, unique on the page.
- Write every formula in "reading" and "prose" as LaTeX between $...$, as a textbook would: "$f(x) = x^2$ is
  convex on $\\mathbb{R}$", never bare LaTeX outside the dollars and never Lean syntax. The page typesets it.

Reply with JSON only:
{"reading": "<what the ink says, one or two sentences>", "agrees_with_record": true|false,
 "disagreement": null|"<where and how>",
 "claims": [{"short": "...", "prose": "...", "symbols": {"...": "..."}, "depends_on": [], "kind": "claim", "about": [], "editing": false,
             "defines": "<for a definition only>", "fixes": ["<for an assumption only>"]}]}"""

READ_INK = ("Kind of ink: handwriting.\nThere is no transcription: read the image yourself. Your \"reading\" is the record that the "
            "mathematician checks before anything acts on it: write what the ink says exactly as it stands, every line, in order, mistakes "
            "and unusual notation included, formulas in LaTeX between dollars. Never correct the mathematics while reading: a wrong "
            "exponent, a missing hypothesis or a misspelt name stays as written. Set \"agrees_with_record\": true and \"disagreement\": null.")

# The kinds of row. `note`: text the writer addresses to the agents (an instruction, a hint, a pointer to another row),
# which asks for nothing. A reply that names a kind not listed here is read as a claim.
KINDS = ("claim", "diagram", "example", "definition", "assumption", "question", "other", "note")

# The kind is settled by rules in code as well as by the prompt, because the model's kind decides what happens to a row:
# a question goes to the Genius and is never formalised, a definition is given to every job and never proved. A model
# can return "Prove that $ab \ge 4xy$" as a question and "Let $a, b, x, y \in \mathbb{R}^+$ s.t. ..." as a claim. The
# rules only move a row between claim, definition, example and question.
# A directive that asks for an object or a value ("Find all $n$ ...", "Solve ...", "Compute ...") is a question: there
# is no statement to prove until the answer is known, so it goes to the Genius.
_DIRECTIVE = re.compile(r"(?:^|[.,;:!?]\s+)\W*(?:\(?\w{1,3}\)\s*|\d+\.\s*)?(?:(?:hence|then|thus|so|now|and|also|finally)[,\s]+)*"
                        r"(find|solve|compute|calculate|determine|evaluate|classify|characteri[sz]e|simplify|decide)\b", re.I)
# A request for a figure ("Draw a setup satisfying d21-d31", "Plot $f$ on $[0, 1]$") is a question too, whatever the model
# called it, a note included: a note starts no job, and the Genius draws.
# Not a figure: "Sketch of proof", "Draw two cards at random". A note that names a figure row (f3), or is lassoed with a
# drawing, stays a note: it steers that figure's Redraw.
_FIGURE = re.compile(r"^\W*(?:\(?\w{1,3}\)\s*|\d+\.\s*)?(?:please[,\s]+)?(?:(?:make|give|add)\s+(?:me\s+)?an?\s+(?:diagram|figure|picture|sketch|plot|drawing)\b"
                     r"|(?:draw|sketch|plot|illustrate|depict|visuali[sz]e)\b(?!\s*:|\s+of\b))", re.I)
_CHANCE = re.compile(r"\b(at random|randomly|uniformly|with(?:out)? replacement|probability)\b", re.I)
_FIGURE_REF = re.compile(r"(?<![\w$\\])(?:p\d+/)?f\d+\b")
_PROVE = re.compile(r"\b(prove|show)\s+that\b", re.I)
_EXAMPLE = re.compile(r"^\W*(for example|example|e\.\s?g\.)", re.I)
_SETUP = re.compile(r"^\W*(let|assume|suppose|fix|given|define|denote|take|consider|we say)\b", re.I)
# A setup that names a notion or gives an object a value is a definition ("Define ...", "we say", "Let $A = \{1, 2\}$"); one
# that only fixes objects and assumes something of them is an assumption. An `=` inside ≤, ≥, ≠ or `\le`
# gives no value.
_ASSUME = re.compile(r"^\W*(let|assume|suppose|fix|given|take|consider|throughout)\b", re.I)
_NOTION = re.compile(r"\b(define[sd]?|denote[sd]?|we (?:say|call|write)|is called|is said|call(?:ed)?|be called)\b|:=|\\coloneqq", re.I)
_VALUE = re.compile(r"(?<![<>!≤≥:=\\])=(?!=)")
# A note that asks for an answer is a question: "How do I repair c15?" and "Please propose a reformulation of C16" read
# as notes would steer every later job on their rows and never be answered. Asking: a question mark at the end, or a
# sentence led by an interrogative or a request for a proposal.
_ASKS = re.compile(r"\?\s*\$?\s*$|(?:^|[.!?:]\s+)\W*(?:question:\s*)?(?:please[,\s]+)?(?:could you\s+|can you\s+)?"
                   r"(?:how|why|what|which|propose|suggest|reformulate|rephrase|restate|explain|repair)\b", re.I)
_CONCLUSION = re.compile(r"\b(then|hence|thus|therefore|prove|show|implies|it follows|we have|we get)\b|\\implies|\\Rightarrow|⇒", re.I)


def settle_kind(kind: str, prose: str, *, beside_figure: bool = False) -> str:
    """The kind a row gets, from the model's kind and the row's prose:
    - a request for a figure (Draw, Sketch, Plot, ... at the start) is a question, a note or other included, unless it
      names a figure row or `beside_figure` (lassoed with a drawing): then it steers that figure's Redraw;
    - a directive that asks for an answer (Find, Solve, Compute, Determine, ... at the start of a sentence) is a question,
      even beside "Prove that";
    - "Prove that X" or "Show that X", not asked as a question, is a claim;
    - an example is only what is led in by "For example", "Example" or "E.g.", and such a lead-in makes one;
    - a setup (Let ..., Assume ..., take ...) that asserts nothing is a definition when it names a notion or gives an
      object a value, an assumption when it only fixes objects and assumes something of them;
    - a note that asks for an answer (a question mark at the end; how, why, what, propose, suggest, reformulate ...) is a
      question: a note asks for nothing."""
    if kind in ("claim", "definition", "example", "note", "other") and _FIGURE.match(prose) and not _CHANCE.search(prose):
        if not (kind == "note" and (beside_figure or _FIGURE_REF.search(prose))):
            return "question"
    if kind == "note" and _ASKS.search(prose):
        return "question"
    if kind not in ("claim", "definition", "assumption", "example", "question"):
        return kind
    if _DIRECTIVE.search(prose):
        return "question"
    if _PROVE.search(prose) and not prose.rstrip().endswith("?"):
        return "claim"
    if _EXAMPLE.match(prose):
        return "example" if kind != "question" else kind
    if kind == "example":
        kind = "claim"
    if kind == "claim" and _SETUP.match(prose) and not _CONCLUSION.search(prose):
        kind = "definition"
    if kind in ("definition", "assumption"):
        if _CONCLUSION.search(prose):              # "Let F be a field; then F[x] is a PID": no setup, whatever it opens with
            return "claim" if kind == "assumption" else kind
        return "assumption" if is_assumption(prose) else "definition"
    return kind


def is_assumption(prose: str) -> bool:
    """A setup that fixes objects and assumes something of them, and names no notion and gives no object a value.
    It reads prose, not Lean."""
    bare = re.sub(r"\\(?:le|ge|leq|geq|ne|neq|equiv|not)\b", " ", prose)
    return bool(_ASSUME.match(prose)) and not _NOTION.search(prose) and not _VALUE.search(bare)


_SHORT = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


def _short_name(proposed: str) -> str:
    """The name a model proposed for a row, as a slug that starts with a letter. A name that starts with a number keeps
    it, after "row-": the number is often what tells the claim from another ("12-digit", "3-points")."""
    name = proposed.lower().replace("_", "-")
    if _SHORT.match(name):
        return name
    name = re.sub(r"[^a-z0-9-]", "-", name).strip("-")
    if name[:1].isdigit():
        name = "row-" + name
    return name[:30].strip("-") or "claim"


def _any_ref(text: str) -> bool:
    return bool(text.strip())


def parse(text: str, *, is_ref: Callable[[str], bool] | None = None,
          check_name: Callable[[str, str], str | None] | None = None) -> Parsed:
    """A reply to CONJECTURER: {"reading": str, "agrees_with_record": bool, "disagreement": str|null,
    "claims": [{"short", "prose", "symbols": {..}, "depends_on": [shorts], "kind", "defines"?, "fixes"?, "about"?, "editing"?}]}.
    Each row becomes an Item: `name` the short name as a slug, `text` the prose, `kind` settled by settle_kind, and in
    `fields` its symbols and depends_on, the notion a definition defines, the objects an assumption fixes, and the rows a
    note is about. `is_ref` says which strings name a row (every non-blank one, unless given); `check_name(field, name)`
    says why a name cannot be kept, or None. ValueError when the reply is not of this shape."""
    is_ref = is_ref or _any_ref
    d = extract_json(text)
    if not isinstance(d, dict):
        raise ValueError("no JSON object")

    def named(name: str, field: str) -> str:
        if check_name is not None and (why := check_name(field, name)):
            raise ValueError(why)
        return name

    rows = [c for c in d.get("claims") or [] if isinstance(c, dict)]
    beside_figure = any(c.get("kind") == "diagram" for c in rows)
    names = {p: _short_name(p) for p in (text_field(c, "short") for c in rows)}
    items: list[Item] = []
    for c in rows:
        short = names[text_field(c, "short")]
        kind = settle_kind(c.get("kind") if c.get("kind") in KINDS else "claim", text_field(c, "prose"), beside_figure=beside_figure)
        symbols = c.get("symbols") if isinstance(c.get("symbols"), dict) else {}
        depends = [names.get(x, x) for x in (c.get("depends_on") or []) if isinstance(x, str)]     # a row of this reply by its name as kept
        if c.get("kind") == "note" and kind == "question":          # the rows a note named are what the question is about
            depends += [x.strip() for x in (c.get("about") or []) if isinstance(x, str) and is_ref(x) and x.strip() not in depends]
        fields: dict = {"symbols": {str(k): str(v) for k, v in symbols.items()}, "depends_on": depends}
        # the notion a definition defines, as written
        if kind == "definition" and (d_ := named(text_field(c, "defines", False) or "", "defines")):
            fields["defines"] = d_
        # the variables an assumption fixes, as written
        if kind == "assumption" and (f_ := [named(str(x).strip(), "fixes") for x in (c.get("fixes") or [])
                                            if isinstance(x, (str, int)) and str(x).strip()]):
            fields["fixes"] = f_
        # the rows a note names, by identifier; anything else the model wrote here is dropped
        if kind == "note":
            fields["about"] = [x.strip() for x in (c.get("about") or []) if isinstance(x, str) and is_ref(x)]
            # a note on how the rows are arranged (a section, an order): the writer's to act on, not a brief to its jobs
            if c.get("editing") is True:
                fields["editing"] = True
        items.append(Item(kind=kind, text=text_field(c, "prose"), name=short, fields=fields))
    return Parsed(reading=text_field(d, "reading", False) or "", items=items,
                  agrees=bool(d.get("agrees_with_record", True)), disagreement=text_field(d, "disagreement", False))


def compose(reading: Reading, context: Context, *, image: bool, settled: str | None = None) -> str:
    """The user message beside CONJECTURER. Four cases: a transcription a person confirmed over the model's differing
    reading (`settled`, no image); text known exactly (no image); no transcription, the image to be read; a
    transcription with the image, or without it when the model reads text only (`image` false)."""
    existing = "\n".join(f"- {r.ref or '?'} ({r.name}): {r.text}" for r in context.rows) or "(none)"
    exact = "".join(f"\n- {s}" for s in context.exact)
    text, kind = reading.record, reading.kind or "group"
    if settled is not None:
        return (f"Kind of ink: {kind}.\nRecogniser's transcription (the record), confirmed by the mathematician: where a reading "
                f"of the image differed from it ({settled}), the transcription is right.\n{text}\n\n"
                f"Claims already on the page:\n{existing}\n\nThere is no image. Write the rows from this transcription exactly "
                f"as it reads, with \"reading\" the transcription and \"agrees_with_record\": true, and reply with the JSON.")
    if reading.exact:
        return (f"Kind of ink: typed text.\nTyped by the mathematician with the keyboard (exact, not a transcription; the record):\n"
                f"{text}\n\nClaims already on the page:\n{existing}\n\nThere is no image. Write the rows from this text exactly as it "
                f"reads, with \"reading\" this text and \"agrees_with_record\": true, and reply with the JSON.")
    if reading.text is None and reading.description is None:
        return (READ_INK + (f"\nParts of this ink were typed by the mathematician with the keyboard; they read exactly:{exact}" if exact else "")
                + f"\n\nClaims already on the page:\n{existing}\n\nRead the image and reply with the JSON.")
    return (f"Kind of ink: {kind}.\nRecogniser's transcription (the record):\n{text}\n\n"
            + (f"Parts of this ink were typed by the mathematician with the keyboard; they read exactly:{exact}\n"
               f"Where the transcription differs from them, they are right.\n\n" if exact else "")
            + f"Claims already on the page:\n{existing}\n\n"
            + ("Read the image and reply with the JSON." if image else
               "There is no image: write the rows from the transcription, and reply with the JSON."))


MATHEMATICS = Profile(
    id="mathematics", label="Mathematics",
    description="Handwritten mathematics and sketches: formulas in LaTeX between dollars, prose as text, a drawing "
                "described on its own line; then rows: claims, definitions, assumptions, examples, questions, notes, diagrams.",
    reading=UNIFIED, items=CONJECTURER, kinds=KINDS, compose=compose, parse=parse,
    split=partial(split, "unified"), reading_sampling=dict(SAMPLING["unified"]), items_sampling={"temperature": 0.2})


def reading_profile(prompt: str) -> Profile:
    """MATHEMATICS reading with another of stevin_ink.prompts.PROMPTS (expression, group, diagram, unified), its sampling
    and its way of splitting the reply: the bench's routes."""
    if prompt not in PROMPTS:
        raise ValueError(f"unknown prompt {prompt!r}; one of {', '.join(PROMPTS)}")
    return replace(MATHEMATICS, reading=PROMPTS[prompt], reading_sampling=dict(SAMPLING[prompt]), split=partial(split, prompt))
