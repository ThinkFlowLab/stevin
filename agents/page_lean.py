"""A statement's file, put together by code from the page's definition rows (R-155). Pure.

A statement formalised under the page's namespace declares nothing of its own. Its file is

    import Mathlib

    namespace Page

    -- page definition r
    noncomputable section
    <the signed Lean of d6, which defines r>
    end

    -- page definition z
    …
    …

    -- the statement
    <its `open`s and its theorem>

    end Page

with every definition row the theorem reaches (transitively), each once, in dependency order, ties broken by name, so the
same rows always give the same file and hash the same (`sha`). Each row stands in a `noncomputable section` of its own:
its `open`s stay in it, and a definition that needs `noncomputable` compiles without its author writing it. The markers
are comments, so Lean ignores them; code reads the file back by them (`parse`). They name what a section declares and
nothing of the page, so a row copied to another page gives the same file there; the statement event's `defs` lists the
rows in the order of the sections.

A model's file (the statement stage writes a theorem, and often a `def` before it) is split by `split_model`: its theorem,
its `open`s, and each other declaration as a definition it proposes, which becomes a definition row of its own
unless the page already has it."""

from __future__ import annotations

import functools
import hashlib
import re

from kernel import leanid

MARK = re.compile(r"^-- page definition (?P<names>.+?)\s*$")
STATEMENT = "-- the statement"
HEAD = "import Mathlib"

_DECL = re.compile(rf"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|partial|unsafe)\s+)*"
                   rf"(def|abbrev|instance|structure|inductive|class|theorem|lemma|opaque|axiom|example|notation|infix|infixl|infixr|"
                   rf"prefix|postfix|macro|syntax)\b\s*(?:\([^)]*\)\s*)?(?P<name>{leanid.IDENT})?")
_START = re.compile(r"^(?:/--|@\[|(?:private|protected|noncomputable|partial|unsafe)\s|def\s|abbrev\s|instance\b|structure\s|"
                    r"inductive\s|class\s|theorem\s|lemma\s|opaque\s|axiom\s|example\b|notation|infix|prefix|postfix|macro\b|"
                    r"syntax\b|open\s|set_option\s|namespace\s|section\b|noncomputable\s+section\b|end\b|variable\s|universe\s|#|attribute\s)")
_SCOPE = re.compile(r"^\s*(?:noncomputable\s+)?section\b.*$|^\s*end\b\s*\S*\s*$")


def sha(lean: str) -> str:
    """What a statement's file is, for comparing the same rows on two pages (copies) or two branches."""
    return hashlib.sha256(lean.encode("utf-8")).hexdigest()[:16]


def section(names: list[str], decl: str) -> str:
    return f"-- page definition {', '.join(names) or '(notation)'}\nnoncomputable section\n{decl.strip()}\nend"


def page_file(sections: list[dict], body: str) -> str:
    """The whole file: `sections` (each {names, decl}) in the order given, then the statement's `body` (its `open`s and
    theorem; empty for a definition row's own file)."""
    parts = [HEAD, "", "namespace Page", ""]
    for s in sections:
        parts += [section(s.get("names") or [], s["decl"]), ""]
    if body.strip():
        parts += [STATEMENT, body.strip(), ""]
    parts += ["end Page", ""]
    return "\n".join(parts)


