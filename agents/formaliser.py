"""The Formaliser: a Lean statement from a claim, a read-back of that Lean in textbook notation (R-11), a
definitions audit, and a statement event that waits for the mathematician's signature (R-10, R-14). Every
rule is a gate here, not a prompt.

One formalisation per request, with no second, independent formalisation to agree with: two readings of handwriting
differ whenever the ink is ambiguous, which says little, and a comparison of elaborated terms counts `Set.univ`
against `⊤` as disagreement. A statement that does not say what the ink means is corrected by
changing the ink and lassoing again, or by re-formalising at another temperature.
"""

from __future__ import annotations

import asyncio
import json
import re

from agents import assumptions as page_assumptions, definitions, page_lean
from agents.faults import fault
from kernel import leanid, outline
from kernel.certificate import PERMITTED_AXIOM_SET as PERMITTED
from agents.bus import PageBus, new_id
from agents.context import named_block, page_context
from agents.kernel_client import KernelClient
from agents.prompts import (FORMALISER_CHAIN, FORMALISER_LOOKUP, FORMALISER_READBACK, FORMALISER_STATEMENT, FORMALISER_TRIVIAL,
                            page_tools_block)
from agents.schemas import extract_json, extract_lean, name_too_long
from agents.tools import page_tools, run_with_tools
from agents import edits
from server.negation import negation

MAX_ATTEMPTS = 3


def theorem_name_for(short: str) -> str:
    return "claim_" + re.sub(r"[^a-z0-9]+", "_", short.lower()).strip("_")


def module_name_for(short: str, version: int) -> str:
    return "C" + "".join(w.capitalize() for w in re.split(r"[^A-Za-z0-9]+", short) if w) + f"V{version}"


def rename_theorem(source: str, new: str) -> str:
    """The file's first theorem named `new`, at the name Lean's parser read (a universe list kept); the caller asked
    Lean for the outline of `source` first. Unchanged when Lean reads no theorem."""
    from agents import lean_read, lean_shape as sh
    thms = sh.theorems(lean_read.cached(source))
    return sh.renamed(source, thms[0], new) if thms else source


# Tactics that prove only what is true by unfolding, by `True` or by a hypothesis, never a fact of mathematics:
# `(1 : ℝ) + 1 = 2` survives them (instances are not unfolded), `2 * π * r = 2 * π * r` and `a ∈ Set.univ` do not
# (checked against the kernel).
TRIVIAL_TACTICS = ("intros", "try and_intros", "all_goals first | with_reducible rfl | exact trivial | assumption")
TRIVIAL = ("the statement is trivially true (by unfolding, by True, or by restating a hypothesis), so it says nothing "
           "about the claim: state the claim's mathematical content, with every notion it uses")


def trivial_copy(source: str, theorem: str, *, suffix: str = "_trivial", tactics: tuple[str, ...] = TRIVIAL_TACTICS) -> str | None:
    """The theorem again as `<theorem><suffix> : type_of% @<theorem>`, proved by `tactics`: Lean's own type of the
    statement, so no part of it is read from the text. None for no theorem. `suffix`, `tactics`: another copy, the
    triviality warning's (`trivial_by`)."""
    if not theorem or not source.strip():
        return None
    return f"theorem {theorem}{suffix} : type_of% @{theorem} := by\n" + "".join(f"  {tac}\n" for tac in tactics)


def _before_end(source: str, copies: list[str]) -> tuple[str, list[tuple[int, int]]]:
    """`source` with `copies` put before its last `end Page` (in the page's namespace, where the theorem's bare name is
    read), else at its end, and each copy's first and last lines (1-based)."""
    k = source.rfind("\nend Page")
    head, rest = (source[:k + 1], source[k + 1:]) if k >= 0 else (source.rstrip() + "\n", "")
    text, spans = head, []
    for copy in copies:
        text += "\n"
        start = text.count("\n") + 1
        text += copy
        spans.append((start, start + copy.rstrip("\n").count("\n")))
    return text + ("\n" + rest if rest else ""), spans


# The trivial step's proof (R-293): the gate's tactics and two that compute, so that `17 * 23 = 391` and `(2 : ℝ) < 3`
# are trivial too. A statement the model calls trivial is one this closes; it is then its proof, certified on Sign.
TRIVIAL_PROOF = ("intros", "try and_intros", "all_goals first | rfl | exact trivial | assumption | decide | norm_num")
NOT_TRIVIAL = "not trivial: Lean's trivial tactics and `decide`, `norm_num` do not close it"


def trivial_proof(lean: str, theorem: str) -> str:
    """The statement's file proved by the trivial step's tactics, under its frozen header (agents/search.theorem_parts)."""
    from agents.search import theorem_parts
    before, header, after = theorem_parts(lean, theorem)
    return before + header + "\n" + "".join(f"  {t}\n" for t in TRIVIAL_PROOF) + after


def with_proving_copy(source: str, theorem: str) -> tuple[str, tuple[int, int] | None]:
    """`with_trivial_copy`, with the trivial step's tactics: a copy that must close the statement (R-293)."""
    copy = trivial_copy(source, theorem, tactics=TRIVIAL_PROOF)
    if copy is None:
        return source, None
    out, spans = _before_end(source, [copy])
    return out, spans[0]


# Tactics that may prove a fact of mathematics, so no gate, only a warning in the row's detail before signing: a claim can follow
# from its own hypotheses by rewriting and a lemma such as `cosh ≥ 1`
TRIVIAL_BY = ("simp_all", "aesop")


async def trivial_by(kernel, lean: str, theorem: str, *, timeout_s: float = 30) -> str | None:
    """Whether the assembled statement follows from its own hypotheses by `simp_all` or `aesop`: one compile with a
    copy of the theorem per tactic after it, each copy's errors told apart by its lines. The first that closes it, or
    None (a compile that fails or times out says nothing)."""
    copies = [trivial_copy(lean, theorem, suffix=f"_by_{tac}", tactics=("intros", tac)) for tac in TRIVIAL_BY]
    if any(c is None for c in copies):
        return None
    source, spans = _before_end(lean, copies)
    try:
        c = await kernel.compile(source, [], timeout_s=timeout_s)
    except Exception:  # noqa: BLE001  (a warning, never a reason to lose the statement)
        return None
    errors = [x for x in c.get("messages") or [] if x.get("severity") == "error"]
    if any(not any(lo <= int(x.get("line") or 0) <= hi for lo, hi in spans) for x in errors):
        return None                                  # the file itself did not compile here: nothing is said
    for tac, (lo, hi) in zip(TRIVIAL_BY, spans):
        if not any(lo <= int(x.get("line") or 0) <= hi for x in errors):
            return tac
    return None


def with_trivial_copy(source: str, theorem: str) -> tuple[str, tuple[int, int] | None]:
    """The source with the trivial copy put before its last `end Page` (or at its end), and the copy's first and last
    lines (1-based). The copy states `type_of% @<theorem>`, so it reads nothing of the statement and carries no scope of
    its own. The `end Page` it finds is code's own (`page_lean.page_file` wrote the statement's file; R-235 lets code
    read its own format where it wrote it), and the file is compiled. Tests: tests/test_agents_pure.py."""
    copy = trivial_copy(source, theorem)
    if copy is None:
        return source, None
    out, spans = _before_end(source, [copy])
    return out, spans[0]


def split_messages(messages: list[dict], copy: int | tuple[int, int] | None) -> tuple[list[dict], list[dict]]:
    """Errors of the statement itself, and errors of its trivial copy: those within the copy's lines (a first line alone
    reaches to the end of the file, as a copy at the end of the file does). Anything else, the kernel's `#print axioms` after
    the file included, is the statement's."""
    errors = [m for m in messages if m.get("severity") == "error"]
    if copy is None:
        return errors, []
    lo, hi = copy if isinstance(copy, tuple) else (copy, 10 ** 9)
    inside = lambda m: lo <= int(m.get("line") or 0) <= hi        # noqa: E731
    return [m for m in errors if not inside(m)], [m for m in errors if inside(m)]


def gate(source: str, theorem: str, cmds: list[dict] | None = None) -> str | None:
    """Static checks before the compiler, on what Lean's parser read (`cmds`, the outline of `source`; read here when
    not given, by a caller that asked Lean first): one theorem, named as asked, `sorry` its body and nowhere in its
    statement, no `axiom`; then the scopes and the empty hypothesis. A `sorry`, `admit` or `native_decide` inside another
    declaration is the compile's to refuse (`definitions.assemble_statement`)."""
    from agents import lean_read, lean_shape as sh
    cmds = lean_read.cached(source) if cmds is None else cmds
    names = [c["name"] for c in sh.theorems(cmds)]
    if len(names) != 1:
        return f"the file must contain exactly one theorem, found {len(names)}"
    if names[0] != theorem:
        return f"the theorem must be named {theorem}"
    if not source.lstrip().startswith("import Mathlib"):
        return "the file must start with `import Mathlib`"
    bad = sorted({sh.word(c) for c in cmds if sh.word(c) in ("axiom", "opaque")})
    if bad:
        return f"forbidden: {', '.join(bad)}"
    thm = sh.theorems(cmds)[0]
    if not thm.get("sorryBody") or thm.get("sorryInSig"):
        return "exactly one `sorry`, as the theorem's body"
    return scopes(source, theorem, cmds) or empty_hypothesis(source, theorem, cmds)


NAMESPACE = ("no `namespace`: it renames the theorem ({ns}.{theorem}), and the kernel and the certificate check look for "
             "{theorem}; write the definitions at the top level, or in a `noncomputable section`")
VARIABLE = ("no `variable`: it adds hypotheses to the theorem that its own declaration does not show, so the frozen "
            "statement, its read-back and its negation would leave them out; put every hypothesis in the theorem itself")


