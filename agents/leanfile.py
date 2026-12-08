"""Proofs put together from parts that Lean has read. Pure.

A model's accepted file is cut once, at acceptance or when first read, into a **Part**: its declarations as Lean's
parser found them (`kernel/outline.py`), each with its exact text, the `set_option`s and bare `open`s it wrote, the
theorem it proves, and the page's signed definitions it was accepted against. Scope lines are code's to write and are
dropped (`namespace Page`, `end Page`, the anonymous `section`/`noncomputable section` and `end`, the markers, which
are comments); a section the file opens is dropped with it, the `open`s inside it ending at its `end`; what changes scope in ways code
cannot carry (`variable`, `universe`, `namespace Foo`, `attribute`, `#eval` and the like) is refused with a reason. The model's copy of a signed definition is dropped: the
signed one is the page's.

An assembly joins Parts by name (`join`), never by reading text again: one declaration of a name with the same text;
a theorem or lemma that another part already declares otherwise is renamed in its own part, and a name that is some
part's main theorem is never taken by a helper (the helper is renamed). `render` is the only writer of Lean: the
imports, the options, `namespace Page`, the signed definitions as `page_lean.section` writes them, the statement marker,
then every declaration in one `noncomputable section`, each with the `open … in` its part had in force, `end`,
`end Page`. No declaration's text holds a scope command (Lean's parser said so), so `render` cannot nest, close early
or reopen anything. Whether each declaration still elaborates in its place is Lean's to say: the postcondition
(`agents/well_formed.py`) compiles every assembled file before it is certified.

A row's proof is written by `render_namespaced` instead (R-252): each part with a theorem inside a namespace of its
own within `Page`, its theorem and the public names at `Page`, so the parts' helpers never meet and nothing is renamed;
`join` and its renames serve what cannot be written so (a text without its Part) and reuse until it relinks from the
recorded parts."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field

from agents import page_lean
from kernel import leanid

VERSION = "glue-8"               # bumped when normalise or render changes: cached Parts of another version are read again

# commands that only code writes, dropped from a model's file; and those refused, with what to say to the prover
_REFUSE = {
    "variable": "a `variable` line changes every later declaration's binders: state each hypothesis in the declaration",
    "universe": "a `universe` line: write the universe in the declaration",
    "attribute": "an `attribute` line changes another declaration: put the attribute on the declaration itself",
    "eval": "`#eval` in a proof file", "check": "`#check` in a proof file", "print": "`#print` in a proof file",
    "reduce": "`#reduce` in a proof file", "exit": "`#exit` in a proof file", "initialize": "`initialize` in a proof file",
    "export": "an `export` line: name the declaration in full",
}
_DECLS = {"declaration", "lemma", "in", "notation", "mixfix", "macro", "syntax", "macro_rules", "syntaxAbbrev",
          "elab", "elab_rules", "syntaxCat"}
_OPTION = re.compile(r"^set_option\s+(\S+)\s+(\S+)\s*$")


class Refused(ValueError):
    """A model's file that cannot be a Part, with the reason a prover is told."""


@dataclass
class Decl:
    name: str                       # relative to Page ("" for a notation, a macro, an anonymous instance)
    kind: str                       # Lean's command kind: declaration, lemma, in, notation, macro, …
    text: str                       # the command's text exactly, docstring and attributes included
    opens: list[str] = field(default_factory=list)       # bare `open`s of its part in force above it
    keyword: str = ""               # the declaration's keyword as Lean's outline reports it (`theorem`, `definition`, …)

    def key(self) -> str:
        """The declaration's text, whitespace aside: two parts' copies of one declaration are taken once. A rule on
        text (R-237): a type hash needs a compile, which joining two Parts does not have; the joined file is compiled
        and `inspect` reports every declaration's hash before anything rests on it (`well_formed`). Tests:
        tests/test_leanfile.py."""
        return page_lean.normal(self.text)


