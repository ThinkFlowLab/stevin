"""Sage, the statement stage.

Sage is the formalisation pipeline of Thomas Hirtz, Farzad Jafarrahmani, Abdelmouksit Sagueni, Xiang Zhou, Wenping Deng
and Liang Zhang (Huawei Lagrange Center), *Sage: Formalization with Semantic Correction*, arXiv:2609.35790. The paper
publishes no code or prompts; this is written from its description (§4, App. B, App. C), and every departure from it is
named here.

Four role-isolated stages write a first statement: the Distiller (domain, assertion or question), the Preprocessor (a
Declarative Normal Form: supporting objects as signatures, numbered hypotheses, the goal), the Formalizer (Lean with
Mathlib's notions, an anti-trivialisation guard) and the Formatter (a standalone file, the mathematics untouched). Then
a correction loop of up to T rounds exits only on Compile ∧ Sage-SM: the Verifier compiles, the Rater scores seven gated
dimensions and drafts a repair (compiled before the Corrector sees it), and the Corrector gets the first k errors, the
Rater's failing dimensions with rationales, its compiled draft and a log of prior failed attempts.

Chosen in the gear (config/formaliser.toml, server/pipeline.py), and the default on the author's judgement after a
bench against the Formaliser and use. The Formaliser stays a choice.

Departures from the paper:
- The Verifier is our gates as well as the compiler: one theorem, named as asked, one `sorry`, no `admit`, `axiom` or
  `native_decide`, and for a claim the trivial copy (agents/formaliser.check_statement). A gate's refusal goes to the
  Corrector as a compile error does.
- The Formalizer and the Corrector may look Mathlib up (`mathlib.search`, `mathlib.get`; the paper's stages have no
  tools), and the Corrector's compile feedback carries the name check (`mathlib_index.near`), as the prover's does.
- Supporting definitions are a listed preamble, shown whole in the row's detail before signing (R-12, "zero or listed").
- A Lean statement the mathematician wrote in a note on the row is compiled verbatim before Sage runs.
- Only claims and worked examples come here; a question is the Genius's. The Distiller's verdict is kept, not obeyed.
- The Rater's cutoffs are ours: the paper does not give its own. Missing, Wrong and Extra must be empty; the four scores
  must reach CUTOFFS.
- After T rounds without Compile ∧ Sage-SM, the last statement that compiled is returned with the Rater's objections as
  its gaps, for the mathematician to read before signing; the paper's loop just ends.
- Settings: reasoning on at the endpoint's effort ([agents.sage]), the workspace's usual temperature, no token limit
  of our own (R-109); the paper's Table 9 gives temperature 0.6 and 16 384 tokens, and does not say whether thinking was
  on. How much each stage reasons is in the ledger, by tag (sage.distiller, …)."""

from __future__ import annotations

import dataclasses

import re

from agents.prompts import (page_tools_block, FORMALISER_LOOKUP, SAGE_CORRECTOR, SAGE_DISTILLER, SAGE_FORMALIZER, SAGE_FORMATTER,
                            SAGE_PREPROCESSOR, SAGE_RATER)
from agents.schemas import extract_json, extract_lean
from agents.tools import run_with_tools
from agents import edits

ROUNDS = 5                      # T, as on Omni-MATH (App. C.3)
K_ERRORS = 3                    # the first k compiler errors go to the Corrector, the first one first (App. B.2); kept against
                                # the rule of whole outputs on purpose: the later errors mostly follow from the first
CUTOFFS = {"semantic_match": 8, "exactness": 5, "naturality": 5, "descriptive_precision": 5}   # ours: the paper gives none
_LEAN_BLOCK = re.compile(r"```lean4?\s*\n(.*?)```", re.S)



def round_verdict(st, problem: str | None, fails: list[str]) -> str:
    """A round of Sage in a few words, for the row's overview: what the Verifier found, then the Rater."""
    from agents import formaliser
    if st is not None:
        said = "compiled"
    elif problem == formaliser.TRIVIAL:
        said = "refused as trivially true (closed by rfl, trivial or a hypothesis)"
    elif (problem or "").startswith("compiler errors"):
        said = "does not compile: " + formaliser.problem_line(problem)[:120]
    else:
        said = "refused: " + formaliser.problem_line(problem or "")[:120]
    return said + ("; the Rater objects: " + ", ".join(fails) if fails else "; the Rater: passes")

