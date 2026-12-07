"""The steps of a plan proved at once, and put together afterwards (R-91).

A step's proof search is given the signed statements of the plan's earlier steps as stubs: `theorem … := by sorry`,
which the turn's file imports as modules (`compose_modules`). A file in which the prover wrote `sorry` itself is never
taken as conditional (agents/search.py), so every `sorryAx` of a conditional proof comes from a stub. A proof that compiles clean with no other axiom than
`sorryAx` beyond the three permitted is conditional: it holds once the steps it used hold. It sets no mark and is
never certified as it stands.

When every step it used is `proved`, the file is assembled here: the accepted solution of each of those steps, then the
conditional proof, top-level declarations taken once by name. That file goes through the whole certificate check
against the row's own signed statement, like any proof; nothing of the parts is trusted (invariants 1 and 4). The
steps' statements were all signed before any search (invariant 3), so no new statement comes into being on the way.
Pure: no I/O."""

from __future__ import annotations

import re

from agents import page_lean
from kernel import leanid

def without_imports(source: str) -> str:
    return "\n".join(l for l in source.splitlines() if not l.startswith("import ")).strip()


def stub_of(statement_lean: str) -> str:
    """A signed statement as a stub: its theorem alone, body left `sorry`; its definitions are the page's rows, which
    the turn's `Defs` module holds once. It reads code's own format in a signed statement's file (R-235). Tests:
    tests/test_plan.py."""
    return page_lean.parse(statement_lean)["body"]


def stub_block(stubs: list[dict], seen: set[str] | None = None) -> str:
    """The stubs, in plan order, as a prompt shows them: each stub's commands outside its signed sections, as Lean's
    outline lists them (the caller asked Lean first, `stub_texts`), a declaration the first time its name comes and any
    other command the first time its text does (the steps of one plan may each sign the same `def` before their
    theorems), as the turn's `Stubs` module takes them (`compose_modules`). `seen`: shared by blocks shown in one
    prompt, so that a command shown in one is not shown again in the next."""
    from agents import lean_read
    seen = set() if seen is None else seen
    out = []
    for st in stubs:
        lean = st.get("lean") or ""
        for c, text, _ in _commands(lean, lean_read.cached(lean)):
            key = "name " + _bare(c["name"]) if c.get("name") else text.strip()
            if key not in seen:
                seen.add(key)
                out.append(text.strip())
    return "\n\n".join(out)


OUTSIDE = "a statement from before the page's namespace: re-formalise it before a plan's steps are searched"


class OutsidePage(ValueError):
    """Stubs for a statement from before the page's namespace: the stubs are modules a file in `namespace Page`
    imports, and nothing pastes them as text, so such a statement is formalised again first."""


class StubClash(ValueError):
    """Two different statements under one theorem name among the stubs of one file."""


def doubled(stubs: list[dict]) -> str | None:
    """A theorem name two stubs hold with different statements, or None. `stub_block` keeps a declaration the first time
    its name comes, so the second would be dropped without a word (two answers' steps may share a name such as `…_s3`).
    Two copies of one statement are one stub."""
    seen: dict[str, str] = {}
    for s in stubs:
        name, text = s.get("theorem"), page_lean.normal(s.get("lean") or "")
        if not name:
            continue
        if name in seen and seen[name] != text:
            return name
        seen.setdefault(name, text)
    return None


def signed_names(lean: str, theorem: str) -> set[str]:
    """The names the signed statement declares before its theorem: a listed preamble ("zero or listed", R-12), signed
    and frozen with it, as Lean's parser reads the file (the caller asked Lean first). Every gate that checks what an
    agent declared leaves these out: they are the mathematician's, not the agent's own."""
    from agents import lean_read, lean_shape as sh
    cmds = lean_read.cached(lean)
    thm = next((c for c in sh.theorems(cmds) if c["name"] == theorem), None)
    end = (thm or {}).get("cmd", [10 ** 12])[0]
    return {c["name"] for c in sh.declarations(cmds) if c.get("name") and c["name"] != theorem and (c.get("cmd") or [0])[0] < end}