@dataclass
class Part:
    theorem: str                    # its main theorem's name ("" for a toolkit: every declaration a helper)
    decls: list[Decl]               # in the order Lean read them
    options: dict[str, str] = field(default_factory=dict)
    scope: list[dict] = field(default_factory=list)     # the signed definition sections [{names, decl}] it was accepted on
    dropped: list[str] = field(default_factory=list)    # what code dropped from the file, as it was written
    version: str = VERSION

    def as_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Part":
        return Part(d.get("theorem") or "", [Decl(**x) for x in d.get("decls") or []], dict(d.get("options") or {}),
                    list(d.get("scope") or []), list(d.get("dropped") or []), d.get("version") or "")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _slice(lines: list[str], a: list[int], b: list[int]) -> str:
    """The text from (line, col) a to (line, col) b, Lean's 1-based lines and code-point columns."""
    (la, ca), (lb, cb) = a, b
    if la == lb:
        return lines[la - 1][ca:cb]
    return "\n".join([lines[la - 1][ca:]] + lines[la:lb - 1] + [lines[lb - 1][:cb]])


def _bare(name: str) -> str:
    while name.startswith("Page."):
        name = name[5:]
    return name


def options_of(text: str, outline: list[dict]) -> dict[str, str]:
    """The options a file sets at its top level (`set_option k v`), as Lean's outline lists its commands: what a turn's
    file must set again above its own `namespace Page`, where a model's options would otherwise be lost (an option set
    inside a declaration, `set_option … in`, travels with it). The larger number wins when one is set twice.
    It reads the text of a command Lean's outline reports as `set_option` (R-237: the outline gives no span for its name
    and value)."""
    lines = text.splitlines()
    out: dict[str, str] = {}
    for c in outline:
        if c.get("kind") == "set_option" and not c.get("error"):
            m = _OPTION.match(_slice(lines, c["from"], c["to"]).strip())
            if m:
                k, v = m.group(1), m.group(2)
                out[k] = max(out.get(k, v), v, key=lambda x: int(x) if x.isdigit() else -1) if k in out else v
    return out


_OPEN_IN = re.compile(r"\s*open\s+([^\n]+?)\s+in\b")


def _open_in(text: str, c: dict, src: str) -> tuple[list[str], str]:
    """(the `open`s of the `open … in` that lead a declaration's command, the command's text without them). A rule on
    the text between where the outline places the command (`from`) and the declaration's own span (`cmd`), which holds
    only `… in` combinators (R-237: Lean gives no span per combinator; what is written from it is read by Lean again
    when the Part is rendered and compiled). Only a run of `open … in` from the start is taken: after a `set_option …
    in` or a `variable … in` the rest stays the declaration's text, in order. Tests: tests/test_leanfile.py."""
    from kernel import outline as _outline
    if c.get("kind") != "in":
        return [], src
    if not c.get("cmd"):
        # a command with no declaration span (a notation, a macro under `open … in`): the run from its start
        opens, at = [], 0
        while (m := _OPEN_IN.match(src, at)):
            opens.append(m.group(1).strip())
            at = m.end()
        rest = src[at:].strip()
        return (opens, rest) if opens and rest else ([], src)
    lines = text.splitlines(keepends=True)
    a = len("".join(lines[:c["from"][0] - 1])) + c["from"][1]
    prefix = text[a:_outline.char_at(text, c["cmd"][0])]
    if not src.startswith(prefix.strip()[:4]):
        return [], src                      # `src` does not start where the outline's `from` does: left as it is
    opens, at = [], 0
    while (m := _OPEN_IN.match(prefix, at)):
        opens.append(m.group(1).strip())
        at = m.end()
    if not opens:
        return [], src
    return opens, (prefix[at:] + text[_outline.char_at(text, c["cmd"][0]):a + len(src)]).strip()


