#!/usr/bin/env python3
"""Two sections of scripts/run-watch.sh's snapshot, as lines:

    python3 scripts/run_watch.py page <server port> <board> <page> [<claim>]   the page's claims, one in detail
    python3 scripts/run_watch.py egress [<logs/egress.jsonl>]                 what went outside today

Standard library only."""

from __future__ import annotations

import collections
import datetime
import json
import sys
import urllib.error
import urllib.request


def page_lines(d: dict, only: str = "") -> list[str]:
    """The page's counts, then a line per claim (`only`: that claim alone, in detail)."""
    claims = d.get("claims") or []
    out = [f"  {len(d.get('strokes') or [])} strokes, {len(claims)} claims, "
           f"{len(d.get('regions') or [])} regions, seq {d.get('seq')}"]
    picked = [c for c in claims if c.get("short") == only] if only else claims
    if only and not picked:
        return out + [f"  no claim {only!r} on this page"]
    for c in picked:
        r = c.get("record") or {}
        marks = ",".join(c.get("marks") or []) or "-"
        out.append(f"  {c.get('short', '?'):24} {marks:8} {str(c.get('smallPrint') or '')[:90]}")
        if only or len(picked) == 1:
            notes = [(n.get("lane"), str(n.get("text"))[:60]) for n in (r.get("notes") or [])]
            reqs = [(q.get("verb"), str(q.get("id"))[-6:]) for q in (r.get("requests") or [])]
            out.append(f"  {'':24} search={(r.get('search') or {}).get('status')} "
                       f"stmt={(r.get('statement') or {}).get('id')} "
                       f"cert={'yes' if r.get('certificate') else 'no'}")
            out.append(f"  {'':24} notes={notes}")
            out.append(f"  {'':24} reqs ={reqs}")
        elif r.get("notes"):
            lanes = " ".join(sorted({str(n.get("lane")) for n in r["notes"] if n.get("lane")}))
            if lanes:
                out.append(f"  {'':24} at work: {lanes}")
    return out


def page(port: str, board: str, page_: str, only: str = "") -> list[str]:
    url = f"http://127.0.0.1:{port}/api/pages/{board}/{page_}"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            d = json.load(r)
    except urllib.error.URLError as e:
        return [f"  server not answering on {url} ({e.reason}) · ./stevinctl start"]
    except Exception as e:                                               # noqa: BLE001
        return [f"  {url}: {type(e).__name__} {e}"]
    return page_lines(d, only)


def egress_lines(lines, today: str) -> list[str]:
    """How many lookups went outside `today`, by service, and the last of them."""
    by: collections.Counter = collections.Counter()
    last = None
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if str(d.get("at") or d.get("ts") or "").startswith(today):
            by[d.get("service", "?")] += 1
            last = d
    if not by or last is None:
        return ["  nothing went outside today"]
    return ["  " + " · ".join(f"{k}: {v}" for k, v in by.most_common()),
            f"  last: {str(last.get('at') or last.get('ts'))[11:19]} {last.get('service')} "
            f"{str(last.get('q') or last.get('url') or '')[:70]}"]


def main(argv: list[str]) -> int:
    if argv[:1] == ["page"] and len(argv) in (4, 5):
        out = page(*argv[1:4], argv[4] if len(argv) == 5 else "")
    elif argv[:1] == ["egress"] and len(argv) <= 2:
        with open(argv[1] if len(argv) == 2 else "logs/egress.jsonl", errors="replace") as f:
            out = egress_lines(f, datetime.date.today().isoformat())
    else:
        print(__doc__, file=sys.stderr)
        return 2
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