def parse(lean: str) -> dict:
    """{"sections": [{names, decl, first, last}], "body": the statement's lines, "bodyFirst": its first line} of a
    file `page_file` wrote; lines are 1-based. A file without the namespace (an older statement) has no
    sections and its whole text is the body. Code's own format (the markers it writes),
    read only in a file code wrote (R-235): a model's file is read by Lean's outline and its signed sections found by
    their exact text (`stray_markers`, `assemble._commands`). Tests: tests/test_page_lean.py."""
    lines = lean.splitlines()
    if not leanid.namespaced(lean):
        return {"sections": [], "body": lean, "bodyFirst": 1, "namespaced": False}
    sections: list[dict] = []
    body_at = None
    for i, line in enumerate(lines):
        m = MARK.match(line)
        if m:
            if sections:
                sections[-1]["last"] = i
            sections.append({"names": [n.strip() for n in m.group("names").split(",") if n.strip() != "(notation)"],
                             "first": i + 1, "last": None})
        elif line.strip() == STATEMENT and body_at is None:
            if sections and sections[-1]["last"] is None:
                sections[-1]["last"] = i
            body_at = i + 1
    end = max((i for i, l in enumerate(lines) if l.strip() == "end Page"), default=len(lines))
    if sections and sections[-1]["last"] is None:
        sections[-1]["last"] = end
    if body_at is None and not sections:
        # no marker: what the namespace holds is the body (a hidden step's proof file with no definition of its own has
        # no "-- the statement" line; read as empty, the assembled proof would lose its theorem)
        body_at = next((i + 1 for i, l in enumerate(lines) if l.strip() == "namespace Page"), end)
    after: list[str] = []                             # what follows a definition's own section before the statement
    for s in sections:
        inner = lines[s["first"]:s["last"]]          # after the marker
        while inner and not inner[-1].strip():
            inner.pop()
        if inner and inner[0].strip() == "noncomputable section":
            # the section ends at its own `end`; a prover's helper written between it and the statement is the
            # body's (taken into the definition, its `end` would close the namespace in the assembly)
            depth = 0
            for k, l in enumerate(inner):
                t = l.strip()
                if t == "noncomputable section" or t == "section" or t.startswith("section "):
                    depth += 1
                elif t == "end" or (t.startswith("end ") and t != "end Page"):
                    depth -= 1
                    if depth == 0:
                        after += inner[k + 1:]
                        inner = inner[1:k]
                        break
            else:
                inner = inner[1:-1] if inner[-1].strip() == "end" else inner[1:]
        s["decl"] = "\n".join(inner).strip()
    if not sections and body_at is not None:
        # a prover's helper between `namespace Page` and the statement's marker, in a file with no definition of its own,
        # is the body's (else it is in neither, and the assembled proof loses it)
        ns = next((i for i, l in enumerate(lines) if l.strip() == "namespace Page"), None)
        if ns is not None and ns + 1 < body_at - 1:
            after += lines[ns + 1:body_at - 1]
    body = "\n".join(lines[body_at:end]).strip() if body_at is not None else ""
    body = "\n\n".join(x for x in ("\n".join(after).strip(), body) if x)
    # a model's own `namespace Page` (or `end Page`, or `Page.` on a name) inside a stored proof is code's to write, and
    # merged as it stands it nests the namespace (the theorem becomes `Page.Page.…`, and the assembled proof is
    # refused): dropped, as `restore_page` does
    body = without_page_scope(body).strip()
    return {"sections": sections, "body": body, "bodyFirst": (body_at or end) + 1, "namespaced": True}


def unframed(lean: str, *, definitions: bool = True) -> str:
    """A file code wrote, without the page's frame, as a model is shown it: what the file sets above its
    `namespace Page` (`set_option`, `open`), each signed definition's text (with `definitions`), then the statement's
    part (`parse`'s body), blank lines between. A file not in the page's namespace is returned as it stands. The frame is
    code's (R-235): `restore_page` writes it around whatever the model returns. Code's own format, read only in a file
    code wrote (R-235). Tests: tests/test_page_lean.py."""
    p = parse(lean)
    if not p["namespaced"]:
        return lean
    lines = lean.splitlines()
    ns = next((i for i, l in enumerate(lines) if l.strip() == "namespace Page"), 0)
    above = "\n".join(l for l in lines[:ns] if l.strip() and not l.startswith("import "))
    parts = [above, *([s["decl"] for s in p["sections"]] if definitions else []), p["body"]]
    return "\n\n".join(x.strip() for x in parts if x.strip()) + "\n"


def owner_of_line(sections: list[dict], line: int) -> int | None:
    """The index of the section that holds a (1-based) line, or None for the statement's own part."""
    for i, s in enumerate(sections):
        if s["first"] <= line <= (s["last"] or 10 ** 9):
            return i
    return None


def attribute(inspect: dict[str, dict], lean: str) -> dict[int | None, list[str]]:
    """{section index or None: the names its part of the file declares}, by the line Lean says each was declared on."""
    secs = parse(lean)["sections"]
    out: dict[int | None, list[str]] = {}
    for name, d in sorted(inspect.items(), key=lambda kv: (kv[1].get("line") or 0, kv[0])):
        out.setdefault(owner_of_line(secs, int(d.get("line") or 0)), []).append(name)
    return out