def scopes(source: str, theorem: str, cmds: list[dict] | None = None) -> str | None:
    """What a statement may not wrap its theorem in, read from Lean's parser (`cmds`): a `namespace` renames it, a
    `variable` adds hypotheses its declaration does not show, an `end` that closes nothing this file opened is an error
    the compiler reports after the theorem. A `section` or `noncomputable section`, named or not, with or without its
    `end`, is allowed: it changes neither."""
    from agents import lean_read
    cmds = lean_read.cached(source) if cmds is None else cmds
    open_: list[str] = []
    for c in cmds:
        k = c.get("kind")
        if k == "namespace":
            return NAMESPACE.format(ns=c.get("label") or "?", theorem=theorem)
        if k == "variable":
            return VARIABLE
        if k in ("section", "noncomputableSection"):
            open_.append(c.get("label") or "")
        elif k == "end":
            if not open_ or open_[-1] != (c.get("label") or ""):
                said = ("end " + c["label"]) if c.get("label") else "end"
                return f"`{said}` closes no section this file opened: remove it"
            open_.pop()
    return None


def empty_hypothesis(source: str, theorem: str, cmds: list[dict] | None = None) -> str | None:
    """A hypothesis of type `True` (a model's `(h2 : True)`) stands for one that could not be stated: it says nothing,
    and a reader passes it as vacuous. Read from the binder groups Lean's parser read (`cmds`)."""
    from agents import lean_read, lean_shape as sh
    cmds = lean_read.cached(source) if cmds is None else cmds
    thm = next((c for c in sh.theorems(cmds) if c["name"] == theorem), None)
    for g in (thm or {}).get("binderGroups") or []:
        if " ".join(outline.text_of(source, g.get("type")).split()) == "True":
            return "a hypothesis of type `True` says nothing: state the hypothesis it stands for, or drop it"
    return None


async def _nop(text: str) -> None:
    return None


async def check_statement(kernel: KernelClient, lean: str, d: dict, theorem: str, kind: str, *, model=None, attempt: int = 1,
                          progress=_nop, label: str = "statement", trivial: bool = False) -> tuple[dict | None, str | None]:
    """One proposed statement through every gate: the file's shape, the compiler, and for a claim the trivial copy.
    Returns (the statement's fields, None) or (None, the problem to send back). `trivial`: the statement is said to be
    trivial, and its copy must close it instead (R-293).

    The file compiled is put together by code (R-155, doc/spec/3-statements/page-history-and-review.md): the page's
    definition rows the theorem reaches, then the theorem, inside `namespace Page` (agents/definitions.assemble_statement).
    A definition the model writes before its theorem is the page's own when the page has it, a refusal when the page
    defines that name otherwise, and a proposed definition row when it is new."""
    lean = extract_lean(lean)
    if not lean.lstrip().startswith("import"):
        lean = "import Mathlib\n\n" + lean
    # the page's own namespace, copied from a statement the model read, is code's to write: dropped here (else a round is
    # spent on it), never another namespace
    lean = page_lean.without_page_scope(lean)
    # as Lean's parser reads it: `lemma` written `theorem`, and the one theorem named as asked, at the places Lean read
    from agents import lean_read, lean_shape as sh
    cmds = (await lean_read.outlines(kernel, [lean]))[0]
    if any(c.get("keyword") == "lemma" for c in sh.declarations(cmds)):
        lean = sh.as_theorem(lean, cmds)
        cmds = (await lean_read.outlines(kernel, [lean]))[0]
    thms = sh.theorems(cmds)
    if len(thms) == 1 and thms[0]["name"] != theorem:
        lean = sh.renamed(lean, thms[0], theorem)
        cmds = (await lean_read.outlines(kernel, [lean]))[0]
    reason = gate(lean, theorem, cmds)
    if reason:
        return None, reason
    pa = page_assumptions.PAGE_ASSUMPTIONS.get() or {}
    mine = (pa.get("claims") or {}).get(theorem) or {}
    assume = ({"rows": pa["rows"], "setAside": mine.get("setAside") or []}
              if pa.get("rows") and kind in ("claim", "example") and not mine.get("selfContained") else None)
    got, problem = await definitions.assemble_statement(kernel, lean, theorem, kind,
                                                        trivial_copy=with_proving_copy if trivial else with_trivial_copy,
                                                        split_messages=split_messages, defs=definitions.PAGE_DEFS.get(),
                                                        progress=progress, label=label, attempt=attempt, assume=assume,
                                                        trivial_wanted=trivial)
    if got is None:
        return None, {"TRIVIAL": TRIVIAL, "NOT_TRIVIAL": NOT_TRIVIAL}.get(problem, problem)
    taken = await definitions.notion_taken(kernel, [p for p in got.get("proposed") or [] if not p.get("rowId")])
    if taken:
        return None, taken
    drift = None
    if pa.get("rows") and kind in ("claim", "example"):
        # what it assumes of the page's variables against the signed assumptions, shown before the signature
        try:
            drift = await page_assumptions.drift(kernel, got["lean"], theorem, pa["rows"],
                                                 definitions.available(((definitions.PAGE_DEFS.get() or {}).get("table")) or []),
                                                 under_rows=[r for r in pa["rows"] if r["claimId"] in {a["claimId"] for a in got.get("assumptions") or []}])
        except Exception as e:          # a comparison that fails says nothing; the statement stands without it
            fault("assumptions", f"drift of {theorem}: {e!r}"[:300])
    audit = [a for a in (d.get("audit") or []) if isinstance(a, dict) and a.get("notion")]
    gaps = [str(g).strip() for g in (d.get("gaps") or []) if str(g).strip()]
    # R-12: zero declarations beyond the page's definition rows; a new one is a row of its own, shown
    # with its own Sign in the row's detail (`proposed`), never part of the statement
    return {"lean": got["lean"], "audit": audit, "gaps": gaps, "attempts": attempt, "compileSeconds": got.get("compileSeconds"),
            "preamble": [], "preambleLean": [], "model": model, "defs": got["defs"], "proposed": got["proposed"],
            "offers": got.get("offers") or [], "uses": got["uses"], "reach": got["reach"], "shadows": got["shadows"],
            "assumptions": got.get("assumptions") or [], **({"dropped": got["dropped"]} if got.get("dropped") else {}),
            **({"drift": drift} if drift else {})}, None


_HASHES: dict[str, str | None] = {}


async def statement_hash(kernel, lean: str) -> str | None:
    """The elaborated type's hash of a statement file's theorem (Lean's `typeHash`, `kernel/decls.py`): the same for
    two statements of one fact however their binders are named, by sha of the text, asked once. None when Lean reads no
    theorem in it or it does not compile."""
    import hashlib
    from agents import lean_read, lean_shape as sh
    key = hashlib.sha256(lean.encode()).hexdigest()
    if key not in _HASHES:
        thms = sh.theorems((await lean_read.outlines(kernel, [lean]))[0])
        h = None
        if thms:
            c = await kernel.compile(lean, [thms[0]["name"]], inspect=True)
            h = ((c.get("inspect") or {}).get(thms[0]["name"]) or {}).get("typeHash")
        _HASHES[key] = h
    return _HASHES[key]


async def same_statement(kernel, a: str, b: str) -> bool:
    """The same statement up to layout and the names of its binders, as Lean elaborates both (a re-formalization can
    rename the hypotheses of the rejected Lean and keep its flaw): their theorems' `typeHash` equal. The order of the
    hypotheses counts: a reordered statement is another elaborated type."""
    if a == b:
        return True
    ha, hb = await asyncio.gather(statement_hash(kernel, a), statement_hash(kernel, b))
    return bool(ha) and ha == hb


async def same_as_any(kernel, lean: str, others: list[str]) -> bool:
    return any(await asyncio.gather(*[same_statement(kernel, lean, o) for o in others])) if others else False


def refutation_body(solution: str) -> str | None:
    """The tactic block of a refuting certificate's `…_neg` theorem: the counterexample, as the kernel accepted it."""
    lines = (solution or "").splitlines()
    start = next((i for i, l in enumerate(lines) if l.lstrip().startswith("theorem ") and "_neg" in l.split(":")[0]), None)
    if start is None:
        return None
    j = next((i for i in range(start, len(lines)) if lines[i].rstrip().endswith(":= by")), None)
    body = [l for l in lines[j + 1:] if l.strip()] if j is not None else []
    return "\n".join(body) + "\n" if body else None


async def refuted_by(kernel: KernelClient, lean: str, theorem: str, bodies: list[str]) -> str | None:
    """The first counterexample of `bodies` that refutes this statement too: the statement's negation, derived in code,
    compiled with that proof, clean and on the permitted axioms (a claim shown a refuted row's counterexample can restate
    that row with its conjunction turned round). None when none does."""
    neg = negation(lean, theorem)
    if not neg:
        return None

    async def one(body: str) -> str | None:
        # the negation's own `sorry`, the file's last: the signed theorem above it keeps its own
        k = neg.rfind("  sorry\n")
        c = await kernel.compile(neg[:k] + body + neg[k + len("  sorry\n"):], [theorem + "_neg"])
        errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
        axioms = set((c.get("axioms") or {}).get(theorem + "_neg") or [])
        return body if not errors and axioms and axioms <= PERMITTED else None
    # every refuted row of the page, at once: one compile each, on the kernel's slots
    return next((b for b in await asyncio.gather(*[one(b) for b in dict.fromkeys(bodies)]) if b), None)


def labelled_body(ref: str, proof: str) -> str | None:
    """A refuted row's counterexample as `refuted_by` tries it, headed by a comment naming the row, so that a refusal says
    whose counterexample it was."""
    body = refutation_body(proof)
    return f"  -- the counterexample that refuted {ref}\n{body}" if body else None


def still_refuted(body: str) -> str:
    return ("a counterexample the kernel already accepted on this page refutes this statement too, so it is false as well; "
            "the kernel proved its negation with the same proof:\n```lean\n" + body.rstrip() + "\n```\nState the claim so that "
            "this case is excluded, as the mathematician's notes say where they say it")


REJECTED = ("this is the statement the mathematician rejected: they asked for the claim to be formalised again because it "
            "is not what they mean. Read their notes for this row and state the claim differently, as the notes say")


