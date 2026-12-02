#!/usr/bin/env -S uv run python
"""Hands on a live page for a film: a real Chrome on this machine, driven by trusted input
over the DevTools protocol, so the page's own pen, lasso and buttons do the work and `client/capture.js` sees it as a person's.

  demo-drive.py start <url>             Chrome headless on port 9333, the page open; stays up after this exits
  demo-drive.py stop
  demo-drive.py ink <file.json>         strokes [{points: [[x, y, pressure, _, _, ms], …], gap}] as a pen; `gap` ms before each
  demo-drive.py lasso <file.json>       a polygon [[x, y], …] drawn with the lasso tool
  demo-drive.py tap <css selector>      the element's middle, moved to and clicked
  demo-drive.py key <k>                 a key, as a person presses it (l the lasso, p the pen)
  demo-drive.py type <text>             text into what has the focus
  demo-drive.py eval <js>               the value of an expression in the page
  demo-drive.py shot <file.png>
  demo-drive.py shots <dir> [seconds]   a screenshot every so often until stopped: the record to compare a replay with

--dry-run says what it would do. Page coordinates are the page's own, drawn at its default view."""
import argparse
import asyncio
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import aiohttp

PORT = 9333


def target() -> str:
    pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
    return next(p["webSocketDebuggerUrl"] for p in pages if p.get("type") == "page")


