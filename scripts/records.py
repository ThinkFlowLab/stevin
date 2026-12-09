#!/usr/bin/env python3
"""The specification's records (doc/spec/) and the public tree's check.

The specification is many small files, a module per topic, so that two pull requests on different topics never touch
the same one. This puts them together for reading and checks what code can check.

    scripts/records.py spec [--out FILE]       the specification as one HTML page (default build/spec/index.html)
    scripts/records.py next-id                 the next free requirement number
    scripts/records.py check                   what tests/test_records.py runs; exit 1 with the reasons
    scripts/records.py public list             the files the PUBLIC manifest makes public
    scripts/records.py public check [--denylist FILE] [--list]
                                               a public file that names a private path, or matches the denylist

Standard library only, except `spec`, which needs markdown-it-py (a dependency of the server, `uv run`).
"""
from __future__ import annotations

import argparse
import ast
import base64
import gzip
import io
import lzma
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "doc" / "spec"
REQ_HEAD = re.compile(r"^#{2,4} (R-(\d+))\b", re.M)

# --- specification -----------------------------------------------------------------------------------------------
#
# A module is a Markdown file with front matter (`title`, `order`), its parts the directories `<n>-<name>/` in the
# order of their number, its modules in the order of `order`; the README.md of a part comes first. Every module ends
# with a `## Register` (the events behind its requirements and rules), which the built page moves to an appendix.

FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
REGISTER = re.compile(r"## Register\b")


def front(text: str) -> tuple[dict[str, str], str]:
    m = FRONT.match(text)
    if not m:
        return {}, text
    meta = {}
    for ln in m.group(1).splitlines():
        k, _, v = ln.partition(":")
        if k.strip():
            meta[k.strip()] = v.split("#")[0].strip().strip('"')
    return meta, text[m.end():]


def body_and_register(text: str) -> tuple[str, str]:
    """A module's text without its front matter, split at its `## Register` heading."""
    _, text = front(text)
    pos, fenced = 0, False
    for ln in text.splitlines(keepends=True):
        if ln.startswith("```"):
            fenced = not fenced
        elif not fenced and REGISTER.match(ln):
            return text[:pos], text[pos:]
        pos += len(ln)
    return text, ""


def registers() -> Path:
    """Where the modules' registers are kept apart, beside the specification: private where the modules are public."""
    return SPEC.parent / "spec-register"


def register_file(p: Path) -> Path:
    """A module's register: <registers()>/<part>/<module>.md. A module whose register is inline is read as before."""
    return registers() / p.relative_to(SPEC)


def module_text(p: Path) -> tuple[str, str]:
    """A module's body and its register, inline or from the register tree."""
    body, register = body_and_register(p.read_text())
    rf = register_file(p)
    if not register.strip() and rf.is_file():
        register = rf.read_text()
    return body, register


def _order(p: Path) -> tuple:
    meta, _ = front(p.read_text())
    try:
        o = float(meta.get("order", 1e9))
    except ValueError:
        o = 1e9
    return (-1 if p.name == "README.md" else 0, o, p.name)


def spec_files() -> list[Path]:
    """Every module, in reading order: the top README, then each part's README and modules."""
    if not SPEC.is_dir():
        return []
    out = [SPEC / "README.md"] if (SPEC / "README.md").is_file() else []
    for part in sorted((d for d in SPEC.iterdir() if d.is_dir() and re.match(r"\d+-", d.name)),
                       key=lambda d: int(d.name.split("-")[0])):
        out += sorted(part.glob("*.md"), key=_order)
    return out


def requirement_ids() -> dict[int, list[str]]:
    """Where each requirement is headed (`### R-n · title`) in a module's body; the register's headings do not count."""
    seen: dict[int, list[str]] = {}
    for p in spec_files():
        body, _ = body_and_register(p.read_text())
        for m in REQ_HEAD.finditer(body):
            seen.setdefault(int(m.group(2)), []).append(str(p.relative_to(ROOT)))
    return seen


def next_id() -> int:
    return max(requirement_ids(), default=0) + 1


