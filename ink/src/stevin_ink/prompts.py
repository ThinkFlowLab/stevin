"""What a model is told to read ink, and how its reply is split. The reading is the record (R-29), so the
transcription prompts forbid correction: a general vision-language model tends to fix a writer's
mistakes when asked to transcribe (the FERMAT study), which would hide the errors a reader must catch.

`unified` is the one prompt for any selection; the three per-kind prompts are kept for the bench.
"""

from __future__ import annotations

import re

# Uni-MuMER's own prompt, verbatim from its training data (preprocess/examples/mathnet_hmer).
EXPRESSION = ("I have an image of a handwritten mathematical expression. "
              "Please write out the expression of the formula in the image using LaTeX format.")

GROUP = ("Transcribe this handwritten page exactly as written. One output line per handwritten line, "
         "in reading order. Write mathematics in LaTeX and prose as plain text. Keep every error, "
         "crossing-out or oddity you see; do not correct, solve, simplify or complete anything. "
         "Output the transcription only.")

DIAGRAM = ("Describe this hand-drawn diagram in plain prose: the shapes, their arrangement, any labels, "
           "marks or numbers written on it, exactly as drawn. Do not interpret what it means beyond "
           "what is on the page, and do not add mathematics that is not written there.")

# One prompt for any selection, whatever is in it. The three-way split costs a
# classification that a lasso around a sentence, a formula and a sketch together cannot get right: the
# selection gets one kind, and `diagram` throws the formula's LaTeX away. A model that reads prose,
# mathematics and drawings needs no split. Bench it against the split with `./stevinctl bench recog` before
# it replaces anything.
UNIFIED = ("Transcribe this handwritten page exactly as written, and describe any drawing on it. Output one "
           "line per handwritten line, in reading order: prose as plain text, and every formula in LaTeX between "
           "$...$ so it can be typeset, e.g. Pick $\\theta \\in (0,1)$ at random. For each "
           "drawing output one further line beginning 'Diagram:' describing in plain prose its shapes, their "
           "arrangement and the labels written on them, without interpreting what they mean. A page holding both "
           "writing and a drawing must produce both: never leave one of them out, and where there is no drawing "
           "write no such line. Keep every error, crossing-out "
           "or oddity you see; do not correct, solve, simplify or complete anything. No preamble and no "
           "commentary: output those lines only.")

# What the model writes itself, in a language the caller names; what is written is never translated, since the
# reading is the record. Added to the prompts only when a language is given: without one they are as before.
LANGUAGE = ("Language: write every description of a drawing, and the text and name of every item, in {language}. "
            "Transcribe what is written exactly as written, in its own language and notation: never translate it.")


def language_line(language: str | None) -> str:
    """The sentence to append to a prompt for `language` (a language's name as the model reads it, such as
    "Simplified Chinese"), after a blank line; empty when no language is given."""
    name = (language or "").strip()
    return f"\n\n{LANGUAGE.format(language=name)}" if name else ""


PROMPTS = {"expression": EXPRESSION, "group": GROUP, "diagram": DIAGRAM, "unified": UNIFIED}

# Uni-MuMER's evaluation used temperature 0.2 (README); the transcription and description are greedy. No token limit:
# a reading cut at one is a misreading; the prompts ask for those lines only (R-109).
SAMPLING = {
    "expression": {"temperature": 0.2},
    "group": {"temperature": 0.0},
    "diagram": {"temperature": 0.0},
    "unified": {"temperature": 0.0},
}

_MATHY = re.compile(r"[\\^_{}]|\\\(|\$")


def split(kind: str, content: str) -> dict:
    """A reply to the prompt `kind` as {latex, text, description}: the writing, its lines that hold mathematics, and
    the drawing described. A `unified` reply may hold both: transcribed lines, and the lines the model marked as
    drawings (`Diagram: ...`)."""
    content = content.strip()
    if kind == "expression":
        latex = content.strip("$ ").strip()
        return {"latex": latex, "text": latex, "description": None}
    if kind == "group":
        lines = [l.rstrip() for l in content.splitlines() if l.strip()]
        return {"latex": "\n".join(l for l in lines if _MATHY.search(l)), "text": "\n".join(lines), "description": None}
    if kind == "unified":
        lines = [l.rstrip() for l in content.splitlines() if l.strip()]
        drawn = [l for l in lines if l.lstrip().lower().startswith("diagram:")]
        written = [l for l in lines if l not in drawn]
        return {"latex": "\n".join(l for l in written if _MATHY.search(l)) or None,
                "text": "\n".join(written) or None,
                "description": "\n".join(drawn) or None}
    return {"latex": None, "text": None, "description": content}
