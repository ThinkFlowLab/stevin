#!/usr/bin/env python3
"""The glue measured on every proof file on record, by code, no Lean.

  uv run python scripts/glue-corpus.py [--json] [--excerpts N] [--dry-run]

Reads this account's pages and every account's nightly copy in place (agents/glue_corpus.py) and reports, by shape:
  - every accepted part and every assembled file as stored then (what the glue made at the time);
  - every assembly done again now from the parts it was made of, with today's glue (`assemble.assemble`), from the
    Parts the records carry: one with a text no record gives a Part of is counted, not joined (the glue suite has Lean
    read it, scripts/glue-replay.py);
each through `glue_corpus.structure`: one `namespace Page`, one final `end Page`, the theorem once by its plain name, no
`Page.…` theorem, the signed definitions word for word, no part's theorem lost. Counts and short excerpts only
(page, seq, what); nothing of a file is printed. --dry-run is the default and only mode: it writes nothing."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agents import assemble, glue_corpus  # noqa: E402


def shape(problem: str) -> str:
    return problem.split(" declared ")[0] + " declared n times" if " declared " in problem else \
        "a part's theorem lost" if problem.startswith("a part's") else \
        "a definition not as signed" if problem.startswith("the definition of") else problem


def run(paths: dict[str, str] | None = None, excerpts: int = 5) -> dict:
    glue_corpus.learn(paths)
    cases = glue_corpus.corpus(paths)
    seen: set[tuple[str, str]] = set()
    report: dict = {"pages": len(paths or glue_corpus.pages()), "parts": 0, "partsDistinct": 0, "assemblies": 0,
                    "stored": Counter(), "again": Counter(), "examples": {}, "changed": 0, "oldFiles": 0, "notRead": 0}
    for c in cases:
        if c.kind == "part":
            report["parts"] += 1
            if (c.sha, c.theorem) in seen:
                continue
            seen.add((c.sha, c.theorem))
            report["partsDistinct"] += 1
            report["oldFiles"] += "namespace Page" not in c.text
            for p in glue_corpus.structure(c.text, c.theorem, statement=c.statement):
                report["stored"][shape(p)] += 1
                report["examples"].setdefault(shape(p), []).append(f"{c.page} seq {c.seq} ({c.what})")
            continue
        report["assemblies"] += 1
        for p in glue_corpus.structure(c.text, c.theorem, statement=c.statement, parts=c.parts):
            report["stored"][shape(p)] += 1
            report["examples"].setdefault(shape(p), []).append(f"{c.page} seq {c.seq} ({c.what}, as stored)")
        try:
            again = assemble.assemble(c.parts, c.last)
        except assemble.NotRead:
            report["notRead"] += 1
            continue
        except ValueError as e:
            report["again"][f"refused: {e}"[:80]] += 1
            continue
        report["changed"] += again != c.text
        for p in glue_corpus.structure(again, c.theorem, statement=c.statement, parts=c.parts):
            report["again"][shape(p)] += 1
            report["examples"].setdefault("again: " + shape(p), []).append(f"{c.page} seq {c.seq} ({c.what})")
    report["examples"] = {k: v[:excerpts] for k, v in report["examples"].items()}
    report["stored"], report["again"] = dict(report["stored"]), dict(report["again"])
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--excerpts", type=int, default=5, help="examples per shape (page, seq, what)")
    ap.add_argument("--dry-run", action="store_true", help="the default: nothing is written")
    a = ap.parse_args()
    r = run(excerpts=a.excerpts)
    if a.json:
        print(json.dumps(r, indent=1))
        return 0
    print(f"{r['pages']} pages: {r['parts']} accepted parts ({r['partsDistinct']} distinct, {r['oldFiles']} outside the namespace), "
          f"{r['assemblies']} assemblies ({r['changed']} come out differently with today's glue, {r['notRead']} with a text no "
          "record gives a Part of, not joined)")
    for title, counts in (("as stored", r["stored"]), ("assembled again with today's glue", r["again"])):
        print(f"  {title}: " + (", ".join(f"{n} {k}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])) or "nothing found"))
    for k, xs in r["examples"].items():
        print(f"    {k}: " + "; ".join(xs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
