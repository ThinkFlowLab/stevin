"""The proof search plans when it is stuck (R-115).

When a search stops without a proof (five turns without progress, or its turns spent), a planner, a separate call in a
fresh context with reasoning on and the Lean tools (agents/lean_tools.py), writes a skeleton: helper lemmas in dependency
order, each `:= by sorry`, and the signed theorem proved from them. Code checks what a model says: the frozen header is
restored, the helpers are named `<theorem>_…` by code (`named_by_code`), the file declares nothing but them, and it must compile with the theorem
resting on nothing but the permitted axioms and `sorryAx`: then the kernel has checked that the lemmas suffice. Each
lemma is then tried by automation, once, in parallel on the kernel's slots; before signing that records a status only,
never a proof (invariant 3: the Lemma retriever's closing turn runs after the signature, as for every row).

The lemmas become helper claims, rows the server writes under the stuck row with no words of their own (it is up to
the mathematician to give them meaning), each with its Lean and the read-back generated from it, and
signed together. Signed, they are searched at once with stubs and put together as R-91 does (agents/assemble.py).

Pure but for the two async functions at the bottom, which call the model and the kernel."""

from __future__ import annotations

import asyncio
import json
import re

from agents.lean_tools import QUIET, suggestions
from agents.schemas import extract_json
from agents import page_lean
from agents import lean_read
from agents.assemble import with_stubs
from agents.search import PERMITTED, frozen_header, theorem_command, theorem_opens, theorem_parts
from agents.views import marked
from kernel import leanid

AUTOMATION = "first | exact? | (aesop; done) | (nlinarith; done) | (grobner; done) | (trace_state; sorry)"
TRIAGE_WALL_S = 120
NOT_IN_A_SKELETON = {"macro", "syntax", "notation", "mixfix", "elab", "macro_rules", "elab_rules", "attribute", "variable"}
_NAME = re.compile(leanid.ATOM)


def preamble_of(statement: dict) -> str:
    """The signed file before its theorem: imports, `open`s, `set_option`s, and the page's definition
    rows inside `namespace Page`; the skeleton and every lemma start with it, and end with `trailer_of`."""
    try:
        # what stands before the theorem's command as Lean's parser places it: an `open … in` and a docstring over the
        # theorem are the theorem's, in its frozen header
        pre = theorem_parts(statement["lean"], statement["theorem"])[0]
    except ValueError:                  # Lean reads no such theorem: the page's definitions alone
        return page_lean.page_file(page_lean.parse(statement["lean"])["sections"], "").replace("end Page\n", "") \
            if leanid.namespaced(statement["lean"]) else page_lean.HEAD + "\n"
    # the theorem's own `open … in` holds for the plan's lemmas too: they are written in the theorem's context
    opens = theorem_opens(statement["lean"], statement["theorem"])
    return pre.rstrip() + "\n" + "".join(o + "\n" for o in opens)


def trailer_of(statement: dict) -> str:
    """What follows a file that starts with `preamble_of`: `end Page` inside the page's namespace, else nothing."""
    return "\nend Page\n" if leanid.namespaced(statement["lean"]) else ""


def lemma_text(lemma: dict) -> str:
    """The planner's lemma as a Lean command: `theorem <name> …` from what it wrote (`lemma` or `theorem`, or binders
    and a type alone), its body, if it wrote one, kept. A rule on text (R-237): the planner's reply gives a lemma as a
    fragment, which is no Lean until this writes it; Lean reads what it wrote (`read_lemmas`)."""
    text = re.sub(r"^\s*lemma\b", "theorem", lemma["statement"].strip())
    return text if text.startswith("theorem") else f"theorem {lemma['name']} " + text


