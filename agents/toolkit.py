"""A toolkit per plan, written by the capable model for a cheaper prover (R-197).

What the kernel can decide is distilled into a tool, not a prompt. The expensive steps of a plan are often the same work
over and over, such as exact arithmetic in ℚ(√5) on explicit coordinates, re-derived turn by turn. So once a plan
compiles as one file, the capable model writes a toolkit: helper theorems with their proofs and tactic macros, named
`<row>_tk_…`, which code checks as a proof is checked (it compiles on the page's definitions and the plan's own notions,
no `sorry`, `admit`, `native_decide` or `axiom`, every theorem on the permitted axioms) and then puts above every
search's file in the tree and first in the assembled proof. Only theorems and tactic macros: nothing that could change
how the frozen statement parses (a notation, a term macro, `macro_rules`, an instance, an attribute, an option); the
certificate check's `statement_match` catches that anyway (tests/fixtures/lean/exploit2_notation.lean), the gate keeps
it from costing a search first.
"""

from __future__ import annotations

import re


from agents import page_lean
from agents.schemas import extract_json
from kernel import outline
from agents.views import marked

# No bound on entries or length until it is measured how long a toolkit should be for how hard a proof; a silent cut
# from the end loses entries. Only a ceiling far above any toolkit written so far (tens of thousands of characters):
# its file is compiled above every prover file of the tree, and its listing is in every prover's context.
CEILING_CHARS = 400_000
LISTING_LINE = 160        # not a cut: the prover reads the toolkit whole; kept for callers that name it
META_KINDS = {"macro", "syntax", "elab", "macro_rules", "elab_rules", "open"}
META_KEYWORDS = {"theorem", "lemma", "definition"}
META_ATTRIBUTES = {"simp", "local simp", "inherit_doc"}


def _kind(c: dict) -> str:
    """A command's kind, through `open … in`."""
    return (c.get("innerKind") if c.get("kind") == "in" else c.get("kind")) or ""


def _is_simproc(c: dict) -> bool:
    return "simproc" in _kind(c).lower()


def _tactic(c: dict) -> bool:
    return _kind(c) in ("macro", "syntax", "elab")


def gate(lean: str, prefix: str, cmds: list[dict] | None = None) -> tuple[dict | None, str | None]:
    """({kind, name, lean}, None) for one toolkit entry, or (None, why), from what Lean's parser read in it (`cmds`):
    exactly one top-level command, a theorem or a tactic macro, named `<prefix>_tk_…`, no `sorry` or `admit`. What is
    inside it beyond those (`native_decide`, an axiom) is the compile's to refuse (`check`)."""
    from agents import lean_read, lean_shape as sh
    text = lean.strip()
    if (marks := page_lean.marker_lines(text)):
        return None, f"`{marks[0].strip()}` is a line only code writes (a section marker): leave it out"
    cmds = lean_read.cached(text) if cmds is None else cmds
    if len(cmds) != 1:
        return None, f"exactly one declaration, a theorem or a tactic macro (found {', '.join(sh.word(c) for c in cmds) or 'none'})"
    c = cmds[0]
    if not (c.get("keyword") in ("theorem", "lemma") or c.get("kind") == "macro"):
        return None, f"only theorems and tactic macros: `{sh.word(c)}` could change how the statements parse"
    if c.get("holes"):
        return None, "no sorry in the toolkit"
    if c.get("kind") == "macro" and (c.get("category") != "tactic" or not sh.atoms(c)):
        return None, "a macro must be a tactic macro: macro \"<name>\" … : tactic => …"
    name = sh.atoms(c)[0] if c.get("kind") == "macro" else c["name"]
    if not name.startswith(prefix + "_tk_"):
        return None, f"name it {prefix}_tk_…, not {name}"
    return described({"kind": "macro" if c.get("kind") == "macro" else "theorem", "name": name, "lean": text}, cmds), None


