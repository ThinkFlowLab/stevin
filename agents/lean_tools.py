"""Lean as a scratchpad and Mathlib as a library (doc/spec/5-agents/lemma-retriever-and-lean-tools.md).

`lean.try {source}` compiles a file through the kernel's `/compile`, never `/certify`: it sets no mark, writes no `search`
event, and nothing it prints is evidence on a row (invariant 1). `sorry` is allowed. Lean prints no goal at a `sorry`, so
`trace_state` is put before each one here (as `retriever.goal_source` does for Loogle's pattern), and `#print axioms` is
asked for every named declaration, so that the reply says which of them rest on `sorry`. Every Lean run is confined by
the kernel service (no network, the home directory out of reach, the project read-only: `kernel/confine.py`), and runs on
the kernel consent allows (invariant 6), a kernel's slots here.

`mathlib.get {name}`: the pinned index's row and the declaration's source from the local checkout. `mathlib.uses {name}`:
where Mathlib and its Archive use it (the IMO solutions are worked examples). `mathlib.search {query, pattern?}`: the
index, Mathlib's lists of named theorems, LeanSearch and Loogle (under the Mathlib-search consent); only names
that exist at the pinned revision come back. Without them a model leaves "unresolved" what the index and LeanSearch find
in a second, and offers to read Mathlib's source with no tool to do it.

The Lean tools count against a cap of their own (`lean_calls`, [lean] in config/budgets.toml), not the job's tool calls:
a try is iterative."""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import json

from agents import edits
from agents.responses_api import APPLY_PATCH, NOT_APPLIED
from agents.tools import Tool, one_arg, params
from agents.views import Out, handle_of, output_event
from kernel import mathlib_index as mi
from kernel.certificate import PERMITTED_AXIOM_SET as PERMITTED
from server.lean_names import name_re

ROOT = Path(__file__).resolve().parent.parent
_SORRY = re.compile(r"\bsorry\b")
_IMPORT = re.compile(r"^\s*import\s+(\S+)", re.M)
_TRY = re.compile(r"Try this:\s*(?:\[[a-z]+\]\s*)?(.+)", re.S)
QUIET = "set_option linter.unreachableTactic false\nset_option linter.unusedTactic false\n"
HELP = ("Compile a Lean 4 file against the pinned Mathlib, to try things out: never certified, it proves nothing on the page. "
        "`sorry` is allowed: the reply gives the goal at every `sorry` and says which declarations rest on one. Use it to check "
        "that a name exists and see its exact signature (`#check @Name`), to see whether a step closes by automation "
        "(`first | exact? | (aesop; done) | nlinarith [...] | grobner | sorry`; a \"Try this:\" line is the proof Lean found), "
        "and to check that a skeleton of lemmas with `sorry` proves a statement. Put every question in one file: each try is "
        "one compile. No network: `polyrith` does not work; `grobner` and `linear_combination` do. Every file compiled gets a "
        "label (f1, f2, …); to change one, edit it with lean.edit and send only the change, unless most of the file changes.")
EDIT_HELP = ("Change a file compiled earlier in this conversation, named by its label (f1, f2, …), and compile the result as "
             "lean.try does, under a new label: old_str must be text of that file exactly as it stands (spaces and line breaks "
             "count), occurring once; new_str replaces it (empty to delete). Send only what changes; send a whole file to "
             "lean.try again only when most of it changes.")


def config() -> dict:
    try:
        got = tomllib.loads((ROOT / "config" / "budgets.toml").read_text()).get("lean") or {}
    except (OSError, tomllib.TOMLDecodeError):
        got = {}
    return {"calls": 12, "wall_s": 180, "uses": 12, **got}


