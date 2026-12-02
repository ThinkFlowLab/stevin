"""A recorded page made small enough to keep as a fixture: every stroke cut to its first, middle and last points (the fold
needs only which strokes stand and roughly where), drawn strokes and shapes dropped, the full prompt in a `told` cut to
2000 characters, views and timings left out. Everything else is the log as it was.
`uv run python tests/fixtures/pages/make.py server/pages/sum-free/18.jsonl tests/fixtures/pages/sum-free-18.jsonl.gz`"""

import gzip
import json
import sys


def small(ev: dict) -> dict | None:
    t = ev.get("type")
    if t in ("view", "timing"):
        return None
    if t == "stroke":
        pts = ev.get("points") or []
        ev = {k: v for k, v in ev.items() if k not in ("drawn", "shape")}
        ev["points"] = [pts[0], pts[len(pts) // 2], pts[-1]] if len(pts) > 3 else pts
    if t == "told" and isinstance(ev.get("prompt"), str):
        ev = {**ev, "prompt": ev["prompt"][:2000]}
    return ev


src, dst = sys.argv[1], sys.argv[2]
out = [small(json.loads(l)) for l in open(src, encoding="utf-8") if l.strip()]
with gzip.open(dst, "wt", encoding="utf-8") as f:
    for ev in out:
        if ev is not None:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
print(dst, sum(e is not None for e in out), "events")