# A metaprogramming toolkit: steps that stay open are often computations such as with √5 on explicit coordinates,
# which a tactic can do and a macro cannot. Every
# proof term a tactic builds is checked by the kernel and the axiom check, and the certificate check compares the
# elaborated statement outside the prover's file, so what stays refused is what could change how a statement reads
# (notation, instances, coercions, global attributes, options) or bypass the kernel (unsafe code, implemented_by,
# extern, native evaluation; the last read from the compile's references, `check`).
def gate_meta(lean: str, prefix: str, cmds: list[dict] | None = None) -> tuple[dict | None, str | None]:
    """({kind, name, lean}, None) for one entry of a metaprogramming toolkit, or (None, why), from what Lean's parser
    read in it (`cmds`): theorems, defs and tactics (macro, syntax, elab, macro_rules, elab_rules, all in the `tactic`
    category) and simprocs, several declarations to an entry when a tactic needs its helpers, every name and every
    tactic keyword `<prefix>_tk_…`; nothing that changes how a statement reads."""
    from agents import lean_read, lean_shape as sh
    text = lean.strip()
    cmds = lean_read.cached(text) if cmds is None else cmds
    other = sorted({sh.word(c) for c in cmds if not (_kind(c) in META_KINDS or _is_simproc(c)
                                                      or c.get("keyword") in META_KEYWORDS)})
    if other:
        return None, f"not in a toolkit: {', '.join(other)} (could change how the statements read, or run outside the kernel)"
    if any(c.get("holes") for c in cmds):
        return None, "no sorry in the toolkit"
    if any("unsafe" in (c.get("modifiers") or []) for c in cmds):
        return None, "no `unsafe`: everything a tactic proves goes through the kernel"
    for c in sh.declarations(cmds):
        for attr in sh.attributes(lean, c):
            if attr not in META_ATTRIBUTES:
                return None, f"no attribute @[{attr}] beyond simp"
    for c in cmds:
        if _tactic(c) and c.get("category") != "tactic":
            return None, f"a {_kind(c)} must be in the tactic category, not `{c.get('category') or '?'}`"
        if _kind(c) in ("macro_rules", "elab_rules") and any(k != "Tactic" for k in c.get("categories") or []) \
                and not any(x.startswith(prefix + "_tk_") for x in sh.atoms(c)):
            return None, f"{_kind(c)} only for the toolkit's own tactics"
    keywords = [sh.atoms(c)[0] for c in cmds if _tactic(c) and sh.atoms(c)]
    names = [c["name"] for c in sh.declarations(cmds) if c.get("name")] + keywords
    if not names:
        return None, "the entry declares nothing named"
    foreign = [n for n in names if not n.startswith(prefix + "_tk_")]
    if foreign:
        return None, f"name everything {prefix}_tk_…, not {', '.join(foreign)}"
    kind = "tactic" if keywords else ("theorem" if sh.theorems(cmds) else "def")
    return described({"kind": kind, "name": (keywords or names)[0], "lean": text, "meta": True}, cmds), None


def described(e: dict, cmds: list[dict]) -> dict:
    """What the prover is told of an entry, from what Lean's parser read in it: `statement` (a theorem's binders and
    type, a def's header, a tactic's syntax; never the proof) and `inner` (every theorem a metaprogramming entry declares
    besides its own name, with its statement), kept with the entry in its record."""
    from agents import lean_shape as sh
    lean = e["lean"]

    def sig(c: dict) -> str:
        return " ".join(outline.text_of(lean, c.get("sig")).split()).removeprefix(": ")
    own = next((c for c in cmds if c.get("name") == e["name"]), None)
    tac = next((c for c in cmds if _tactic(c)), None)
    if e["kind"] in ("tactic", "macro") and tac is not None:
        statement = f"{_kind(tac)} {' '.join(outline.text_of(lean, tac.get('pattern')).split())} : {tac.get('category')}"
    elif own is not None and own.get("keyword") in ("theorem", "lemma"):
        statement = sig(own)
    elif own is not None:
        a, v = own.get("cmd") or [0, 0], own.get("val") or own.get("cmd") or [0, 0]
        statement = " ".join(outline.text_of(lean, [a[0], v[0]]).split())
    else:
        statement = ""
    inner = [[c["name"], sig(c)] for c in sh.theorems(cmds) if c["name"] != e["name"]] if e.get("meta") else []
    return {**e, "statement": statement, "inner": inner}