def compatible(stubs: list[dict], own: str) -> tuple[list[dict], list[dict]]:
    """(kept, left out) of the stubs for a search on the signed file `own`. A stub whose definition sections define a
    name of the row's own sections (or of a stub kept before it) in other words cannot stand in the same file: Lean
    refuses the second `def`, and every compile fails above the prover's text. It is left out, with the names it words
    otherwise (`names`), and the search runs without it (two rows may sign one `def` in words that differ only in
    brackets or a bound variable's name). The search's records carry the names to the row's small print. The sections
    are code's own format in signed statements (R-235)."""
    defs = {n: page_lean.normal(s["decl"]) for s in page_lean.parse(own)["sections"] for n in s["names"]}
    kept, out = [], []
    for st in stubs:
        mine = {n: page_lean.normal(sec["decl"]) for sec in page_lean.parse(st.get("lean") or "")["sections"]
                for n in sec["names"]}
        differ = [n for n, t in mine.items() if n in defs and defs[n] != t]
        if differ:
            out.append({**st, "names": differ})
            continue
        kept.append(st)
        defs.update({n: t for n, t in mine.items() if n not in defs})
    return kept, out


def name_problems(candidate: str, theorem: str, stubs: list[dict], signed: set[str] | frozenset = frozenset(),
                  in_mathlib=None, taken: set[str] | frozenset = frozenset(), cmds: list[dict] | None = None) -> str | None:
    """What the prover may not declare: a stub restated, another step's name, Mathlib's own declaration stated again.
    Its helpers' names are its own to choose (R-252: each step's helpers stay in its namespace). The names the signed statement declares
    (`signed`, from `signed_names`) are not the prover's: its file must begin with them. The names the file declares are
    the ones Lean's parser reads (`cmds`, the outline of `candidate`; read here when not given)."""
    from agents import lean_read, lean_shape as sh
    cmds = lean_read.cached(candidate) if cmds is None else cmds
    names = [c["name"] for c in sh.declarations(cmds) if c.get("name")]
    stub_names = {s["theorem"] for s in stubs} | {n for s in stubs for n in s.get("names") or []}   # a toolkit's every entry
    restated = [n for n in names if n in stub_names]
    if restated:
        return (f"do not restate {', '.join(restated)}: the signed statements of the earlier steps stand above your file already; "
                "use them by name")
    # another node's name, the toolkit's or an adopted step's (`taken`): it is imported into the turn under that name
    other = [n for n in names if n in taken and n != theorem]
    if other:
        return (f"{', '.join(f'`{n}`' for n in other)} {'is' if len(other) == 1 else 'are'} the name of another step of this proof: "
                "name your helper something else")
    # a prover names its helpers as it likes: code keeps each step's helpers in its own namespace when the steps are
    # put together (leanfile.render_namespaced, R-252), so no name of theirs meets another step's
    theirs = [n for n in names if n != theorem and n not in signed and in_mathlib and in_mathlib(n)]
    if theirs:
        # a Mathlib declaration written out as the prover's own: told to rename it, a prover keeps restating it
        return (f"{', '.join(f'`{n}`' for n in theirs)} {'is' if len(theirs) == 1 else 'are'} Mathlib's own: use "
                f"{'it' if len(theirs) == 1 else 'them'} by name, do not state {'it' if len(theirs) == 1 else 'them'} again")
    return None


def wall_s(text: str, base: float = 300.0) -> float:
    """The wall clock of a Lean run over `text`, sized by it: an assembled proof of 157 000 characters takes about 280 s
    to compile and 408 s in comparator, more than the kernel's fixed 300 s. No less than the kernel's own default; a
    little over twice what such a proof takes, so a loaded kernel does not cut a proof that stands."""
    return max(base, len(text) / 100)


class NotRead(ValueError):
    """Texts of a proof that Lean has not read as Parts: nothing joins them (no rule on their text does), so the job
    that needed them ends on the row's warning sign with this sentence. `texts`: the texts with no Part, in order."""

    def __init__(self, texts: list[str], of: int, why: list[str], names: list[str] = ()):
        self.texts, self.of, self.why = texts, of, why
        reasons = "; ".join(dict.fromkeys(why))
        super().__init__(f"{len(texts)} of the {of} files of this proof {'was' if len(texts) == 1 else 'were'} not read by "
                         f"Lean as parts, so the proof is not put together" + (f": {', '.join(names)}" if names else "")
                         + (f" ({reasons[:300]})" if reasons else ""))

    def named(self, labelled: list[tuple[str, str]]) -> "NotRead":
        """The same, saying which parts they are: `labelled` (label, text) of every file put in."""
        names = list(dict.fromkeys(label for label, text in labelled if text in self.texts))
        return NotRead(self.texts, self.of, self.why, names)


