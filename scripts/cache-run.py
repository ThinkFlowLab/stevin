#!/usr/bin/env python3
"""A capped scripted run on a copy of a recorded page, to measure prompt caching. The workspace server's own code
serves a scratch pages directory holding the page's log up to a line; the driver runs headless on it (`--answers`,
`--max-usd`), with this installation's proxy, kernel and sandbox; the live page is never touched. Afterwards the run's
model calls are read back from logs/stevin.jsonl and summed per tag: input, cached, written, dollars, providers.

  cache-run.py --log <page.jsonl[.xz]> --until <line> --answers <file> --max-usd 3.8 --out <dir> [--board CacheBench]
               [--page 2] [--port 8797] [--fake <replies.json>] [--record <calls.jsonl> | --replay <calls.jsonl>
               --replay-latency 0.5 --replay-tps 100] [--dry-run]
  cache-run.py --summarise <dir>        (only the summary, from the run's own lines kept in <dir>/calls.jsonl)
"""
import argparse
import asyncio
import collections
import json
import lzma
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

LINE = re.compile(r"^(\S+) (\S+): (\d+) in, (\d+) out \((\d+) reasoning\), \$([\d.]+), ([\d.]+) s"
                  r"(?: · (\S+)(?: via (.+?))?)?(?: · cached (\d+), written (\d+))?$")


def page_lines(log: Path, until: int, board: str, page: str) -> list[str]:
    raw = (lzma.open(log, "rt") if log.suffix == ".xz" else log.open()).read().splitlines()[:until]
    out = []
    for x in raw:
        e = json.loads(x)
        e["board"], e["page"] = board, page
        out.append(json.dumps(e, ensure_ascii=False))
    return out


def calls_of(board: str, page: str, since_ms: float, log: Path = ROOT / "logs" / "stevin.jsonl") -> list[dict]:
    rows = []
    with log.open(errors="replace") as f:
        for x in f:
            try:
                e = json.loads(x)
            except ValueError:
                continue
            if e.get("board") != board or str(e.get("page")) != page or e.get("ts", 0) < since_ms:
                continue
            m = LINE.match(e.get("msg") or "")
            if m:
                rows.append({"ts": e["ts"] / 1000, "name": m[1], "tag": m[2], "inp": int(m[3]), "out": int(m[4]),
                             "rs": int(m[5]), "cost": float(m[6]), "secs": float(m[7]), "model": m[8] or "", "prov": m[9] or "",
                             "cached": int(m[10] or 0), "written": int(m[11] or 0)})
    return rows


def summary(rows: list[dict]) -> dict:
    by = collections.defaultdict(lambda: {"calls": 0, "inp": 0, "cached": 0, "written": 0, "out": 0, "cost": 0.0, "providers": collections.Counter()})
    for r in rows:
        t = by[(r["model"], r["tag"])]
        t["calls"] += 1
        for k in ("inp", "cached", "written", "out"):
            t[k] += r[k]
        t["cost"] += r["cost"]
        t["providers"][r["prov"]] += 1
    out = {}
    for (model, tag), t in sorted(by.items(), key=lambda kv: -kv[1]["cost"]):
        out[f"{model} {tag}"] = {**{k: v for k, v in t.items() if k != "providers"}, "cost": round(t["cost"], 4),
                                 "read_share": round(t["cached"] / t["inp"], 3) if t["inp"] else None,
                                 "providers": dict(t["providers"])}
    return out


async def serve(pages_root: Path, port: int):
    from aiohttp import web
    from server import app as srv
    from server import consent
    from server.config import load_config
    cfg = load_config()
    # the installation's kernel, which consent allows, so that a signature freezes its challenge and a search can run
    # (with no recogniser make_app reads no configuration: the run would stop at "challenge not ready")
    app = srv.make_app(pages_root=pages_root, recogniser={}, autostart=False,
                       kernel_url=next(iter(consent.allowed_urls(cfg, "kernel")), None))
    app["kernel_cfg"] = cfg.get("kernel", {})              # its token
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner


async def run(a) -> int:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pages = Path(tempfile.mkdtemp(prefix="cache-run-pages-"))
    (pages / a.board).mkdir()
    lines = page_lines(Path(a.log), a.until, a.board, a.page)
    (pages / a.board / f"{a.page}.jsonl").write_text("\n".join(lines) + "\n")
    print(f"{len(lines)} events of {a.log} as {a.board}/{a.page} in {pages}; server on {a.port}; ceiling ${a.max_usd}")
    if a.dry_run:
        return 0
    runner = await serve(pages, a.port)
    since = time.time() * 1000
    try:
        cmd = [sys.executable, "-m", "agents.driver", "--board", a.board, "--page", a.page, "--answers", a.answers,
               "--server", f"http://127.0.0.1:{a.port}", "--max-usd", str(a.max_usd), "--out", str(out / "report.json"),
               *(["--fake", a.fake] if a.fake else []),
               *(["--record", str(Path(a.record).resolve())] if a.record else []),
               *(["--replay", str(Path(a.replay).resolve()), "--replay-latency", str(a.replay_latency),
                  "--replay-tps", str(a.replay_tps)] if a.replay else [])]
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=ROOT, env={**os.environ})
        code = await proc.wait()
    finally:
        await runner.cleanup()
        # the run's page log, whose events time it
        (out / "page.jsonl").write_text((pages / a.board / f"{a.page}.jsonl").read_text())
    rows = calls_of(a.board, a.page, since)
    (out / "calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (out / "summary.json").write_text(json.dumps(summary(rows), indent=1))
    print(json.dumps(summary(rows), indent=1))
    print(f"driver exit {code}; {len(rows)} calls, ${sum(r['cost'] for r in rows):.4f}")
    return code


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log")
    ap.add_argument("--until", type=int)
    ap.add_argument("--answers")
    ap.add_argument("--max-usd", type=float, default=3.8)
    ap.add_argument("--out")
    ap.add_argument("--board", default="CacheBench")
    ap.add_argument("--page", default="2")
    ap.add_argument("--port", type=int, default=8797)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fake", help="canned replies for the driver (a rehearsal that spends nothing)")
    ap.add_argument("--record", help="the driver writes every model call whole to this JSONL file (agents/llm.Recording)")
    ap.add_argument("--replay", help="the driver serves a --record file's replies instead of calling a host (llm.Replaying)")
    ap.add_argument("--replay-latency", type=float, default=0.5)
    ap.add_argument("--replay-tps", type=float, default=100.0)
    ap.add_argument("--summarise")
    a = ap.parse_args()
    if a.summarise:
        rows = [json.loads(x) for x in (Path(a.summarise) / "calls.jsonl").read_text().splitlines() if x.strip()]
        print(json.dumps(summary(rows), indent=1))
        return 0
    if not (a.log and a.until and a.answers and a.out):
        ap.error("--log, --until, --answers and --out are needed")
    return asyncio.run(run(a))


if __name__ == "__main__":
    sys.exit(main())