async def describe(kernel, entries: list[dict], preludes: list[str] = ()) -> list[dict]:
    """`entries` with what the prover is told of each (`described`), read by Lean for an entry recorded without it."""
    from agents import lean_read
    todo = [e for e in entries if "statement" not in e]
    if not todo:
        return entries
    got = await lean_read.outlines(kernel, [e["lean"] for e in todo], {i: list(preludes) for i in range(len(todo))})
    done = {id(e): described(e, o) for e, o in zip(todo, got)}
    return [done.get(id(e), e) for e in entries]


def bounded(entries: list[dict], chars: int = CEILING_CHARS) -> tuple[list[dict], list[dict]]:
    """(kept, refused): in order, up to the ceiling of `chars` characters of Lean."""
    kept, refused, used = [], [], 0
    for e in entries:
        if used + len(e["lean"]) > chars:
            refused.append({"name": e["name"], "why": f"over the toolkit's ceiling of {chars} characters"})
            continue
        kept.append(e)
        used += len(e["lean"]) + 2
    return kept, refused


def body(entries: list[dict], defs: str = "") -> str:
    return "\n\n".join(([defs.strip()] if defs.strip() else []) + [e["lean"] for e in entries])


def file_of(entries: list[dict], sections: list[dict], defs: str = "") -> str:
    """The toolkit as a file of the page: the page's definitions it needs, the plan's own notions, the entries."""
    return page_lean.page_file(sections, body(entries, defs))


def header(e: dict) -> str:
    """What the prover is told of an entry: a theorem's statement, a macro's syntax; never the proof (`described`)."""
    return e.get("statement") or ""


def inner(e: dict) -> list[tuple[str, str]]:
    """(name, statement) of every theorem a metaprogramming entry declares besides its own name (`described`): a
    helper inside an entry is told too (else it is dropped from a sheet as "not in Mathlib")."""
    return [(n, st) for n, st in e.get("inner") or []]


def listing(entries: list[dict]) -> str:
    lines = []
    for e in entries:
        lines.append(f"- `{e['name']}` ({e['kind']}) : {header(e)}" + (f" · {e['use']}" if e.get("use") else ""))
        lines += [f"  - `{n}` (theorem) : {st}" for n, st in inner(e)]
    return "\n".join(lines)


def statements(entries: list[dict]) -> dict[str, str]:
    return {**{n: st for e in entries for n, st in inner(e)}, **{e["name"]: header(e) for e in entries}}


def stub(tk: dict) -> dict:
    """The toolkit as the search's code above the prover's file (assemble.compose): proved, with its proofs, never a
    condition the proof waits on."""
    return {"claimId": "toolkit", "ref": "the plan's toolkit", "theorem": (tk["entries"] or [{"name": ""}])[0]["name"],
            "names": [e["name"] for e in tk["entries"]], "lean": tk["file"], "proved": True, "toolkit": True}


def placed(text: str, entries: list[dict], start: int = 0) -> dict[str, tuple[int, int]]:
    """{name: (first line, last line)} of each entry in a file code put together: found by its own text, which code
    placed there in order (not a reading of what the Lean means)."""
    out, pos = {}, start
    for e in entries:
        body = e["lean"].strip()
        i = text.find(body, pos)
        if i < 0:
            continue
        a = text.count("\n", 0, i) + 1
        out[e["name"]] = (a, a + body.count("\n"))
        pos = i + len(body)
    return out


def owner_of(spans: dict[str, tuple[int, int]], line: int) -> str | None:
    return next((n for n, (a, b) in spans.items() if line and a <= line <= b), None)