async def _one_statement(llm, kernel: KernelClient, claim: dict, context: str, theorem: str, *, temperature: float,
                         log, progress=_nop, label: str = "statement", mathlib: str = "", tools=None, page_calls: int = 8,
                         rejected: list[str] = (), reason: str = "", refuters: list[str] = (),
                         tried: list | None = None, lookup: int = 0) -> dict | None:
    """A statement that compiles and is not trivially true, or {"gap": ...} when Mathlib has nothing to state the
    claim with, or None; `tried` gets each refused attempt's Lean and why it was refused (the row says why). `context` is the page's index (agents/context.page_context): the definitions in full, the
    mathematician's notes, one line per other row; with `tools` (the page tools) the first turn may pull a row in full."""
    kind = claim.get("kind") or "claim"
    symbols = "\n".join(f"- {k}: {v}" for k, v in (claim.get("symbols") or {}).items()) or "(none)"
    # a re-formalization: the rejected statement and what was wrong with it come right under the claim, not among the
    # page's rows, where a note is ignored. Shown, not withheld: hidden, the model writes the same flaw in a shape the
    # gate does not know; shown, a copy is refused by the gate and the retry fixes it
    shown = []
    for lean in rejected:
        if not await same_as_any(kernel, lean, shown):
            shown.append(lean)
    shown = shown[-3:]
    rej = ("The earlier statement" + ("s" if len(shown) > 1 else "") + " of this claim, which the mathematician rejected; "
           "do not state " + ("any of them" if len(shown) > 1 else "it") + " again, in any form:\n"
           + "\n".join(f"```lean\n{s.strip()}\n```" for s in shown) + "\n\n") if shown else ""
    # without a rejected statement, a reason is a page that changed under the statement, not a fault in it
    why = ((f"What was wrong with the earlier statement of this claim; the new one must not have it:\n{reason}\n\n" if rejected
            else f"Why this claim is formalised again:\n{reason}\n\n") if reason else "")
    user = (f"Kind: {kind}\n\nClaim: {claim['prose']}\n\n{rej}{why}Symbols as used on the page:\n{symbols}\n\n"
            f"{context}\n\n" + (f"{mathlib}\n\n" if mathlib else "") + f"Theorem name: {theorem}"
            + ("\n\nThe mathematician rejected the earlier statement of this claim and asked for it to be formalised again; "
               "the notes for this row say what was wrong. Do not state it as before." if rejected else ""))
    system = FORMALISER_STATEMENT + (f"\n\n{page_tools_block(page_calls)}" if tools else "") \
        + (f"\n\n{FORMALISER_LOOKUP.format(calls=lookup)}" if lookup and any(t.name in LOOKUP_TOOLS for t in tools or []) else "")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    last = None
    gap_check = None
    kept = None
    holder: dict = {"text": ""}           # the model's last lean, as it wrote it (file.edit)
    last_d: dict = {}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        before = holder["text"]
        if attempt == 1 and tools:
            r, why = await run_with_tools(llm, messages, tools, tag="formaliser", page_calls=page_calls, lean_calls=lookup, log=log,
                                          temperature=temperature)
            if r is None:
                log(f"formaliser: {why}")
                return None
        else:
            r = await _reask(llm, messages, holder, temperature=temperature, log=log)
        if r.get("content") is None:
            log(f"formaliser: {r.get('error')}")
            return None
        d = extract_json(r["content"]) or {}
        d = edits.with_edit(d, "lean", holder, before, last_d)     # changed by file.edit, not sent again whole
        holder["text"], last_d = str(d.get("lean") or holder["text"] or ""), d
        if isinstance(d, dict) and d.get("gap") and not d.get("lean"):     # Mathlib has nothing to state the claim with
            log(f"formaliser: gap for {claim.get('short')}: {str(d['gap'])[:120]}")
            # checked by code before it stands: each notion said to be missing is searched for, and
            # what is found is shown once, to be used or refused with a reason
            missing = [m for m in (d.get("missing") or []) if isinstance(m, str)] or [str(d["gap"])]
            if gap_check is None:
                gap_check = await check_gap(missing, log=log)
                if gap_check["found"]:
                    messages = messages + [{"role": "assistant", "content": r["content"]}, {"role": "user", "content":
                        "Mathlib has these, which may be what you said it lacks:\n" + shown_found(gap_check["found"]) +
                        "\n\nUse them and write the statement; or reply with the gap again and say in \"why\" for each "
                        "why it does not fit. Reply with the JSON only."}]
                    continue
            return {"gap": str(d["gap"]).strip(), "model": r.get("model"), "searched": gap_check["searched"],
                    "found": [f["decl"] for f in gap_check["found"]], **({"why": str(d["why"])} if d.get("why") else {}),     # whole (R-111)
                    **({"unchecked": gap_check["unchecked"]} if gap_check["unchecked"] and not gap_check["found"] else {})}
        last, problem = await check_statement(kernel, d.get("lean") or r["content"], d, theorem, kind, model=r.get("model"),
                                              attempt=attempt, progress=progress, label=label)
        if last and await same_as_any(kernel, last["lean"], list(rejected)):     # a gate, not a request: the rejected Lean again
            last, problem = None, REJECTED
        if last and refuters and (body := await refuted_by(kernel, last["lean"], theorem, list(refuters))):
            last, problem = None, still_refuted(body)                          # the old counterexample still applies
        lacking = [g for g in (last or {}).get("gaps") or [] if _LACKS.search(g)]
        if last and lacking and gap_check is None and attempt < MAX_ATTEMPTS:
            # a statement that says a notion is missing from Mathlib is checked as a gap is: a model may state a scalar
            # integral because "Mathlib lacks the line integral", and Mathlib has curveIntegral
            gap_check = await check_gap(lacking, log=log)
            if gap_check["found"]:
                kept = last                 # if the next attempts fail, this statement still stands
                messages = messages + [{"role": "assistant", "content": r["content"]}, {"role": "user", "content":
                    "Your gaps say Mathlib lacks a notion; it has these, which may be it:\n" + shown_found(gap_check["found"]) +
                    "\n\nState the claim with them, or keep your statement and say in its gaps for each why it does not fit. "
                    "Reply with the JSON only."}]
                continue
        if last:
            return last
        log(f"formaliser: attempt {attempt}: {problem_line(problem)[:120]}")
        if tried is not None:
            tried.append({"attempt": attempt, "lean": extract_lean(d.get("lean") or r["content"]), "problem": problem})
        messages = messages + [{"role": "assistant", "content": r["content"]},
                               {"role": "user", "content": f"Rejected: {problem}\nReply with the corrected JSON only. " + edits.hint(llm, what="lean", after='with the JSON without "lean"')}]
    return kept


async def _reask(llm, messages: list[dict], holder: dict, *, temperature: float, log=print) -> dict:
    """An attempt after a refusal: the model may change its last lean with file.edit, sending only what
    changes, or send the JSON whole; without a last lean, a plain call as before."""
    if not holder.get("text"):
        return await llm.chat(messages, temperature=temperature, tag="formaliser")
    r, why = await run_with_tools(llm, messages, [edits.text_tool(holder, what="lean")], tag="formaliser", lean_calls=8,
                                  page_calls=0, log=log, temperature=temperature)
    return r if r is not None else {"content": None, "error": why}


def _def_module(short: str, version: int) -> str:
    """A definition's statement is never a challenge; its name only keeps the record's shape."""
    return "D" + module_name_for(short, version)[1:]


def _slug(name: str, taken: set[str]) -> str:
    base = ("def-" + re.sub(r"[^a-z0-9]+", "-", re.sub(r"([a-z])([A-Z])", r"\1-\2", name).lower()).strip("-"))[:26].strip("-") or "def"
    short, n = base, 2
    while short in taken:
        short, n = f"{base}-{n}", n + 1
    taken.add(short)
    return short


def used_readbacks(names, *, own=(), own_notation=None) -> str:
    """The read-backs of the page definitions a Lean text uses: a read-back given the declaration alone can misread a
    page name such as `NumberWithExactlyPartial a p b 0` as something else. From the job's `PAGE_DEFS`, the rows the names reach, transitively; "" when there are none."""
    job = definitions.PAGE_DEFS.get() or {}
    rows = [r for r in definitions.available(job.get("table") or []) if not set(r["names"]) & set(own)]
    by_name = {n: r for r in rows for n in r["names"]}
    want, todo = {}, [by_name[n] for n in names or () if n in by_name]
    while todo:
        r = todo.pop()
        if r["key"] not in want:
            want[r["key"]] = r
            todo += [by_name[u] for u in r["uses"] if u in by_name]
    told = [r for r in rows if r["key"] in want and r["readback"].strip()]
    text = ("The page's definitions it uses, each read back from its own Lean:\n"
            + "\n".join(f"- {', '.join(f'`{n}`' for n in r['names'])} ({r['ref']}): {r['readback'].strip()}" for r in told)
            ) if told else ""
    mapping = {n: x for r in rows if r["key"] in want for n, x in (r.get("notations") or {}).items()}
    mapping.update(own_notation or {})
    return "\n\n".join(t for t in (text, notation_told(mapping)) if t)


def page_notation(names=()) -> dict[str, str]:
    """{Lean name: the page's notation} for these names, from the job's definitions table and its prose rows."""
    job = definitions.PAGE_DEFS.get() or {}
    out = {n: x for d in list(job.get("table") or []) + list(job.get("prose") or []) for n, x in (d.get("notations") or {}).items()}
    return {n: out[n] for n in names if n in out}


def notation_told(mapping: dict[str, str]) -> str:
    """The page's notation for its Lean names, as a read-back is told it: the mathematician reads the
    page's notation, never the identifier Lean needed; "" when no name has a notation of its own."""
    if not mapping:
        return ""
    return ("The page writes these names in its own notation; write them so in the read-back, never as the Lean identifier:\n"
            + "\n".join(f"- `{n}` is {x}" for n, x in sorted(mapping.items())))


def _readback_input(lean: str, defs_told: str) -> str:
    return f"{defs_told}\n\nThe Lean to read back:\n{lean}" if defs_told else lean


async def definition_readback(llm, decl: str, uses=None, *, own=(), notation=None) -> str:
    """A definition's Lean in textbook words, from the Lean (R-11 for definitions); `uses` the page names it uses, whose
    read-backs it is given, `own` the names it declares itself."""
    from agents.prompts import FORMALISER_DEFINITION_READBACK
    told = used_readbacks(sorted({u for v in (uses or {}).values() for u in v} if isinstance(uses, dict) else (uses or ())), own=own,
                          own_notation={n: x for n, x in (notation or {}).items() if n in own})
    r = await llm.chat([{"role": "system", "content": FORMALISER_DEFINITION_READBACK},
                        {"role": "user", "content": _readback_input(decl, told)}], tag="readback", cache=False)
    text = (r.get("content") or "").strip()
    if r.get("finish") == "length":
        text += "\n\n… [the read-back stopped at the model's length limit here; it is incomplete: do not sign it as it stands]"
    return text


