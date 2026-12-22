"""Recognisers side by side on the same ink: how long each takes and what it reads back.

The question this answers is which model reads a lasso, and whether the three-way split
(expression / group / diagram) is worth keeping. It takes the selections a page's record already
holds — every `recognition` event, or every `lasso` — renders each one exactly as the server does,
and sends the same PNG to each configured route, timing the call from request to reply.

    ./stevinctl bench recog --board B --page P                              the configured routes
    ./stevinctl bench recog --board B --page P --route current --route deepseek-flash --repeat 3
    ./stevinctl bench recog --log server/pages/B/P.jsonl --route qwen-unified

A route is `current` (the [recogniser] the server uses) or the name of a [bench.<name>] section in
config/endpoints.toml. A route may pin a prompt (`prompt = "unified"`) or follow the kind the grouping
gave the selection. Numbers land in a JSON file (`--out`, by default a timestamped file of the bench's own) and nothing is
appended to the page: a bench is not a record (invariant 1 is about marks, but a record the mathematician
did not ask for is noise).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

from recog.client import recognise
from stevin_ink.group import group
from stevin_ink.prompts import PROMPTS
from stevin_ink.render import render
from server import typeset
from server.store import fold

ROOT = Path(__file__).resolve().parent.parent


def load_config() -> dict:
    return tomllib.loads((ROOT / "config" / "endpoints.toml").read_text(encoding="utf-8"))


def routes_from(cfg: dict, names: list[str]) -> list[dict]:
    """A route is {name, prompt|None, endpoint}; `current` is the server's own [recogniser]. Without a
    pinned prompt a route follows the kind the grouping gave the selection."""
    out = []
    for name in names:
        if name == "current":
            rec = cfg.get("recogniser") or {}
            if not rec:
                raise SystemExit("no [recogniser] in config/endpoints.toml")
            section = rec
        else:
            section = (cfg.get("bench") or {}).get(name)
            if not section:
                known = ["current", *sorted((cfg.get("bench") or {}))]
                raise SystemExit(f"unknown route {name!r}; known: {', '.join(known)}")
        prompt = section.get("prompt")
        if prompt and prompt not in PROMPTS:
            raise SystemExit(f"route {name}: prompt must be one of {', '.join(PROMPTS)}")
        out.append({"name": name, "prompt": prompt, "endpoint": section})
    return out


def endpoint_for(route: dict, kind: str) -> tuple[dict | None, str]:
    """The endpoint this route uses for a selection of that kind, and the prompt to send it under."""
    return route["endpoint"], route["prompt"] or kind


def selections(events: list[dict], present: dict, source: str, *, only: list[str] | None = None,
               limit: int | None = None, union: list[str] | None = None) -> list[dict]:
    """The pieces of ink to bench: the page's recognitions (default) or its lassos, newest wins per
    stroke set so the same selection is not benched twice. `only` keeps the named ones, `union` adds
    one selection of several put together — the mixed lasso (prose, formula and sketch at once) that
    the three-way split has to collapse to a single kind."""
    seen: dict[tuple, dict] = {}
    for e in events:
        if e.get("type") != source:
            continue
        ids = [i for i in e.get("strokeIds", []) if i in present]
        if not ids or (only and e["id"] not in only and e["id"] not in (union or [])):
            continue
        seen[tuple(sorted(ids))] = {"from": e["id"], "strokeIds": ids, "kindOnRecord": e.get("kind"),
                                    "secondsOnRecord": e.get("seconds"), "modelOnRecord": e.get("model")}
    out = list(seen.values())
    if union:
        parts = [s for s in out if s["from"] in union]
        missing = [u for u in union if u not in {s["from"] for s in parts}]
        if missing:
            raise SystemExit(f"--union: no such selection on this page: {', '.join(missing)}")
        ids, have = [], set()
        for s in parts:
            for i in s["strokeIds"]:
                if i not in have:
                    have.add(i); ids.append(i)
        out = [s for s in out if only is None or s["from"] in only]
        out.append({"from": "+".join(union), "strokeIds": ids, "kindOnRecord": None,
                    "secondsOnRecord": None, "modelOnRecord": None})
    return out[:limit] if limit else out


async def bench(events: list[dict], routes: list[dict], *, source: str = "recognition", repeat: int = 1,
                warmup: bool = True, only: list[str] | None = None, limit: int | None = None,
                union: list[str] | None = None, log=print) -> dict:
    present = {s["id"]: s for s in fold(events)["strokes"]}
    sels = selections(events, present, source, only=only, limit=limit, union=union)
    if not sels:
        raise SystemExit(f"no {source} events with surviving strokes in this record")
    for sel in sels:
        g = group([present[i] for i in sel["strokeIds"]], sel["strokeIds"])
        png, tf = render(typeset.render_strokes([present[i] for i in g.ids]), g.row_height)
        sel.update({"kind": g.kind, "rows": len(g.rows), "strokes": len(g.ids), "png": png,
                    "image_bytes": len(png), "pixels": f"{tf['width']}x{tf['height']}"})
        log(f"{sel['from']}: {sel['kind']}, {sel['strokes']} strokes, {sel['rows']} rows, {tf['width']}x{tf['height']} px, {len(png)} bytes")

    results = []
    for route in routes:
        for sel in sels:
            cfg, kind = endpoint_for(route, sel["kind"])
            row = {"route": route["name"], "selection": sel["from"], "inkKind": sel["kind"], "sentAs": kind,
                   "strokes": sel["strokes"], "rows": sel["rows"], "model": (cfg or {}).get("model"),
                   "machine": (cfg or {}).get("machine"), "seconds": [], "text": None, "reading": None, "error": None}
            if not cfg:
                row["error"] = f"route {route['name']} has no endpoint for {sel['kind']}"
                results.append(row)
                log(f"  {route['name']:16s} {sel['from']}: {row['error']}")
                continue
            if warmup:
                await recognise(kind, sel["png"], cfg)
            for _ in range(repeat):
                r = await recognise(kind, sel["png"], cfg)
                if "error" in r:
                    row["error"] = r["error"]
                    break
                row["seconds"].append(r["seconds"])
                row["text"], row["latex"], row["description"] = r.get("text"), r.get("latex"), r.get("description")
                # What the rows would show: a unified reply holds the transcription and the drawing at once,
                # and a route that drops one of the two must be visible here.
                row["reading"] = "\n".join(x for x in (r.get("text"), r.get("description")) if x)
                row["usage"] = r.get("usage")
                row["model"] = r.get("model", row["model"])
            if row["seconds"]:
                row["medianSeconds"] = round(statistics.median(row["seconds"]), 2)
            log(f"  {route['name']:16s} {sel['from']}: " +
                (row["error"] if row["error"] else f"{row['medianSeconds']} s · {(row['reading'] or '')[:90]!r}"))
            results.append(row)

    per_route: dict[str, dict] = {}
    for row in results:
        p = per_route.setdefault(row["route"], {"selections": 0, "calls": 0, "errors": 0, "seconds": []})
        p["selections"] += 1
        p["calls"] += len(row["seconds"])
        p["errors"] += 1 if row["error"] else 0
        p["seconds"] += row["seconds"]
    summary = {k: {"selections": v["selections"], "calls": v["calls"], "errors": v["errors"],
                   "medianSeconds": round(statistics.median(v["seconds"]), 2) if v["seconds"] else None,
                   "minSeconds": round(min(v["seconds"]), 2) if v["seconds"] else None,
                   "maxSeconds": round(max(v["seconds"]), 2) if v["seconds"] else None} for k, v in per_route.items()}
    return {"date": time.strftime("%Y-%m-%d %H:%M"), "what": "recognisers on the same ink: response time and what each read",
            "source": source, "repeat": repeat, "warmup": warmup,
            "selections": [{k: v for k, v in s.items() if k != "png"} for s in sels],
            "byRoute": summary, "results": results}


def table(rep: dict) -> str:
    lines = [f"{len(rep['selections'])} selections from the record, {rep['repeat']} call(s) each"
             f"{' after a warm-up call' if rep['warmup'] else ''}"]
    for name, v in rep["byRoute"].items():
        lines.append(f"{name:16s} median {v['medianSeconds']} s · {v['minSeconds']} to {v['maxSeconds']} s · "
                     f"{v['calls']} calls over {v['selections']} selections" + (f" · {v['errors']} failed" if v["errors"] else ""))
    for row in rep["results"]:
        head = f"  {row['route']:16s} {row['inkKind']:10s} {row['strokes']:3d} strokes"
        lines.append(f"{head} {row['error']}" if row["error"] else
                     f"{head} {row.get('medianSeconds')} s  {(row['reading'] or '')[:100]!r}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="recognisers side by side on the same ink")
    ap.add_argument("--board", default="sum-free")
    ap.add_argument("--page", default="2")
    ap.add_argument("--log", help="an events.jsonl instead of the running server")
    ap.add_argument("--server")
    ap.add_argument("--route", action="append", help="'current' or a [bench.<name>] section; repeatable (default: all of them)")
    ap.add_argument("--source", choices=("recognition", "lasso"), default="recognition")
    ap.add_argument("--repeat", type=int, default=1, help="calls per selection; the median is reported")
    ap.add_argument("--only", help="comma-separated selection ids (default: every one on the page)")
    ap.add_argument("--limit", type=int, help="bench at most this many selections")
    ap.add_argument("--union", help="comma-separated selection ids to bench as one mixed selection as well")
    ap.add_argument("--no-warmup", action="store_true", help="count the first call too (a cold model is slower)")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    cfg = load_config()
    names = args.route or ["current", *sorted((cfg.get("bench") or {}))]
    routes = routes_from(cfg, names)
    if args.log:
        text = Path(args.log).read_text(encoding="utf-8")
    else:
        port = cfg["server"]["port"]
        server = args.server or f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{server}/api/pages/{args.board}/{args.page}/export", timeout=30) as r:
            text = r.read().decode("utf-8")
    events = [json.loads(l) for l in text.splitlines() if l.strip()]
    rep = {"page": args.log or f"{args.board}/{args.page}", **asyncio.run(
        bench(events, routes, source=args.source, repeat=args.repeat, warmup=not args.no_warmup,
              only=args.only.split(",") if args.only else None, limit=args.limit,
              union=args.union.split(",") if args.union else None))}
    out = Path(args.out or ROOT / "doc" / "measurements" / f"recog-bench-{time.strftime('%Y%m%d-%H%M%S')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    print()
    print(table(rep))
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