def _code(source: str) -> list[tuple[int, int]]:
    """The spans of `source` that are Lean code, not comments or strings: a `sorry` in a comment is left alone."""
    spans, i, n, start = [], 0, len(source), 0
    while i < n:
        if source.startswith("/-", i):
            spans.append((start, i))
            depth, i = 1, i + 2
            while i < n and depth:
                if source.startswith("/-", i):
                    depth, i = depth + 1, i + 2
                elif source.startswith("-/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            start = i
        elif source.startswith("--", i):
            spans.append((start, i))
            j = source.find("\n", i)
            i = n if j < 0 else j
            start = i
        elif source[i] == '"':
            spans.append((start, i))
            i += 1
            while i < n and source[i] != '"':
                i += 2 if source[i] == "\\" else 1
            i += 1
            start = i
        else:
            i += 1
    spans.append((start, n))
    return [(a, b) for a, b in spans if b > a]


def prepared(source: str) -> str:
    """The file compiled. `import Mathlib` is put first when the file has no import; `trace_state` goes before each
    `sorry` in code: after `:=` a `sorry` is a term (`by trace_state; sorry`), elsewhere a tactic (`(trace_state;
    sorry)`). A `sorry` inside a term (`⟨sorry, h⟩`, `exact sorry`) is left alone. Which declarations the file has is
    not read here: the compile asks Lean (`own`), so a name Lean reads differently from a pattern (a universe list, a
    letter outside ASCII, `open … in`) is never guessed.

    A deviation from asking Lean (R-237): where a `sorry` is, and whether it is a term or a tactic, is found in the text (its
    comments and strings blanked) to rewrite the model's file before Lean sees it; Lean's parser would need the file
    parsed twice to place `trace_state`. A `sorry` misplaced here costs a goal not shown, never a compile wrongly
    reported: the file Lean compiles is the one reported."""
    text = source.strip("\n")
    if not _IMPORT.search(text):
        text = "import Mathlib\n\n" + text
    # a `first | exact? | (aesop; done) | sorry` line is the point of a try, not a style fault: the linters' "never
    # executed" and "does nothing" for every alternative not taken would bury the answer
    head = list(_IMPORT.finditer(text))[-1].end()
    text = text[:head] + "\n" + QUIET + text[head:]
    out, last = [], 0
    for a, b in _code(text):
        for m in _SORRY.finditer(text, a, b):
            before = text[:m.start()].rstrip()
            if before.endswith(":="):
                rep = "by trace_state; sorry"
            elif _tactic_at(text, m.start()):
                rep = "(trace_state; sorry)"
            else:
                continue
            out += [text[last:m.start()], rep]
            last = m.end()
    out.append(text[last:])
    return "".join(out)


def declared(result: dict) -> list[str]:
    """The declarations Lean read in the compiled file, in the file's order, by the name the file wrote (`Page.` left
    off): the compile's `own`. Empty when the file stopped Lean before the end (an unclosed comment)."""
    own = result.get("own") or {}
    return [n.removeprefix("Page.") for n, _ in sorted(own.items(), key=lambda kv: (kv[1].get("line") or 0, kv[0]))]


def _tactic_at(text: str, at: int) -> bool:
    """A `sorry` that starts its line (after indentation) or follows `by`, `·`, `;`, `<;>` or `=>` is a tactic."""
    line = text[text.rfind("\n", 0, at) + 1:at]
    head = line.rstrip()
    return not head.strip() or head.endswith(("by", "·", ";", "<;>", "=>", "|"))


def imports_ok(text: str) -> str | None:
    """Only Mathlib (and what it is built on) may be imported: the kernel's own Challenges and Solutions are not a model's to
    read, and Archive is not built.
    A rule on lines (R-237) that only refuses (an import other than Mathlib's); the compile reads the file."""
    for mod in _IMPORT.findall(text):
        if not re.match(r"^(Mathlib|Batteries|Aesop|Qq|ProofWidgets|Plausible|LeanSearchClient|Lean|Init|Std)(\.|$)", mod):
            return f"only Mathlib may be imported here, not {mod}"
    return None


def message_kind(m: dict) -> str:
    t = m.get("text") or ""
    return "goal" if m.get("severity") in ("information", "info") and "⊢" in t and "Try this" not in t else str(m.get("severity"))


def information(msgs: list[dict], text: str) -> str:
    """What a compile said besides its errors, as `lean.try` gives it: the output of #check, #print and #eval, the "Try
    this:" of exact?, simp? and apply?, logInfo, and the goal at each sorry; the axiom lines and the linters' warnings
    left out. Every one, whole: the prover reads all it is shown. A prover shown its errors only gets nothing back from
    `logInfo` and turns its lookups into errors with `throwError`.
    It reads Lean's own output (its `#print axioms` messages), outside R-235."""
    lines = text.splitlines()
    keep = [m for m in msgs if m.get("severity") in ("information", "info") and not _AXIOMS.search(m.get("text") or "")]
    if not keep:
        return ""
    out = []
    for m in keep:
        t = (m.get("text") or "").strip()
        ln = int(m.get("line") or 0)
        src = f"  ⟵ {lines[ln - 1].strip()}" if 0 < ln <= len(lines) else ""
        out.append(f"line {ln} {message_kind(m)}:{src}\n{t}")
    return "What Lean said besides the errors (#check, #eval, Try this, the goals at each sorry):\n" + "\n\n".join(out)


_LOOKUP = re.compile(r"(?<![A-Za-z0-9_'])(exact\?|apply\?|simp\?|simp_all\?|rw\?|aesop\?|hint)(?![A-Za-z0-9_'?])|^\s*#(check|print|eval|find|synth)\b", re.M)


def lookups_left(source: str) -> list[str]:
    """The commands in a file that ask Lean for a suggestion or show something, which a finished proof does not keep."""
    return sorted({(m.group(1) or "#" + m.group(2)) for m in _LOOKUP.finditer(_code_only(source))})


def _code_only(source: str) -> str:
    """The source with comments and strings blanked, so a lookup named in a comment is not taken for one."""
    out = re.sub(r"/-.*?-/", lambda m: " " * len(m.group(0)), source, flags=re.S)
    out = re.sub(r"--[^\n]*", "", out)
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', out)


def report(result: dict, text: str, names: list[str]) -> str:
    """The compile as the model reads it: verdict, every message with its line and the source line it is about, the
    goals at the `sorry`s, the "Try this:" lines, and per declaration whether it rests on `sorry` or another axiom.
    `text` is the model's own file and the messages' lines are its lines: a model sees only what it wrote, since an edit
    quoting the prepared file's lines (`import`, linter options, `trace_state`) cannot apply to the model's file.
    It reads Lean's own output (its `#print axioms` messages), outside R-235."""
    lines = text.splitlines()
    msgs = result.get("messages") or []
    errors = [m for m in msgs if m.get("severity") == "error"]
    axioms = result.get("axioms") or {}
    head = ("It compiled" if result.get("ok") else f"It did not compile: {len(errors)} error(s)") + \
           f" ({result.get('seconds', '?')} s on {result.get('machine') or 'the kernel'}). This proves nothing on the page."
    out = [head]
    for m in msgs:
        t = (m.get("text") or "").strip()
        if _AXIOMS.search(t):
            continue
        ln = int(m.get("line") or 0)
        src = f"  ⟵ {lines[ln - 1].strip()}" if 0 < ln <= len(lines) else ""
        out.append(f"\nline {ln} {message_kind(m)}:{src}\n{t}")
    if names:
        out.append("\nDeclarations:")
        for n in names:
            ax = axioms.get(n)
            if ax is None:
                out.append(f"- {n}: not checked (it did not elaborate)")
            elif "sorryAx" in ax:
                out.append(f"- {n}: rests on sorry")
            elif set(ax) - PERMITTED:
                out.append(f"- {n}: uses {', '.join(sorted(set(ax) - PERMITTED))}")
            else:
                out.append(f"- {n}: complete (axioms: {', '.join(ax) or 'none'})")
    out.append("\nLine numbers are of your file as you sent it; code puts `import Mathlib` first when it has none, turns off two "
               "linters, and puts `trace_state` before each `sorry`, which is how the goals there come back.")
    return "\n".join(out)


_AXIOMS = re.compile(r"(depends on axioms|does not depend on any axioms)")


def suggestions(result: dict) -> list[str]:
    """Lean's own "Try this:" lines out of a compile."""
    got = []
    for m in result.get("messages") or []:
        if "Try this:" in (m.get("text") or ""):
            g = _TRY.search(m["text"])
            if g:
                got.append(" ".join(g.group(1).split()))
    return got


# ---- Mathlib's source

def checkout() -> Path:
    return mi.project_of() / ".lake" / "packages" / "mathlib"


def source_of(row: dict, *, root: Path | None = None, most: int = 60) -> str | None:
    """A declaration's source from its first line to the next top-level declaration, at most `most` lines. None for a
    name Lean generated (line 0) or a file not in the checkout.
    A rule on lines (R-237) over Mathlib's own sources, to show a model a declaration; it decides nothing."""
    line = int(row.get("line") or 0)
    module = str(row.get("module") or "")
    if line <= 0 or not module:
        return None
    base = root or checkout()
    if not module.startswith("Mathlib"):
        base = base.parent / module.split(".")[0].lower()
    path = base / (module.replace(".", "/") + ".lean")
    try:
        src = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    body = [src[line - 1]] if line - 1 < len(src) else []
    for ln in src[line:line - 1 + most]:
        if re.match(r"^(@\[|/--|theorem |lemma |def |abbrev |instance |structure |class |inductive |section|end\b|namespace |"
                    r"variable|open |noncomputable |private |protected |alias |#)", ln):
            break
        body.append(ln)
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body)


