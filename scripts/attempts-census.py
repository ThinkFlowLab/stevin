#!/usr/bin/env python3
"""How often a row's job is tried again, what the repeats cost, and how often they end as the one before. Read-only
over the recorded pages; writes one JSON file.

  uv run python scripts/attempts-census.py [--pages server/pages] [--since DATE] [--out FILE] [--dry-run]

Counts, per lane and kind of job (a statement: formalise, Re-formalize, a plan; a proof search; a Genius answer; …):
  - jobs, rows, rows tried more than once, the repeats' cost and seconds, repeats that ended as the job before
    (from the `told` records, R-80);
  - statements: rows with more than one, and versions that restate an earlier version of their row up to the order and
    names of hypotheses (`formaliser.same_statement`) — from every page;
  - proof searches: rows searched more than once, and how the first search ended;
  - across rows: pages where two rows' failed searches name the same unknown identifier, or two rows
    declared the same Mathlib gap.
--dry-run prints the counts and writes nothing."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agents.schemas import theorem_names  # noqa: E402
from server.negation import split_header  # noqa: E402

KIND = {"formalise": "statement", "reformalise": "statement", "formalise plan": "statement", "prove": "search"}
UNKNOWN = re.compile(r"[Uu]nknown (?:identifier|constant)[ :]*['`‘]([^'`’\s]+)['`’]")




def _groups(binders: str) -> list[str]:
    """The bracketed binder groups of a theorem header, each without its names: `(hn : 1 ≤ n)` and `(h : 1 ≤ n)` are one."""
    out, depth, start = [], 0, None
    for i, ch in enumerate(binders):
        if ch in "([{⦃" and depth == 0:
            start = i
        if ch in "([{⦃":
            depth += 1
        elif ch in ")]}⦄":
            depth -= 1
            if depth == 0 and start is not None:
                g = " ".join(binders[start:i + 1].split())
                out.append(re.sub(r"^([(\[{⦃])[^:]*?:\s*", r"\1_ : ", g) if ":" in g else g)
    return out


def same_statement(a: str, b: str) -> bool:
    """(As the workspace compared statements by their words before it asked Lean's `typeHash`; kept to measure.) The same statement up to layout, the order of its hypotheses and the names of its binders (a re-formalization
    can reorder and rename the hypotheses of the rejected Lean and keep its flaw)."""
    ta, tb = theorem_names(a), theorem_names(b)
    pa = split_header(a, ta[0]) if ta else None
    pb = split_header(b, tb[0]) if tb else None
    if not pa or not pb:
        return " ".join(a.split()) == " ".join(b.split())
    return sorted(_groups(pa[0])) == sorted(_groups(pb[0])) and " ".join(pa[1].split()) == " ".join(pb[1].split())

def readable(line: str) -> dict | None:
    """One line of a page's log, or None for a blank or unreadable one (a power cut's zeros)."""
    try:
        return json.loads(line) if line.strip() else None
    except json.JSONDecodeError:
        return None

def load(pages: Path) -> dict[str, list[dict]]:
    out = {}
    for f in sorted(pages.glob("*/*.jsonl")):
        out[f"{f.parent.name}/{f.stem}"] = [e for e in map(readable, f.open()) if e is not None]
    return out


def jobs(pages: dict, since_ms: int) -> dict:
    """Repeats per (lane, kind), from the `told` records."""
    by = defaultdict(list)          # (page, row, lane, kind) -> told records in order
    for page, evs in pages.items():
        for e in evs:
            if e.get("type") == "told" and e.get("ts", 0) >= since_ms:
                kind = KIND.get(e.get("verb"), e.get("verb"))
                by[(page, e.get("claimId"), e.get("lane"), kind)].append(e)
    lanes = defaultdict(lambda: {"jobs": 0, "rows": 0, "rows_repeated": 0, "repeats": 0, "repeat_cost": 0.0,
                                 "repeat_seconds": 0.0, "repeat_same_end": 0, "cost": 0.0, "ends": Counter()})
    for (page, row, lane, kind), ts in by.items():
        ts.sort(key=lambda e: e["ts"])
        s = lanes[f"{lane} · {kind}"]
        s["jobs"] += len(ts)
        s["rows"] += 1
        s["cost"] += sum(e.get("cost") or 0 for e in ts)
        s["ends"].update(str(e.get("status"))[:40] for e in ts)
        if len(ts) > 1:
            s["rows_repeated"] += 1
        for prev, e in zip(ts, ts[1:]):
            s["repeats"] += 1
            s["repeat_cost"] += e.get("cost") or 0
            s["repeat_seconds"] += e.get("seconds") or 0
            s["repeat_same_end"] += e.get("status") == prev.get("status")
    return {k: {**v, "cost": round(v["cost"], 4), "repeat_cost": round(v["repeat_cost"], 4),
                "repeat_seconds": round(v["repeat_seconds"], 1), "ends": dict(v["ends"].most_common())}
            for k, v in sorted(lanes.items())}


def statements(pages: dict) -> dict:
    rows = rows_multi = versions_after = restated = 0
    examples = []
    for page, evs in pages.items():
        by = defaultdict(list)
        for e in evs:
            if e.get("type") == "statement" and e.get("lean"):
                by[e.get("claimId")].append(e)
        for row, sts in by.items():
            rows += 1
            if len(sts) > 1:
                rows_multi += 1
            for i, e in enumerate(sts[1:], 1):
                versions_after += 1
                if any(same_statement(e["lean"], p["lean"]) for p in sts[:i]):
                    restated += 1
                    if len(examples) < 20:
                        examples.append(f"{page} {row} v{e.get('version')}")
    return {"rows": rows, "rows_with_more_than_one": rows_multi, "versions_after_the_first": versions_after,
            "restating_an_earlier_version": restated, "examples": examples}


def searches(pages: dict, since_ms: int) -> dict:
    """Open question 1: is a row searched again, and how did the search before end?"""
    rows = repeated = 0
    first_end = Counter()
    after_stop = 0
    stopped_cost = 0.0
    for page, evs in pages.items():
        by = defaultdict(list)
        for e in evs:
            if e.get("type") == "told" and e.get("verb") == "prove" and e.get("ts", 0) >= since_ms:
                by[e.get("claimId")].append(e)
        stopped = {e.get("claimId") for e in evs if e.get("type") == "search" and e.get("status") == "stopped"}
        for e in evs:
            if e.get("type") == "search" and e.get("status") == "stopped":
                stopped_cost += e.get("cost") or 0
        for row, ts in by.items():
            ts.sort(key=lambda e: e["ts"])
            rows += 1
            if len(ts) > 1:
                repeated += 1
                first_end[str(ts[0].get("status"))[:40]] += 1
                after_stop += row in stopped
    return {"rows_searched": rows, "rows_searched_again": repeated, "first_search_ended": dict(first_end),
            "rows_searched_again_after_a_stopped_search": after_stop, "cost_on_stopped_search_events": round(stopped_cost, 4)}


def across(pages: dict) -> dict:
    """Open question 2: residue two rows of one page have in common."""
    shared_names, shared_gaps = [], []
    for page, evs in pages.items():
        names = defaultdict(set)
        gaps = defaultdict(set)
        for e in evs:
            if e.get("type") == "search" and e.get("lastMessage"):
                for n in UNKNOWN.findall(e["lastMessage"]):
                    names[n].add(e.get("claimId"))
            if e.get("type") == "gap" and e.get("text"):
                gaps[" ".join(e["text"].lower().split())[:120]].add(e.get("claimId"))
        shared_names += [f"{page}: {n} ({len(r)} rows)" for n, r in names.items() if len(r) > 1]
        shared_gaps += [f"{page}: {g} ({len(r)} rows)" for g, r in gaps.items() if len(r) > 1]
    return {"unknown_names_shared_by_rows": shared_names, "gaps_shared_by_rows": shared_gaps}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pages", default=str(ROOT / "server/pages"))
    ap.add_argument("--since", default="2026-09-23", help="told records from this date (they exist since 2026-09-23)")
    ap.add_argument("--out", help="default logs/benches/attempts-census-<today>.json")
    ap.add_argument("--dry-run", action="store_true", help="print, write nothing")
    a = ap.parse_args()
    since_ms = int(dt.datetime.fromisoformat(a.since).timestamp() * 1000)
    pages = load(Path(a.pages))
    report = {"date": dt.date.today().isoformat(), "pages": len(pages), "told_since": a.since,
              "jobs": jobs(pages, since_ms), "statements": statements(pages), "searches": searches(pages, since_ms),
              "across_rows": across(pages)}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if not a.dry_run:
        out = Path(a.out or ROOT / f"logs/benches/attempts-census-{report['date'].replace('-', '')}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
        print(f"wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}", file=sys.stderr)


if __name__ == "__main__":
    main()
