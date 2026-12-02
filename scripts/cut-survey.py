#!/usr/bin/env python3
"""Where the records hold text that was cut before it was stored. Read-only over the recorded pages; prints two
tables and, with --out, writes them as one JSON file.

  uv run python scripts/cut-survey.py [--pages DIR ...] [--since DATE] [--out FILE] [--dry-run]

  - markers: every "[cut: N more characters" in a string field of an event, by the field's path (type.field[].sub),
    with the characters lost (median, most) and the pages it is on;
  - at a cap: string fields whose length is exactly one of the caps the agents once used (120 … 20000) and that
    hold no marker: a silent cut leaves only its length behind. A field at a cap now and then is chance; most of a
    field's values at one cap is a cut.

The `told`, `output`, `stroke` and `view` events are left out of the second table: they hold prompts, tool replies and
ink, whose own cuts carry their marker. --pages defaults to server/pages and, when it exists, ~/stevin-backup (the
hosted accounts' pages as backed up; their users' consent covers measurements). An event seen in two places counts once.
--dry-run prints the tables and writes nothing (as without --out)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUT = re.compile(r"\[cut: ([\d  ]+) more characters")
CAPS = (120, 140, 160, 200, 240, 300, 400, 500, 600, 800, 1200, 1500, 2000, 4000, 8000, 16000, 20000)
NOT_RECORDS = ("told", "output", "stroke", "view")


def strings(o, path: str):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from strings(v, f"{path}.{k}")
    elif isinstance(o, list):
        for v in o:
            yield from strings(v, f"{path}[]")
    elif isinstance(o, str):
        yield path, o


def survey(roots: list[Path], since_ms: int = 0) -> dict:
    marks, lost, pages = Counter(), defaultdict(list), defaultdict(set)
    at_cap, total = Counter(), Counter()
    seen = set()
    for root in roots:
        for f in sorted(root.rglob("*.jsonl")):
            page = f"{f.parent.name}/{f.stem}"
            for line in f.open(errors="replace"):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict) or int(e.get("ts") or 0) < since_ms:
                    continue
                key = (e.get("type"), e.get("id"), e.get("ts"))
                if key in seen:
                    continue
                seen.add(key)
                for path, s in strings(e, e.get("type") or "?"):
                    found = CUT.findall(s)
                    for m in found:
                        marks[path] += 1
                        lost[path].append(int(re.sub(r"\D", "", m)))
                        pages[path].add(page)
                    if e.get("type") in NOT_RECORDS:
                        continue
                    total[path] += 1
                    if not found and len(s) in CAPS:
                        at_cap[(path, len(s))] += 1
    return {
        "markers": [{"field": p, "count": n, "lostMedian": sorted(lost[p])[len(lost[p]) // 2], "lostMost": max(lost[p]),
                     "pages": len(pages[p])} for p, n in marks.most_common()],
        "atCap": [{"field": p, "cap": cap, "count": n, "of": total[p]} for (p, cap), n in at_cap.most_common() if n >= 2],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pages", nargs="*", type=Path, help="directories of page logs (default: server/pages, ~/stevin-backup)")
    ap.add_argument("--since", help="only events from this date on (YYYY-MM-DD)")
    ap.add_argument("--out", type=Path, help="write the tables as JSON here")
    ap.add_argument("--dry-run", action="store_true", help="print only")
    a = ap.parse_args()
    roots = a.pages or [ROOT / "server" / "pages"] + [p for p in [Path.home() / "stevin-backup"] if p.is_dir()]
    since = int(dt.datetime.fromisoformat(a.since).timestamp() * 1000) if a.since else 0
    got = survey([r for r in roots if r.is_dir()], since)
    print("markers ([cut: …] in a stored field)")
    for r in got["markers"]:
        print(f"  {r['count']:5d}  {r['field']:50s} lost median {r['lostMedian']:6d}, most {r['lostMost']:6d}, on {r['pages']} pages")
    print("at a cap (silent cuts leave only their length)")
    for r in got["atCap"][:40]:
        print(f"  {r['count']:5d}  {r['field']:50s} at {r['cap']:5d} of {r['of']}")
    if a.out and not a.dry_run:
        a.out.write_text(json.dumps({"roots": [str(r) for r in roots], "since": a.since, **got}, indent=1) + "\n")
        print(f"written: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