def uses_of(name: str, *, root: Path | None = None, most: int = 12) -> list[tuple[str, int, str]]:
    """(file, line, the lines around it) where `name`'s last component is used in Mathlib and Archive, Archive first:
    a grep for the word, the definition left out. Plain text, never a shell.
    A grep over Mathlib's own sources (R-237), to show a model where a name is used; it decides nothing."""
    base = root or checkout()
    short = name.split(".")[-1]
    if not mi.DECL_NAME.match(short):
        return []
    dirs = [str(base / d) for d in ("Archive", "Mathlib") if (base / d).is_dir()]
    if not dirs:
        return []
    try:
        got = subprocess.run(["grep", "-rnw", "--include=*.lean", "-F", "--", short, *dirs], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    hits = []
    for l in got.splitlines():
        f, _, rest = l.partition(":")
        n, _, text = rest.partition(":")
        if re.match(r"^\s*(@\[[^\]]*\]\s*)?(theorem|lemma|def|alias)\s", text) and re.search(rf"\b{name_re(short)}", text.split(":")[0]):
            continue                                        # the definition itself
        hits.append((f, int(n) if n.isdigit() else 0))
    hits.sort(key=lambda h: (0 if "/Archive/" in h[0] else 1, h[0], h[1]))
    out = []
    for f, n in hits[:most]:
        try:
            src = Path(f).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        out.append((str(Path(f).relative_to(base)), n, "\n".join(src[max(0, n - 3):n + 2])))
    return out


def area(prefix: str, *, root: Path | None = None, most: int = 40, per: int = 3) -> list[dict]:
    """What Mathlib covers under a module path (`Mathlib.Geometry.Euclidean`): each module with its count of declarations,
    the first line of its own header (`/-! # … -/`), and its documented theorems, a few each. From the pinned index and the
    local checkout; no model, nothing leaves this machine."""
    import sqlite3
    prefix = prefix.strip().strip("/").replace("/", ".").removesuffix(".lean")
    if not re.fullmatch(r"(Mathlib|Archive)(\.[A-Za-z0-9_]+)*", prefix) or not mi.available():
        return []
    with sqlite3.connect(mi.DB) as con:
        mods = con.execute("select module, count(*) from decls where module = ? or module like ? group by module order by module",
                           (prefix, prefix + ".%")).fetchall()[:most]
        out = []
        for mod, n in mods:
            docs = con.execute("select name, doc from decls where module = ? and kind in ('theorem', 'lemma') and doc != '' order by line limit ?",
                               (mod, per)).fetchall()
            out.append({"module": mod, "count": n, "title": _title(mod, root), "theorems": [{"name": a, "doc": b[:160]} for a, b in docs]})
    return out


def _title(module: str, root: Path | None) -> str:
    try:
        src = ((root or checkout()) / (module.replace(".", "/") + ".lean")).read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"/-!\s*(?:#\s*)?([^\n]+)", src)
    return m.group(1).strip()[:120] if m else ""