def definition_event(row_id: str, short: str, got: dict, readback_text: str, *, version: int = 1, model=None,
                     proposed_with: str | None = None, **extra) -> dict:
    """The `statement` event of a definition row (server/defs.py): its declarations and the kernel's reading of them."""
    return {"type": "statement", "id": new_id("st"), "claimId": row_id, "author": "formaliser", "version": version,
            "name": _def_module(short, version), "theorem": "", "definition": True, "decl": got["decl"], "decls": got["decls"],
            "hashes": got.get("hashes") or {}, "uses": got.get("uses") or {}, "kinds": got.get("kinds") or {},
            "shadows": got.get("shadows") or [], "tokens": got.get("tokens") or [], "lean": got["lean"],
            "readback": readback_text, **({"defines": got["defines"]} if got.get("defines") else {}),
            **({"proposedWith": proposed_with} if proposed_with else {}), "model": model, **extra}


SETTLE_ROUNDS = 3


def _write_lock(job: dict) -> asyncio.Lock:
    """The page's lock in a driver's jobs; a job's own where there is no driver (a script, a test)."""
    return definitions.PAGE_LOCK.get() or job.setdefault("lock", asyncio.Lock())


async def settled(bus: PageBus, llm, kernel, claim: dict, got: dict, claims: list[dict], *, theorem: str, verifier=None, log=print,
                  progress=_nop) -> tuple[dict | None, list[dict]]:
    """The statement's proposed definitions against the page as it stands when they are written (invariant 9): under the
    page's lock the table is read again; a name free is written, a name or a term another job wrote meanwhile is that job's
    (first write wins), and this statement is put together on its row, by code, else with one call. So the
    statement that is then read back and frozen stands on what is on the page. Returns (the statement, its `defs`)."""
    for _ in range(SETTLE_ROUNDS):
        props = list(got.get("proposed") or [])
        if not props:
            return got, [{k: d[k] for k in ("claimId", "statementId")} for d in got.get("defs") or []]
        job = definitions.PAGE_DEFS.get() or {}
        rbs = await asyncio.gather(*[definition_readback(llm, p["decl"], p.get("uses"), own=p.get("decls") or (), notation=page_notation(p.get("decls") or ())) for p in props])
        notes = {}                              # the Critic's look is a model call, so outside the lock
        rows = definitions.available(job.get("table") or [])
        for p in props:
            dup = definitions.duplicates(rows, p)
            if not dup and verifier is not None:
                dup = await definitions.same_notion(verifier, kernel, p["decl"], p["decls"], rows)
            if dup:
                notes[p["defines"]] = dup
        async with _write_lock(job):
            now = await definitions.fresh(bus, job) or claims
            hits = definitions.collisions(definitions.available(job.get("table") or []), props)
            if not hits:
                return got, await _write_proposed(bus, claim, got, props, rbs, now, {c.get("short") for c in now}, {},
                                                  job.setdefault("written", {}), model=got.get("model"), notes=notes)
        taken = ", ".join(f"`{h['name']}` ({h['ref']})" for h in hits)
        log(f"formaliser: {claim.get('ref') or claim.get('short')}: {taken} written meanwhile by another job; stating it on those rows")
        await progress(f"{taken} came from another job meanwhile: stating this on those rows")
        got = await _on_rows(llm, kernel, claim, got, hits, now, theorem=theorem, log=log, progress=progress)
        if not got or got.get("gap"):
            return got, []
    log(f"formaliser: {claim.get('ref') or claim.get('short')}: the page's definitions kept changing under it")
    return None, []


async def _on_rows(llm, kernel, claim: dict, got: dict, hits: list[dict], claims: list[dict], *, theorem: str, log, progress) -> dict | None:
    """The statement again without the definitions another job wrote first: its own theorem above what is left of its
    proposals, compiled on the rows as they now are; only if that fails (the row's term is another's), one statement call."""
    gone = {h["name"] for h in hits}
    keep = [p["decl"] for p in got.get("proposed") or [] if p["defines"] not in gone]
    rename = {h["name"]: h["as"] for h in hits if h.get("as")}
    body = statement_part(got["lean"], got)
    if not rename:
        file = "import Mathlib\n\n" + "\n\n".join([*keep, body])
        new, problem = await check_statement(kernel, file, {"audit": got.get("audit"), "gaps": got.get("gaps")}, theorem, claim.get("kind") or "claim",
                                             model=got.get("model"), progress=progress, label="the statement on the page's rows")
        if new:
            return {**new, "pipeline": got.get("pipeline")} if got.get("pipeline") else new
    else:
        problem = "another row holds the same term under another name"
    why = "; ".join(f"`{h['name']}` is now {h['ref']}'s" + (f" as `{h['as']}`" if h.get("as") else "") for h in hits)
    return await _one_statement(llm, kernel, claim, page_context(claim, claims), theorem, temperature=0.2, log=log, progress=progress,
                                label="the statement on the page's rows", tools=None,
                                reason=f"While this was stated another job defined these on the page: {why}. Use those rows by name and do "
                                       f"not declare them. Your earlier statement was:\n```lean\n{body.strip()}\n```\nand it failed on them: {problem}")


async def written_meanwhile(bus: PageBus, claim: dict, version: int) -> dict | None:
    """A row's statement of this version or later that another job wrote while this one worked: a parent's chain
    and a tap on its step, or two steps. The row is stated; a second one would only lose to it."""
    if not hasattr(bus, "state"):
        return None
    cur = next((c for c in (await bus.state()).get("claims") or [] if c.get("id") == claim["id"]), None)
    st = ((cur or {}).get("record") or {}).get("statement")
    return st if st and st.get("id") and int(st.get("version") or 0) >= int(version) else None


async def publish_proposed(bus: PageBus, llm, claim: dict, got: dict, claims: list[dict], *, model=None, kernel=None,
                           verifier=None) -> list[dict]:
    """Each definition the statement proposed: a definition row of its own beside the claim, or the
    prose definition row it formalises, with its own statement to sign; the claim's `defs` with their ids."""
    props = list(got.get("proposed") or [])
    if not props:
        return [{k: d[k] for k in ("claimId", "statementId")} for d in got.get("defs") or []]
    rbs = await asyncio.gather(*[definition_readback(llm, p["decl"], p.get("uses"), own=p.get("decls") or (), notation=page_notation(p.get("decls") or ())) for p in props])
    taken = {c.get("short") for c in claims}
    written: dict[str, dict] = {}
    # one job, one row per new name: a plan's steps state at once, and two that propose the same `z` share its row
    job = definitions.PAGE_DEFS.get() or {}
    lock = job.setdefault("lock", asyncio.Lock())
    async with lock:
        return await _write_proposed(bus, claim, got, props, rbs, claims, taken, written, job.setdefault("written", {}), model=model,
                                     kernel=kernel, verifier=verifier)


async def _write_proposed(bus, claim, got, props, rbs, claims, taken, written, earlier, *, model=None, kernel=None,
                          verifier=None, notes=None) -> list[dict]:
    for p, rb in zip(props, rbs):
        same = earlier.get(p["defines"])
        if same is not None:
            if page_lean.normal(same["decl"]) == page_lean.normal(p["decl"]):
                written[p["defines"]] = {"claimId": same["claimId"], "statementId": same["statementId"]}
            continue                        # another step's `z`, worded otherwise: not a second row; this claim's Sign waits on it
        rid = p.get("rowId")
        row = next((c for c in claims if c["id"] == rid), None) if rid else None
        short = (row or {}).get("short") or _slug(p["defines"], taken)
        if not rid:
            row = {"type": "claim", "id": new_id("c"), "author": "formaliser", "strokeIds": claim.get("strokeIds") or [], "short": short,
                   "prose": rb.split("\n\n")[0] if rb else f"Definition of `{p['defines']}`", "symbols": {}, "dependsOn": [],
                   "kind": "definition", "buttons": ["formalise", "ideas", "literature"], "proposedWith": claim["id"],
                   "defines": p["defines"]}
            await bus.append(row)
            rid = row["id"]
        if notes is not None:
            dup = notes.get(p["defines"])
        else:
            rows = definitions.available((definitions.PAGE_DEFS.get() or {}).get("table") or [])
            dup = definitions.duplicates(rows, p)
            if not dup and verifier is not None:
                dup = await definitions.same_notion(verifier, kernel, p["decl"], p["decls"], rows)
        ev = definition_event(rid, short, p, rb, model=model, proposed_with=claim["id"], **({"duplicates": dup} if dup else {}))
        await bus.append(ev)
        written[p["defines"]] = {"claimId": rid, "statementId": ev["id"]}
        earlier[p["defines"]] = {**written[p["defines"]], "decl": p["decl"]}
    # a name another step of the job wrote otherwise stays unbacked: the claim cannot be signed until it is stated again
    return [written[d["proposed"]] if "proposed" in d and d["proposed"] in written
            else {"claimId": "", "statementId": "", "ref": f"`{d['proposed']}` (another step of the plan defines it otherwise)"}
            if "proposed" in d else {k: d[k] for k in ("claimId", "statementId")} for d in got.get("defs") or []]


def page_names_line(got: dict) -> str:
    """What the read-back adds, by code: the page's names the statement uses, and the Mathlib names they hide."""
    names = [n for n in got.get("uses") or []]
    if not names:
        return ""
    hidden = [n for n in got.get("shadows") or [] if n in (got.get("reach") or [])]
    return ("\n\nUses the page's definitions: " + ", ".join(f"`{n}`" for n in names) + "."
            + (" " + ", ".join(f"`{n}`" for n in hidden) + (" is" if len(hidden) == 1 else " are")
               + " the page's own, not Mathlib's of the same name." if hidden else ""))


