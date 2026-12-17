#!/usr/bin/env python3
"""The slow suite's plan over its copies, and the durations for the next plan: scripts/slow-copies.sh.

    python3 scripts/slow_copies.py plan <copies> <box> [--dry-run]   ids.txt to part<k>.txt, balanced by durations.json
    python3 scripts/slow_copies.py durations <copies> <box>          part<k>.log's --durations lines into durations.json

Standard library only."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def unit(test_id: str) -> str:
    """An id with spaces or escapes (a Lean statement in a parameter) cannot pass the command line: its function goes
    whole."""
    return test_id.split("[")[0] if re.search(r"[\s\\]", test_id) else test_id


def durations(box: Path) -> dict[str, float]:
    try:
        return json.loads((box / "durations.json").read_text())
    except (OSError, ValueError):
        return {}


def plan(ids: list[str], n: int, dur: dict[str, float]) -> tuple[list[list[str]], list[float]]:
    """The tests in `n` parts of about equal seconds: the longest first, each to the part with the least so far."""
    load, parts = [0.0] * n, [[] for _ in range(n)]
    for i in sorted(sorted({unit(i) for i in ids if i}), key=lambda i: -dur.get(i, 1.0)):
        k = load.index(min(load))
        parts[k].append(i)
        load[k] += dur.get(i, 1.0)
    return parts, load


def measured(logs: list[str]) -> dict[str, float]:
    """Seconds per test (setup, call and teardown together) from pytest's --durations lines."""
    new: dict[str, float] = {}
    for text in logs:
        for m in re.finditer(r"^\s*([\d.]+)s (?:setup|call|teardown)\s+(\S+)", text, re.M):
            new[unit(m.group(2))] = new.get(unit(m.group(2)), 0.0) + float(m.group(1))
    return new


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4) or argv[0] not in ("plan", "durations"):
        print(__doc__, file=sys.stderr)
        return 2
    n, box = int(argv[1]), Path(argv[2])
    dur = durations(box)
    if argv[0] == "plan":
        ids_file = box / "ids.txt"
        ids = ids_file.read_text().split("\n") if ids_file.exists() else []
        parts, load = plan(ids, n, dur)
        if "--dry-run" not in argv:
            for k, p in enumerate(parts):
                (box / f"part{k}.txt").write_text("".join(x + "\n" for x in p))
        print(f"{sum(len(p) for p in parts)} tests in {n} copies, planned seconds per copy: {[round(x) for x in load]}")
        return 0
    logs = [(box / f"part{k}.log").read_text() for k in range(n) if (box / f"part{k}.log").exists()]
    dur.update({k: round(v, 2) for k, v in measured(logs).items()})
    (box / "durations.json").write_text(json.dumps(dur, indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