def normalise(text: str, outline: list[dict], *, theorem: str, statement: str = "", signed: set[str] | frozenset = frozenset(),
              stubs: set[str] | frozenset = frozenset()) -> Part:
    """A model's accepted file as a Part, from Lean's outline of it; raises Refused with the reason. `statement`: the
    signed Lean it was accepted against (its definition sections are the Part's scope, and declarations of their names
    are the model's copies, dropped); `signed`: further names the page declares (assumptions' and other rows'
    definitions); `stubs`: names of other parts' theorems placed above it, dropped if the file restates them.
    An option is read from the text of a command the outline reports as `set_option` (R-237: no span for its name and
    value)."""
    if any(c.get("error") for c in outline):
        bad = next(c for c in outline if c.get("error"))
        raise Refused(f"Lean could not parse the file at line {bad['from'][0]}")
    lines = text.splitlines()
    scope = [{"names": s["names"], "decl": s["decl"]} for s in page_lean.parse(statement)["sections"]] \
        if statement and leanid.namespaced(statement) else []
    page_names = set(signed) | {n for s in scope for n in list(s["names"]) + page_lean.declared(s["decl"])}
    thm = _bare(theorem)
    decls: list[Decl] = []
    options: dict[str, str] = {}
    opens: list[str] = []
    dropped: list[str] = []
    sections_open: list[tuple[str, int]] = []  # the file's own sections: (label, how many `open`s were in force)
    for c in outline:
        kind, src = c["kind"], _slice(lines, c["from"], c["to"]).strip()
        head = src.split("\n", 1)[0].strip()
        if kind == "namespace":
            if head != "namespace Page":
                raise Refused(f"`{head}`: declare everything in the page's namespace, which code opens")
            dropped.append(head)
        elif kind in ("section", "noncomputableSection"):
            # a section scopes `open`s (and `variable`s, refused): dropped, the `open`s inside it ending at its `end`
            # (a prover's `section helpers` around its lemmas); a `noncomputable section` is
            # what `render` writes around every declaration anyway
            sections_open.append((head.split()[-1] if head.split()[-1] != "section" else "", len(opens)))
            if head not in ("section", "noncomputable section"):
                dropped.append(head)
        elif kind == "end":
            label = head[len("end"):].strip()
            if label == "Page":
                dropped.append(head)
            elif sections_open and sections_open[-1][0] == label:
                _, keep = sections_open.pop()
                del opens[keep:]
            elif not label:
                dropped.append(head)                            # an `end` of a section code wrote, its opener dropped
            else:
                raise Refused(f"`{head}`: only the page's namespace and the file's own sections may be closed")
        elif kind == "open":
            opens.append(src[len("open"):].strip())
        elif kind == "set_option":
            m = _OPTION.match(src)
            if not m:
                raise Refused(f"`{head}`: an option of that form is not kept")
            k, v = m.group(1), m.group(2)
            options[k] = max(options.get(k, v), v, key=lambda x: int(x) if x.isdigit() else -1) if k in options else v
        elif kind in _REFUSE:
            raise Refused(_REFUSE[kind])
        elif kind in _DECLS:
            if (marks := page_lean.marker_lines(src)):
                raise Refused(f"`{marks[0].strip()}` is a line only code writes (a section marker), inside a declaration: "
                              "leave it out")
            name = _bare(c.get("name") or "")
            if (c.get("name") or "").startswith("_root_."):
                raise Refused(f"`{c['name']}` is outside the page's namespace")
            if name and name in page_names and name != thm:
                dropped.append(f"its copy of {name}")            # the signed definition is the page's
                continue
            if name and name in stubs and name != thm:
                dropped.append(f"its copy of the stub {name}")
                continue
            # a leading `open … in` is the declaration's own `open`, as `render` writes it back: kept with its opens,
            # so that a Part read from its own rendering is the same Part
            own, src = _open_in(text, c, src)
            decls.append(Decl(name, kind, page_lean._PAGE_QUAL.sub("", src) if (c.get("name") or "").startswith("Page.") else src,
                              list(opens) + own, c.get("keyword") or ""))
        elif kind == "example":
            dropped.append("an example")
        elif kind == "moduleDoc":
            dropped.append("a module docstring")                 # a comment
        else:
            raise Refused(f"a top-level `{head[:40]}` ({kind}) is not kept in a proof")
    if thm:
        mine = [d for d in decls if d.name == thm]
        if len(mine) != 1:
            raise Refused(f"the file declares {thm} {len(mine)} times" if mine else f"the file does not declare {thm}")
    return Part(thm, decls, options, scope, dropped)


# ---- assembly ---------------------------------------------------------------------------------------------------------