async def read_lemmas(kernel, statement: dict, lemmas: list[dict]) -> None:
    """Each lemma's header as Lean's parser places it, kept on the lemma (`source`): the command up to the `:=` of its
    value. A named argument (`(M := R)`) or a `letI x := …` in its type is no value; cut at the first `:=` by text, such
    a lemma lost the rest of its statement (scripts/public-lean.py checks it over Mathlib). Each lemma is read where the
    skeleton puts it, after `preamble_of(statement)` (the signed definitions and the statement's `open`s, which a
    statement read as a prelude closes with its `end Page`), as the planner wrote it and again with ` := by sorry` after
    it (a header alone is no command Lean parses): the first that parses whole with a value gives the header, the second
    only where its value is the one code added. A lemma Lean parses neither way gets no `source` (the skeleton's compile
    then says what is wrong). The statement's outline is read first (`theorem_parts`)."""
    from kernel import outline as _outline
    pre, post = preamble_of(statement) + "\n", "\n" + trailer_of(statement)
    texts = [lemma_text(l) for l in lemmas]
    tail = " := by\n  sorry"
    got = await lean_read.outlines(kernel, [pre + t + post for t in texts] + [pre + t + tail + post for t in texts])

    def theorem(cmds: list[dict], name: str) -> dict | None:
        if any(x.get("error") for x in cmds):
            return None
        c = _outline.declaring(cmds, name, ("theorem", "lemma"))
        return c if c and c.get("val") and c.get("cmd") else None

    for l, t, as_written, with_tail in zip(lemmas, texts, got[:len(texts)], got[len(texts):]):
        l.pop("source", None)                       # a lemma edited since it was read is read again
        if (c := theorem(as_written, l["name"])):
            whole = pre + t + post
            l["source"] = whole[len(pre):_outline.char_at(whole, c["val"][0])].rstrip()
        elif (c := theorem(with_tail, l["name"])) and _outline.char_at(pre + t + tail + post, c["val"][0]) >= len(pre + t):
            l["source"] = t.rstrip()


def lemma_source(lemma: dict) -> str:
    """`theorem <name> <binders> : <type>`, as Lean read it (`read_lemmas`, kept on the lemma as `source`). A lemma
    recorded before that, or one Lean read no theorem in, is cut at its first `:=`: a rule on text kept for those alone
    (R-237), whose skeleton Lean then compiles and gates (`judge`). Tests: tests/test_planner.py."""
    if lemma.get("source"):
        return lemma["source"]
    text = lemma_text(lemma)
    cut = re.search(r":=", text)
    return (text[:cut.start()] if cut else text).rstrip()