def build_spec(out: Path) -> Path:
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        sys.exit("records: spec needs markdown-it-py: uv run scripts/records.py spec")
    md = MarkdownIt("commonmark", {"html": True}).enable("table")
    css = (SPEC / "assets" / "mockup.css").read_text() if (SPEC / "assets" / "mockup.css").is_file() else ""
    parts, toc, registers, reqs = [], [], [], []

    def html_of(p: Path, text: str, prefix: str) -> str:
        h = md.render(text)
        h = re.sub(r'<img src="([^"]+\.svg)"[^>]*>', lambda m: _inline_svg(p.parent / m.group(1)), h)
        h = re.sub(r'<img src="([^"]+\.(webp|png|jpg))"', lambda m: _inline_image(p.parent / m.group(1)), h)
        return re.sub(r"<h([2-4])>(R-(\d+))\b", lambda m: f'<h{m.group(1)} id="{prefix}{m.group(2)}">{m.group(2)}', h)

    for p in spec_files():
        rel = p.relative_to(SPEC).with_suffix("")
        anchor = str(rel).replace("/", "--")
        meta, _ = front(p.read_text())
        body, register = module_text(p)
        title = meta.get("title") or next((ln.lstrip("# ").strip() for ln in body.splitlines()
                                            if ln.startswith("# ")), str(rel))
        depth = 0 if p == SPEC / "README.md" or p.name == "README.md" else 1
        toc.append(f'<li class="d{depth}"><a href="#{anchor}">{title}</a></li>')
        for m in re.finditer(r"^#{2,4} (R-(\d+))\s*[·:-]?\s*(.*)$", body, re.M):
            reqs.append((int(m.group(2)), m.group(3).strip(), anchor))
        parts.append(f'<section id="{anchor}">{html_of(p, body, "")}</section>')
        if register.strip():
            reg = register.replace("## Register", f"## {title}", 1)
            registers.append(f'<section id="register--{anchor}">{html_of(p, reg, "why-")}'
                             f'<p class="back"><a href="#{anchor}">back to the module</a></p></section>')
    index = "".join(f'<li><a href="#R-{n}">R-{n}</a> {t}</li>' for n, t, _ in sorted(reqs))
    body = ("\n".join(parts)
            + '<section id="requirements-index"><h1>Index of requirements</h1><ul class="idx">' + index + "</ul></section>"
            + '<section id="register"><h1>Appendix: the register</h1><p>Why each requirement and rule is as it is: '
              "the events that revealed or changed it, module by module.</p>" + "\n".join(registers) + "</section>")
    toc += ['<li class="d0"><a href="#requirements-index">Index of requirements</a></li>',
            '<li class="d0"><a href="#register">Appendix: the register</a></li>']
    page = PAGE.replace("{toc}", "\n".join(toc)).replace("{body}", body).replace("{css}", css)
    # a link to a figure (to open it at full size) points at a copy beside the page; the images are inlined
    page = re.sub(r'href="(?:\.\./)+figures/', 'href="figures/', page)
    out.parent.mkdir(parents=True, exist_ok=True)
    if (SPEC / "figures").is_dir():
        shutil.copytree(SPEC / "figures", out.parent / "figures", dirs_exist_ok=True)
    out.write_text(page)
    return out


def _inline_image(p: Path) -> str:
    """A screenshot as a data URI, so that the built page is one file."""
    if not p.is_file():
        return '<img class="missing" alt="missing figure ' + p.name + '"'
    kind = {"jpg": "jpeg"}.get(p.suffix[1:], p.suffix[1:])
    return f'<img src="data:image/{kind};base64,{base64.b64encode(p.read_bytes()).decode()}"'


