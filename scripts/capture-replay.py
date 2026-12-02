#!/usr/bin/env python3
"""A captured page played back into the real client (server/capture.py): the workspace server's own code on a scratch
pages directory, no agents and no models, each event of the page's log appended and sent on as the server sends it, and the
tickers among them, at their recorded spacing divided by --speed. The fold and the margin are the real ones, so what is on
screen is what the code at the capture's commit draws. Stands behind a film's mock GUI; here it shows a capture is enough.

  capture-replay.py <board> <page> [--speed 8] [--gap-max 5] [--port 8799] [--until-seq N] [--dry-run]

Then open http://localhost:<port>/?board=<board>&page=<page>."""
import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiohttp import web  # noqa: E402

from server import app as srv  # noqa: E402


def timeline(log: Path, capture: Path) -> list[tuple[int, str, dict]]:
    """(ms, "log" | "server", event) in order of time. What the server wrote on a tap comes back from the log, so nothing runs."""
    items = [(json.loads(x)["ts"], "log", json.loads(x)) for x in log.read_text().splitlines() if x.strip()]
    if capture.exists():
        for line in capture.read_text().splitlines():
            d = json.loads(line)
            if d["kind"] == "server" and d["body"].get("type") in ("ticker", "hold"):
                items.append((d["ts"], "server", d["body"]))
    return sorted(items, key=lambda x: x[0])


async def play(app, board: str, page: str, items: list, *, speed: float, gap_max: float, until: int | None) -> None:
    pages = app["pages"]
    while not pages.sockets.get((board, page)):
        await asyncio.sleep(0.2)
    await asyncio.sleep(1.0)
    store = pages.store(board, page)
    last = None
    for ts, kind, ev in items:
        if last is not None:
            await asyncio.sleep(min(gap_max, (ts - last) / 1000 / speed))
        last = ts
        if kind == "log":
            if until and ev.get("seq", 0) > until:
                break
            body = {k: v for k, v in ev.items() if k not in ("seq", "ts")}
            for k in ("t0",):
                if isinstance(body.get(k), int):
                    body[k] = int(time.time() * 1000)
            seq = store.append(body)
            await srv.broadcast(pages, board, page, dict(body, seq=seq, ts=int(time.time() * 1000)))
            await srv.push_margin(app, store)
        else:
            await srv.broadcast(pages, board, page, ev)
    print("played", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("board")
    ap.add_argument("page")
    ap.add_argument("--speed", type=float, default=8.0)
    ap.add_argument("--gap-max", type=float, default=5.0)
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--until-seq", type=int)
    ap.add_argument("--pages", default=str(srv.PAGES))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    src = Path(a.pages) / a.board
    items = timeline(src / f"{a.page}.jsonl", src / f"{a.page}.capture.lines")
    print(len(items), "items,", sum(1 for x in items if x[1] == "server"), "tickers and holds")
    if a.dry_run:
        return
    app = srv.make_app(pages_root=Path(tempfile.mkdtemp(prefix="replay-pages-")), recogniser={}, autostart=False)

    async def begin(app_):
        app_["player"] = asyncio.create_task(play(app_, a.board, a.page, items, speed=a.speed, gap_max=a.gap_max, until=a.until_seq))
    app.on_startup.append(begin)
    web.run_app(app, host="127.0.0.1", port=a.port, print=None)


if __name__ == "__main__":
    main()