def _head(lines: list[str]) -> str:
    """The first line of a piece after its docstrings and attributes; a docstring may run over several lines
    (a two-line docstring before a `def` must not read as "declares nothing by name")."""
    inside = False
    for l in lines:
        if inside:
            inside = "-/" not in l
            continue
        if l.startswith("/--"):
            inside = "-/" not in l[3:]
            continue
        if l.startswith("@[") or not l.strip():
            continue
        return l
    return lines[0] if lines else ""


def chunks(text: str) -> list[tuple[str | None, str, str]]:
    """Top-level pieces of Lean text: (declared name or None, keyword, text). A docstring or an attribute goes with the
    declaration after it; `section` and `end` lines are pieces of their own (keyword "scope").
    A rule on lines (R-237), for old records and the signed rows' text where no outline is at hand;
    scripts/public-lean.py compares it with the outline."""
    lines = text.splitlines()
    spans: list[list[int]] = []
    carry = False
    for i, line in enumerate(lines):
        starts = bool(_START.match(line))
        if (starts and not carry) or not spans:
            spans.append([i, i + 1])
        else:
            spans[-1][1] = i + 1
        if starts:
            carry = (line.startswith("/--") or line.startswith("@[")) and not _DECL.match(line)
    out = []
    for a, b in spans:
        piece = "\n".join(lines[a:b]).strip()
        if not piece:
            continue
        head = _head(lines[a:b])
        if _SCOPE.match(head):
            out.append((None, "scope", piece))
            continue
        m = _DECL.match(head)
        if m:
            out.append((m.group("name"), m.group(1), piece))
        elif head.startswith("open ") or head.startswith("set_option "):
            out.append((None, head.split()[0], piece))
        elif head.startswith("import "):
            out.append((None, "import", piece))
        else:
            out.append((None, "other", piece))
    return out


def split_model(lean: str, theorem: str) -> dict:
    """A model's statement file in parts: {"opens": [...], "proposed": [(name, text)], "theorem": text, "other": [...]}.
    `section`/`end` lines go (each definition gets a section of its own); a docstring stays with its declaration;
    `other` is what is neither, which the gate refuses."""
    opens, proposed, other, thm = [], [], [], ""
    for name, kw, text in chunks(lean):
        if kw in ("import", "scope"):
            continue
        if kw in ("open", "set_option"):
            opens.append(text)
        elif kw in ("theorem", "lemma") and name and leanid.same(name, theorem):
            thm = text
        elif kw in ("def", "abbrev", "instance", "structure", "inductive", "class", "opaque", "notation", "infix", "infixl",
                    "infixr", "prefix", "postfix", "macro", "syntax"):
            proposed.append((name, text))
        else:
            other.append(text)
    # an anonymous instance or a notation goes with the declaration it is about: the one before it
    merged: list[tuple[str | None, str]] = []
    for name, text in proposed:
        if (name is None or text.lstrip().startswith(("instance", "notation", "infix", "prefix", "postfix"))) and merged:
            merged[-1] = (merged[-1][0], merged[-1][1] + "\n\n" + text)
        else:
            merged.append((name, text))
    return {"opens": opens, "proposed": merged, "theorem": thm, "other": other}


def body(opens: list[str], theorem_text: str) -> str:
    return "\n".join(opens + ([""] if opens else []) + [theorem_text.strip()])


def declared(text: str) -> list[str]:
    """The names a piece of Lean declares by its words (Lean's own list comes from the kernel's inspection). A rule on
    text (R-237), for a signed definition's text in the records, read where no outline is at hand; the file it helps put
    together is compiled and `inspect` lists what it declares. scripts/public-lean.py compares it with the outline.
    Tests: tests/test_page_lean.py."""
    return [n for n, kw, _ in chunks(text) if n and kw not in ("notation", "infix", "infixl", "infixr", "prefix", "postfix", "macro", "syntax")]


def mentions(text: str, name: str) -> bool:
    """Whether Lean text names `name` (a page name, bare or in guillemets), not as part of a longer identifier. A rule
    on text (R-237): Lean's outline reports no identifiers, and its callers pass fragments (binders, a body) where no
    kernel is at hand; it over-estimates (a name in a comment counts), and what it lets in is trimmed by the kernel's
    reading of the compiled file (`definitions.needed`) or only refuses (`tree.alias_refusal`). Tests:
    tests/test_definition_rows.py."""
    plain = re.escape(name)
    return bool(re.search(rf"(?<!{leanid.CONT}){plain}(?!{leanid.CONT})", text) or f"«{name}»" in text)