def skeleton(statement: dict, lemmas: list[dict], proof: str) -> tuple[str, str]:
    """(the skeleton file, the main theorem's own part): the preamble, each lemma `:= by sorry`, then the frozen theorem
    with the planner's proof.
    The planner's proof is indented under the frozen header by a rule on its text (R-237); Lean reads and compiles the
    skeleton at once (`judge`)."""
    header = frozen_header(statement["lean"], statement["theorem"])
    # the tactic block after `:= by`, as the planner wrote it, indented under the frozen header: a rule on its text
    # (R-237) whose skeleton Lean reads and compiles at once (`judge`)
    text = re.sub(r"^\s*by\b", "", proof.strip("\n"))
    lines = [l for l in text.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    body = "\n".join(lines if all(l.startswith("  ") or not l.strip() for l in lines) else
                     [("  " + l) if l.strip() else l for l in lines])
    main = f"{header}\n{body}\n"
    parts = [preamble_of(statement)] + [f"{lemma_source(l)} := by\n  sorry\n" for l in lemmas] + [main]
    return "\n".join(parts) + trailer_of(statement), main


def _flat(text: str) -> str:
    """A rule on text (R-237) for comparing a lemma's header with the one Lean read, whitespace aside."""
    return " ".join(re.sub(r"^\s*lemma\b", "theorem", text.strip()).split())


def written_proofs(files: list[str], lemmas: list[dict]) -> dict[str, str]:
    """{lemma name: the proof after `:=`} the planner wrote for a lemma in a file it compiled, the latest file first, when
    that file states the lemma as the plan does (whitespace aside) and the proof has no `sorry`, each read as Lean's
    outline lists the file's commands (the async caller asked Lean first): the header from the keyword to the `:=`, the
    proof from the `:=` to the command's end, `holes` for `sorry` and `admit`."""
    from kernel import outline
    want = {l["name"]: _flat(lemma_source(l)) for l in lemmas}
    out: dict[str, str] = {}
    for src in reversed(files):
        for c in lean_read.cached(src):
            bare = (c.get("name") or "").rsplit(".", 1)[-1]
            if bare not in want or bare in out or c.get("keyword") not in ("theorem", "lemma"):
                continue
            if not c.get("kw") or not c.get("val") or not c.get("cmd") or c.get("holes"):
                continue
            k, v, e = (outline.char_at(src, c["kw"][1]), outline.char_at(src, c["val"][0]), outline.char_at(src, c["cmd"][1]))
            if _flat("theorem " + src[k:v]) != want[bare] or not src[v:].startswith(":="):
                continue
            out[bare] = src[v + 2:e].rstrip()
    return out


async def kept_proofs(kernel, statement: dict, lemmas: list[dict], main: str, files: list[str],
                      stubs: list[dict] = ()) -> dict[str, dict]:
    """The lemma proofs of a plan worth keeping: {name: {"proof",
    "rests"}} for each lemma whose proof, as the planner wrote it in a file it compiled, compiles in the plan's own file,
    each other lemma `sorry`. `rests`: the sibling lemmas the proof names; with none, the lemma is proved (no `sorryAx`).
    A proof that errors is dropped and the file compiled again, at most three rounds; a proof that names an adopted
    step, or rests on `sorry` without naming a sibling, is not kept."""
    from agents import lean_uses
    await lean_read.outlines(kernel, list(files))
    found = written_proofs(files, lemmas)
    names = [l["name"] for l in lemmas]
    stub_names = {s.get("theorem") for s in stubs or () if s.get("theorem")}
    for _ in range(3):
        if not found:
            return {}
        parts = [preamble_of(statement)] + [f"{lemma_source(l)} :=" + (found[l["name"]] if l["name"] in found else " by\n  sorry") + "\n"
                                            for l in lemmas] + [main]
        file = "\n".join(parts) + trailer_of(statement)
        composed, extra, back = await with_stubs(kernel, file, list(stubs or ()), statement["lean"], f"plan {statement['theorem']}")
        c = await kernel.compile(composed, [statement["theorem"], *names], inspect=True, **extra)
        errors = [m for m in back(c.get("messages") or []) if m.get("severity") == "error"]
        if errors:
            # each lemma's lines as Lean's parser places its command in the file
            spans = {(c.get("name") or "").rsplit(".", 1)[-1]: (int(c["from"][0]), int(c["to"][0]))
                     for c in (await lean_read.outlines(kernel, [file]))[0] if c.get("name")}
            bad = {n for n in found for e in errors if n in spans and spans[n][0] <= int(e.get("line") or 0) <= spans[n][1] + 1}
            if not bad:                         # an error outside the kept proofs: keep none rather than guess
                return {}
            found = {n: p for n, p in found.items() if n not in bad}
            continue
        axioms = c.get("axioms") or {}
        ins = (await lean_uses.readable(kernel, composed, [statement["theorem"], *names], c)).get("inspect") or {}
        out = {}
        for n, p in found.items():
            ax = axioms.get(n)
            if ax is None or set(ax) - PERMITTED - {"sorryAx"} or n not in ins:
                continue
            if lean_uses.reached(ins, n, stub_names):
                continue                        # a proof resting on an adopted step is not kept (Lean says it uses one)
            sib = lean_uses.reached(ins, n, set(names) - {n})
            rests = [x for x in names if x in sib]
            if "sorryAx" in ax and not rests:
                continue
            out[n] = {"proof": p, "rests": rests}
        # a kept proof resting on a sibling whose proof was not kept is still kept: it closes when that sibling does
        return out
    return {}


def used_lemmas(direct: list[str], lemmas: list[dict]) -> list[str]:
    """The lemmas a plan's proof uses, followed through the kept proofs' `rests` (R-179): a
    node closes once these have, and the others are not needed. `direct`: the lemmas the proof itself uses, as Lean says
    (the planner's `mainUses`)."""
    by = {l["name"]: l for l in lemmas}
    todo = [n for n in by if n in set(direct)]
    seen: list[str] = []
    while todo:
        n = todo.pop(0)
        if n in seen:
            continue
        seen.append(n)
        todo += [r for r in (by[n].get("rests") or []) if r in by]
    return [l["name"] for l in lemmas if l["name"] in seen]


def gates(statement: dict, lemmas: list[dict], file: str, stubs: list[dict] = (), taken: set[str] | frozenset = frozenset(),
          cmds: list[dict] | None = None) -> str | None:
    """Why the skeleton is refused before compiling, or None. `stubs`: the row's adopted steps, signed, which a skeleton
    may use in place of lemmas of its own. `taken`: the names other nodes of the row's tree hold; a lemma
    under one of them would mean two statements by one name (`<row>_block` + `_expansion` under the node `…_block` is
    the level-1 lemma `<row>` + `_block_expansion`)."""
    theorem = statement["theorem"]
    if not lemmas and not stubs:
        return "the skeleton has no lemmas"
    # a line only code writes, in what the planner wrote: never read as code's (R-235)
    if (marks := page_lean.stray_markers(file, statement["lean"])):
        return f"`{marks[0].strip()}` is a line only code writes (a section marker): leave it out"
    if len(lemmas) > 12:
        return "at most 12 lemmas in one skeleton"
    names = [l.get("name") or "" for l in lemmas]
    for n in names:
        if not _NAME.fullmatch(n) or not n.startswith(theorem + "_"):
            return f"every lemma is named {theorem}_…, not {n!r}"
    if len(set(names)) != len(names):
        return "two lemmas have the same name"
    if (clash := sorted(set(names) & set(taken))):
        return f"{', '.join(clash)} already names another step of this row's tree: name the lemma otherwise"
    # what the planner wrote, as Lean's parser read the skeleton (`cmds`; read here when not given, by a caller that asked
    # Lean first): the commands after the signed preamble, whose declarations passed sign-off ("zero or listed", R-12) and
    # are not the planner's (counting them would refuse every skeleton for a statement with a listed `def`)
    from agents import lean_read, lean_shape as sh
    cmds = lean_read.cached(file) if cmds is None else cmds
    pre = preamble_of(statement)
    start = len(pre.encode()) if file.startswith(pre) else 0
    own = [c for c in cmds if (c.get("cmd") or [0])[0] >= start]
    decls = sh.declarations(own)
    extra = sorted({sh.word(c) for c in decls if c.get("keyword") not in ("theorem", "lemma")}
                   | {sh.word(c) for c in own if c.get("kind") in NOT_IN_A_SKELETON})
    if extra:
        return (f"the skeleton declares {', '.join(extra)}: only your lemmas and the signed theorem may be added "
                "to the signed preamble")
    if len(sh.theorems(own)) != len(lemmas) + 1:
        return "the skeleton declares more theorems than its lemmas and the signed theorem"
    by_name = {c["name"]: c for c in sh.theorems(own)}
    for l in lemmas:
        c = by_name.get(l["name"])
        if c is not None and c.get("sorryInSig"):
            return f"{l['name']}'s statement has sorry, admit, axiom or native_decide in it"
    if any(c.get("admits") for c in sh.declarations(own)):
        return "admit, axiom and native_decide are refused"
    # `native_decide` and an axiom in a proof are the compile's to refuse (`verdict`: the theorem rests on them)
    return None


STUB_HEADS = (("steps", "Steps of the plan the mathematician adopted, each a signed statement of its own row, searched there:"),
              ("closed", "Lemmas of your last plan that the kernel closed:"),
              ("toolkit", "The plan's toolkit:"))


def stub_kind(stub: dict) -> str:
    """What a statement above the skeleton is: the plan's toolkit (`toolkit`), a lemma of the node's last plan the
    kernel closed (`lastPlan`), else a step the mathematician adopted."""
    return "toolkit" if stub.get("toolkit") else "closed" if stub.get("lastPlan") else "steps"


def stubs_told(stubs: list[dict]) -> str:
    """What the planner is told of what stands above its skeleton (`stubs`), grouped by what each is (`STUB_HEADS`, a
    group with nothing in it not sent): the row's adopted steps (signed statements of their own, searched on their own
    rows), the lemmas of the node's last plan that the kernel closed, and the plan's toolkit; then once that all are used
    by name and never stated again as lemmas (a planner told only the row's statement writes an adopted step as a lemma
    of its own, and the row rests on that copy). `page.closed_facts` leaves them out (`driver.tree_callbacks`)."""
    from agents.assemble import stub_block
    if not stubs:
        return ""
    seen: set[str] = set()
    groups = []
    for kind, head in STUB_HEADS:
        block = stub_block([s for s in stubs if stub_kind(s) == kind], seen).strip()
        if block:
            groups.append(head + "\n```lean\n" + block + "\n```")
    return ("These statements stand above your skeleton already.\n\n" + "\n\n".join(groups) + "\n\nUse them by name "
            "where the proof needs them, and never state one of them again as a lemma of yours. When you try a file with "
            "lean.try, put them above your lemmas as they stand here.")


def before(statement: dict) -> str | None:
    """Why no skeleton can pass the gates, decided from the signed statement alone, before any model is called; or
    None: a refusal certain from the start is not found only at the end."""
    lean, theorem = statement["lean"], statement["theorem"]
    try:
        theorem_command(lean, theorem)             # as Lean's parser reads it (the caller asked Lean first)
    except ValueError:
        return f"the signed statement has no `theorem {theorem}` to plan for"
    return None


def signed_declarations(statement: dict) -> str:
    """A sentence for the planner naming what the signed preamble declares, or ""."""
    from agents.assemble import signed_names
    names = sorted(signed_names(statement["lean"], statement["theorem"]))
    if not names:
        return ""
    return (f"The signed statement declares {', '.join(names)} in its preamble: they are signed and frozen with it, stand "
            "above your skeleton already, and your lemmas may use them. Do not declare them again.")


def verdict(compiled: dict, statement: dict, lemmas: list[dict]) -> tuple[str, str]:
    """("proved" | "skeleton" | "fails", why) of a skeleton's compile: proved outright when the theorem rests on no
    `sorry`; a skeleton when it rests on `sorryAx` and the permitted axioms only; else it fails."""
    errors = [m for m in compiled.get("messages") or [] if m.get("severity") == "error"]
    if errors:
        return "fails", "\n".join(f"line {e.get('line')}: {e.get('text') or ''}" for e in errors)      # every error, whole
    ax = set((compiled.get("axioms") or {}).get(statement["theorem"], []) or [])
    if statement["theorem"] not in (compiled.get("axioms") or {}):
        return "fails", "the signed theorem did not elaborate"
    if ax <= PERMITTED:
        return "proved", "the theorem compiled without any sorry"
    if ax - PERMITTED == {"sorryAx"}:
        return "skeleton", ""
    return "fails", f"the theorem uses {', '.join(sorted(ax - PERMITTED - {'sorryAx'}))}"


def parse(reply: str) -> dict:
    """{"lemmas": [{name, statement}], "proof": str} or {"gap": str}; ValueError when it is neither."""
    d = extract_json(reply)
    if not isinstance(d, dict):
        raise ValueError("the reply is not a JSON object")
    if isinstance(d.get("gap"), str) and d["gap"].strip():
        return {"gap": d["gap"].strip()}
    lemmas, proof = d.get("lemmas"), d.get("proof")
    if not isinstance(lemmas, list) or not all(isinstance(l, dict) and isinstance(l.get("name"), str) and isinstance(l.get("statement"), str)
                                                for l in lemmas) or not isinstance(proof, str) or not proof.strip():
        raise ValueError('the reply needs "lemmas": [{"name", "statement"}] and "proof", or "gap"')
    return {"lemmas": [{"name": l["name"].strip(), "statement": l["statement"].strip(),
                        **({"title": l["title"].strip()} if isinstance(l.get("title"), str) and l["title"].strip() else {})} for l in lemmas],
            "proof": proof}


def triage_file(statement: dict, lemma: dict) -> str:
    return f"{preamble_of(statement)}{QUIET}\n{lemma_source(lemma)} := by\n  {AUTOMATION}\n{trailer_of(statement)}"


def triage_status(compiled: dict, name: str) -> dict:
    """{status: "closes by automation" | "open", suggestion?, goal?} of one lemma's automation try: a status, never a proof."""
    errors = [m for m in compiled.get("messages") or [] if m.get("severity") == "error"]
    ax = (compiled.get("axioms") or {}).get(name)
    tries = suggestions(compiled)
    if not errors and ax is not None and "sorryAx" not in ax and set(ax) <= PERMITTED:
        return {"status": "closes by automation", **({"suggestion": tries[0]} if tries else {})}
    goal = next((m.get("text") for m in compiled.get("messages") or [] if "⊢" in (m.get("text") or "")), None)
    return {"status": "open", **({"goal": goal} if goal else {})}


def named_by_code(theorem: str, got: dict, taken: set[str] | frozenset = frozenset()) -> dict[str, str]:
    """The planner's lemmas named by code, in `got` in place: a lemma whose name does not begin `<theorem>_` becomes
    `<theorem>_<its name>` (the steps of a row are declared at `Page`, so their names carry the row's), made unique
    against the plan's other lemmas and the row's other steps (`taken`); every reference in the lemmas' statements
    and the plan's proof follows (`rename_refs`, a deviation: the skeleton is compiled by Lean right after, R-237).
    Returns {old: new}."""
    names = [str(l.get("name") or "") for l in got.get("lemmas") or []]
    used = set(names) | set(taken)
    renames: dict[str, str] = {}
    for n in names:
        if not n or n.startswith(theorem + "_") or not _NAME.fullmatch(n):
            continue
        new = f"{theorem}_{n}"
        k = 2
        while new in used:
            new, k = f"{theorem}_{n}_{k}", k + 1
        used.add(new)
        renames[n] = new
    if renames:
        for l in got["lemmas"]:
            for key, v in list(l.items()):
                if isinstance(v, str) and key != "title":
                    l[key] = rename_refs(v, renames)
        got["proof"] = rename_refs(got.get("proof") or "", renames)
    return renames


def rename_refs(text: str, names: dict[str, str]) -> str:
    """The planner's lemma names replaced by other names, as whole words: the rows' theorem names, or code's names for the
    lemmas (`named_by_code`). A deviation (R-237): Lean cannot rename a name a text not yet compiled uses; what it
    writes is compiled by Lean before anything rests on it (the skeleton's compile, `inspect` in the plan's check)."""
    for old, new in sorted(names.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"(?<![\w.']){re.escape(old)}(?![\w'])", new, text)
    return text


async def triage(kernel, statement: dict, lemmas: list[dict]) -> list[dict]:
    """Each lemma tried by automation at once (one compile a lemma: a kernel with slots runs them side by side; a single-slot kernel
    queues them). A status only (invariant 3)."""
    async def one(l: dict) -> dict:
        try:
            c = await kernel.compile(triage_file(statement, l), [l["name"]], timeout_s=TRIAGE_WALL_S)
        except Exception as e:  # noqa: BLE001
            return {"status": "open", "note": f"not tried: {e}"}
        return triage_status(c, l["name"])
    return list(await asyncio.gather(*[one(l) for l in lemmas]))


async def plan(llm, kernel, statement: dict, *, tools: list, context: str, tries: int = 3, lean_calls: int = 20, page_calls: int = 8,
               log=print, progress=None, stubs: list[dict] = (), files: list[str] | None = None,
               taken: set[str] | frozenset = frozenset()) -> dict:
    """The planning stage: {"skeleton", "main", "lemmas": [{name, statement, triage…}], "uses", "model", "turns"} when a
    skeleton compiled; {"proved": file} when the planner proved the theorem outright; {"gap": why} or {"failed": why}.
    `stubs`: the row's adopted steps, signed: told, compiled above the skeleton, and the ones its proof names
    returned as `uses` (claim ids), which the proof then rests on beside its lemmas. `files`: the files the planner compiles
    during the call (`lean_tools(on_file=…)`), from which each lemma's proof is kept when it compiles:
    a lemma then carries `proof` and `rests` (the sibling lemmas the proof names)."""
    from agents.prompts import PLANNER
    from agents.tools import run_with_tools
    await lean_read.outlines(kernel, [statement["lean"], *[s["lean"] for s in stubs or () if s.get("lean")]])
    why = before(statement)
    if why:
        return {"failed": why, "cls": "workspace"}
    told = signed_declarations(statement)
    messages = [{"role": "system", "content": PLANNER},
                {"role": "user", "content": context + "\n\nThe signed statement, frozen:\n```lean\n" + statement["lean"].strip() + "\n```\n\n"
                 + (told + "\n\n" if told else "") + (stubs_told(stubs) + "\n\n" if stubs else "")}]
    from agents import plan_edits

    hashes: dict[str, str] = {}                     # the last judged file's lemmas' type hashes
    judged: dict = {}                               # the last judged file's compile, with Lean's `inspect`

    async def judge(got: dict) -> tuple[str, str, str, str]:
        """(kind, why, file, main) of a plan: the gates, then the compile with the stubs, then the verdict; `why`'s lines
        are the skeleton file's."""
        named_by_code(statement["theorem"], got, taken)
        await read_lemmas(kernel, statement, got["lemmas"])          # each lemma's header where Lean places it
        file, main = skeleton(statement, got["lemmas"], got["proof"])        # the header is code's: the frozen one
        why = gates(statement, got["lemmas"], file, stubs, taken, (await lean_read.outlines(kernel, [file]))[0])
        if why is not None:
            return "fails", why, file, main
        from agents import lean_uses
        from agents.assemble import StubClash
        try:
            composed, extra, back = await with_stubs(kernel, file, list(stubs), statement["lean"], f"plan {statement['theorem']}")
        except StubClash as e:
            return "fails", str(e), file, main
        c = await kernel.compile(composed, [statement["theorem"], *[l["name"] for l in got["lemmas"]]], inspect=True, **extra)
        hashes.clear()
        hashes.update({n: d.get("typeHash") for n, d in (c.get("inspect") or {}).items() if d.get("typeHash")})
        judged.clear()
        judged.update(await lean_uses.readable(kernel, composed, [statement["theorem"], *[l["name"] for l in got["lemmas"]]], c))
        c = {**c, "messages": back(c.get("messages") or [])}
        kind, why = verdict(c, statement, got["lemmas"])
        return kind, why, file, main

    def pieces_of(got: dict) -> dict[str, str]:
        """The plan as the model wrote it: its proof and each lemma's statement (agents/plan_edits.py)."""
        return {"proof": got["proof"], **{f"lemma {l['name']}": l["statement"] for l in got["lemmas"]}}

    def from_pieces(got: dict, pieces: dict[str, str]) -> dict:
        return {"lemmas": [{**l, "statement": pieces.get(f"lemma {l['name']}", l["statement"])} for l in got["lemmas"]],
                "proof": pieces.get("proof", got["proof"])}

    why = ""
    got: dict | None = None
    pieces: dict[str, str] | None = None
    edit: list = []                                  # the plan.edit tool of the last refusal, when there was one
    for attempt in range(1, tries + 1):
        if progress:
            await progress(f"planning · attempt {attempt} of {tries}" if attempt > 1 else "planning a decomposition into lemmas")
        r, err = await run_with_tools(llm, messages, tools + edit, tag="planner", lean_calls=lean_calls, page_calls=page_calls, log=log)
        if r is None:
            return {"failed": err or "the planner did not answer", "cls": "service"}
        text = r.get("content") or ""
        if got is not None and pieces is not None and plan_edits.is_done(text):
            got = from_pieces(got, pieces)           # edited by plan.edit, not sent again whole
        else:
            try:
                got = parse(text)
            except ValueError as e:
                if got is not None and pieces is not None:
                    got = from_pieces(got, pieces)   # edits made, then a reply that is not the plan: the edited plan stands
                else:
                    why = str(e)
                    messages += [{"role": "assistant", "content": text},
                                 {"role": "user", "content": f"That could not be read: {why}. Reply with ONLY the JSON object."}]
                    continue
        if "gap" in got:
            return {"gap": got["gap"], "model": r.get("model")}
        kind, why, file, main = await judge(got)
        log(f"planner: attempt {attempt}: {kind} {why[:120]}")
        if kind == "proved":
            return {"proved": file, "model": r.get("model")}
        if kind == "skeleton":
            # what the plan's proof uses, as Lean says it: the adopted steps, and its own lemmas (a node waits for these)
            from agents import lean_uses
            stub_uses = lean_uses.of(judged, statement["theorem"], list(stubs))
            main_uses = [l["name"] for l in lean_uses.of(judged, statement["theorem"], got["lemmas"], key="name")]
            if not got["lemmas"] and not stub_uses:
                kind, why = "fails", "the skeleton has no lemmas and uses none of the adopted steps"
        if kind == "skeleton":
            if progress:
                await progress(f"the skeleton compiles · trying automation on its {len(got['lemmas'])} lemmas")
            kept: dict[str, dict] = {}
            if files:
                try:
                    kept = await kept_proofs(kernel, statement, got["lemmas"], main, list(files), stubs)
                except Exception as e:  # noqa: BLE001  (no proof kept: the plan stands, its lemmas searched as before)
                    log(f"planner: the written proofs were not checked: {e!r}"[:200])
                if kept:
                    log(f"planner: {len(kept)} of {len(got['lemmas'])} lemma proof(s) kept from its files: {', '.join(kept)}")
            rest = [l for l in got["lemmas"] if l["name"] not in kept]
            tri = dict(zip([l["name"] for l in rest], await triage(kernel, statement, rest))) if rest else {}
            lemmas = [{**l, **(kept.get(l["name"]) or tri.get(l["name"]) or {}),
                       **({"typeHash": hashes[l["name"]]} if hashes.get(l["name"]) else {})} for l in got["lemmas"]]
            return {"skeleton": file, "main": main, "lemmas": lemmas, "model": r.get("model"), "turns": attempt,
                    "uses": [s["claimId"] for s in stub_uses], "mainUses": main_uses}
        # refused: edited, not asked again whole; the refusal's lines are the pieces' own
        pieces = pieces_of(got)
        base = got

        async def check(pieces=pieces, base=base) -> str:
            k, w, f, _ = await judge(from_pieces(base, pieces))
            if k == "fails":
                return "The skeleton is still refused: " + plan_edits.own_lines(w, pieces, f)
            return "The skeleton compiles" + (": it proves the theorem outright." if k == "proved" else ", resting on its lemmas' sorry.")
        edit = [plan_edits.edit_tool(pieces, check, what="the skeleton")]
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": plan_edits.asked("The skeleton was refused: " + plan_edits.own_lines(why, pieces, file),
                                                                  pieces, "the whole JSON object", llm)}]
    # no skeleton compiled: never the planner's word that the step is false (a failure in the stubs is the workspace's
    # own error, and so is a stubs' build that failed without one)
    if "in the stubs" in why or "the kernel could not build" in why:
        return {"failed": "the stubs above the planner's lemmas did not compile: " + why, "cls": "workspace"}
    return {"failed": "no skeleton of the planner's compiled: " + (why or "nothing came"), "cls": "planner"}