# ---- the tools

_MISSING = re.compile(r"Unknown (?:identifier|constant) `([^`\n]+)`|The environment does not contain `([^`\n]+)`")
REPAIR_NAMES = 3            # missing names repaired per compile, each with up to three near names


def missing_names(errors: list[dict], own: set[str] = frozenset()) -> list[str]:
    """The names a compile says do not exist, in order, once each; the file's own declarations and their dotted children
    are not Mathlib's to repair."""
    out: list[str] = []
    for e in errors:
        for m in _MISSING.finditer(e.get("text") or ""):
            name = (m.group(1) or m.group(2)).lstrip("@")
            if name in out or any(name == o or name.startswith(o + ".") or name.startswith(o + "_") for o in own):
                continue
            out.append(name)
    return out


# what a Mathlib tool says when the index is not on this machine, instead of "No declaration X": without the index the
# two cannot be told apart, and a model told a real lemma does not exist stops using it (server/indexes.py)
NO_INDEX = ("The Mathlib index is not on this machine (./stevinctl retriever build), so the pinned Mathlib cannot be looked up here; "
            "this says nothing about whether {name} exists. `#check @{name}` in lean.try asks the kernel itself.")


def repair_names(errors: list[dict], own: set[str] = frozenset(), *, near=None) -> tuple[str, list[dict]]:
    """For each name the compile says does not exist, the names near it that do, from the pinned index: code, not a model
    call or a tool (gates in code): a search can end turn after turn on "Invalid field `prod`" when `HasDerivAt.prodMk`
    is one lookup away. Returns (the text appended
    to the compiler's message, [{name, near}] for the record); ("", []) when nothing is missing or the index is absent."""
    if near is None and not mi.available():
        return "", []                       # nothing to say by code; the compiler's own message stands
    near = near or mi.near
    lines, record = [], []
    for name in missing_names(errors, own)[:REPAIR_NAMES]:
        found = near(name)
        record.append({"name": name, "near": [d["name"] for d in found]})
        if found:
            lines.append(f"`{name}` is not in the pinned Mathlib. Names that exist near it:\n"
                         + "\n".join(f"  {d['name']} : {' '.join(d['statement'].split())}" for d in found))
        else:
            lines.append(f"`{name}` is not in the pinned Mathlib, and no name near it was found.")
    if not lines:
        return "", record
    tail = ("\nA field is looked up on every type the expression unfolds to, so the name may be meant for the type you wrote "
            "(`h.prodMk` for a `HasDerivAt` h when `HasFDerivAtFilter.prodMk` exists)." if any("does not contain" in (e.get("text") or "") for e in errors) else "")
    return "Name check (the pinned Mathlib index, by code):\n" + "\n".join(lines) + tail, record