async def _nop(text: str) -> None:
    return None


def failing(rating: dict) -> list[str]:
    """The Rater's dimensions that fail the gate (Sage-SM): any component missing, wrong or extra, or a score below its
    cutoff. A rating that could not be read fails as a whole."""
    if not isinstance(rating, dict) or not rating:
        return ["the rating could not be read"]
    out = [k for k in ("missing", "wrong", "extra") if rating.get(k)]
    for k, cut in CUTOFFS.items():
        try:
            if float(rating.get(k)) < cut:
                out.append(k)
        except (TypeError, ValueError):
            out.append(k)
    return out


def rating_text(rating: dict, fails: list[str]) -> str:
    """The Rater's failing dimensions with their rationales, as the Corrector reads them."""
    why = rating.get("rationales") if isinstance(rating.get("rationales"), dict) else {}
    lines = []
    for k in fails:
        v = rating.get(k)
        shown = "; ".join(map(str, v)) if isinstance(v, list) else str(v)
        lines.append(f"- {k}: {shown}" + (f" — {why.get(k)}" if why.get(k) else ""))
    return "\n".join(lines)


async def _json(llm, system: str, user: str, tag: str, temperature: float, *, tools=None, lookup: int = 0, page: list | None = None,
                page_calls: int = 0, log=print, extra: list | None = None) -> tuple[dict, str, str | None]:
    """One stage's call: (its JSON, its text, its model). With `tools`, the stage may look Mathlib up first; with `page`,
    it may read rows of the page (page.get, page.search)."""
    mathlib = list(tools or []) if lookup else []
    on_page = list(page or []) if page_calls else []
    messages = [{"role": "system", "content": system + (f"\n\n{page_tools_block(page_calls)}" if on_page else "")
                 + (f"\n\n{FORMALISER_LOOKUP.format(calls=lookup)}" if mathlib else "")},
                {"role": "user", "content": user}]
    if mathlib or on_page or extra:
        # `extra`: the corrector's file.edit on the statement it is shown, its own allowance of calls
        r, why = await run_with_tools(llm, messages, on_page + mathlib + list(extra or []), tag=tag, lean_calls=lookup + (8 if extra else 0),
                                      page_calls=page_calls, log=log, temperature=temperature)
        if r is None:
            return {}, "", None
    else:
        r = await llm.chat(messages, temperature=temperature, tag=tag, cache=False)
    text = r.get("content") or ""
    d = extract_json(text)
    return (d if isinstance(d, dict) else {}), text, r.get("model")


def from_notes(context: str) -> list[str]:
    """The Lean statements written in the row's notes, fenced, each with a `theorem`: compiled verbatim before Sage runs.
    A rule on text (R-237) that picks fenced blocks out of a row's notes; each is compiled verbatim before Sage runs."""
    return [b for b in _LEAN_BLOCK.findall(context or "") if re.search(r"^\s*theorem\b", b, re.M)]


def _errors(problem: str) -> list[dict]:
    """A Verifier's problem as error records ("12:4 unknown identifier …" lines), for the name check."""
    out = []
    for line in (problem or "").splitlines():
        m = re.match(r"(\d+):(\d+) (.*)", line)
        if m:
            out.append({"line": int(m.group(1)), "col": int(m.group(2)), "text": m.group(3)})
    return out or ([{"line": 0, "col": 0, "text": problem}] if problem else [])


def _first_errors(problem: str, k: int = K_ERRORS) -> str:
    lines = [l for l in (problem or "").splitlines() if l.strip()]
    if lines and lines[0].startswith("compiler errors"):
        errs = lines[1:]
        return "compiler errors, the first one first:\n" + "\n".join(errs[:k]) + (f"\n(and {len(errs) - k} more, which may follow from these)" if len(errs) > k else "")
    return problem