def assemble(parts: list[str], own: str) -> str:
    """The whole file: each accepted solution of the steps used (in plan order), then the conditional proof, written
    from their Parts (`leanfile.join_part`, `render`). A text with no Part Lean read is never joined by its text: the
    caller has Lean read it first (`well_formed.read_parts`), and one Lean could not read ends the job (`NotRead`, with
    why). Every text is in the page's namespace (a statement outside it is archived, the record's format 3 drops the
    formalisations and proofs of pages signed outside it). Tests: tests/test_hidden_subgoals.py,
    tests/test_bridges_and_projections.py."""
    from agents import leanfile, well_formed
    if not leanid.namespaced(own) and any(leanid.namespaced(p) for p in parts):
        # parts inside the page's namespace under a file outside it would nest the namespaces, and the certificate check
        # would not find the theorem: a bug of ours, said here and not there
        raise ValueError("a proof outside the page's namespace put together with parts inside it")
    texts = [*parts, own]
    known = [leanfile.known(x) for x in texts]
    if not all(known):
        missing = [t for t, k in zip(texts, known) if k is None]
        raise NotRead(missing, len(texts), [well_formed.UNREAD.get(leanfile.sha(t), "not read yet") for t in missing])
    p = leanfile.join_part(known)
    whole = leanfile.render_part(p)
    leanfile.remember(whole, p)
    return whole


def _toolchain(type_hash: str) -> str | None:
    """The toolchain a type hash names, `v4.35.0` of `v4.35.0:339442727`; None for a hash that names none."""
    head, sep, _ = str(type_hash).partition(":")
    return head if sep else None


def postcondition(inspect: dict[str, dict], expected: dict[str, str | None]) -> str | None:
    """What is wrong with a file code put together, by what Lean says it declares (`kernel/decls.py` inspect, its names
    relative to `Page`), or None: each expected theorem declared at `Page.<name>`, with the type hash it was accepted with
    where one is known, and nothing declared inside a second `namespace Page` (a theorem at `Page.Page.…` aborts the
    certificate check on the assembled file)."""
    nested = sorted(n for n in inspect if n.startswith("Page."))
    if nested:
        return f"Page.{nested[0]} is declared inside a second `namespace Page`"
    missing = [n for n in expected if n not in inspect]
    if missing:
        return f"Page.{missing[0]} is not declared"
    for n, h in expected.items():
        got = (inspect.get(n) or {}).get("typeHash")
        # a hash names its toolchain (`v4.35.0:339442727`, kernel/decls.py): one from another toolchain hashes the same type
        # otherwise, and says nothing (a step accepted on one toolchain would be refused on the next). The certificate
        # check compares the signed statement itself; this check is the glue's
        if h and got and _toolchain(got) == _toolchain(h) and got != h:
            return f"Page.{n} states something else than the part accepted for it (its type hash changed)"
    return None


def owner(name: str, parts: list[tuple[str, str]]) -> str | None:
    """The label of the first part whose text declares `name` (bare), for saying which part broke an assembly. A rule
    on text (R-237) that only words a refusal Lean or the postcondition already made. Tests: tests/test_hidden_subgoals.py."""
    bare = name.rsplit(".", 1)[-1]
    for label, text in parts:
        if bare in page_lean.declared(page_lean.parse(text)["body"] if leanid.namespaced(text) else text):
            return label
    return None


# ---- a search turn with its stubs as modules ---------------------------------------------------------------------

def stub_texts(stubs: list[dict]) -> list[str]:
    """The texts of the stubs above a file, as Lean is asked to read them (each a signed statement's file)."""
    return [st["lean"] for st in stubs if st.get("lean")]


async def read_for(kernel, candidate: str | None, stubs: list[dict], statement_lean: str) -> None:
    """Ask Lean for the outlines `compose_modules` reads: the file (with the stubs' texts before it, for their
    notations; None when the caller holds its outline), the statement, and each stub. Read once per text and kept
    (`agents/lean_read.py`)."""
    from agents import lean_read
    pre = stub_texts(stubs)
    if candidate is None:
        await lean_read.outlines(kernel, [statement_lean, *pre])
    else:
        await lean_read.outlines(kernel, [candidate, statement_lean, *pre], {0: pre})


def _bare(name: str) -> str:
    while name.startswith("Page."):
        name = name[5:]
    return name