@functools.lru_cache(maxsize=65536)
def normal(text: str) -> str:
    """Lean text up to layout and guillemets, for telling a restated definition from another one. A rule on text
    (R-237): the two texts are compared where no compile is at hand (a definition's hash needs one); a pair it calls the
    same goes into a file Lean compiles, where `inspect` reports each declaration's hash. Tests:
    tests/test_page_lean.py."""
    t = re.sub(r"«([^»]+)»", lambda m: m.group(1) if re.fullmatch(rf"[{leanid.FIRST}][{leanid.REST}]*", m.group(1)) else m.group(0), text)
    t = re.sub(r"--[^\n]*", "", t)
    t = re.sub(r"\bnoncomputable\s+", "", t)
    t = re.sub(r"\s*([:(),=\[\]{}⟨⟩|])\s*", r"\1", t)
    return " ".join(t.split())


def order(rows: list[dict]) -> list[dict]:
    """Rows ({key, names, uses}) in dependency order: a row after every row whose names it uses, ties by name."""
    by_name = {n: r["key"] for r in rows for n in r["names"]}
    deps = {r["key"]: {by_name[u] for u in r["uses"] if u in by_name and by_name[u] != r["key"]} for r in rows}
    key = {r["key"]: (min(r["names"]) if r["names"] else r["key"]) for r in rows}
    done: list[str] = []
    left = {r["key"] for r in rows}
    while left:
        ready = sorted((c for c in left if deps[c] <= set(done)), key=lambda c: key[c])
        if not ready:                               # a cycle cannot compile anyway; keep the rest by name
            ready = sorted(left, key=lambda c: key[c])
        done.append(ready[0])
        left.discard(ready[0])
    pos = {c: i for i, c in enumerate(done)}
    return sorted(rows, key=lambda r: pos[r["key"]])


def merge(parts: list[str], last: str) -> str:
    """Files put together into one: `last` (a namespaced statement or proof file) and above it the parts (other rows'
    statements or accepted proofs). Old files (no namespace) go first, as they stand; then one `namespace Page` with every
    definition section once (the first of a text), each part's statement part in order, and `last`'s; `end Page`.
    A part's definition section that names what an earlier one names in other words is left out here: the caller's
    `compatible` guard keeps such parts out of a search in the first place. A rule on text (R-237), for old records
    only: a text with no Part Lean read (`assemble.assemble`, which counts each such assembly in `OLD_GLUE`); the file
    is compiled and its `postcondition` checked by Lean before it is certified. Tests: tests/test_page_lean.py,
    tests/test_hidden_subgoals.py."""
    old, sections, bodies, options = [], [], [], []
    seen_text: set[str] = set()
    seen_names: set[str] = set()
    seen_decl: dict[str, str] = {}
    for src in list(parts) + [last]:
        p = parse(src)
        if not p["namespaced"]:
            old.append("\n".join(l for l in src.splitlines() if not l.startswith("import ")).strip())
            continue
        # what a file sets before its namespace (`set_option maxHeartbeats …`, `open …`) holds for the whole of it, so it
        # stays above the merged namespace (else a part's heartbeats are lost and its proof times out)
        for l in src.splitlines():
            if l.strip() == "namespace Page":
                break
            if l.startswith(("set_option ", "open ")) and l not in options:
                options.append(l)
        # one value per option: two parts' `set_option maxHeartbeats` both kept let the later win, and a large budget
        # undone by a smaller one below it times out; the largest budget holds for the whole file
        options = _one_value(options)
        for s in p["sections"]:
            key = normal(s["decl"])
            if key in seen_text or set(s["names"]) & seen_names:
                continue
            seen_text.add(key)
            seen_names |= set(s["names"])
            sections.append(s)
        if p["body"].strip():
            # a declaration two parts both make (a notion the steps of a tree share, word for word) is taken once; a
            # theorem a part declares under a name another part already declared otherwise is the part's own helper,
            # renamed in that part (dropped for the tree's node of that name, the part's proof would call the wrong
            # lemma)
            body = p["body"].strip()
            for n, kw, text in chunks(body):
                if n and n in seen_names and kw in ("theorem", "lemma") and normal(text) != seen_decl.get(n):
                    new = _fresh(n, seen_names)
                    body = re.sub(rf"(?<![\w.'»]){re.escape(n)}(?![\w'])", new, body)
            kept = []
            for n, _kw, text in chunks(body):
                if n and n in seen_names:
                    continue
                if n:
                    seen_names.add(n)
                    seen_decl[n] = normal(text)
                kept.append(text)
            if kept:
                bodies.append("\n\n".join(kept))
    out = [HEAD, ""] + [o + "\n" for o in options] + [o + "\n" for o in old if o] + ["namespace Page", ""]
    for s in sections:
        out += [section(s["names"], s["decl"]), ""]
    for b in bodies:
        out += [b, ""]
    out += ["end Page", ""]
    return "\n".join(out)


