#!/usr/bin/env python3
"""No machine attribution in the repository's record; a human's attribution stays.

A change is answered for by the person who submits it and signs it off (CONTRIBUTING.md, the DCO), whatever tools
they used. So no commit message, commit identity, pull request, issue or comment names a coding assistant as an
author: no `Co-authored-by:` trailer for a tool, no "Generated with …" footer, no session link, no commit made under a
tool's identity. A human co-author's trailer and every `Signed-off-by:` of a person are kept.

Dependabot is not a coding assistant and is named as what it is: its commits change the lock files and the workflows'
pins by running the package manager, no model writes any of it, and the person who merges its pull request answers
for it. Its identity, and no other GitHub App's, passes as an author and in its own `Signed-off-by:`.

Every commit of a pull request is signed off (CONTRIBUTING.md): a `Signed-off-by:` line whose address is its
author's, compared without regard to case. Dependabot's commits pass with the sign-off GitHub writes for it, under its
own name and GitHub's support address.

    attribution.py check [--markdown] FILE|-      the machine lines of a text; exit 1 when there is one
    attribution.py strip [--markdown] FILE|-      the text without them, on stdout
    attribution.py commits RANGE                  every commit of a git range: message, author and committer
    attribution.py signoff RANGE                  every commit of a git range is signed off by its author
    attribution.py hook MSGFILE                   git's commit-msg hook: strips the lines, refuses a tool's identity
    attribution.py install-hook                   writes the commit-msg hook into this checkout's hooks directory

`--markdown` reads the text as Markdown (a pull request, an issue, a comment): what is quoted in a code span or a
fenced block is an example, not an attribution. Only the standard library, so that the hook runs under any Python 3.
The patterns name the tools by their published identities; a person's name alone never matches.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

# A tool's identity, in a trailer's value or a commit's author or committer.
_IDENTITY = re.compile(
    r"""
    @anthropic\.com\b
    | ^claude$                                         # the bare name, as a tool signs
    | ^claude[\s-]+(code|opus|sonnet|haiku|fable|ai|\d)  # Claude Code, Claude Opus 5.5, ...
    | \(aider\)                                        # aider appends it to the user's name
    | ^aider\b
    | copilot                                          # GitHub Copilot and its coding agent
    | ^cursor(\s*agent)?$ | cursoragent@ | @cursor\.(com|sh)\b
    | \bcodex\b | @openai\.com\b | chatgpt
    | devin-ai | ^devin\s*ai\b | @cognition
    | gemini | google-labs-jules | ^jules$
    | windsurf | codeium
    | \[bot\]                                          # any GitHub App acting as an author
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Dependabot's identity as GitHub writes it: the name with one of its two addresses, the App's own as an author and
# GitHub's support address in its sign-off. The name alone, or with any other address, is a tool's like every `[bot]`.
_DEPENDABOT = ("dependabot[bot]", {"49699333+dependabot[bot]@users.noreply.github.com", "support@github.com"})
# A trailer that attributes: its value is checked against _IDENTITY.
_TRAILER = re.compile(
    r"^\s*(co-authored-by|signed-off-by|assisted-by|generated-by|helped-by|authored-by|made-with)\s*:\s*(?P<v>.+)$",
    re.IGNORECASE,
)
# A line that is an attribution whatever it names.
_FOOTER = re.compile(
    r"""
    generated\s+(with|by|using)\s+\[?\s*(claude|copilot|cursor|aider|codex|chatgpt|gemini|devin|windsurf|jules
                                          |an?\s+(ai|llm|language\s+model))
    | 🤖.*\b(generated|created|written)\b
    | ^\s*claude-session\s*:
    | claude\.ai/code/session
    | chatgpt\.com/codex
    | app\.devin\.ai/sessions
    | ^\s*aider\s*:                                    # aider's subject prefix
    | made\s+with\s+cursor
    """,
    re.IGNORECASE | re.VERBOSE,
)
_FENCE = re.compile(r"^\s*(```|~~~)")
_CODE_SPAN = re.compile(r"(`+).+?\1")


def machine_identity(ident: str) -> bool:
    """Whether a name, an address or `Name <address>` is a tool's identity. Dependabot's is not."""
    ident = ident.strip()
    m = re.match(r"^(?P<name>.*?)\s*<(?P<mail>[^>]*)>\s*$", ident)
    if m and m["name"].strip() == _DEPENDABOT[0] and m["mail"].strip() in _DEPENDABOT[1]:
        return False
    parts = [m["name"], m["mail"]] if m else [ident]
    return any(_IDENTITY.search(p.strip()) for p in parts if p.strip())


def machine_line(line: str) -> bool:
    if _FOOTER.search(line):
        return True
    t = _TRAILER.match(line)
    return bool(t and machine_identity(t["v"]))


def machine_lines(text: str, markdown: bool = False) -> list[tuple[int, str]]:
    """The (1-based line number, line) of every attribution to a tool."""
    out, fenced = [], False
    for i, line in enumerate(text.splitlines(), 1):
        probe = line
        if markdown:
            if _FENCE.match(line):
                fenced = not fenced
                continue
            if fenced:
                continue
            probe = _CODE_SPAN.sub("", line)
        if machine_line(probe):
            out.append((i, line))
    return out


