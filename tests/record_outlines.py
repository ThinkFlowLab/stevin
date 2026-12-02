#!/usr/bin/env python3
"""Lean's outline of every text the fast tests asked for and did not find (tests/fixtures/outlines/missing.jsonl),
read by this installation's kernel and recorded in tests/fixtures/outlines/recorded.jsonl (tests/conftest.py).
`--all` reads every recorded text again: after a change to what the outline reports (kernel/outline.py)."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import lean_read  # noqa: E402
from agents.kernel_client import KernelClient  # noqa: E402
from server.config import load_config  # noqa: E402

HERE = Path(__file__).parent / "fixtures" / "outlines"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    rec = HERE / "recorded.jsonl"
    old = [json.loads(l) for l in rec.read_text().splitlines()] if rec.exists() else []
    miss = HERE / "missing.jsonl"
    want = [json.loads(l) for l in miss.read_text().splitlines()] if miss.exists() else []
    if a.all:
        want += [{"text": d["text"], "preludes": d.get("preludes", [])} for d in old]
        old = []
    keep = {d["sha"]: d for d in old if d.get("version") == lean_read.VERSION}
    todo = {}
    for w in want:
        k = lean_read.key(w["text"], w["preludes"])
        if k not in keep:
            todo[k] = w
    if not todo:
        print("record outlines: nothing to read")
        miss.unlink(missing_ok=True)
        return 0
    kcfg = load_config().get("kernel", {})
    url = kcfg.get("url") or f"http://127.0.0.1:{kcfg.get('port', 8600)}"
    items = list(todo.values())
    got = asyncio.run(lean_read._batch(KernelClient(url, timeout_s=900), [(w["text"], w["preludes"]) for w in items]))
    for (k, w), o in zip(todo.items(), got):
        keep[k] = {"sha": k, "version": lean_read.VERSION, "text": w["text"], "preludes": w["preludes"], "outline": o}
    rec.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in sorted(keep.values(), key=lambda d: d["sha"])))
    miss.unlink(missing_ok=True)
    print(f"record outlines: {len(items)} read by Lean, {len(keep)} recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