async def check(kernel, entries: list[dict], sections: list[dict], defs: str = "", permitted: frozenset = frozenset(),
                tries: int = 3) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): the entries that compile together on the page's definitions and the plan's own notions, each
    declaration Lean read in them resting on the permitted axioms only and referring to nothing that runs outside the
    kernel (`own`, `refs`). An entry an error falls in is dropped and the rest compiled again."""
    from agents import lean_shape as sh
    kept, dropped = list(entries), []
    for _ in range(tries):
        if not kept:
            break
        text = file_of(kept, sections, defs)
        c = await kernel.compile(text, [], own=True)
        spans = placed(text, kept)
        first = min((a for a, _ in spans.values()), default=0)
        bad: dict[str, str] = {}
        for m in c.get("messages") or []:
            if m.get("severity") != "error":
                continue
            line = int(m.get("line") or 0)
            owner = owner_of(spans, line)
            if owner:
                a = spans[owner][0]
                bad.setdefault(owner, f"line {line - a + 1}: {marked(m.get('text'), 1500)}")
            elif line < first and not bad:     # an error before every entry: the plan's notions; nothing can be kept
                return [], dropped + [{"name": e["name"], "why": str(m.get("text"))} for e in kept]
        for n, d in (c.get("own") or {}).items():
            owner = owner_of(spans, int(d.get("line") or 0))
            extra = set(d.get("axioms") or []) - set(permitted)
            if owner and owner not in bad and extra:
                bad[owner] = f"rests on {', '.join(sorted(sh.axiom_word(a) for a in extra))}"
        for name, (a, b) in spans.items():
            refused = sh.banned(c.get("refs"), (a, b))
            if name not in bad and refused:
                bad[name] = f"refers to {', '.join(refused[:4])}: everything a tactic proves goes through the kernel"
        if not bad:
            return kept, dropped
        dropped += [{"name": n, "why": w} for n, w in bad.items()]
        kept = [e for e in kept if e["name"] not in bad]
    return kept, dropped


# a line of the toolkit's module where Lean stopped, as the kernel says it (`in the stubs (Parts.X.Stubs, line N): …`,
# kernel/service.build_errors), or as lake printed it to a kernel before that (`…/Stubs.lean:N:C: …`)
STUB_LINE = re.compile(r"\(Parts\.\w+\.Stubs, line (\d+)\)|Stubs\.lean:(\d+):\d+:")


async def fit(kernel, tk: dict, lean: str, tries: int = 3) -> tuple[dict, list[dict]]:
    """(the toolkit for this file, dropped): the entries that compile above one step's own statement, `lean`, placed as
    a search places them (modules the step's file imports, `assemble.with_stubs`). A step words a notion its own way (its σ₀ need not be the toolkit's, and a
    lemma about the toolkit's then fails above it in every turn), so an entry that fails there is left out of that
    step's file and listing, and of no other. An error before every entry (the toolkit's own notions clash) leaves no
    toolkit."""
    from agents import assemble
    entries, dropped = list(tk.get("entries") or []), []
    for _ in range(tries):
        if not entries:
            break
        cur = {"entries": entries, "file": _without(tk, entries)}
        # the toolkit is the module the step's file imports: Lean names a failing entry's line there
        text, extra, _ = await assemble.with_stubs(kernel, lean, [stub(cur)], lean, f"fit {(entries[0] or {}).get('name')}")
        bad: dict[str, str] = {}
        c = await kernel.compile(text, [], **extra)
        module = next(v for k, v in extra["modules"].items() if k.endswith(".Stubs"))
        spans = placed(module, entries)
        for m in c.get("messages") or []:
            hit = STUB_LINE.search(str(m.get("text") or "")) if m.get("severity") == "error" else None
            if not hit:
                continue                                  # the step's own statement, `sorry` and all, is not the toolkit's
            owner = owner_of(spans, int(hit.group(1) or hit.group(2)))
            if owner is None:
                return {}, dropped + [{"name": e["name"], "why": "the toolkit's notions do not fit this step: " + str(m.get("text"))}
                                      for e in entries]
            bad.setdefault(owner, f"above this step: {marked(m.get('text'), 1500)}")
        if not bad:
            return {"entries": entries, "file": _without(tk, entries)}, dropped
        dropped += [{"name": k, "why": w} for k, w in bad.items()]
        entries = [e for e in entries if e["name"] not in bad]
    return ({"entries": entries, "file": _without(tk, entries)} if entries else {}), dropped


def _without(tk: dict, entries: list[dict]) -> str:
    """The toolkit's file with only `entries` of its entries: the others' text taken out."""
    keep = {e["name"] for e in entries}
    file = tk["file"]
    for e in tk.get("entries") or []:
        if e["name"] not in keep:
            file = file.replace(e["lean"].strip(), "")
    return file


async def parse(text: str, prefix: str, meta: bool = False, *, kernel=None, preludes: list[str] = ()) -> tuple[list[dict], list[dict]]:
    """(entries, refused) from the model's reply {"entries": [{"lean", "use"}]}; `meta`: by gate_meta. Each entry is
    read by Lean's parser after `preludes` (the toolkit so far) and the entries before it, whose tactics it may use."""
    from agents import lean_read
    d = extract_json(text or "") or {}
    xs = [x for x in ((d.get("entries") or []) if isinstance(d, dict) else []) if isinstance(x, dict) and isinstance(x.get("lean"), str)]
    got = await lean_read.outlines(kernel, [x["lean"].strip() for x in xs],
                                   {i: [*preludes, *[y["lean"].strip() for y in xs[:i]]] for i in range(len(xs))}) if xs else []
    out, refused = [], []
    for x, cmds in zip(xs, got):
        e, why = (gate_meta if meta else gate)(x["lean"], prefix, cmds)
        if e is None:
            refused.append({"name": str(x.get("name") or "?")[:80], "why": why})
            continue
        out.append({**e, "use": " ".join(str(x.get("use") or "").split())})
    return out, refused