async def readback(llm, lean: str, uses=None) -> str:
    """The statement in textbook notation, from the Lean. No token limit of its own (R-109): under a small one a long
    statement's read-back stops mid-formula. One that still stops at the model's limit says so, since the mathematician
    signs what it says. `uses` the page's definitions it reaches, whose read-backs it is given."""
    r = await llm.chat([{"role": "system", "content": FORMALISER_READBACK},
                        {"role": "user", "content": _readback_input(lean, used_readbacks(uses))}], tag="readback", cache=False)
    text = (r.get("content") or "").strip()
    if r.get("finish") == "length":
        text += "\n\n… [the read-back stopped at the model's length limit here; it is incomplete: do not sign it as it stands]"
    return text


COMPARE_VERDICTS = ("implies", "implied by", "equivalent", "related", "unrelated", "unclear")


async def compare(llm, found: str, prose: str, *, lean: str | None = None, readback_text: str | None = None) -> dict:
    """Whether a statement found in the literature implies the row's, and how their hypotheses differ: a model's reading,
    {verdict, differences, why, cost}. It grants nothing (invariant 1): a `known` rests on a verbatim passage that two
    readers take the same way (R-6), a `proved` on the kernel. The research task's loop asks it of what it finds; with the
    row's Lean, the comparison is with the statement the mathematician signed or will sign."""
    from agents.prompts import FORMALISER_COMPARE
    page = prose.strip() + (f"\n\nIts Lean statement:\n```lean\n{lean.strip()}\n```" if lean else "") \
        + (f"\nRead back: {readback_text.strip()}" if readback_text else "")
    r = await llm.chat([{"role": "system", "content": FORMALISER_COMPARE},
                        {"role": "user", "content": f"The statement on the page:\n{page}\n\nThe statement found:\n{found.strip()}"}],
                       tag="formaliser.compare", cache=False)
    got = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(got, dict) or got.get("verdict") not in COMPARE_VERDICTS:
        return {"verdict": "unclear", "differences": [], "why": r.get("error") or "the reply could not be read", "cost": r.get("cost") or 0.0}
    diffs = [str(d)[:400] for d in got.get("differences") or [] if str(d).strip()][:8]
    return {"verdict": got["verdict"], "differences": diffs, "why": str(got.get("why") or "")[:800], "cost": r.get("cost") or 0.0}


async def _build_challenge(kernel: KernelClient, short: str, lean: str, version: int, log):
    """Freeze the first statement as a kernel challenge under the first free version name."""
    name = module_name_for(short, version)
    status, d = await kernel.add_challenge(name, lean)
    while status == 409 and version < 20:
        version += 1
        name = module_name_for(short, version)
        status, d = await kernel.add_challenge(name, lean)
    if status != 200 or not d.get("built"):
        log(f"formaliser: challenge {name} not built: {str(d)[:200]}")
        return None, version
    return name, version


REFORMALISE_TEMPERATURES = (0.2, 0.7, 1.0, 0.45, 0.85)   # the n-th formalisation of a claim uses the n-th, cycling


def temperature_for(n_before: int) -> float:
    """The temperature of a claim's next formalisation, given how many attempts it already has (statements and gaps)."""
    return REFORMALISE_TEMPERATURES[n_before % len(REFORMALISE_TEMPERATURES)]


LOOKUP_TOOLS = ("mathlib.search", "mathlib.get")
_LACKS = re.compile(r"\b(lacks?|missing|no (?:notion|definition)|not (?:in|available in) Mathlib|does not have|has no)\b", re.I)
LOOKUP_CALLS = 6                # [session] briefing_calls, as the prover's briefing turn has


def lookup_tools(kernel, log=print) -> list:
    """`mathlib.search` and `mathlib.get` for the Formaliser's first turn; none without a kernel to
    configure them against."""
    if kernel is None:
        return []
    from agents.lean_tools import lean_tools
    from search import client as services
    return [t for t in lean_tools(kernel, search=services, log=log) if t.name in LOOKUP_TOOLS]


async def check_gap(missing: list[str], *, log=print) -> dict:
    """Search Mathlib for each notion a gap says it lacks: the pinned
    index by name and words, and LeanSearch when it is up. {"searched": [...], "found": [{decl, statement, doc}],
    "unchecked": why or None}. A notion is found when a declaration's name or docstring carries its words."""
    from kernel import mathlib_index as mi
    from search import client as services
    searched, found, unchecked = [], {}, None
    if not mi.available():
        return {"searched": [], "found": [], "unchecked": "no Mathlib index on this machine"}
    for notion in [m for m in missing if isinstance(m, str) and m.strip()][:6]:
        searched.append(notion)
        words = [w.lower() for w in re.findall(r"[^\W\d_]{4,}", notion)]
        rows = mi.search(notion, k=6, kinds=None) + mi.by_title(notion)
        if unchecked is None:
            ans = await services.leansearch(notion, expect_rev=mi.status().get("rev"), k=6)
            if ans.get("hits") is None:
                if "configured" not in str(ans.get("error")):
                    unchecked = f"LeanSearch: {ans.get('error')}"
            else:
                rows += [d for h in ans["hits"] if (d := mi.get(str(h.get("name") or "")))]
        for d in rows:
            text = (mi.name_words(d["name"]) + " " + (d.get("doc") or "")).lower()
            if words and all(w[:6] in text for w in words[:2]) and d["name"] not in found:
                found[d["name"]] = {"decl": d["name"], "statement": d.get("statement") or "", "doc": d.get("doc") or ""}
    log(f"formaliser: the gap's notions {searched}: {', '.join(list(found)[:6]) or 'nothing found'}" + (f" ({unchecked})" if unchecked else ""))
    return {"searched": searched, "found": list(found.values()), "unchecked": unchecked}


def shown_found(found: list[dict]) -> str:
    return "\n".join(f"- `{f['decl']}`: {f['statement']}" + (f"   -- {f['doc']}" if f.get("doc") else "") for f in found)


def pipeline_fields(got: dict) -> dict:
    """What a statement event says of the pipeline that wrote it: Sage's rounds and its Rater's scores."""
    if got.get("pipeline") != "sage":
        return {"pipeline": "standard"}
    return {"pipeline": "sage", "rounds": int(got.get("rounds") or 0),
            **({"rater": {k: v for k, v in (got.get("rater") or {}).items() if isinstance(v, (int, float, str))}} if got.get("rater") else {}),
            **({"fromNote": True} if got.get("fromNote") else {})}


def problem_line(problem: str) -> str:
    """A refusal's first line worth logging: under the header "compiler errors:" the first error, not the header (else
    the log says "refused: compiler errors:", and what the Corrector was asked to fix is lost)."""
    lines = [l for l in (problem or "").splitlines() if l.strip()]
    return lines[1] if len(lines) > 1 and lines[0].startswith("compiler errors") else (lines[0] if lines else "")


def why_refused(tried: list[dict]) -> str:
    """The row's reason when no attempt gave a statement: the last attempt's first error, where it stood."""
    if not tried:
        return "no statement that compiles: the model gave none"
    last = tried[-1]
    head = problem_line(last["problem"])
    m = re.match(r"(\d+):(\d+) (.*)", head)
    where = f"line {m.group(1)}: {m.group(3)}" if m else head
    return f"no statement that compiles: attempt {last['attempt']}, {where}"[:240]


async def no_statement(bus: PageBus, claim: dict, tried: list[dict]) -> None:
    """Each refused attempt kept whole as an output that opens from the row, and the reason the job ended, so that
    the compile errors are on the page and not in the driver's log alone."""
    from agents import faults
    from agents.views import output_event
    ids = []
    for t in tried:
        ev = output_event(f"Attempt {t['attempt']}, refused:\n{t['problem'].strip()}\n\n```lean\n{t['lean'].strip()}\n```\n", "compiler",
                          claim["id"], tool=f"formaliser attempt {t['attempt']}")
        await bus.append(ev)
        ids.append(ev["id"])
    faults.outcome(why_refused(tried), ids)


def trivial_question(claim: dict, context: str, theorem: str) -> str:
    """What the trivial step is asked: the claim itself first, as the statement call is told it, then the rest of the
    page, whose notes on the claim say what it means as they do for any statement of it."""
    return (f"Kind: {claim.get('kind') or 'claim'}\n\nClaim: {claim.get('prose') or ''}\n\nTheorem name: {theorem}\n\n"
            f"The rest of the page: its definitions, the mathematician's notes, and its other rows:\n{context}")


async def trivial_statement(llm, kernel: KernelClient, claim: dict, context: str, theorem: str, *, log=print,
                            progress=_nop) -> dict | None:
    """The step before Sage (R-293): is the claim trivial? If the model says so, its statement, checked by the trivial
    copy, which must close it: the statement's fields with `trivial` (the model's why), or None (not trivial, or the
    model was wrong, which the log says). One call, one compile."""
    await progress("is this trivial? · one call")
    try:
        r = await llm.chat([{"role": "system", "content": FORMALISER_TRIVIAL},
                            {"role": "user", "content": trivial_question(claim, context, theorem)}],
                           temperature=0.0, tag="formaliser.trivial", cache=False)
    except Exception as e:  # noqa: BLE001  (the step is a shortcut: without it the statement is made as before)
        log(f"formaliser: {claim['short']}: the trivial step failed: {e!r}"[:200])
        return None
    d = extract_json(r.get("content") or "") or {}
    if not isinstance(d, dict) or d.get("trivial") is not True or not str(d.get("lean") or "").strip():
        log(f"formaliser: {claim['short']}: not trivial" + (f" ({str(d.get('why'))[:160]})" if isinstance(d, dict) and d.get("why") else ""))
        return None
    why = str(d.get("why") or "").strip()[:300]
    got, problem = await check_statement(kernel, str(d["lean"]), {}, theorem, claim.get("kind") or "claim", model=r.get("model"),
                                         progress=progress, label="the trivial statement", trivial=True)
    if got is None:
        log(f"formaliser: {claim['short']}: said to be trivial, but {problem_line(problem or '')[:160]}; Sage states it")
        return None
    log(f"formaliser: {claim['short']}: trivial, stated in one call ({why})")
    return {**got, "trivial": {"why": why}}