def lean_tools(kernel, *, search=None, log=print, keep=None, claim_id: str = "", on_file=None) -> list[Tool]:
    """`lean.try`, `mathlib.get`, `mathlib.uses`, `mathlib.search`. `kernel`: a KernelClient (the one consent allows);
    `search`: the search services' client (search/client.py), None in tests. `keep`: async (event) -> None, the page's log
    (the bus's `append`): every file a model sends is kept whole there once, as an `output` of kind `source` whose id is
    its hash, so that what was compiled can be read and replayed; None in the
    bench and in tests. `on_file`: called with every file compiled through `lean.try` or `lean.edit`, as the model wrote it
    (the planner's proofs are kept from them)."""
    cfg = config()
    kept: set[str] = set()
    files: dict[str, str] = {}                   # label -> file: every file of this job's conversations, never changed or reused

    async def keep_source(text: str, tool: str, args: str = "") -> str:
        """The file's handle; the file kept on the page the first time it is seen (the server keeps an output once)."""
        h = handle_of(text)
        if keep is not None and h not in kept:
            try:
                await keep(output_event(text, "source", claim_id, tool=tool, args=args))
                kept.add(h)
            except Exception as e:  # noqa: BLE001  (not kept: the compile goes on, the log says so)
                log(f"{tool}: the file could not be kept: {type(e).__name__}: {e}")
        return h

    def label(source: str) -> str:
        name = f"f{len(files) + 1}"
        files[name] = source
        return name

    async def compiled(source: str, name: str, how: str = "lean.try"):
        """The file compiled and reported, the report headed by the file's label."""
        text = prepared(source)
        if on_file is not None:
            on_file(source)
        why = imports_ok(text)
        if why:
            raise ValueError(why)
        try:
            res = await kernel.compile(text, [], timeout_s=float(cfg["wall_s"]), own=True)
        except Exception as e:  # noqa: BLE001  (consent off, the kernel down: a sentence to the model)
            return f"File {name} ({len(source.splitlines())} lines). The kernel could not be reached: {e}. Nothing was compiled."
        names = declared(res)
        log(f"{how}: {'ok' if res.get('ok') else 'errors'}, {res.get('seconds')} s, {len(names)} declaration(s)")
        mapped = {**res, "messages": edits.to_own(res.get("messages") or [], edits.line_map(source, text))}
        return Out(f"File {name} ({len(source.splitlines())} lines).\n" + report(mapped, source, names), "compiler")

    async def try_(args: dict):
        source = one_arg(args, "source")
        await keep_source(source, "lean.try")
        return await compiled(source, label(source))

    async def edit(args: dict):
        """`str_replace` {path, old_str, new_str}, or an apply_patch operation {type, path, diff} (Responses API)."""
        path = str(args.get("path") or "").strip().lstrip("/")
        base = files.get(path)
        if base is None:
            known = ", ".join(files) or "none yet: send a whole file to lean.try first"
            return f"{NOT_APPLIED} there is no file {path or '(no path)'} in this conversation; its files are {known}."
        kind = args.get("type")
        if kind == "delete_file":
            return f"{NOT_APPLIED} a file is not deleted; send the file you want to lean.try."
        if kind == "create_file":
            new, why = "\n".join(l[1:] for l in str(args.get("diff") or "").split("\n") if l.startswith("+")), None
        elif "diff" in args:
            new, why = edits.apply_v4a(base, str(args.get("diff") or ""))
        else:
            new, why = edits.str_replace(base, args.get("old_str") if isinstance(args.get("old_str"), str) else "",
                                         args.get("new_str") if isinstance(args.get("new_str"), str) else None)
        if new is None:
            log(f"lean.edit {path}: refused: {why[:120]}")
            return f"{NOT_APPLIED} {why}"
        name = label(new)
        # the edit as sent, with the hashes of its file and of the file it made: every file can be rebuilt from the page
        await keep_source(json.dumps({"base": handle_of(base.strip()), "result": handle_of(new.strip()), "edit": args}, ensure_ascii=False),
                          "lean.edit", args=f"{path} -> {name}")
        try:
            return await compiled(new, name, "lean.edit")
        except ValueError as e:
            return f"{NOT_APPLIED} the edited file {name} cannot be compiled: {e}"

    async def get(args: dict):
        name = one_arg(args, "name")
        if not mi.DECL_NAME.match(name):
            raise ValueError("name must be a declaration's full name, such as EuclideanGeometry.similar_of_angle_angle")
        if not mi.available():
            return NO_INDEX.format(name=name)
        row = mi.get(name)
        if row is None:
            near = [d["name"] for d in mi.search(name.replace(".", " ").replace("_", " "), k=6)]
            return f"No declaration {name} in the pinned Mathlib." + (f" Near names: {', '.join(near)}." if near else "")
        src = source_of(row)
        head = f"{row['name']} ({row['kind']}, {row['module']}" + (f", line {row['line']}" if row.get("line") else "") + ")"
        body = [head, f"Statement: {row['statement']}"] + ([f"Docstring: {row['doc']}"] if row.get("doc") else [])
        body.append(f"Source:\n```lean\n{src}\n```" if src else "No source: Lean generated this name (e.g. by to_additive); "
                    "`#check @Name` in lean.try gives its full signature.")
        return Out("\n".join(body), "other")

    async def uses(args: dict):
        name = one_arg(args, "name")
        if not mi.available():
            return NO_INDEX.format(name=name)
        if not mi.exists(name):
            return f"No declaration {name} in the pinned Mathlib."
        hits = uses_of(name, most=int(cfg["uses"]))
        if not hits:
            return f"{name} is not used by name elsewhere in Mathlib or its Archive."
        return Out("\n\n".join(f"{f}:{n}\n{ctx}" for f, n, ctx in hits), "search")

    async def find(args: dict):
        query = str(args.get("query") or "").strip()
        pattern = str(args.get("pattern") or "").strip()
        if not query and not pattern:
            raise ValueError("the call needs a query (words) or a pattern (Loogle's syntax)")
        rev = mi.status().get("rev")
        found: dict[str, tuple[str, dict]] = {}
        notes = []
        if query:
            for d in mi.by_title(query) + mi.search(query, k=8):
                found.setdefault(d["name"], ("index", d))
            if search is not None:
                ans = await search.leansearch(query, expect_rev=rev, k=8)
                if ans.get("error"):
                    notes.append(f"LeanSearch: {ans['error']}")
                for h in ans.get("hits") or []:
                    if (d := mi.get(str(h.get("name") or ""))):
                        found.setdefault(d["name"], ("leansearch", d))
        if pattern and search is not None:
            ans = await search.loogle(pattern, expect_rev=rev)
            if ans.get("error"):
                notes.append(f"Loogle: {ans['error']}")
            for h in (ans.get("hits") or [])[:10]:
                if (d := mi.get(str(h.get("name") or ""))):
                    found.setdefault(d["name"], ("loogle", d))
        if not found:
            if not mi.available():          # every hit is checked against the index; without it none could be
                notes.insert(0, "The Mathlib index is not on this machine (./stevinctl retriever build): no hit could be checked against the pinned Mathlib.")
            return "Nothing found." + (" " + " ".join(notes) if notes else "")
        out = [f"{n} ({src}; {d['module']})\n  {d['statement'][:400]}" for n, (src, d) in found.items()]
        return Out("\n".join(out) + ("\n\n" + " ".join(notes) if notes else ""), "search")

    async def area_(args: dict):
        prefix = one_arg(args, "path")
        mods = area(prefix)
        if not mods and not mi.available():
            return NO_INDEX.format(name=prefix)
        if not mods:
            return f"No modules under {prefix} in the pinned Mathlib (give a module path such as Mathlib.Geometry.Euclidean)."
        lines = []
        for m in mods:
            lines.append(f"{m['module']} ({m['count']} declarations){': ' + m['title'] if m['title'] else ''}")
            lines += [f"  {t['name']}: {t['doc']}" for t in m["theorems"]]
        return Out("\n".join(lines), "search")

    return [Tool("lean.try", try_, pool="lean", kind="compiler", description=HELP,
                 parameters=params(("source",), source="A Lean 4 file; `import Mathlib` is added when it has no import.")),
            # the edit tool in the form the model was trained on: the str_replace
            # contract as a function tool, or on the Responses API OpenRouter's apply_patch (V4A), whose calls come back named so
            Tool("lean.edit", edit, pool="lean", kind="compiler", description=EDIT_HELP,
                 parameters=params(("path", "old_str", "new_str"), path="The file's label, such as f2.",
                                   old_str="Text of that file exactly as it stands, occurring once.",
                                   new_str="What replaces it; empty to delete it."),
                 responses_spec={"type": "openrouter:apply_patch"}, responses_name=APPLY_PATCH),
            Tool("mathlib.get", get, pool="lean", kind="other",
                 description="A Mathlib declaration of the pinned revision: its statement, docstring and source.",
                 parameters=params(("name",), name="The full name, such as EuclideanGeometry.similar_of_angle_angle.")),
            Tool("mathlib.uses", uses, pool="lean", kind="search",
                 description="Where Mathlib and its Archive (IMO solutions) use a declaration: worked examples of applying it.",
                 parameters=params(("name",), name="The full name of a declaration.")),
            Tool("mathlib.search", find, pool="lean", kind="search",
                 description="Mathlib declarations that exist at the pinned revision: by words (the index, Mathlib's lists of named "
                             "theorems, LeanSearch) and by a Loogle pattern of constants and shapes.",
                 parameters=params((), query="Words, such as: triangles with two equal angles are similar.",
                                   pattern="A Loogle pattern, such as: EuclideanGeometry.Cospherical, EuclideanGeometry.oangle")),
            Tool("mathlib.area", area_, pool="lean", kind="search",
                 description="What Mathlib covers under a module path: each module, its size and title, and its documented theorems.",
                 parameters=params(("path",), path="A module path, such as Mathlib.Geometry.Euclidean or Mathlib.Geometry.Euclidean.Sphere."))]