def strip(text: str, markdown: bool = False) -> str:
    """The text without its machine lines, and without the blank lines they leave at its end."""
    drop = {i for i, _ in machine_lines(text, markdown)}
    if not drop:
        return text
    kept = [line for i, line in enumerate(text.splitlines(), 1) if i not in drop]
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept) + ("\n" if text.endswith("\n") else "")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def commit_problems(rev_range: str) -> list[str]:
    """Every machine attribution in the commits of a range: their messages and their identities."""
    problems = []
    log = _git("log", "--format=%H%x1f%an <%ae>%x1f%cn <%ce>%x1f%B%x1e", rev_range)
    for rec in filter(str.strip, log.split("\x1e")):
        sha, author, committer, body = rec.strip("\n").split("\x1f", 3)
        short = sha[:12]
        if machine_identity(author):
            problems.append(f"{short}: author is a tool: {author}")
        # GitHub's own committer for a merge or a web edit is the platform, not an author
        if machine_identity(committer) and "noreply@github.com" not in committer:
            problems.append(f"{short}: committer is a tool: {committer}")
        problems += [f"{short}: line {n}: {line.strip()}" for n, line in machine_lines(body)]
    return problems


_SIGNOFF = re.compile(r"^\s*signed-off-by\s*:\s*(?P<name>.*?)\s*<(?P<mail>[^>]+)>\s*$", re.IGNORECASE | re.MULTILINE)


def signoff_problems(rev_range: str) -> list[str]:
    """Every commit of a range that is not signed off by its author; merge commits are not counted."""
    problems = []
    log = _git("log", "--no-merges", "--format=%H%x1f%an%x1f%ae%x1f%B%x1e", rev_range)
    for rec in filter(str.strip, log.split("\x1e")):
        sha, name, mail, body = rec.strip("\n").split("\x1f", 3)
        signoffs = [(m["name"].strip(), m["mail"].strip().lower()) for m in _SIGNOFF.finditer(body)]
        if name == _DEPENDABOT[0] and mail in _DEPENDABOT[1]:
            ok = any(n == _DEPENDABOT[0] and m in _DEPENDABOT[1] for n, m in signoffs)
        else:
            ok = any(m == mail.strip().lower() for _, m in signoffs)
        if not ok:
            problems.append(f"{sha[:12]}: no Signed-off-by: with its author's address <{mail}>"
                            + (f" (signed off as {', '.join(f'<{m}>' for _, m in signoffs)})" if signoffs else ""))
    return problems


def _read(arg: str) -> str:
    return sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8")


HOOK = """#!/bin/sh
# Written by scripts/attribution.py install-hook: no machine attribution in a commit message (AGENTS.md).
s="$(git rev-parse --show-toplevel)/scripts/attribution.py"
[ -f "$s" ] || exit 0
exec python3 -I "$s" hook "$1"
"""


def install_hook() -> int:
    path = Path(_git("rev-parse", "--git-path", "hooks").strip()) / "commit-msg"
    if not path.is_absolute():
        path = Path(_git("rev-parse", "--show-toplevel").strip()) / path
    if path.exists() and "attribution.py" not in path.read_text(errors="replace"):
        print(f"attribution: {path} exists and is not this script's: left alone; call "
              f"`python3 -I scripts/attribution.py hook \"$1\"` from it by hand", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HOOK)
    path.chmod(0o755)
    print(f"attribution: commit-msg hook in {path}")
    return 0


def hook(msgfile: str) -> int:
    author = os.environ.get("GIT_AUTHOR_NAME", "") + " <" + os.environ.get("GIT_AUTHOR_EMAIL", "") + ">"
    if not os.environ.get("GIT_AUTHOR_NAME"):
        author = re.sub(r"\s+\d+\s+[+-]\d{4}$", "", _git("var", "GIT_AUTHOR_IDENT").strip())
    if machine_identity(author):
        print(f"commit-msg: the author is a tool ({author}); commit as the person who answers for the change "
              "(AGENTS.md, Attribution)", file=sys.stderr)
        return 1
    p = Path(msgfile)
    text = p.read_text(encoding="utf-8")
    cleaned = strip(text)
    if cleaned != text:
        p.write_text(cleaned, encoding="utf-8")
        for _, line in machine_lines(text):
            print(f"commit-msg: removed a machine attribution: {line.strip()}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    markdown = "--markdown" in rest
    rest = [a for a in rest if a != "--markdown"]
    if cmd in ("check", "strip") and len(rest) == 1:
        text = _read(rest[0])
        if cmd == "strip":
            sys.stdout.write(strip(text, markdown))
            return 0
        found = machine_lines(text, markdown)
        for n, line in found:
            print(f"line {n}: {line.strip()}")
        return 1 if found else 0
    if cmd == "commits" and len(rest) == 1:
        problems = commit_problems(rest[0])
        print("\n".join(problems) if problems else f"attribution: no machine attribution in {rest[0]}")
        return 1 if problems else 0
    if cmd == "signoff" and len(rest) == 1:
        problems = signoff_problems(rest[0])
        if problems:
            print("\n".join(problems))
            print("Sign the commits off (CONTRIBUTING.md): git rebase --signoff origin/main, then push again")
        else:
            print(f"attribution: every commit in {rest[0]} is signed off by its author")
        return 1 if problems else 0
    if cmd == "hook" and len(rest) == 1:
        return hook(rest[0])
    if cmd == "install-hook" and not rest:
        return install_hook()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