async def formalise(bus: PageBus, llm, kernel: KernelClient, claim: dict, page_claims: list[dict], *, version: int = 1,
                    temperature: float = 0.2, log=print, progress=_nop, mathlib: str = "", page_calls: int = 8,
                    rejected: list[str] = (), reason: str = "", refuters: list[str] = (), lookup: int = LOOKUP_CALLS,
                    sage_llm=None, verifier=None, trivial_step: bool = False) -> dict | None:
    """The statement event for a claim, or {"gap": ...} when Mathlib has nothing to state it with, or None.
    `trivial_step`: ask first whether the claim is trivial (R-293).
    `progress(text)` is told each stage (the margin's small print). The
    statement is frozen as a kernel challenge under the first free version name before it reaches the page, so
    a signature can start the search at once."""
    theorem = theorem_name_for(claim["short"])
    context = page_context(claim, page_claims)
    if definitions.PAGE_DEFS.get() is None and hasattr(bus, "state"):      # the rows every attempt assembles against (R-155)
        state = await bus.state()
        definitions.PAGE_DEFS.set({**definitions.page_defs(state, tutor=(state.get("page") or {}).get("kind") == "tutor"),
                                   "before": definitions.own_rows_before(state, claim), "verifier": verifier})
        page_assumptions.PAGE_ASSUMPTIONS.set(assumptions_for(state))
    await progress("asking the model for a Lean statement" + (f" (temperature {temperature})" if version > 1 else ""))
    tried: list[dict] = []
    first = None
    if trivial_step and (claim.get("kind") or "claim") == "claim":
        first = await trivial_statement(llm, kernel, claim, context, theorem, log=log, progress=progress)
    if first is not None:
        pass                                    # trivial: no Sage, no rounds
    elif sage_llm is not None:                  # Sage, chosen in the gear (agents/sage.py)
        from agents import sage
        named = named_block(claim, page_claims)
        first = await sage.statement(sage_llm, kernel, claim, context + (f"\n\n{named}" if named else ""), theorem, temperature=temperature,
                                     mathlib=mathlib, rejected=rejected, reason=reason, refuters=refuters, tools=lookup_tools(kernel, log=log),
                                     page_tools=page_tools(bus, page=getattr(bus, "page", None)), page_calls=page_calls,
                                     lookup=lookup, tried=tried, log=log, progress=progress)
    else:
        first = await _one_statement(llm, kernel, claim, context, theorem, temperature=temperature, log=log, progress=progress,
                                     label="the statement", mathlib=mathlib, page_calls=page_calls, rejected=rejected, reason=reason,
                                     refuters=refuters, tried=tried, lookup=lookup,
                                     tools=page_tools(bus, page=getattr(bus, "page", None)) + lookup_tools(kernel, log=log))
    if first and first.get("gap"):
        return first                                  # {"gap": ...}: the driver records it under the claim
    if not first:
        log(f"formaliser: no statement for {claim['short']} after {MAX_ATTEMPTS} attempts")
        await no_statement(bus, claim, tried)
        return None
    first, defs = await settled(bus, llm, kernel, claim, first, page_claims, theorem=theorem, verifier=verifier, log=log, progress=progress)
    if first and first.get("gap"):
        return first
    if not first:
        await no_statement(bus, claim, tried)
        return None
    await progress("reading the Lean back; freezing the statement as a kernel challenge (about 45 s)")
    rb, (name, version) = await asyncio.gather(readback(llm, statement_part(first["lean"], first), _reach(first)),
                                               _build_challenge(kernel, claim["short"], first["lean"], version, log))
    if not name:
        return None
    await offer_readbacks(llm, first)
    trivial = await trivial_by(kernel, first["lean"], theorem) if (claim.get("kind") or "claim") == "claim" and not first.get("trivial") else None
    ev = {"type": "statement", "id": new_id("st"), "claimId": claim["id"], "author": "formaliser", "version": version,
          "name": name, "theorem": theorem, "lean": first["lean"], "readback": under_prefix(first) + rb + page_names_line(first), "audit": first["audit"], "gaps": first["gaps"],
          "temperature": temperature, "preambleDecls": len(first["preamble"]), "preambleList": first["preamble"], "preambleLean": first.get("preambleLean", []),
          "compileSeconds": first["compileSeconds"], "attempts": first["attempts"], "model": first["model"],
          **({"trivialBy": trivial} if trivial else {}), **({"trivial": first["trivial"]} if first.get("trivial") else {}),
          **page_fields(first, defs), **pipeline_fields(first)}
    async with _write_lock(definitions.PAGE_DEFS.get() or {}):
        if (there := await written_meanwhile(bus, claim, version)):
            log(f"formaliser: {claim['short']} was stated by another job meanwhile; its statement stands")
            return there
        return await bus.append(ev)


def assumptions_for(state: dict) -> dict:
    """What a job on the page states against: the signed assumptions, and for each claim's theorem whether
    it is a step that states its own hypotheses and which assumptions the mathematician set aside on it."""
    return {"rows": page_assumptions.rows_of(state.get("assumptions") or [], newest=True),
            "claims": {theorem_name_for(c["short"]): {"selfContained": page_assumptions.self_contained(c), "setAside": c.get("setAside") or []}
                       for c in state.get("claims") or [] if c.get("kind") in ("claim", "example") and c.get("short")}}


def statement_part(lean: str, got: dict | None = None) -> str:
    """What a read-back reads: the statement, without the page's definitions above it (they have read-backs of their own),
    and without the assumptions' binders code put before its own (`got`), which the read-back's "Under a1:" says."""
    parts = page_lean.parse(lean)
    body = parts["body"] if parts["namespaced"] and parts["body"] else lean
    return page_assumptions.own_part(body, "", (got or {}).get("assumptions") or [])


def _reach(got: dict) -> list[str]:
    """The page names a statement reaches, as the kernel read the compiled file, else those its text names."""
    return list(got.get("reach") or got.get("uses") or [])


def under_prefix(got: dict) -> str:
    """"Under a1, a2: " before a read-back whose statement code put under assumptions."""
    return page_assumptions.under_line(got.get("assumptions") or [])


def page_fields(got: dict, defs: list[dict]) -> dict:
    """A claim statement's record of the page's definitions it was assembled from (server/defs.py, R-155), and the
    replacements of signed definitions it offers, each with its read-back (`offer_readbacks`)."""
    if "defs" not in got:
        return {}
    return {"defs": defs, "uses": list(got.get("uses") or []), "reach": list(got.get("reach") or []),
            "shadows": list(got.get("shadows") or []), **({"offers": got["offers"]} if got.get("offers") else {}),
            # the assumptions code put it under, what of the model's it dropped as said again, and its drift
            **({"assumptions": [{k: a[k] for k in ("claimId", "statementId", "ref")} for a in got["assumptions"]]}
               if got.get("assumptions") else {}),
            **({"dropped": got["dropped"]} if got.get("dropped") else {}), **({"drift": got["drift"]} if got.get("drift") else {})}


async def offer_readbacks(llm, got: dict) -> None:
    """Each offered replacement read back in textbook notation from its Lean, as a proposed definition is: the row's detail shows it beside the signed definition's read-back."""
    offers = got.get("offers") or []
    if offers:
        rbs = await asyncio.gather(*[definition_readback(llm, o["decl"], o.get("uses"), own=o.get("decls") or (), notation=page_notation(o.get("decls") or ())) for o in offers])
        for o, rb in zip(offers, rbs):
            o["readback"] = rb


def item_number(row: dict) -> int:
    """A step's place in its reply: 's3' -> 3; a row that is not a step goes last."""
    item = str(row.get("item") or "")
    return int(item[1:]) if item[:1] == "s" and item[1:].isdigit() else 10**6


def plan_items(rows: list[dict]) -> str:
    return "\n".join(f"{n}. ref {c.get('ref') or c['id']} · theorem {theorem_name_for(c['short'])} · kind {c.get('kind') or 'claim'}"
                     + (" · the claim the plan proves" if not c.get("replyId") else "") + f": {c['prose']}"
                     + (f" (hypotheses: {'; '.join(map(str, (c.get('sketch') or {}).get('hypotheses') or []))})"
                        if (c.get("sketch") or {}).get("hypotheses") else "")
                     for n, c in enumerate(rows, 1))