async def write(llm, kernel, statement: dict, steps: list[dict], *, tools: list, sections: list[dict], defs: str = "",
                permitted: frozenset = frozenset(), have: list[dict] | None = None, attempt: dict | None = None,
                log=print, calls: int = 10, meta: bool = False) -> dict:
    """The toolkit after the plan compiled (`have` None), or what a failure adds to it (`have`, `attempt`): {"entries",
    "file", "dropped", "cost"}; `entries` is the whole toolkit, the old entries unchanged and first. {} when nothing came."""
    from agents.ledger import tally
    with tally() as spent:
        got = await _write(llm, kernel, statement, steps, tools, sections=sections, defs=defs, permitted=permitted, have=have,
                           attempt=attempt, log=log, calls=calls, meta=meta)
    # every turn of the tool loops, not only the last reply's
    return {**got, "cost": max(spent.cost, float(got.get("cost") or 0.0))} if got else {}


async def _write(llm, kernel, statement: dict, steps: list[dict], tools: list, *, sections, defs, permitted, have, attempt, log,
                 calls, meta) -> dict:
    from agents.tools import run_with_tools
    prefix = statement["theorem"]
    have = list(have or [])
    messages = request(statement, steps, defs=defs, have=have, attempt=attempt, meta=meta)
    r, why = await run_with_tools(llm, messages, tools, tag="planner.toolkit", lean_calls=calls, page_calls=0, log=log, temperature=0.2)
    if r is None:
        log(f"toolkit: {prefix}: not written: {why}"[:200])
        return {}
    cost = r.get("cost") or 0.0
    out: list[dict] = []
    got = await accept(r.get("content") or "", kernel, statement, sections=sections, defs=defs, permitted=permitted, have=have, log=log,
                       meta=meta, out=out)
    if out:
        # sent back once with what was dropped, as a sheet is (one stray backslash can lose most entries); what stood
        # stays, and the reply adds to it
        keep = (got or {}).get("entries") or have
        text = "\n".join(f"- {d.get('name')}: {d.get('why')}" for d in out)
        again = messages + [{"role": "assistant", "content": r.get("content") or ""},
                            {"role": "user", "content": "Code checked your toolkit. These entries were dropped:\n" + text
                             + "\nReply with the JSON object again, with only these entries, corrected. The others stand."}]
        r2, why2 = await run_with_tools(llm, again, tools, tag="planner.toolkit", lean_calls=calls, page_calls=0, log=log, temperature=0.2)
        if r2 is None:
            log(f"toolkit: {prefix}: not sent back: {why2}"[:200])
        else:
            cost += r2.get("cost") or 0.0
            more = await accept(r2.get("content") or "", kernel, statement, sections=sections, defs=defs, permitted=permitted, have=keep,
                                log=log, meta=meta)
            if more:
                got = {**more, "dropped": more["dropped"]}
    return {**got, "cost": cost} if got else {}