def _rename(decls: list[Decl], old: str, new: str) -> list[Decl]:
    """`old` renamed `new` in the declarations' texts: the old joining's answer to two parts' theorems of one name, for
    the files the namespaced writer cannot write (R-256). A rule on text (R-237): the joined file is compiled and its
    postcondition read by `inspect` (every theorem at `Page.<name>` with its type hash) before it is certified. Tests:
    tests/test_leanfile.py."""
    pat = re.compile(rf"(?<![\w.'»]){re.escape(old)}(?![\w'])")
    return [Decl(new if d.name == old else d.name, d.kind, pat.sub(new, d.text), d.opens, d.keyword) for d in decls]


def join(parts: list[Part]) -> tuple[list[dict], list[Decl], dict[str, str]]:
    """(the signed sections, the declarations, the options) of parts put together in order, the last being the file's
    own (a row's conditional proof, a node's plan). Each name once: the same text is one declaration; a theorem or lemma
    named as an earlier one but different is renamed in its own part (`<name>_<n>`); a helper named as any part's main
    theorem is renamed in its own part; a definition named as an earlier one is taken once, the first (the kernel's
    hashes tell them apart before certifying, `driver.notions_differ`). The signed sections once each, in order."""
    reserved = {p.theorem for p in parts if p.theorem}
    sections: list[dict] = []
    seen_sec: set[str] = set()
    out: list[Decl] = []
    by_name: dict[str, str] = {}
    unnamed: set[str] = set()            # the keys of the notations and macros taken: a toolkit's are in every copy of it
    options: dict[str, str] = {}
    for p in parts:
        for s in p.scope:
            key = page_lean.normal(s["decl"])
            if key in seen_sec or any(set(s["names"]) & set(x["names"]) for x in sections):
                continue
            seen_sec.add(key)
            sections.append(s)
    # a declaration of a name a signed section declares is that definition's copy (an old record's assembled file holds
    # other steps' definitions besides its own statement's): the section is kept, the copy is not
    signed = {n for s in sections for n in list(s["names"]) + page_lean.declared(s["decl"])}
    for p in parts:
        decls = [d for d in p.decls if not (d.name and d.name in signed and d.name != p.theorem)]
        taken = set(by_name) | reserved
        for d in list(decls):
            if not d.name:
                continue
            clash = (d.name in reserved and d.name != p.theorem) or (
                d.name in by_name and by_name[d.name] != d.key() and _is_theorem(d))
            if clash:
                new = _fresh(d.name, taken | {x.name for x in decls})
                decls = _rename(decls, d.name, new)
                taken.add(new)
        for d in decls:
            if d.name and d.name in by_name:
                continue                       # the same declaration again, or a definition taken once
            if d.name:
                by_name[d.name] = d.key()
            elif d.key() in unnamed:
                continue                       # the same notation or macro again
            else:
                unnamed.add(d.key())
            out.append(d)
        for k, v in p.options.items():
            options[k] = v if k not in options else max(options[k], v, key=lambda x: int(x) if x.isdigit() else -1)
    return sections, out, options


def _is_theorem(d: Decl) -> bool:
    """Whether a declaration is a theorem: the keyword Lean's outline reported (`normalise` keeps it). A Part kept before
    that has none: its text's first keyword, by a rule on text (R-237) for those Parts alone, whose joined file Lean
    compiles before anything rests on it. Tests: tests/test_leanfile.py."""
    if d.keyword:
        return d.keyword in ("theorem", "lemma")
    return bool(re.search(r"(?m)^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected)\s+)*(?:theorem|lemma)\s", d.text)) or d.kind == "lemma"


def _fresh(name: str, taken: set[str]) -> str:
    k = 2
    while f"{name}_{k}" in taken:
        k += 1
    return f"{name}_{k}"


def with_opens(opens: list[str], text: str) -> list[str]:
    """A declaration's lines with its `open`s: in a `section` of its own, its `open`s plain, one per line (`open Real`
    and `open scoped Topology` are two commands, never one line). Not `open … in` before it: Lean has an `open … in`
    term and tactic too, so after a declaration that ends in a term or a tactic block (a `calc` step, a macro's `do`
    block) it is read as part of that one, and the file no longer parses; and `open … hiding … in` does not parse at
    all. `section` is a command alone. scripts/public-lean.py checks the round trip over Mathlib."""
    if not opens:
        return [text.strip()]
    return ["section"] + [f"open {o}" for o in opens] + [text.strip(), "end"]