async def statement(llm, kernel, claim: dict, context: str, theorem: str, *, temperature: float = 0.2, mathlib: str = "",
                    rejected: list[str] = (), reason: str = "", refuters: list[str] = (), tools=None, lookup: int = 6,
                    tried: list | None = None, log=print, progress=_nop, page_tools: list | None = None, page_calls: int = 8) -> dict | None:
    """A statement for the claim through Sage's stages and correction loop: the fields `check_statement` gives, with
    "pipeline": "sage", the rounds and the Rater's verdict; or None, each failed round in `tried` (point 11's reason)."""
    from agents import formaliser
    from agents.lean_tools import repair_names
    kind = claim.get("kind") or "claim"
    tried = tried if tried is not None else []

    async def verify(lean: str, d: dict, rnd: int, label: str = "the statement") -> tuple[dict | None, str | None]:
        st, problem = await formaliser.check_statement(kernel, lean, d, theorem, kind, model=d.get("_model"), attempt=rnd,
                                                       progress=progress, label=label)
        if st and await formaliser.same_as_any(kernel, st["lean"], list(rejected)):
            return None, formaliser.REJECTED
        if st and refuters and (body := await formaliser.refuted_by(kernel, st["lean"], theorem, list(refuters))):
            return None, formaliser.still_refuted(body)
        return st, problem

    # a Lean statement the mathematician wrote in a note on the row goes first, verbatim
    for block in from_notes(context):
        st, problem = await verify(block, {}, 0, label="the note's statement")
        if st:
            log(f"sage: {claim.get('short')}: the note's Lean compiled as it stands; Sage did not run")
            return {**st, "pipeline": "sage", "rounds": 0, "fromNote": True}
        log(f"sage: the note's Lean did not pass: {formaliser.problem_line(problem)[:120]}")

    head0 = (f"Kind: {kind}\n\nThe statement: {claim['prose']}\n\n{context}" + (f"\n\n{mathlib}" if mathlib else "")
             + (f"\n\nWhy it is formalised again:\n{reason}" if reason else "")
             + ("\n\nThe statements the mathematician rejected; do not state any of them again:\n"
                + "\n".join(f"```lean\n{x.strip()}\n```" for x in rejected[-3:]) if rejected else ""))
    # Sage reads the page as the Formaliser does: what a stage pulls is kept whole and goes
    # to every later stage, the Rater included, so that each judges against the rows and not their index lines
    pulled: list[str] = []

    def keeping(t):
        async def handler(args):
            out = await t.handler(args)
            text = getattr(out, "text", None) or str(out)
            if text not in pulled and not text.startswith("refused"):
                pulled.append(text)
            return out
        return dataclasses.replace(t, handler=handler)
    page = [keeping(t) for t in page_tools or []]

    def head_now() -> str:
        return head0 + ("\n\nRows read from the page by the stages before:\n" + "\n\n".join(pulled) if pulled else "")
    await progress("Sage: the Distiller")
    dist, _, model = await _json(llm, SAGE_DISTILLER, head0, "sage.distiller", temperature, page=page, page_calls=page_calls, log=log)
    head = head_now()
    if dist.get("type") == "question":
        log(f"sage: the Distiller read {claim.get('short')} as a question; it is a {kind} here and is stated as one")
    await progress("Sage: the Preprocessor")
    pre, pre_text, _ = await _json(llm, SAGE_PREPROCESSOR, head + f"\n\nThe Distiller: {dist or '(no reading)'}", "sage.preprocessor",
                                   temperature, page=page, page_calls=page_calls, log=log)
    head = head_now()
    dnf = pre_text if pre else "(no normal form)"
    await progress("Sage: the Formalizer")
    form, form_text, model = await _json(llm, SAGE_FORMALIZER, head + f"\n\nThe Declarative Normal Form:\n{dnf}\n\nTheorem name: {theorem}",
                                         "sage.formalizer", temperature, tools=tools, lookup=lookup, page=page, page_calls=page_calls, log=log)
    head = head_now()                            # the Rater and the Corrector read what every stage read
    await progress("Sage: the Formatter")
    r = await llm.chat([{"role": "system", "content": SAGE_FORMATTER},
                        {"role": "user", "content": "```lean\n" + extract_lean(form.get("lean") or form_text).strip() + "\n```"}],
                       temperature=temperature, tag="sage.formatter", cache=False)
    lean = extract_lean(r.get("content") or form.get("lean") or form_text)
    d = {"audit": form.get("audit") or [], "gaps": form.get("gaps") or [], "_model": model}

    history: list[str] = []
    best = None                                  # the last statement that compiled, with what the Rater said of it
    for rnd in range(1, ROUNDS + 1):
        await progress(f"Sage: round {rnd} of {ROUNDS}, the Verifier")
        st, problem = await verify(lean, d, rnd)
        await progress(f"Sage: round {rnd} of {ROUNDS}, the Rater")
        rating, _, _ = await _json(llm, SAGE_RATER, head + f"\n\nThe Lean statement:\n```lean\n{lean.strip()}\n```", "sage.rater", temperature, log=log)
        fails = failing(rating)
        log(f"sage: {claim.get('short')} round {rnd}: " + ("compiled" if st else f"refused: {formaliser.problem_line(problem)[:160]}")
            + (f"; the Rater: {', '.join(fails)}" if fails else "; the Rater: passes"))
        await progress(f"Sage: round {rnd} of {ROUNDS}: {round_verdict(st, problem, fails)}")     # the overview's (R-292)
        if st and not fails:
            return {**st, "pipeline": "sage", "rounds": rnd, "rater": {k: rating.get(k) for k in CUTOFFS}}
        if st:
            best = (st, fails, rating, rnd)
        why = _first_errors(problem or "") + (("\n" if problem else "") + "the Rater: " + ", ".join(fails) if fails else "")
        tried.append({"attempt": rnd, "lean": lean, "problem": problem or ("compiled, but the Rater says: " + rating_text(rating, fails))})
        history.append(f"Round {rnd}:\n```lean\n{lean.strip()}\n```\nfailed: {why}")
        if rnd == ROUNDS:
            break
        # the Rater's draft is compiled before the Corrector sees it (App. B.4)
        draft = extract_lean(rating.get("draft")) if isinstance(rating.get("draft"), str) and rating["draft"].strip() else ""
        draft_said = ""
        if draft.strip():
            dst, dproblem = await verify(draft, {}, rnd, label="the Rater's draft")
            draft_said = (f"The Rater's draft:\n```lean\n{draft.strip()}\n```\n"
                          + ("It compiles and passes the gates." if dst else f"It does not compile: {_first_errors(dproblem or '')}"))
        hint = ""
        if problem and problem.startswith("compiler errors"):
            hint, _ = repair_names(_errors(problem))
        await progress(f"Sage: round {rnd} of {ROUNDS}, the Corrector")
        holder = {"text": lean.strip()}              # the statement as shown to the corrector, which file.edit changes
        corr, corr_text, model = await _json(
            llm, SAGE_CORRECTOR,
            head + f"\n\nThe Declarative Normal Form:\n{dnf}\n\nTheorem name: {theorem}\n\nThe current statement:\n```lean\n{lean.strip()}\n```\n\n"
            + (f"The Verifier: {_first_errors(problem)}\n\n" if problem else "The Verifier: it compiles and passes the gates.\n\n")
            + (f"{hint}\n\n" if hint else "")
            + (f"The Rater's failing dimensions:\n{rating_text(rating, fails)}\n\n" if fails else "")
            + (f"{draft_said}\n\n" if draft_said else "")
            + "Prior failed attempts, and why each failed:\n" + "\n\n".join(history[-4:]) + "\n\n"
            + edits.hint(llm, what="statement (the current statement above)", after='with the JSON without "lean"'),
            "sage.corrector", temperature, tools=tools, lookup=lookup, log=log, extra=[edits.text_tool(holder, what="statement")])
        corr = edits.with_edit(corr, "lean", holder, lean.strip())     # changed by file.edit, not written again whole
        lean = extract_lean(corr.get("lean") or corr_text)
        d = {"audit": corr.get("audit") or d["audit"], "gaps": corr.get("gaps") or [], "_model": model}
    if best:
        st, fails, rating, rnd = best
        said = rating_text(rating, fails).replace("\n", " ")
        log(f"sage: {claim.get('short')}: no round passed the Rater; the statement of round {rnd} compiled and is shown with its objections")
        return {**st, "pipeline": "sage", "rounds": ROUNDS, "gaps": list(st.get("gaps") or []) + [f"Sage's Rater, not satisfied: {said}"],
                "rater": {k: rating.get(k) for k in CUTOFFS}}
    return None