# ---- the plan as one file (the Genius's plan is a graph; searched as unrelated theorems, a step may state the claim
# again while the others search on) ----

PLAN_FORBIDDEN = re.compile(r"\b(sorry|admit|native_decide|axiom)\b")


async def plan_file(kernel, statement: dict, steps: list[dict], conditions: list[dict], skeleton: str) -> dict:
    """The whole plan compiled before any search: the hidden steps (`steps`, stubs: {claimId, theorem, lean}) and the
    adopted steps (`conditions`) with `sorry`, then the signed claim with `skeleton`, the plan's proof from them. One of
    {"file", "uses"} (the claim rests on the steps' `sorry` and the permitted axioms only; `uses` the stubs the skeleton
    names, in plan order), {"proved": file} (the skeleton proves the claim without any step), or {"why": …} (refused or
    failed: a step the plan needs is missing or does not fit, a cycle, a skeleton that does not reach the claim). A
    hypothesis a step needs from another is in the step's statement, so the compile checks the graph.
    The word check is a rule on text (R-237) that only refuses; the plan file is compiled."""
    from agents import assemble
    text = (skeleton or "").strip()
    if not text:
        return {"why": "no plan's proof (skeleton) was given"}
    if PLAN_FORBIDDEN.search(re.sub(r"--[^\n]*", "", text)):
        return {"why": "the plan's proof has sorry, admit, native_decide or axiom in it: it must prove the claim from the steps alone"}
    await lean_read.outlines(kernel, [statement["lean"]])
    file, main = skeleton_file(statement, text)
    stubs = list(conditions) + list(steps)
    try:
        composed, extra, _ = await assemble.with_stubs(kernel, file, stubs, statement["lean"], f"plan file {statement['theorem']}")
    except assemble.StubClash as e:                     # refused when written, before any search
        return {"why": str(e)}
    compiled = await kernel.compile(composed, [statement["theorem"]], inspect=True, **extra)
    v, why = verdict(compiled, statement, [])
    if v == "fails":
        return {"why": why, "compiled": composed}          # its lines are the composed file's (plan_edits.own_lines)
    if v == "proved":
        return {"proved": file}
    from agents import lean_uses
    compiled = await lean_uses.readable(kernel, composed, [statement["theorem"]], compiled)
    uses = lean_uses.of(compiled, statement["theorem"], list(stubs))   # what Lean says the plan's proof uses
    if not uses:
        return {"why": "the plan's proof names none of the steps"}
    return {"file": file, "uses": [s["claimId"] for s in uses]}