def declarations(text: str) -> str:
    """A file code wrote, as a model is shown it without the page's frame (R-235) and without the page's definitions:
    where Lean has read it as a Part (`known`), the Part's options, then each declaration with the `open`s in force
    above it (`with_opens`); otherwise what the file holds besides its frame and its signed sections
    (`page_lean.unframed`), and a file from before the page's namespace without its imports."""
    p = known(text)
    if p is None:
        if not leanid.namespaced(text):
            return "\n".join(l for l in text.splitlines() if not l.startswith("import ")).strip() + "\n"
        return page_lean.unframed(text, definitions=False)
    out = [f"set_option {k} {v}" for k, v in p.options.items()]
    for d in p.decls:
        out.append("\n".join(with_opens(d.opens, d.text)))
    return "\n\n".join(out) + "\n"


def render(sections: list[dict], decls: list[Decl], options: dict[str, str] | None = None) -> str:
    """The only writer of Lean here: a well-formed page file from its signed sections and declarations."""
    out = [page_lean.HEAD, ""]
    for k, v in (options or {}).items():
        out.append(f"set_option {k} {v}")
    if options:
        out.append("")
    out += ["namespace Page", ""]
    for s in sections:
        out += [page_lean.section(s.get("names") or [], s["decl"]), ""]
    out += [page_lean.STATEMENT, "noncomputable section", ""]
    for d in decls:
        # one `open … in` per `open` the part wrote: `open Real` and `open scoped Topology` are two commands, never one
        # line ("open Matrix Real scoped Topology in" does not parse)
        out += with_opens(d.opens, d.text) + [""]
    out += ["end", "", "end Page", ""]
    return "\n".join(out)


def render_part(p: Part) -> str:
    return render(p.scope, p.decls, p.options)


def join_part(parts: list[Part]) -> Part:
    """Parts put together as one Part: the last one's theorem, every declaration once (`join`)."""
    sections, decls, options = join(parts)
    return Part(parts[-1].theorem, decls, options, sections, [x for p in parts for x in p.dropped])


# ---- the cache: a Part for each accepted file, by its text ---------------------------------------------------------

CACHE: dict[str, Part] = {}


def remember(text: str, part: Part | dict) -> Part:
    p = part if isinstance(part, Part) else Part.from_dict(part)
    if p.version == VERSION:
        CACHE[sha(text)] = p
    return p


def known(text: str) -> Part | None:
    return CACHE.get(sha(text))


def learn(events: list[dict]) -> int:
    """The Parts the records carry (`part` beside `solution` on search, subgoal and certificate events)."""
    n = 0
    for e in events:
        if e.get("part") and e.get("solution"):
            remember(e["solution"], e["part"])
            n += 1
    return n


# ---- one file, a namespace per part (doc/spec/4-proof/assembly-and-reuse.md) --------------------------------------------

_NS_SAFE = re.compile(r"[^A-Za-z0-9_]")


def part_hash(p: Part) -> str:
    """Eight hex characters of a part's declarations as written: two parts with the same text are one part."""
    return hashlib.sha256("\n\n".join(d.text for d in p.decls).encode("utf-8")).hexdigest()[:8]


def namespace_of(p: Part) -> str:
    """The namespace a part's declarations are written in, inside `Page`: `<its theorem>_<part_hash>`, or
    `U<part_hash>` for a part without a theorem's name a namespace can carry."""
    h = part_hash(p)
    base = _NS_SAFE.sub("_", p.theorem) if p.theorem else ""
    return f"{base}_{h}" if base and base[0].isalpha() else f"U{h}"


