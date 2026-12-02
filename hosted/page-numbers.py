#!/usr/bin/env python3
"""A page's work in numbers only, nothing of its text (for a restricted zone: what a page holds may not leave it,
and a proof that did not close in an hour still has to be understood from outside). Run in the account's checkout:

    python3 hosted/page-numbers.py <board> <page>          (as root: hosted/as.sh <account> python3 hosted/page-numbers.py …)

Prints, from the page's log (server/pages/<board>/<page>.jsonl) and the drivers' reports of it (logs/drivers/), only
counts, seconds, tokens and the names of event types, agents and purposes: the events by type, the proof searches'
endings by kind, and per purpose of model call the calls, errors, seconds and tokens. No claim, no Lean, no reply, no
error message, no board or page name. Read the output before carrying it anywhere."""

from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORD = re.compile(r"^[A-Za-z_.:-]{1,40}$")          # an event type, a tag or a status; anything else is not printed


def word(v) -> str:
    return v if isinstance(v, str) and WORD.match(v) else "(other)"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.split("\n\n")[1])
        return 2
    board, page = argv
    log = ROOT / "server" / "pages" / board / f"{page}.jsonl"
    if not log.is_file():
        print("no such page in this account")
        return 1
    types, endings, ts = collections.Counter(), collections.Counter(), []
    for line in log.open(encoding="utf-8", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t = word(e.get("type"))
        types[t] += 1
        if isinstance(e.get("ts"), (int, float)):
            ts.append(e["ts"])
        # how searches and jobs ended: a status, an outcome or a verdict word, never their text
        for k in ("status", "outcome", "verdict", "state", "stage"):
            if k in e:
                endings[f"{t}.{k}={word(e[k])}"] += 1
    span = (max(ts) - min(ts)) / (1000 if ts and max(ts) > 1e11 else 1) / 60 if len(ts) > 1 else 0
    print(f"page log: {sum(types.values())} events over {span:.0f} min")
    for t, n in types.most_common():
        print(f"  {n:6d}  {t}")
    if endings:
        print("endings:")
        for k, n in sorted(endings.items()):
            print(f"  {n:6d}  {k}")
    tags: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    reports = sorted((ROOT / "logs" / "drivers").glob(f"{board}-{page}-*.json"))
    for r in reports:
        try:
            led = json.loads(r.read_text()).get("ledger") or {}
        except (OSError, ValueError):
            continue
        for tag, v in (led.get("by_tag") or {}).items():
            c = tags[word(tag)]
            for k in ("calls", "errors", "tokens_in", "tokens_out", "tokens_reasoning"):
                c[k] += int(v.get(k) or 0)
            c["seconds"] += float((v.get("seconds") or {}).get("total") or 0)
    print(f"model calls, from {len(reports)} driver report(s):")
    print(f"  {'purpose':28s} {'calls':>6s} {'errors':>6s} {'seconds':>8s} {'tok in':>9s} {'tok out':>8s} {'thinking':>9s} {'out/s':>6s}")
    for tag, c in sorted(tags.items(), key=lambda kv: -kv[1]["seconds"]):
        rate = c["tokens_out"] / c["seconds"] if c["seconds"] else 0
        print(f"  {tag:28s} {c['calls']:6d} {c['errors']:6d} {c['seconds']:8.0f} {c['tokens_in']:9d} {c['tokens_out']:8d} "
              f"{c['tokens_reasoning']:9d} {rate:6.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