async def merge(kernel, now: list[dict], added: list[dict], *, sections: list[dict], defs: str = "", permitted: frozenset = frozenset(),
                log=print) -> dict:
    """What a planner added to the toolkit it read, on the toolkit as it stands now (read, a long call, assign, and the
    last writer won): what now stands is unchanged and first, a name taken is left out, and the whole compiled. {} when
    nothing of `added` stands."""
    taken = {e["name"] for e in now}
    new = [e for e in added if e["name"] not in taken]
    if not new:
        return {}
    kept, dropped = await check(kernel, now + new, sections, defs, permitted)
    if [e["name"] for e in kept[:len(now)]] != [e["name"] for e in now] or len(kept) == len(now):
        return {}
    log(f"toolkit: merged {len(kept) - len(now)} entries onto what stood, {len(dropped)} dropped")
    return {"entries": kept, "file": file_of(kept, sections, defs), "dropped": dropped}


def request(statement: dict, steps: list[dict], *, defs: str = "", have: list[dict] | None = None,
            attempt: dict | None = None, meta: bool = False) -> list[dict]:
    """The toolkit's call, as messages (agents/prover_bench.py writes them to a file); `lean.try` is its one tool.
    `meta`: the metaprogramming toolkit's prompt (TOOLKIT_META)."""
    from agents.prompts import TOOLKIT, TOOLKIT_META
    have = list(have or [])
    user = "\n\n".join(x for x in [
        "The claim:\n```lean\n" + statement["lean"].strip() + "\n```",
        "Its plan's steps, each to be proved on its own:\n" + "\n".join(f"```lean\n{page_lean.parse(s['lean'])['body'].strip()}\n```" for s in steps),
        ("The plan's own notions, above every file:\n```lean\n" + defs.strip() + "\n```") if defs.strip() else "",
        ("The toolkit so far (keep it; add only what is missing):\n" + listing(have)) if have else "",
        ("A search failed; its prover's last reply was in words, with no Lean file:\n" + (attempt.get("file") or "").strip())
        if attempt and attempt.get("declined") else
        ("A search failed; its last file and the compiler's last message:\n```lean\n" + (attempt.get("file") or "")
         + "\n```\n" + (attempt.get("message") or "")) if attempt else "",
        f"Name every entry {statement['theorem']}_tk_…."] if x)
    return [{"role": "system", "content": TOOLKIT_META if meta else TOOLKIT}, {"role": "user", "content": user}]


async def accept(reply: str, kernel, statement: dict, *, sections: list[dict], defs: str = "", permitted: frozenset = frozenset(),
                 have: list[dict] | None = None, log=print, meta: bool = False, out: list | None = None) -> dict:
    """What code makes of the model's reply: the gate, the bounds, the compile; {"entries", "file", "dropped"} with the old
    entries unchanged and first, or {} when nothing new stands. `out` is given what was refused or dropped, whichever."""
    prefix = statement["theorem"]
    have = list(have or [])
    new, refused = await parse(reply, prefix, meta, kernel=kernel, preludes=[file_of(have, sections, defs)])
    new = [e for e in new if e["name"] not in {h["name"] for h in have}]
    new, full = bounded(have + new)
    new = new[len(have):]
    if out is not None:
        out += refused + full
    if not new:
        return {}
    kept, dropped = await check(kernel, have + new, sections, defs, permitted)
    if out is not None:
        out += dropped
    if [e["name"] for e in kept[:len(have)]] != [e["name"] for e in have]:
        return {}                              # what was there before is never changed: a new entry that breaks it goes
    entries = kept
    if len(entries) == len(have):
        return {}
    log(f"toolkit: {prefix}: {len(entries) - len(have)} entr{'y' if len(entries) - len(have) == 1 else 'ies'} kept, "
        f"{len(dropped) + len(refused) + len(full)} dropped")
    return {"entries": entries, "file": file_of(entries, sections, defs), "dropped": refused + full + dropped}