def _commands(text: str, cmds: list[dict], signed: list[dict] | None = None) -> list[tuple[dict, str, list[int]]]:
    """(command, its text, the file's line of each of its lines) for each top-level command of a file in
    `namespace Page`, as Lean's outline lists them. Left out: the page's own `namespace Page`,
    the `end Page` that closes it, and each signed section code wrote (`page_lean.section`: a marker comment, then
    `noncomputable section` … `end`, as Lean's outline nests them; the marker is a comment Lean never reports, so its
    line comes from `page_lean.parse`, which reads code's own format). A comment between commands is no command; a
    command's docstring and attributes are its own. `signed`: for a model's file, the records' signed sections; each is
    found by the exact text code writes for it, never by the marker, so a section the model marked itself stays its own
    declarations (R-235)."""
    lines = text.splitlines()
    # each signed section's marker line: the `noncomputable section` after it opens the section, and the commands up to
    # the `end` that closes it are the signed definition's; what follows that `end` is the body's (`page_lean.parse`)
    if signed is not None:
        marks = set()
        for s in signed:
            at = text.find(page_lean.section(s["names"], s["decl"]))
            if at >= 0 and (at == 0 or text[at - 1] == "\n"):
                marks.add(text[:at].count("\n") + 1)
    else:
        p = page_lean.parse(text)
        marks = {int(s["first"]) for s in p["sections"]} if p["namespaced"] else set()
    out, taken = [], set()
    depth = 0
    for c in cmds:
        a, b = int(c["from"][0]), int(c["to"][0])
        kind = c.get("kind")
        if depth:
            if kind in ("section", "noncomputableSection"):
                depth += 1
            elif kind == "end":
                depth -= 1
            continue
        if kind in ("section", "noncomputableSection") and (a - 1) in marks:
            depth = 1
            continue
        head = lines[a - 1].strip() if 0 < a <= len(lines) else ""
        if (c.get("kind") == "namespace" and head == "namespace Page") or (c.get("kind") == "end" and head == "end Page"):
            continue
        keep = [k for k in range(a, b + 1) if k not in taken and k <= len(lines)]   # two commands on one line: once
        if keep:
            taken |= set(keep)
            out.append((c, "\n".join(lines[k - 1] for k in keep), keep))
    return out


def compose_modules(candidate: str, stubs: list[dict], statement_lean: str, name: str,
                    options: dict[str, str] | None = None, outline: list[dict] | None = None
                    ) -> tuple[str, dict[str, str], list[int]] | None:
    """(the file compiled, its modules, a line map) for a turn whose file imports what would otherwise be pasted above
    it: `Parts.<name>.Defs`, the signed sections the statement and the stubs have, each once, and the statement's own
    notions; `Parts.<name>.Stubs`, the other steps' theorems (and their notions), each once, but those the candidate
    declares. The file is `import Mathlib`, the two imports, the file's options, and the candidate's commands inside
    `namespace Page`, without the notions now in Defs. `map[i]` is the candidate's line of the file's line i + 1, 0 for
    a line code wrote. Every text is read as Lean's outline lists its commands (`read_for` asks for them first;
    `outline`: the candidate's, when the caller holds it); the signed sections are code's own markers. None for a
    statement outside the page's namespace (an old record)."""
    from agents import lean_read
    if not stubs or not page_lean.parse(statement_lean)["namespaced"] or not leanid.namespaced(candidate):
        return None
    if (clash := doubled(stubs)):
        raise StubClash(f"two different steps are named {clash}: one name, one statement (record invariant 1)")
    cmds = outline if outline is not None else lean_read.cached(candidate, stub_texts(stubs))
    # the signed sections from the records (the statement, the stubs), never from the model's file
    have, names, secs = set(), set(), []
    for src in [page_lean.parse(statement_lean), *(page_lean.parse(st["lean"]) for st in stubs)]:
        for sec in src["sections"]:
            key = page_lean.normal(sec["decl"])
            if key in have or set(sec["names"]) & names:
                continue
            have.add(key)
            names |= set(sec["names"])
            secs.append(sec)
    # the statement's own notions: what its body declares by name above its theorem (a hidden step's notions, which
    # have no definition rows)
    notions = []
    for c, text, _ in _commands(statement_lean, lean_read.cached(statement_lean)):
        if c.get("keyword") in ("theorem", "lemma"):
            break
        if c.get("name"):
            notions.append((_bare(c["name"]), text))
    notion_names = {n for n, _ in notions}
    body = [(_bare(c.get("name") or ""), t, at) for c, t, at in _commands(candidate, cmds, secs)
            if _bare(c.get("name") or "") not in notion_names or not c.get("name")]
    mine = {n for n, _, _ in body if n} | notion_names
    # the stubs: each statement's commands outside its signed sections, a name the first time it comes and any other command
    # the first time its text does
    seen: set[str] = set()
    pieces = []
    for st in stubs:
        lean = st["lean"]
        for c, text, _ in _commands(lean, lean_read.cached(lean)):
            n = _bare(c.get("name") or "")
            key = "name " + n if n else text.strip()
            if key in seen or (n and n in mine):
                continue
            seen.add(key)
            pieces.append(text.strip())
    defs = f"Parts.{name}.Defs"
    head = page_lean.HEAD
    mods = {defs: "\n".join([head, "", "namespace Page", ""] + [x for s in secs for x in (page_lean.section(s["names"], s["decl"]), "")]
                            + ["noncomputable section", ""] + [t for _, t in notions] + ["", "end", "", "end Page", ""]),
            f"Parts.{name}.Stubs": "\n".join([head, f"import {defs}", "", "namespace Page", "", "noncomputable section", ""]
                                             + [x for p in pieces for x in (p, "")] + ["end", "", "end Page", ""])}
    # the file's own options, as Lean's outline read them (a rendered Part writes them above `namespace Page`, which this
    # file does not keep: a step's `maxHeartbeats` lost, its acceptance may time out)
    out = [head, f"import {defs}", f"import Parts.{name}.Stubs", "", *[f"set_option {k} {v}" for k, v in (options or {}).items()],
           "", "namespace Page", ""]
    lmap = [0] * len(out)
    for _, text, at in body:
        # each command's lines as Lean's outline placed them in the candidate
        for l, k in zip(text.splitlines(), at):
            out.append(l)
            lmap.append(k)
        out.append("")
        lmap.append(0)
    out += ["end Page", ""]
    lmap += [0, 0]
    return "\n".join(out), mods, lmap