_OPTION = re.compile(r"^set_option\s+(\S+)\s+(\S+)\s*$")



def _one_value(options: list[str]) -> list[str]:
    """`open`s and `set_option`s with each option once: the largest number for a numeric one (heartbeats), else the first.
    It reads `set_option` lines code keeps for an old record's merge (R-237, old records only)."""
    out: list[str] = []
    at: dict[str, int] = {}
    for l in options:
        m = _OPTION.match(l)
        if not m:
            out.append(l)
            continue
        k, v = m.group(1), m.group(2)
        if k not in at:
            at[k] = len(out)
            out.append(l)
        elif v.isdigit() and (old := _OPTION.match(out[at[k]]).group(2)).isdigit() and int(v) > int(old):
            out[at[k]] = l
    return out



def notion_versions(parts: list[str]) -> dict[str, list[tuple[str, str]]]:
    """{name: [(a file up to and including its declaration, inside the namespace), …]} of each notion that parts of a tree state
    in different words, so the kernel compares them (`driver.notions_agree`). Seen: `tau` with a type ascription, `O`
    with a trailing comment. A theorem is not a notion."""
    seen: dict[str, dict[str, str]] = {}
    for src in parts:
        p = parse(src)
        if not p["namespaced"]:
            continue
        before: list[str] = []
        for n, kw, text in chunks(p["body"]):
            before.append(text)
            if n and kw not in ("theorem", "lemma"):
                seen.setdefault(n, {}).setdefault(normal(text), page_file([{"names": s["names"], "decl": s["decl"]} for s in p["sections"]],
                                                                          "\n\n".join(before)))
    return {n: list(v.items()) for n, v in seen.items() if len(v) > 1}


def _fresh(name: str, taken: set[str]) -> str:
    k = 2
    while f"{name}_{k}" in taken:
        k += 1
    return f"{name}_{k}"


def marker_lines(text: str) -> list[str]:
    """The lines of `text` that only code writes as markers (`-- page definition …`, `-- the statement`), at column 0,
    as they stand. Code's own format, read only where code wrote it (R-237): a model's text that holds one is refused
    where it enters a file code writes, or has it dropped."""
    return [l for l in text.splitlines() if MARK.match(l) or l.rstrip() == STATEMENT]


def stray_markers(candidate: str, statement_lean: str) -> list[str]:
    """The marker lines of a model's file that are not code's: every one but the first line of each signed section the
    statement's record holds, found in the file by its exact text, and one `-- the statement` line."""
    out = marker_lines(candidate)
    for s in parse(statement_lean)["sections"]:
        block = section(s["names"], s["decl"])
        if block in candidate:
            first = block.splitlines()[0]
            if first in out:
                out.remove(first)
    if STATEMENT in out:
        out.remove(STATEMENT)
    return out


def restore_page(candidate: str, statement_lean: str) -> tuple[str, bool]:
    """A prover's file with the page's definitions exactly as the frozen statement has them: (file, whether code changed
    it). The prover's own copy of a page definition, faithful or not, and any it left out are replaced by the signed
    sections; its helpers, `open`s and theorem follow them; so with the notions a statement states itself above its
    theorem. Like `restore_header` for the theorem's line, a gate in code: a prover has been seen to drop the definitions,
    keep only some ("unknown `K`"), and then decline. A file that has them word for word is left as it stands."""
    p = parse(statement_lean)
    notions = own_notions(p["body"]) if p["namespaced"] else []
    if not p["namespaced"]:
        return candidate, False
    # a marker the model wrote is never read as code's: the file is rebuilt, which drops it (`without_page_scope`)
    stray = stray_markers(candidate, statement_lean)
    if not (p["sections"] or notions) and leanid.namespaced(candidate) and not scope_lines(candidate) and not stray:
        return candidate, False
    lines = [l.strip() for l in candidate.splitlines() if l.strip()]
    # an `end Page` before the theorem puts it outside the namespace, its page's names unknown (DeepSeek closes the
    # namespace after its helpers, "Unknown identifier `…_M`" turn after turn): rebuilt
    closed_last = lines.count("end Page") == 1 and lines[-1] == "end Page"
    if (leanid.namespaced(candidate) and closed_last and not scope_lines(candidate) and not stray
            and all(section(s["names"], s["decl"]) in candidate for s in p["sections"])
            and all(text in candidate for _, text in notions)):
        return candidate, False
    names = {n for s in p["sections"] for n in list(s["names"]) + declared(s["decl"])} | {n for n, _ in notions}
    text = "\n".join(l for l in without_page_scope(candidate).splitlines() if not l.startswith("import "))
    own = [text for name, kw, text in chunks(text)
           if kw not in ("import", "scope") and not (name and any(leanid.same(name, n) for n in names))]
    return page_file([{"names": s["names"], "decl": s["decl"]} for s in p["sections"]],
                     "\n\n".join([text for _, text in notions] + own)), True