def _at_page(d: Decl, where: dict | None) -> Decl | None:
    """`d` declared at `Page.<name>` from inside its part's namespace: `_root_.Page.` written before its name where
    Lean's parser places the name (`where`: Lean's outline of `d.text` alone, its declaration's `id`); None when Lean
    gave no place for it."""
    if not where or not where.get("id"):
        return None
    b = d.text.encode("utf-8")
    at = int(where["id"][0])
    return Decl(d.name, d.kind, (b[:at] + b"_root_.Page." + b[at:]).decode("utf-8"), list(d.opens), d.keyword)


def render_namespaced(parts: list[Part], public: set[str], outline_of) -> tuple[str, list[Part], set[str]]:
    """(the one file, the parts it holds in order, the helpers' names it wrote inside a part's namespace) of parts put together with a namespace each: every part with a
    theorem inside `namespace <namespace_of(part)>` within `Page`, its theorem and the `public` names (the steps'
    theorems, the definitions a step's statement declares, the row's theorem) declared at `Page.<name>`; a toolkit's
    declarations at `Page`. So two parts' helpers, the names Lean generates for them and their anonymous instances are
    qualified by their part and never meet, and no body is renamed. Taken once: a part whose text came before; a part
    whose theorem an earlier part declares (another proof of the same step: its theorem is the one used); what is
    declared at `Page` (a public name, a toolkit's declaration) when an earlier part declared it with the same text; a
    nameless declaration (a notation, a macro) with the same text. Raises Refused for a name declared at `Page` twice
    with different texts, and for a name Lean gives no place for (`outline_of(text)`: Lean's outline of a text)."""
    sections, _, options = join(parts)
    signed = {n for s in sections for n in list(s["names"]) + page_lean.declared(s["decl"])}
    # the same declaration (name and text) in two parts is one, shared: a plan's notion that several steps declare, a
    # lemma two steps both wrote; it goes at `Page` once, where every part's references meet it
    holders: dict[tuple[str, str], set[int]] = {}
    for i, p in enumerate(parts):
        for d in p.decls:
            if d.name:
                holders.setdefault((d.name, d.key()), set()).add(part_hash(p))
    shared = {n for (n, _), where in holders.items() if len(where) > 1}
    keep = set(public) | shared | {p.theorem for p in parts if p.theorem}
    at_page: dict[str, str] = {}
    inside: set[str] = set()
    nameless: set[str] = set()
    hashes: set[str] = set()
    held: list[Part] = []
    out = [page_lean.HEAD, ""] + [f"set_option {k} {v}" for k, v in options.items()] + ([""] if options else [])
    out += ["namespace Page", ""]
    for s in sections:
        out += [page_lean.section(s.get("names") or [], s["decl"]), ""]
    out += [page_lean.STATEMENT, "noncomputable section", ""]
    for p in parts:
        h = part_hash(p)
        if h in hashes or (p.theorem and p.theorem in at_page):
            continue
        hashes.add(h)
        held.append(p)
        body: list[str] = []
        mine: dict[str, str] = {}
        for d in p.decls:
            if d.name and d.name in signed and d.name != p.theorem:
                continue                                    # a copy of a signed definition: the section is kept
            if d.name and d.name in mine:                   # a part that carries a declaration twice (an old record)
                if mine[d.name] != d.key():
                    raise Refused(f"`{d.name}` is declared twice in one part with different texts")
                continue
            if d.name:
                mine[d.name] = d.key()
            if not d.name:
                if d.key() in nameless:
                    continue
                nameless.add(d.key())
            elif d.name in keep or not p.theorem:
                if d.name in at_page:
                    if at_page[d.name] != d.key():
                        raise Refused(f"`{d.name}` is declared twice with different texts")
                    continue
                at_page[d.name] = d.key()
                if p.theorem:
                    ol = next((c for c in (outline_of(d.text) or []) if c.get("keyword")), None)
                    nd = _at_page(d, ol)
                    if nd is None:
                        raise Refused(f"Lean gives no place for `{d.name}`'s name")
                    d = nd
            elif d.name:
                inside.add(d.name)
            body += with_opens(d.opens, d.text) + [""]
        if p.theorem and body:
            ns = namespace_of(p)
            out += [f"namespace {ns}", ""] + body + [f"end {ns}", ""]
        else:
            out += body
    out += ["end", "", "end Page", ""]
    return "\n".join(out), held, inside - set(at_page)
