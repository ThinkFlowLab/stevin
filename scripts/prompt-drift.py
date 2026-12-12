#!/usr/bin/env python3
"""Which of the agents' prompts and the MCP server's tools changed between two commits, and how. Read-only; writes
nothing but its report.

  uv run python scripts/prompt-drift.py --since REV [--until REV] [--json] [NAME ...] [--tool NAME ...]
  uv run python scripts/prompt-drift.py --since REV --all

For text written from Stevin's prompts or against its MCP tools elsewhere (a Skill of another system, a document), so
that keeping it in step starts from what moved instead of from a reading of the whole of `agents/prompts.py`.

  NAME     a prompt: an upper-case text constant of `agents/prompts.py`, compared as Python evaluates it (so a prompt
           built from another, or imported from `stevin_ink`, is compared as the agent receives it);
  --tool   a tool of `mcpserver/tools.py`, compared as `tools/list` lists it (name, title, description, input schema,
           annotations);
  --all    every prompt and every tool at either commit.

Each commit's files are read from git (`git archive`), never from the working tree, and loaded in a child process.
Prints one line per name (`same`, `changed`, `added`, `removed`, `absent`), then the unified diff of each change.
Exit status: 0 when everything named is the same at both commits, 1 when anything changed or is missing at either,
2 when a commit cannot be read."""
from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATHS = ("agents/prompts.py", "ink/src/stevin_ink", "mcpserver/tools.py")

# Run in the child, with the commit's tree first on sys.path: prints {"prompts": {...}, "tools": {...}}.
LOADER = r"""
import importlib, json, os, sys
root = sys.argv[1]
sys.path[:0] = [root, root + "/ink/src"]
out = {"prompts": {}, "tools": {}}
if os.path.exists(root + "/agents/prompts.py"):
    prompts = importlib.import_module("agents.prompts")
    out["prompts"] = {k: v for k, v in vars(prompts).items() if k.isupper() and isinstance(v, str)}
if os.path.exists(root + "/mcpserver/tools.py"):
    tools = importlib.import_module("mcpserver.tools")
    out["tools"] = {name: t.listed() for name, t in getattr(tools, "TOOLS", {}).items()}
json.dump(out, sys.stdout)
"""


def snapshot(repo: Path, rev: str) -> dict:
    """The prompts and tools at `rev`, as the child process loads them from that commit's files."""
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{rev}^{{commit}}"],
                         capture_output=True, text=True)
    if sha.returncode:
        raise SystemExit(f"prompt-drift: cannot read commit {rev!r}: {sha.stderr.strip()}")
    present = subprocess.run(["git", "-C", str(repo), "ls-tree", "--name-only", sha.stdout.strip(), "--", *PATHS],
                             capture_output=True, text=True, check=True).stdout.split()
    with tempfile.TemporaryDirectory(prefix="prompt-drift-") as tmp:
        if present:
            archive = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", sha.stdout.strip(), "--",
                                      *present], capture_output=True, check=True).stdout
            with tempfile.TemporaryFile() as f:
                f.write(archive)
                f.seek(0)
                with tarfile.open(fileobj=f) as tar:
                    tar.extractall(tmp, filter="data")
        child = subprocess.run([sys.executable, "-I", "-c", LOADER, tmp], capture_output=True, text=True, cwd=tmp)
        if child.returncode:
            raise SystemExit(f"prompt-drift: cannot load {rev}: {child.stderr.strip().splitlines()[-1:]}")
        return {"sha": sha.stdout.strip(), **json.loads(child.stdout)}


def _text(kind: str, value) -> str:
    return value if kind == "prompt" else json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)


def compare(old: dict, new: dict, names: list[str], tools: list[str]) -> list[dict]:
    """One entry per name: its kind, its status and, when it changed, the unified diff and the lines in and out."""
    out = []
    for kind, key, wanted in (("prompt", "prompts", names), ("tool", "tools", tools)):
        for name in wanted:
            a, b = old[key].get(name), new[key].get(name)
            status = ("absent" if a is None and b is None else "added" if a is None else "removed" if b is None
                      else "same" if a == b else "changed")
            entry = {"kind": kind, "name": name, "status": status}
            if status == "changed":
                diff = list(difflib.unified_diff(_text(kind, a).splitlines(), _text(kind, b).splitlines(),
                                                 f"{name}@{old['sha'][:8]}", f"{name}@{new['sha'][:8]}", lineterm=""))
                body = [line for line in diff[2:] if not line.startswith("@@")]
                entry.update(diff="\n".join(diff), lines_out=sum(line.startswith("-") for line in body),
                             lines_in=sum(line.startswith("+") for line in body))
            out.append(entry)
    return out


def _n(k: int) -> str:
    return f"{k} line" + ("" if k == 1 else "s")


def report(entries: list[dict], old: dict, new: dict) -> str:
    width = max((len(e["name"]) for e in entries), default=0)
    lines = [f"prompts and tools, {old['sha'][:8]} -> {new['sha'][:8]}"]
    for e in entries:
        more = f": {_n(e['lines_out'])} out, {_n(e['lines_in'])} in" if e["status"] == "changed" else ""
        lines.append(f"  {e['kind']:6} {e['name']:{width}}  {e['status']}{more}")
    for e in entries:
        if e["status"] == "changed":
            lines += ["", e["diff"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", metavar="NAME", help="a prompt of agents/prompts.py")
    ap.add_argument("--tool", action="append", default=[], metavar="NAME", help="a tool of mcpserver/tools.py")
    ap.add_argument("--all", action="store_true", help="every prompt and tool at either commit")
    ap.add_argument("--since", required=True, metavar="REV", help="the commit the text was written from")
    ap.add_argument("--until", default="HEAD", metavar="REV", help="the commit to compare with (default HEAD)")
    ap.add_argument("--json", action="store_true", help="the entries as JSON, diffs included")
    ap.add_argument("--repo", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if not (args.names or args.tool or args.all):
        ap.error("name at least one prompt or --tool, or give --all")
    try:
        old, new = snapshot(args.repo, args.since), snapshot(args.repo, args.until)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    names, tools = list(args.names), list(args.tool)
    if args.all:
        names = sorted(set(old["prompts"]) | set(new["prompts"]))
        tools = sorted(set(old["tools"]) | set(new["tools"]))
    entries = compare(old, new, names, tools)
    if args.all:
        entries = [e for e in entries if e["status"] != "same"]
    print(json.dumps({"since": old["sha"], "until": new["sha"], "entries": entries}, indent=2, ensure_ascii=False)
          if args.json else report(entries, old, new))
    return 0 if all(e["status"] == "same" for e in entries) else 1


if __name__ == "__main__":
    sys.exit(main())