async def formalise_chain(bus: PageBus, llm, kernel: KernelClient, anchor: dict, rows: list[dict], page_claims: list[dict], *,
                          fixed: list[tuple[dict, str]] = (), refuted: list[dict] = (), versions: dict | None = None, argument: str = "",
                          log=print, progress=_nop, page_calls: int = 8, refuters: list[str] = (), sage_llm=None,
                          row_tasks: dict | None = None, verifier=None) -> dict[str, dict | None]:
    """A plan's statements in one call (R-90): `rows` are the steps of one Genius answer in their order, then
    the claim they prove when it is to be stated too; `fixed` the rows of the plan already stated, with their Lean, given as
    they stand. Each proposed statement then goes through the gates one by one (check_statement), at once; one that fails
    is asked for again alone (_one_statement), with the plan's accepted statements beside it, so it keeps their names and
    forms. Every accepted statement is read back and frozen as its own challenge, and becomes its row's own `statement`
    event, awaiting its own signature. Returns row id -> the event, {"gap": ...} or None."""
    versions = versions or {}
    context = page_context(anchor, page_claims)
    if definitions.PAGE_DEFS.get() is None and hasattr(bus, "state"):
        state = await bus.state()
        definitions.PAGE_DEFS.set(definitions.page_defs(state, tutor=(state.get("page") or {}).get("kind") == "tutor"))
        page_assumptions.PAGE_ASSUMPTIONS.set(assumptions_for(state))
    stated = "".join(f"\n- ref {c.get('ref') or c['id']} · theorem {theorem_name_for(c['short'])}:\n```lean\n{lean.strip()}\n```" for c, lean in fixed)
    user = (f"The plan of proof, as the Genius wrote it:\n{argument or '(not given)'}\n\nState these items, in this order:\n{plan_items(rows)}\n\n"
            + (f"Already stated, not to be changed; the new statements use the same names and forms:{stated}\n\n" if fixed else "")
            + ("Refuted: the kernel proved the NEGATION of these statements of the plan, so they are false as stated. No "
               "item may take over their hypotheses; the proof of the negation shows the counterexample:" + "".join(
                   f"\n- ref {r['row'].get('ref') or r['row']['id']}, stated as:\n```lean\n{r['lean'].strip()}\n```\n  and refuted by:\n```lean\n{r['proof'].strip()}\n```"
                   for r in refuted) + "\n\n" if refuted else "")
            + context)
    tools = page_tools(bus, page=getattr(bus, "page", None)) + lookup_tools(kernel, log=log)
    messages = [{"role": "system", "content": FORMALISER_CHAIN + f"\n\n{page_tools_block(page_calls)}"
                 + (f"\n\n{FORMALISER_LOOKUP.format(calls=LOOKUP_CALLS)}" if len(tools) > len(page_tools(bus, page=getattr(bus, "page", None))) else "")},
                {"role": "user", "content": user}]
    if sage_llm is not None:
        # Sage states the plan's steps one by one, each through its stages and its loop; no one-call plan
        r, why = None, "Sage states each step on its own"
    else:
        await progress(f"asking the model for {len(rows)} Lean statements, one plan")
        r, why = await run_with_tools(llm, messages, tools, tag="formaliser", page_calls=page_calls, lean_calls=LOOKUP_CALLS, log=log,
                                      temperature=0.2)
    if r is None or r.get("content") is None:
        if sage_llm is None:
            log(f"formaliser: the plan: {why or (r or {}).get('error')}")
        proposed = {}
    else:
        d = extract_json(r["content"]) or {}
        entries = [e for e in (d.get("statements") or []) if isinstance(e, dict)] if isinstance(d, dict) else []
        by_ref = {str(e.get("ref")): e for e in entries}
        proposed = {c["id"]: by_ref.get(str(c.get("ref") or c["id"])) or (entries[i] if i < len(entries) and not entries[i].get("ref") else None)
                    for i, c in enumerate(rows)}
    model = (r or {}).get("model")

    out: dict[str, dict | None] = {}

    async def first_try(c: dict) -> tuple[dict, dict | None, str | None]:
        e = proposed.get(c["id"])
        if not e:
            return c, None, "the plan's reply had no statement for this item"
        if e.get("gap") and not e.get("lean"):
            return c, {"gap": str(e["gap"]).strip(), "model": model}, None
        got, problem = await check_statement(kernel, str(e.get("lean") or ""), e, theorem_name_for(c["short"]), c.get("kind") or "claim",
                                             model=model, progress=progress, label=f"{c.get('ref') or c['short']}")
        if got and await same_as_any(kernel, got["lean"], [r["lean"] for r in refuted if r["row"]["id"] == c["id"]]):
            got, problem = None, "this is the statement the kernel refuted"
        if got and bodies and (body := await refuted_by(kernel, got["lean"], theorem_name_for(c["short"]), bodies)):
            got, problem = None, still_refuted(body)
        return c, got, problem

    # the plan's refuted rows and every other refuted row of the page (a row restating a refuted claim has no link to it)
    bodies = list(dict.fromkeys([b for r in refuted if (b := labelled_body(r["row"].get("ref") or r["row"]["id"], r["proof"]))]
                                + list(refuters)))
    firsts = await asyncio.gather(*[first_try(c) for c in rows]) if sage_llm is None else []
    accepted = {c["id"]: got for c, got, _ in firsts if got and not got.get("gap")}
    for c, got, problem in firsts:
        if got:
            out[c["id"]] = got
        else:
            log(f"formaliser: plan item {c.get('ref') or c['short']}: {problem_line(problem)[:120]}")

    def siblings(c: dict) -> str:
        others = [(x, accepted[x["id"]]["lean"]) for x in rows if x["id"] in accepted and x["id"] != c["id"]] + list(fixed)
        return ("The other statements of this plan, already accepted; use the same names, types and forms:"
                + "".join(f"\n- {theorem_name_for(x['short'])}:\n```lean\n{lean.strip()}\n```" for x, lean in others)) if others else ""

    async def again(c: dict) -> tuple[str, dict | None]:
        mine = [r for r in refuted if r["row"]["id"] == c["id"]]
        if sage_llm is not None:
            from agents import sage
            named = named_block(c, page_claims)
            got = await sage.statement(sage_llm, kernel, c, context + (f"\n\n{named}" if named else "")
                                       + (f"\n\nThe plan of proof, as the Genius wrote it:\n{argument}" if argument else ""),
                                       theorem_name_for(c["short"]), temperature=0.2, mathlib=siblings(c),
                                       page_tools=page_tools(bus, page=getattr(bus, "page", None)), page_calls=page_calls,
                                       rejected=[r["lean"] for r in mine], refuters=bodies, tools=lookup_tools(kernel, log=log),
                                       reason="".join(f"The kernel proved its negation:\n```lean\n{r['proof'].strip()}\n```" for r in mine),
                                       log=log, progress=progress)
            return c["id"], got
        got = await _one_statement(llm, kernel, c, context, theorem_name_for(c["short"]), temperature=0.2, log=log, progress=progress,
                                   label=f"{c.get('ref') or c['short']}", mathlib=siblings(c), tools=None, page_calls=page_calls,
                                   rejected=[r["lean"] for r in mine], refuters=bodies,
                                   reason="".join(f"The kernel proved its negation:\n```lean\n{r['proof'].strip()}\n```" for r in mine))
        return c["id"], got

    # one task per row, which a forget of that row cancels (`row_tasks`, the driver's): a forgotten step is not formalised
    # on for minutes
    gone: set[str] = set()
    tasks = {c["id"]: asyncio.ensure_future(again(c)) for c in rows if c["id"] not in out}
    if row_tasks is not None:
        row_tasks.update(tasks)
    me = asyncio.current_task()
    try:
        for cid, t in tasks.items():
            try:
                out[cid] = (await t)[1]
            except asyncio.CancelledError:
                # a cancel of the job reaches the step it awaits, so that step's being cancelled says nothing; the job's own
                # count does (else a Stop is taken for a forget, and the other steps run on)
                if not t.cancelled() or (me and me.cancelling()):
                    raise                               # the job itself was stopped
                out[cid], _ = None, gone.add(cid)
    finally:                                            # a stopped job stops every step it started
        for cid, t in tasks.items():
            t.cancel()
            if row_tasks is not None:
                row_tasks.pop(cid, None)
    if hasattr(bus, "state"):
        live = {c["id"] for c in (await bus.state())["claims"]}
        gone |= {c["id"] for c in rows if c["id"] not in live}
    for cid in gone:
        log(f"formaliser: plan item {cid} was forgotten; no statement is written for it")

    await progress("reading the Lean back; freezing each statement as a kernel challenge")

    async def publish(c: dict) -> tuple[str, dict | None]:
        if c["id"] in gone:
            return c["id"], None
        got = out.get(c["id"])
        if not got or got.get("gap"):
            return c["id"], got
        v = int(versions.get(c["id"], 1))
        got, defs = await settled(bus, llm, kernel, c, got, page_claims, theorem=theorem_name_for(c["short"]), verifier=verifier, log=log, progress=progress)
        if not got or got.get("gap"):
            return c["id"], got
        rb, (name, v) = await asyncio.gather(readback(llm, statement_part(got["lean"], got), _reach(got)), _build_challenge(kernel, c["short"], got["lean"], v, log))
        if not name:
            return c["id"], None
        await offer_readbacks(llm, got)
        trivial = await trivial_by(kernel, got["lean"], theorem_name_for(c["short"])) if (c.get("kind") or "claim") == "claim" else None
        ev = {"type": "statement", "id": new_id("st"), "claimId": c["id"], "author": "formaliser", "version": v, "name": name,
              "theorem": theorem_name_for(c["short"]), "lean": got["lean"], "readback": under_prefix(got) + rb + page_names_line(got), "audit": got["audit"], "gaps": got["gaps"],
              "temperature": 0.2, "preambleDecls": len(got["preamble"]), "preambleList": got["preamble"], "preambleLean": got.get("preambleLean", []),
              "compileSeconds": got["compileSeconds"], "attempts": got["attempts"], "model": got["model"], "plan": anchor["id"],
              **({"trivialBy": trivial} if trivial else {}), **page_fields(got, defs), **pipeline_fields(got)}
        async with _write_lock(definitions.PAGE_DEFS.get() or {}):
            if (there := await written_meanwhile(bus, c, v)):
                log(f"formaliser: {c['short']} was stated by another job meanwhile; its statement stands")
                return c["id"], there
            return c["id"], await bus.append(ev)

    return dict(await asyncio.gather(*[publish(c) for c in rows]))