# an error on a line code wrote around the prover's file: the imports, `namespace Page`, the closing `end Page`
AROUND = ("at a line code wrote around your file, not in your text and not in the stubs; Lean stops there when your file "
          "leaves a `section`, `namespace` or `noncomputable section` open: ")


def map_errors(errors: list[dict], lmap: list[int]) -> list[dict]:
    """`shift_errors` for a file `compose_modules` wrote: each error at the prover's own line. Only an error Lean
    reported in a stub module (the kernel's `in the stubs` from the modules' build) is said as the stubs'; one on a line
    code wrote is said as that (`AROUND`), and one with no line as the compile's."""
    out = []
    for e in errors:
        line = int(e.get("line") or 0)
        text = str(e.get("text") or "")
        if 0 < line <= len(lmap) and lmap[line - 1]:
            out.append({**e, "line": lmap[line - 1]})
        elif text.startswith("in the stubs") or text.startswith("the kernel could not build"):
            out.append({**e, "line": 0})
        elif line > 0:
            out.append({**e, "line": 0, "text": AROUND + text})
        else:
            out.append({**e, "line": 0, "text": "the compile, not a line of your file: " + text})
    return out


async def with_stubs(kernel, candidate: str, stubs: list[dict], statement_lean: str, name: str) -> tuple[str, dict, object]:
    """What to compile for `candidate` with `stubs` above it, as every caller that composes does: (the file, the
    compile's extra arguments, a function that maps the compile's messages back to the candidate's lines). The stubs are
    modules the file imports (`compose_modules`, built once per `name`, which says whose they are: a row, a node, a
    purpose), every text read by Lean first (`read_for`); a statement outside the page's namespace (an old record) is
    refused (`OutsidePage`). No stubs: the candidate as it is."""
    from agents import leanfile
    if not stubs:
        return candidate, {}, lambda ms: list(ms)
    await read_for(kernel, candidate, list(stubs), statement_lean)
    # the file's own options, where Lean has read it as a Part (`render` writes them above `namespace Page`)
    known = leanfile.known(candidate)
    as_mods = compose_modules(candidate, list(stubs), statement_lean, "W" + leanfile.sha(name)[:12].upper(),
                              options=known.options if known else None)
    if as_mods is None:
        raise OutsidePage(OUTSIDE)
    composed, mods, lmap = as_mods
    return composed, {"modules": mods, "key": "w" + leanfile.sha(name)}, lambda ms: map_errors(list(ms), lmap)