def _inline_svg(p: Path) -> str:
    return p.read_text() if p.is_file() else f'<p class="missing">missing figure {p.name}</p>'


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Stevin specification</title>
<style>
:root{--bg:#fff;--fg:#1b1b1b;--muted:#666;--rule:#ddd;--link:#1a5fb4}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#161616;--fg:#e8e8e8;--muted:#999;--rule:#333;--link:#8ab4f8}}
:root[data-theme="dark"]{--bg:#161616;--fg:#e8e8e8;--muted:#999;--rule:#333;--link:#8ab4f8}
body{background:var(--bg);color:var(--fg);font:16px/1.55 Georgia,serif;margin:0 auto;max-width:52rem;padding:0 16px}
a{color:var(--link)} nav{border-bottom:1px solid var(--rule);margin-bottom:2rem} nav li.d1{margin-left:1.5rem}
section{border-bottom:1px solid var(--rule);padding-bottom:1rem} table{border-collapse:collapse;display:block;overflow-x:auto}
td,th{border:1px solid var(--rule);padding:.25rem .5rem;vertical-align:top} code{font-size:.92em}
pre{overflow-x:auto} svg{max-width:100%;height:auto} .missing{color:#c00} .idx{columns:2}
figure.shot-taken img{max-width:100%;height:auto;border:1px solid var(--rule)}
figure.shot{border:1px dashed var(--muted);padding:2rem 1rem;color:var(--muted)}
figure.shot::before{content:"Screenshot to be taken: " attr(data-shot);display:block;margin-bottom:.5rem}
#register{font-size:.94em} .back{font-size:.85em}
{css}
</style></head><body><nav><h1>The Stevin specification</h1><ol>{toc}</ol></nav>{body}</body></html>
"""


# --- the public tree ------------------------------------------------------------------------------------------------
#
# PUBLIC is the manifest: one git pathspec per line (`:(exclude)…` for an exception), `#` comments. Git decides what
# it covers, `git ls-files` here and `git archive` at the cut-over, so there is no matcher of our own. A file it leaves
# out stays private.

PUBLIC_FILE = ROOT / "PUBLIC"
# A token that looks like a repository path: two or more segments joined by '/', optionally led by ./ or ../
PATH_TOKEN = re.compile(r"(?<![\w@:/.-])((?:\.\.?/)*[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)+/?)")
# Files that are public but not read for pointers: the manifest names the private paths by design, vendored code is
# someone else's text.
NOT_READ = ("PUBLIC", "client/vendor/")
# Files whose purpose is to name people, so the denylist's names do not apply to them; pointers and anecdotes still do.
NAMES_PEOPLE = ("ACKNOWLEDGEMENTS.md",)


def manifest() -> list[str]:
    lines = PUBLIC_FILE.read_text().splitlines() if PUBLIC_FILE.is_file() else []
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def _ls_files(*pathspecs: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", *pathspecs],
                         capture_output=True, check=True).stdout.decode()
    return [f for f in out.split("\0") if f]


def public_paths() -> list[str]:
    """The tracked files the manifest makes public; none without a manifest."""
    spec = manifest()
    return _ls_files(*spec) if spec else []


def _private_index(tracked: list[str], public: set[str]) -> tuple[set[str], set[str]]:
    """(the private files, the directories every tracked file under which is private)."""
    private = {f for f in tracked if f not in public}
    seen_public: set[str] = set()
    dirs: set[str] = set()
    for f in tracked:
        parts = f.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            d = "/".join(parts[:i])
            dirs.add(d)
            if f in public:
                seen_public.add(d)
    return private, dirs - seen_public


def _text(path: Path) -> str | None:
    """A file's text, a compressed one's too (recorded pages are kept as .jsonl.gz, trees as .json.xz); None for binary."""
    try:
        b = path.read_bytes()
        if path.suffix == ".gz":
            b = gzip.decompress(b)
        elif path.suffix == ".xz":
            b = lzma.decompress(b)
    except (OSError, EOFError, gzip.BadGzipFile, lzma.LZMAError):
        return None
    if b"\0" in b[:8192]:
        return None
    try:
        return b.decode()
    except UnicodeDecodeError:
        return None


def _normal(token: str, base: str) -> list[str]:
    """Where a token may point: from the repository's root and from the file's own directory."""
    out = []
    for start in ("", base):
        parts: list[str] = [p for p in start.split("/") if p]
        ok = True
        for seg in token.rstrip("/").split("/"):
            if seg == ".":
                continue
            if seg == "..":
                if not parts:
                    ok = False
                    break
                parts.pop()
            else:
                parts.append(seg)
        if ok and parts:
            out.append("/".join(parts))
    return out


# An anecdote: the story of a rule where the public text should hold the rule alone. Read in comments and docstrings of
# code, in Markdown whole; fixtures and the kernel's challenge files are recorded material, the anonymiser's.
ANECDOTE = {
    "date": re.compile(r"\b20\d\d-\d\d-\d\d\b"),
    "issue": re.compile(r"(?:^|(?<=[\s(\[]))(?<!:\s)#\d{1,4}\b"),
    "page": re.compile(r"(?<![\w./~-])\b(?!(?:HTTP|TLS|UTF|SSL|IPv|Python|Lean|Mathlib)/)(?:[A-Z][A-Za-z0-9]*|[a-z]+(?:-[a-z]+)+)/\d+\b"
                       r"(?![./]\d)"),
    "rfc": re.compile(r"\bRFC v\d+\b"),
}
NOT_ANECDOTE = ("tests/fixtures/", "kernel/lean/Challenges/", "doc/spec/9-project/references.md")
# A date that says when a source was read or a claim checked is evidence the writing conventions ask for, not a story:
# "accessed 2026-09-10", "unconfirmed, checked 2026-10-30".
CITED = re.compile(r"\b(?:accessed|checked|read|resolved|retrieved|unconfirmed|confirmed)\b[^.;:]{0,20}$", re.I)
# In code, strings included, an issue number is told by its form alone, since a bare `#12` there is as often a colour, a
# TeX macro's argument or a Lean command: the number after "issue", "PR" or "pull request", or alone in parentheses.
ISSUE_IN_CODE = re.compile(r"\b(?:[Ii]ssues?|PRs?|[Pp]ull requests?)\s+#\d{1,4}\b|\(#\d{1,4}\)")
CODE_FILES = (".py", ".js", ".mjs")
HASH_COMMENTS = (".sh", ".toml", ".yml", ".yaml", ".cfg", ".txt")
SLASH_COMMENTS = (".js", ".mjs", ".css")


def _py_prose(text: str) -> list[tuple[int, str]]:
    """The comments and docstrings of Python source, as (line, text)."""
    out: list[tuple[int, str]] = []
    try:
        import tokenize
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                out.append((tok.start[0], tok.string))
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    for i, ln in enumerate(first.value.value.splitlines()):
                        out.append((first.lineno + i, ln))
    except (SyntaxError, ValueError, tokenize.TokenError):
        return list(enumerate(text.splitlines(), 1))
    return sorted(out, key=lambda x: x[0])


def _hash_prose(text: str) -> list[tuple[int, str]]:
    """`#` comments: a line that starts with one, or the part after ` #` outside quotes."""
    out = []
    for n, ln in enumerate(text.splitlines(), 1):
        q = None
        for i, ch in enumerate(ln):
            if q:
                q = None if ch == q else q
            elif ch in "\"'":
                q = ch
            elif ch == "#" and (i == 0 or ln[i - 1] in " \t"):
                out.append((n, ln[i:]))
                break
    return out


def js_split(text: str) -> tuple[str, list[tuple[int, str]]]:
    """JavaScript or CSS as (the code without its comments, the comments as (line, text)). Strings and template
    literals are code, a template's `${…}` code again, nested to any depth; a regular expression literal is read as
    code, which holds as long as it has no quote or comment marker in it."""
    code: list[str] = []
    notes: list[tuple[int, str]] = []
    stack: list[list] = [["code", 0]]
    i, n, line = 0, len(text), 1
    while i < n:
        ch, nxt = text[i], text[i + 1:i + 2]
        top = stack[-1]
        if top[0] == "code":
            if ch == "/" and nxt == "/":
                j = text.find("\n", i)
                j = n if j < 0 else j
                notes.append((line, text[i:j]))
                i = j
                continue
            if ch == "/" and nxt == "*":
                j = text.find("*/", i + 2)
                j = n if j < 0 else j + 2
                for k, part in enumerate(text[i:j].split("\n")):
                    notes.append((line + k, part))
                line += text[i:j].count("\n")
                code.append("\n" * text[i:j].count("\n"))
                i = j
                continue
            if ch in "'\"":
                stack.append([ch])
            elif ch == "`":
                stack.append(["`"])
            elif ch == "{":
                top[1] += 1
            elif ch == "}":
                if top[1] == 0 and len(stack) > 1:
                    stack.pop()
                else:
                    top[1] -= 1
        elif top[0] == "`":
            if ch == "\\":
                code.append(text[i:i + 2])
                line += text[i:i + 2].count("\n")
                i += 2
                continue
            if ch == "`":
                stack.pop()
            elif ch == "$" and nxt == "{":
                stack.append(["code", 0])
                code.append("${")
                i += 2
                continue
        else:                                   # a quoted string, which ends at its quote or the line's end
            if ch == "\\":
                code.append(text[i:i + 2])
                line += text[i:i + 2].count("\n")
                i += 2
                continue
            if ch == top[0] or ch == "\n":
                stack.pop()
        code.append(ch)
        line += ch == "\n"
        i += 1
    return "".join(code), notes


def _slash_prose(text: str) -> list[tuple[int, str]]:
    """`//` and `/* */` comments outside strings and template literals, line by line."""
    return [(n, s) for n, s in js_split(text)[1] if s.strip()]


def prose(path: str, text: str) -> list[tuple[int, str]]:
    """What of a public file is prose for the anecdote check: comments and docstrings of code, Markdown and HTML whole;
    nothing of data."""
    name = path.rsplit("/", 1)[-1]
    if path.endswith(".py"):
        return _py_prose(text)
    if path.endswith((".md", ".html")):
        return list(enumerate(text.splitlines(), 1))
    if path.endswith(SLASH_COMMENTS):
        return _slash_prose(text)
    if path.endswith(HASH_COMMENTS) or name in ("stevinctl", "Dockerfile", ".gitignore") or text.startswith("#!"):
        return _hash_prose(text)
    return []


def anecdotes(path: str, text: str) -> list[tuple[int, str, str]]:
    """(line, kind, what) for each anecdote in a public file's prose, and each issue number in its code."""
    if path.startswith(NOT_ANECDOTE):
        return []
    out = []
    for n, ln in prose(path, text):
        for kind, pat in ANECDOTE.items():
            for m in pat.finditer(ln):
                if kind == "date" and CITED.search(ln[:m.start()]):
                    continue
                out.append((n, kind, m.group(0).strip()))
    if path.endswith(CODE_FILES):
        seen = {(n, what) for n, kind, what in out if kind == "issue"}
        for n, ln in enumerate(text.splitlines(), 1):
            for m in ISSUE_IN_CODE.finditer(ln):
                what = m.group(0)[m.group(0).index("#"):].rstrip(")")
                if (n, what) not in seen:
                    seen.add((n, what))
                    out.append((n, "issue", what))
        out.sort(key=lambda x: x[0])
    return out


# A denylist line `allow <path>: <text>` lets one public file carry one exact text that a pattern would match (the
# maintainer's name, where SUPPORT.md names the maintainer): narrower than NAMES_PEOPLE, and kept in the private denylist with the
# patterns it relaxes.
ALLOW = re.compile(r"^allow (\S+): (.+)$")


def load_denylist(path: Path) -> list[re.Pattern]:
    """The denylist's patterns, one regular expression per line; `#` starts a comment line, `allow` an allowance."""
    return [re.compile(ln.strip()) for ln in path.read_text().splitlines()
            if ln.strip() and not ln.startswith("#") and not ALLOW.match(ln.strip())]


def load_allowances(path: Path) -> dict[str, list[str]]:
    """{public file: the exact texts in it no pattern is applied to}, from the denylist's `allow` lines."""
    out: dict[str, list[str]] = {}
    for ln in path.read_text().splitlines():
        if m := ALLOW.match(ln.strip()):
            out.setdefault(m.group(1), []).append(m.group(2))
    return out


def public_problems(denylist: Path | None = None) -> tuple[list[str], list[str]]:
    """(problems as `path:line: kind: what`, notes). Kinds: `pointer`, a public file naming a private path;
    `denylisted`, a public file's line matching a pattern of the denylist (a private file: it names what may not
    be published); `anecdote`, a date, an issue number, a board and page or an RFC version in a public file's prose,
    or an issue number in its code."""
    public = public_paths()
    pub = set(public)
    private, private_dirs = _private_index(_ls_files(), pub)
    patterns: list[re.Pattern] = []
    allowed: dict[str, list[str]] = {}
    notes: list[str] = []
    if denylist is None:
        notes.append("denylist skipped: none given (--denylist FILE)")
    elif not denylist.is_file():
        notes.append(f"denylist skipped: {denylist} does not exist")
    else:
        patterns = load_denylist(denylist)
        allowed = load_allowances(denylist)
    bad: list[str] = []
    for f in public:
        if f.startswith(NOT_READ) or f in NOT_READ:
            continue
        text = _text(ROOT / f)
        if text is None:
            continue
        base = f.rpartition("/")[0]
        for n, line in enumerate(text.splitlines(), 1):
            named = set()
            for m in PATH_TOKEN.finditer(line):
                tok = m.group(1).rstrip(".,:;")
                for cand in _normal(tok, base):
                    if cand in private or cand in private_dirs:
                        named.add(cand)
                        break
            for cand in sorted(named):
                bad.append(f"{f}:{n}: pointer: {cand}")
            checked = line
            for text in allowed.get(f, ()):
                checked = checked.replace(text, "")
            for pat in () if f in NAMES_PEOPLE else patterns:
                if pat.search(checked):
                    bad.append(f"{f}:{n}: denylisted: {pat.pattern}")
        for n, kind, what in anecdotes(f, text):
            bad.append(f"{f}:{n}: anecdote: {kind} {what}")
    return bad, notes


def public_report(bad: list[str]) -> str:
    """Counts per kind and per top-level directory."""
    by: dict[str, dict[str, int]] = {}
    for b in bad:
        path, _, rest = b.partition(":")
        kind = rest.split(": ", 2)[1] if rest.count(": ") >= 1 else "?"
        top = path.split("/")[0] if "/" in path else path
        by.setdefault(kind, {}).setdefault(top, 0)
        by[kind][top] += 1
    lines = []
    for kind in sorted(by):
        files = len({b.split(":")[0] for b in bad if f": {kind}: " in b})
        tops = ", ".join(f"{t} {c}" for t, c in sorted(by[kind].items(), key=lambda x: (-x[1], x[0])))
        lines.append(f"  {kind}: {sum(by[kind].values())} in {files} files ({tops})")
    return "\n".join(lines)


# --- the record's event types ------------------------------------------------------------------------------------

RECORD_MODULE = "6-runtime/the-record.md"


def _schema():
    """server/schema.py, read by path (standard library only), or None in a tree without it."""
    import importlib.util
    path = ROOT / "server" / "schema.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("stevin_schema", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["stevin_schema"] = mod           # a dataclass looks its module up while it is made
    spec.loader.exec_module(mod)
    return mod


def schema_table(text: str, sc) -> str:
    """The module's text with the table between the markers made from the declarations."""
    i, j = text.index(sc.TABLE_BEGIN), text.index(sc.TABLE_END)
    return text[:i] + sc.TABLE_BEGIN + "\n" + sc.table() + "\n" + text[j:]


def schema_problems() -> list[str]:
    sc, mod = _schema(), SPEC / RECORD_MODULE
    if sc is None or not mod.is_file():
        return []
    text = mod.read_text()
    if sc.TABLE_BEGIN not in text or sc.TABLE_END not in text:
        return [f"{mod.relative_to(ROOT)}: the markers of the event types' table are missing"]
    bad = []
    if schema_table(text, sc) != text:
        bad.append(f"{mod.relative_to(ROOT)}: the event types' table is not server/schema.py's; run scripts/records.py schema")
    have = requirement_ids()
    for e in sc.SCHEMA.values():
        bad += [f"server/schema.py: {e.name} names R-{r}, headed in no module" for r in e.rules if r not in have]
    return bad


# --- checks ------------------------------------------------------------------------------------------------------

MODULE_LINK = re.compile(r"\[[^\]]+\]\([^)#:]+\.md(#[^)]*)?\)")

# AGENTS.md is how to work plus an index into the specification: its invariant lines are the specification's own
# one-liners, and every path and requirement number it cites exists
INVARIANT_ROW = re.compile(r"^\| (\d) \| (.+?) \(`8-invariants/invariant-\d\.md`\) \| (.+?) \|$", re.M)
AGENTS_SPEC_PATH = re.compile(r"`(doc/spec/[^`\s]+)`")
AGENTS_REQ = re.compile(r"\bR-(\d+)\b")
# a rule is cited from code by its requirement number or its module's path, never by the instructions file
CODE_DIRS = ("agents/", "server/", "kernel/", "sandbox/", "client/", "corpus/", "ink/", "recog/", "proxy/", "search/", "speech/")
CITES_INSTRUCTIONS = re.compile(r"\b(AGENTS|CLAUDE)\.md\b")


def agents_index_problems() -> list[str]:
    """AGENTS.md's index out of step with the specification."""
    agents, readme = ROOT / "AGENTS.md", SPEC / "8-invariants" / "README.md"
    if not agents.is_file():
        return []
    text, bad = agents.read_text(), []
    if readme.is_file():
        for n, name, one in INVARIANT_ROW.findall(readme.read_text()):
            line = f"{n}. **{name}**: {one} (`doc/spec/8-invariants/invariant-{n}.md`)"
            if line not in text.splitlines():
                bad.append(f"AGENTS.md: invariant {n} is not the line of doc/spec/8-invariants/README.md: {line}")
    for m in AGENTS_SPEC_PATH.finditer(text):
        if not (ROOT / m.group(1)).exists():
            bad.append(f"AGENTS.md: {m.group(1)} does not exist")
    have = requirement_ids()
    for n in sorted({int(m.group(1)) for m in AGENTS_REQ.finditer(text)}):
        if n not in have:
            bad.append(f"AGENTS.md: R-{n} is headed in no module")
    return bad


def code_citing_instructions() -> list[str]:
    """Code under the code directories that cites AGENTS.md or CLAUDE.md for a rule."""
    try:
        files = _ls_files(*CODE_DIRS)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    bad = []
    for f in files:
        if f.endswith(".md") or "/vendor/" in f:
            continue
        try:
            lines = (ROOT / f).read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        bad += [f"{f}:{i}: cites the instructions file; cite the requirement number or the module's path"
                for i, line in enumerate(lines, 1) if CITES_INSTRUCTIONS.search(line)]
    return bad


def check() -> list[str]:
    bad: list[str] = []
    # the specification: the register is a module's last section, so that nothing of the body lands in the appendix
    modules = spec_files()
    for p in modules:
        _, inline = body_and_register(p.read_text())
        rf = register_file(p)
        if inline.strip() and rf.is_file():
            bad.append(f"{p.relative_to(ROOT)}: a register inline and in {rf.relative_to(ROOT)}; keep one")
        _, reg = module_text(p)
        if reg.strip() and not REGISTER.match(reg):
            bad.append(f"{rf.relative_to(ROOT)}: a register begins with '## Register'")
        later = [ln for ln in reg.splitlines()[1:] if ln.startswith("## ")]
        if later:
            bad.append(f"{p.relative_to(ROOT)}: '{later[0]}' after '## Register'; the register is the last section")
    have = {register_file(p) for p in modules}
    for rf in sorted(registers().rglob("*.md")) if registers().is_dir() else []:
        if rf not in have:
            bad.append(f"{rf.relative_to(ROOT)}: a register with no module at {SPEC.relative_to(ROOT)}/{rf.relative_to(registers())}")
    # the specification: a reference to a module is its path in code font (doc/spec/README.md), since the built page
    # puts every module on one page and a Markdown link to a file would point nowhere there
    for p in modules:
        body, _ = body_and_register(p.read_text())
        for m in MODULE_LINK.finditer(body):
            bad.append(f"{p.relative_to(ROOT)}: a link to a module, {m.group(0)}; write its path from doc/spec/ in code font")
    # the specification: every requirement number once
    for n, where in sorted(requirement_ids().items()):
        if len(where) > 1:
            bad.append(f"R-{n} is headed in {len(where)} places: {', '.join(where)} "
                       f"(the later pull request takes `scripts/records.py next-id`)")
    bad += agents_index_problems()
    bad += code_citing_instructions()
    bad += schema_problems()
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("spec")
    s.add_argument("--out", type=Path, default=ROOT / "build" / "spec" / "index.html")
    sub.add_parser("next-id")
    sub.add_parser("check")
    sub.add_parser("schema", help="write the event types' table of the record's module from server/schema.py")
    pu = sub.add_parser("public", help="the public tree of the PUBLIC manifest, and what in it points out of it")
    pu.add_argument("what", choices=["list", "check"])
    pu.add_argument("--denylist", type=Path, help="patterns, one per line, no public file may match (kept private)")
    pu.add_argument("--list", action="store_true", help="every problem, as path:line: kind: what")
    a = ap.parse_args(argv)
    if a.cmd == "spec":
        print(build_spec(a.out))
    elif a.cmd == "next-id":
        print(f"R-{next_id()}")
    elif a.cmd == "schema":
        sc, mod = _schema(), SPEC / RECORD_MODULE
        mod.write_text(schema_table(mod.read_text(), sc))
        print(f"{mod.relative_to(ROOT)}: {len(sc.SCHEMA)} event types")
    elif a.cmd == "check":
        bad = check()
        for b in bad:
            print(b)
        print(f"records: {'ok' if not bad else f'{len(bad)} problems'}")
        return 1 if bad else 0
    elif a.cmd == "public":
        if a.what == "list":
            for f in public_paths():
                print(f)
            return 0
        bad, notes = public_problems(a.denylist)
        print(f"public: {len(public_paths())} of {len(_ls_files())} tracked files")
        for n in notes:
            print(f"  {n}")
        if a.list:
            for b in bad:
                print(b)
        if bad:
            print(public_report(bad))
        print(f"public: {'ok' if not bad else f'{len(bad)} problems'}")
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