def own_notions(body: str) -> list[tuple[str, str]]:
    """(name, text) of what a statement's body declares above its theorem: a tree's hidden steps may state notions
    there, and have no definition rows; a prover told code puts them back leaves them out, so code must put them
    back. A rule on text (R-237): its callers have no kernel at hand (`restore_page` before a turn's outline is asked
    for; the server's plans), and a turn's modules take the notions from the statement's outline instead
    (`assemble.compose_modules`); what `restore_page` writes is compiled at the turn. Tests:
    tests/test_definition_rows.py, tests/test_sheet.py."""
    out = []
    for name, kw, text in chunks(body):
        if kw in ("theorem", "lemma"):
            break
        if name:
            out.append((name, text))
    return out


_PAGE_QUAL = re.compile(r"(?<![\w.'«])Page\.(?=[\w«])")
_QUALIFIED_DECL = re.compile(rf"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|partial|unsafe)\s+)*"
                             rf"(?:def|abbrev|instance|structure|inductive|class|theorem|lemma|opaque)\s+(Page\.{leanid.IDENT})")


def scope_lines(lean: str, statement_lean: str = "") -> list[str]:
    """What a model's file writes of the page's scope beyond the one `namespace Page` and the `end Page` that ends the
    file: code writes those (a second `namespace Page` above a theorem makes it `Page.Page.…`; `restore_page` drops them
    and the prover is told), and with `statement_lean`, every marker line it wrote that is not code's (`stray_markers`).
    Each as the line says it, for the prover's feedback.
    A rule on lines (R-237): it reads the prover's file before Lean has (`restore_page` runs before the turn's outline
    is asked for), and only to tell the prover what was dropped; the file code makes of it is read by Lean's outline
    and compiled at the same turn. Tests: tests/test_page_lean.py, tests/test_leanfile.py."""
    lines = [l.strip() for l in lean.splitlines()]
    filled = [l for l in lines if l]
    out: list[str] = []
    opens = [i for i, l in enumerate(lines) if l == "namespace Page"]
    out += ["namespace Page"] * max(0, len(opens) - 1)
    ends = [i for i, l in enumerate(lines) if l == "end Page"]
    last = filled[-1] if filled else ""
    out += ["end Page"] * (len(ends) - (1 if last == "end Page" else 0))
    out += [m.group(1) for l in lean.splitlines() if (m := _QUALIFIED_DECL.match(l.strip()))]
    if statement_lean:
        out += stray_markers(lean, statement_lean)          # a marker it wrote, which code drops
    return out


def without_page_scope(lean: str) -> str:
    """A model's file without what only code writes: the lines `namespace Page`, `end Page` and the section markers, and
    the qualifier `Page.` (inside the namespace `Page.M` is `M`; a `def Page.M` written after reading d1's Lean would
    become a definition row of its own beside d1's `M`). A rule on lines (R-237): it runs before the turn's outline is
    asked for (`restore_page`, `tree.check`); a `Page.` inside a string loses its qualifier too, and the file it gives is
    read by Lean's outline and compiled at once. Tests: tests/test_page_lean.py, tests/test_glue_mutations.py."""
    out = [l for l in lean.splitlines() if l.strip() not in ("namespace Page", "end Page", STATEMENT) and not MARK.match(l)]
    return _PAGE_QUAL.sub("", "\n".join(out)) + ("\n" if lean.endswith("\n") else "")