async def formalise_definition(bus: PageBus, llm, kernel: KernelClient, claim: dict, state: dict, *, version: int = 1,
                               temperature: float = 0.2, log=print, progress=_nop, rejected: list[str] = (), reason: str = "",
                               page_calls: int = 8, lookup: int = LOOKUP_CALLS, verifier=None) -> dict | None:
    """Formalise on a definition row (R-155): the declarations of its one notion under the name its prose defines
    (gate 4), compiled after the page's definitions it uses, read back, and written as the row's definition statement, to
    be signed. A Lean name the page already signs elsewhere with other Lean is a clash, which the fold reads; one with the
    same term is the same definition, said in the row's detail."""
    from agents.prompts import FORMALISER_DEFINITION
    rows = definitions.available(state.get("definitions") or [])
    want = claim.get("leanName") or ""
    wants = claim.get("leanNames") or ([want] if want else [])          # a row may define several notions (p, K, F)
    others = [r for r in rows if r["claimId"] != claim["id"]]
    # a row that defines a name the page already signs is a change of it: that definition is shown as the one it may
    # replace, never as Lean to use (shown as Lean to use, a model copies it and drops the row's own conditions)
    same = [r for r in others if set(wants) & set(r["names"])]
    told = definitions.told_block([r for r in others if r["signed"] and r not in same])
    if same:
        told += ("\n\n" if told else "") + "".join(
            f"The page's signed definition {r['ref']} of `{(n := next(w for w in wants if w in r['names']))}` is below. This "
            f"row defines `{n}` anew, and may mean "
            f"something else: write what THIS row says, every condition of its words, not a copy of {r['ref']}; if it means "
            f"the same, the kernel will find the two equal.\n```lean\n{r['decl'].strip()}\n```\n" for r in same)
    shown = []
    for lean in rejected:
        if lean.strip() and lean.strip() not in shown:
            shown.append(lean.strip())
    rej = ("Earlier Lean of this definition, which the mathematician asked to be written again; do not write it again:\n"
           + "\n".join(f"```lean\n{x}\n```" for x in shown[-3:]) + "\n\n") if shown else ""
    why = f"Why it is formalised again:\n{reason}\n\n" if reason else ""
    user = (f"Definition: {claim.get('prose')}\n\n" + (f"Lean name{'s' if len(wants) > 1 else ''}: {', '.join(wants)}\n\n" if wants else "Lean name: (none given; say it in \"defines\")\n\n")
            + rej + why + (f"{told}\n\n" if told else "") + page_context(claim, state.get("claims") or []))
    tools = page_tools(bus, page=getattr(bus, "page", None)) + lookup_tools(kernel, log=log)
    messages = [{"role": "system", "content": FORMALISER_DEFINITION + f"\n\n{page_tools_block(page_calls)}"
                 + (f"\n\n{FORMALISER_LOOKUP.format(calls=lookup)}" if any(t.name in LOOKUP_TOOLS for t in tools) else "")},
                {"role": "user", "content": user}]
    await progress("asking the model for the definition's Lean" + (f" (temperature {temperature})" if version > 1 else ""))
    tried: list[dict] = []
    holder: dict = {"text": ""}           # the model's last lean, as it wrote it (file.edit)
    last_d: dict = {}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        before = holder["text"]
        if attempt == 1:
            r, why_not = await run_with_tools(llm, messages, tools, tag="formaliser", page_calls=page_calls, lean_calls=lookup, log=log,
                                              temperature=temperature)
            if r is None:
                log(f"formaliser: {why_not}")
                return None
        else:
            r = await _reask(llm, messages, holder, temperature=temperature, log=log)
        if r.get("content") is None:
            log(f"formaliser: {r.get('error')}")
            return None
        d = extract_json(r["content"]) or {}
        d = edits.with_edit(d, "lean", holder, before, last_d)     # changed by file.edit, not sent again whole
        holder["text"], last_d = str(d.get("lean") or holder["text"] or ""), d
        decl = extract_lean(str(d.get("lean") or "")).strip()
        decl = page_lean.without_page_scope("\n".join(l for l in decl.splitlines() if not l.startswith("import "))).strip()
        named = wants or leanid.lean_names(str(d.get("defines") or ""))
        from agents import lean_read
        problem = (name_too_long("defines", d.get("defines")) or ("write the definition's Lean: its declarations" if not decl.strip() else
                   definitions.definition_gate(decl, named, (await lean_read.outlines(kernel, [decl]))[0]))) \
            or definitions.names_of_others(decl, wants, claim["id"], state)
        if problem is None and any(page_lean.normal(decl) == page_lean.normal(x) for x in shown):
            problem = REJECTED
        got = None
        if problem is None:
            await progress(f"compiling the definition (attempt {attempt}; about 10 s)")
            got, problem, _ = await definitions.compile_definition(kernel, decl, rows, own=claim["id"])
        if got is not None:
            break
        log(f"formaliser: definition attempt {attempt}: {problem_line(problem)[:120]}")
        tried.append({"attempt": attempt, "lean": decl, "problem": problem})
        messages = messages + [{"role": "assistant", "content": r["content"]},
                               {"role": "user", "content": f"Rejected: {problem}\nReply with the corrected JSON only. " + edits.hint(llm, what="lean", after='with the JSON without "lean"')}]
    else:
        await no_statement(bus, claim, tried)
        return None
    got = {**got, "decl": decl, **({"defines": str(d.get("defines"))} if d.get("defines") else {})}
    await progress("reading the definition back")
    rb = await definition_readback(llm, decl, got.get("uses"), own=got.get("decls") or (),
                                  notation={**page_notation(got.get("decls") or ()), **(claim.get("notations") or {})})
    dup = definitions.duplicates(rows, got, own=claim["id"])
    if not dup and verifier is not None:        # by code first, then the Critic: a warning, never a refusal
        dup = await definitions.same_notion(verifier, kernel, decl, got["decls"], [r for r in rows if r["claimId"] != claim["id"]], log=log)
    ev = definition_event(claim["id"], claim.get("short") or "def", got, rb, version=version, model=r.get("model"),
                          temperature=temperature, audit=[a for a in (d.get("audit") or []) if isinstance(a, dict) and a.get("notion")],
                          attempts=attempt, compileSeconds=got.get("compileSeconds"),
                          **({"duplicates": dup} if dup else {}))
    return await bus.append(ev)


async def assumption_readback(llm, binders: str, earlier: list[dict]) -> str:
    """An assumption's binders in textbook words, from the Lean (R-11 for assumptions)."""
    from agents.prompts import FORMALISER_ASSUMPTION_READBACK
    # only the names of the earlier variables these use, never their binders: shown them, a read-back reads the earlier
    # assumptions' conditions as its own and says every one again
    used = [f"{v} ({r['ref']})" for r in earlier for v in r["vars"] if page_assumptions.names_var(binders, v)]
    r = await llm.chat([{"role": "system", "content": FORMALISER_ASSUMPTION_READBACK},
                        {"role": "user", "content": f"The binders:\n{binders}" + (f"\n\nFixed earlier, used here without being fixed: {', '.join(used)}" if used else "")}],
                       tag="readback", cache=False)
    text = (r.get("content") or "").strip()
    if r.get("finish") == "length":
        text += "\n\n… [the read-back stopped at the model's length limit here; it is incomplete: do not sign it as it stands]"
    return text


async def formalise_assumption(bus: PageBus, llm, kernel: KernelClient, claim: dict, state: dict, *, version: int = 1,
                               temperature: float = 0.2, log=print, progress=_nop, rejected: list[str] = (), reason: str = "",
                               page_calls: int = 8, lookup: int = LOOKUP_CALLS) -> dict | None:
    """Formalise on an assumption row (agents/assumptions.py): its binders, under the names of what it fixes,
    compiled after the earlier signed assumptions and the page's definitions they use, read by Lean (which binder is a
    hypothesis), read back, and written as the row's assumption statement, to be signed. Not as a definition row: there
    "Let a, b ∈ ℕ, a, b > 0" comes back as `def a : ℕ := 1`."""
    from agents.prompts import FORMALISER_ASSUMPTION
    place = claim.get("place", float("inf"))
    rows = page_assumptions.rows_of(state.get("assumptions") or [], newest=True)
    by_place = {c["id"]: c.get("place", float("inf")) for c in state.get("claims") or []}
    earlier = [r for r in rows if r["claimId"] != claim["id"] and by_place.get(r["claimId"], 0) < place]
    defs = definitions.available(state.get("definitions") or [])
    fixes = page_assumptions.fixes_of(claim)
    fixed = page_assumptions.fixed_names(earlier)
    told = "\n".join(f"- {r['ref']} ({'signed' if r['signed'] else 'not signed yet'}) fixes {', '.join(r['vars']) or 'nothing new'}: `{r['binders']}`" for r in earlier)
    shown = list(dict.fromkeys(x.strip() for x in rejected if x.strip()))
    rej = ("Earlier Lean of this assumption, which the mathematician asked to be written again; do not write it again:\n"
           + "\n".join(f"`{x}`" for x in shown[-3:]) + "\n\n") if shown else ""
    why = f"Why it is formalised again:\n{reason}\n\n" if reason else ""
    user = (f"Assumption: {claim.get('prose')}\n\nFixes: {', '.join(fixes) or '(nothing new: it assumes something of objects fixed earlier)'}\n\n"
            + rej + why + (f"The page's earlier assumptions (their variables are in scope):\n{told}\n\n" if told else "")
            + (definitions.told_block(defs) + "\n\n" if defs else "")
            + page_context(claim, state.get("claims") or []))
    tools = page_tools(bus, page=getattr(bus, "page", None)) + lookup_tools(kernel, log=log)
    messages = [{"role": "system", "content": FORMALISER_ASSUMPTION + f"\n\n{page_tools_block(page_calls)}"
                 + (f"\n\n{FORMALISER_LOOKUP.format(calls=lookup)}" if any(t.name in LOOKUP_TOOLS for t in tools) else "")},
                {"role": "user", "content": user}]
    await progress("asking the model for the assumption's Lean" + (f" (temperature {temperature})" if version > 1 else ""))
    tried: list[dict] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if attempt == 1:
            r, why_not = await run_with_tools(llm, messages, tools, tag="formaliser", page_calls=page_calls, lean_calls=lookup, log=log,
                                              temperature=temperature)
            if r is None:
                log(f"formaliser: {why_not}")
                return None
        else:
            r = await llm.chat(messages, temperature=temperature, tag="formaliser")
        if r.get("content") is None:
            log(f"formaliser: {r.get('error')}")
            return None
        d = extract_json(r["content"]) or {}
        binders = " ".join(extract_lean(str(d.get("binders") or "")).split())
        problem = page_assumptions.gate(binders, fixes, fixed)
        if problem is None and binders in shown:
            problem = REJECTED
        got = None
        if problem is None:
            await progress(f"compiling the assumption (attempt {attempt}; about 10 s)")
            got, problem = await page_assumptions.compile_assumption(kernel, binders, earlier, defs)
        if got is not None and not (got["vars"] or got["hyps"]):
            got, problem = None, "the binders fix nothing and assume nothing"
        if got is not None:
            break
        log(f"formaliser: assumption attempt {attempt}: {problem_line(problem)[:120]}")
        tried.append({"attempt": attempt, "lean": binders, "problem": problem})
        messages = messages + [{"role": "assistant", "content": r["content"]},
                               {"role": "user", "content": f"Rejected: {problem}\nReply with the corrected JSON only."}]
    else:
        await no_statement(bus, claim, tried)
        return None
    await progress("reading the assumption back")
    rb = await assumption_readback(llm, binders, earlier)
    ev = {"type": "statement", "id": new_id("st"), "claimId": claim["id"], "author": "formaliser", "version": version,
          "name": "A" + module_name_for(claim.get("short") or "assumption", version)[1:], "theorem": "", "assumption": True,
          "binders": binders, "vars": got["vars"], "hyps": got["hyps"], "uses": got["uses"], "usesRows": got["usesRows"],
          "defs": got["defs"], "lean": got["lean"], "readback": rb, "model": r.get("model"), "temperature": temperature,
          "audit": [a for a in (d.get("audit") or []) if isinstance(a, dict) and a.get("notion")], "attempts": attempt,
          "compileSeconds": got.get("compileSeconds")}
    return await bus.append(ev)