class Cdp:
    async def __aenter__(self):
        self.s = aiohttp.ClientSession()
        self.ws = await self.s.ws_connect(target(), max_msg_size=0)
        self.n = 0
        return self

    async def __aexit__(self, *a):
        await self.ws.close()
        await self.s.close()

    async def call(self, method: str, **params):
        self.n += 1
        await self.ws.send_json({"id": self.n, "method": method, "params": params})
        while True:
            m = json.loads((await self.ws.receive()).data)
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m.get("result") or {}

    async def mouse(self, kind: str, x: float, y: float, *, pen=False, pressure=0.5, buttons=1):
        await self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left" if kind != "mouseMoved" or buttons else "none",
                        buttons=buttons, clickCount=1 if kind != "mouseMoved" else 0, force=pressure, pointerType="pen" if pen else "mouse")

    async def value(self, js: str):
        r = await self.call("Runtime.evaluate", expression=js, returnByValue=True, awaitPromise=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(r["exceptionDetails"].get("text"))
        return (r.get("result") or {}).get("value")

    async def origin(self) -> list:
        """Where the page's (0, 0) is in the window: the ink's own canvas, right of the margin, at the default view."""
        return await self.value("(() => { const b = [...document.querySelectorAll('canvas')].sort((p, q) => "
                                "q.getBoundingClientRect().width - p.getBoundingClientRect().width)[0].getBoundingClientRect(); return [b.x, b.y]; })()")

    async def stroke(self, points: list, *, pen=True, gap_ms=0.0):
        """One stroke at the pace it was written: each point's own offset in ms (the sixth column), pressure the third."""
        await asyncio.sleep(gap_ms / 1000)
        x0, y0 = points[0][0], points[0][1]
        await self.mouse("mouseMoved", x0, y0, pen=pen, buttons=0)
        await self.mouse("mousePressed", x0, y0, pen=pen, pressure=points[0][2] if len(points[0]) > 2 else 0.5)
        t0, began = (points[0][5] if len(points[0]) > 5 else 0), time.monotonic()
        for i, p in enumerate(points[1:]):
            due = ((p[5] - t0) / 1000) if len(p) > 5 else i * 0.012
            if (w := due - (time.monotonic() - began)) > 0:
                await asyncio.sleep(w)
            await self.mouse("mouseMoved", p[0], p[1], pen=pen, pressure=p[2] if len(p) > 2 else 0.5)
        await self.mouse("mouseReleased", points[-1][0], points[-1][1], pen=pen, buttons=0)


def chrome() -> str:
    for c in ("google-chrome", "google-chrome-stable", "chromium"):
        if shutil.which(c):
            return c
    sys.exit("no Chrome on the PATH")


async def main(a) -> None:
    if a.cmd == "start":
        d = tempfile.mkdtemp(prefix="demo-chrome-")
        subprocess.Popen([chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1600,1000", f"--remote-debugging-port={PORT}",
                          f"--user-data-dir={d}", "--no-first-run", a.arg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(60):
            try:
                target()
                print("up:", a.arg)
                return
            except Exception:  # noqa: BLE001  (not yet)
                time.sleep(0.5)
        sys.exit("Chrome did not come up")
    async with Cdp() as c:
        if a.cmd == "stop":
            await c.ws.send_json({"id": 1, "method": "Browser.close"})
        elif a.cmd == "ink":
            strokes = json.loads(Path(a.arg).read_text())
            ox, oy = await c.origin()
            for i, s in enumerate(strokes):
                await c.stroke([[p[0] + ox, p[1] + oy, *p[2:]] for p in s["points"]], gap_ms=s.get("gap", 0))
                if i % 20 == 0:
                    print(i, len(strokes), flush=True)
        elif a.cmd == "lasso":
            poly = json.loads(Path(a.arg).read_text())
            ox, oy = await c.origin()
            await c.stroke([[p[0] + ox, p[1] + oy, 0.5] for p in poly], pen=False)
        elif a.cmd == "tap":
            # `text:Sign`: the smallest visible element that says it, a button first; else a CSS selector
            find = (f"document.querySelector({json.dumps(a.arg)})" if not a.arg.startswith("text:") else
                    "(() => { const w = " + json.dumps(a.arg[5:].lower()) + "; const seen = (e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 "
                    "&& !e.disabled; }; const all = [...document.querySelectorAll('button, [role=button], a')].filter(seen); "
                    "return all.find((e) => e.textContent.trim().toLowerCase() === w) || all.find((e) => e.textContent.trim().toLowerCase().startsWith(w)) "
                    "|| [...document.querySelectorAll('body *')].filter(seen).filter((e) => e.textContent.toLowerCase().includes(w))"
                    ".sort((p, q) => p.textContent.length - q.textContent.length)[0]; })()")
            r = await c.value(f"(async () => {{ const e = {find}; if (!e) return null; e.scrollIntoView({{block: 'center'}}); "
                              "await new Promise((go) => setTimeout(go, 500)); const b = e.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()")
            if not r:
                sys.exit(f"nothing matches {a.arg}")
            await c.mouse("mouseMoved", r[0], r[1], buttons=0)
            await asyncio.sleep(0.25)
            await c.mouse("mousePressed", r[0], r[1])
            await c.mouse("mouseReleased", r[0], r[1], buttons=0)
            print("tapped", a.arg, r)
        elif a.cmd == "key":
            await c.call("Input.dispatchKeyEvent", type="keyDown", key=a.arg, code=a.arg, windowsVirtualKeyCode=27 if a.arg == "Escape" else 0,
                         **({"text": a.arg} if len(a.arg) == 1 else {}))
            await c.call("Input.dispatchKeyEvent", type="keyUp", key=a.arg)
        elif a.cmd == "type":
            await c.call("Input.insertText", text=a.arg)
        elif a.cmd == "eval":
            print(json.dumps(await c.value(a.arg), ensure_ascii=False))
        elif a.cmd == "shot":
            Path(a.arg).write_bytes(base64.b64decode((await c.call("Page.captureScreenshot", format="png"))["data"]))
        elif a.cmd == "shots":
            d = Path(a.arg)
            d.mkdir(parents=True, exist_ok=True)
            while True:
                (d / f"{int(time.time())}.jpg").write_bytes(base64.b64decode((await c.call("Page.captureScreenshot", format="jpeg", quality=70))["data"]))
                await asyncio.sleep(a.every)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["start", "stop", "ink", "lasso", "tap", "key", "type", "eval", "shot", "shots"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("every", nargs="?", type=float, default=30.0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.dry_run:
        print(args)
    else:
        asyncio.run(main(args))