async def fits_parent(kernel, parent: dict, lemmas: list[dict]) -> str | None:
    """Why a planned node's own proof (`parent["main"]`, its whole file) no longer compiles from its lemmas (`lemmas`:
    {"node", "theorem", "lean"}, each with `sorry` above it), or None when it does. The check plan_file makes for the
    plan's steps, for a lemma one level down (a lemma stated again breaks a proof that called the old statement)."""
    from agents import assemble
    main = (parent.get("main") or "").strip()
    if not main:
        return None
    stubs = [{"claimId": l["node"], "ref": l.get("title") or l["theorem"], "theorem": l["theorem"], "lean": l["lean"]} for l in lemmas]
    composed, extra, _ = await assemble.with_stubs(kernel, main, stubs, parent.get("lean") or main, f"fits {parent['theorem']}")
    c = await kernel.compile(composed, [parent["theorem"]], **extra)
    v, why = verdict(c, {"theorem": parent["theorem"], "lean": parent.get("lean") or main}, [])
    return why if v == "fails" else None


async def adapt(llm, statement: dict, old_proof: str, stubs: list[dict], changed: dict, why: str, *, tools, lean_calls: int, log=print) -> str | None:
    """The proof of `statement` from `stubs`, adapted in one call to a lemma stated again (`changed`: {theorem, old, new}), or
    None; the caller checks it, as any plan's proof is."""
    from agents.prompts import TREE_ADAPT
    from agents.tools import run_with_tools
    user = "\n\n".join([
        "The statement to prove:\n```lean\n" + statement["lean"].strip() + "\n```",
        "Its proof as it stands, from the lemmas:\n```lean\n" + old_proof.strip() + "\n```",
        f"The lemma {changed['theorem']} as it was:\n```lean\n" + page_lean.parse(changed["old"])["body"].strip() + "\n```",
        "As it is now:\n```lean\n" + page_lean.parse(changed["new"])["body"].strip() + "\n```",
        "The compiler on the old proof: " + why,
        "The lemmas, all as they stand (each compiled above the proof with `sorry`):\n" + "\n".join(
            f"```lean\n{page_lean.parse(s['lean'])['body'].strip()}\n```" for s in stubs)])
    r, err = await run_with_tools(llm, [{"role": "system", "content": TREE_ADAPT}, {"role": "user", "content": user}], tools, tag="planner.adapt",
                                  lean_calls=lean_calls, page_calls=0, log=log)
    d = extract_json((r or {}).get("content") or "")
    if isinstance(d, dict) and isinstance(d.get("proof"), str) and d["proof"].strip():
        return d["proof"].strip()
    log(f"planner: {statement['theorem']} not adapted: {err or (d or {}).get('gap') if isinstance(d, dict) or err else 'no reply'}"[:200])
    return None


def skeleton_file(statement: dict, proof: str) -> tuple[str, str]:
    """The signed claim's file with `proof` as its tactic block, and the claim's own part (`skeleton` without lemmas)."""
    return skeleton(statement, [], proof)
