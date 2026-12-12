"""What a page's log does not hold, kept for a page's film: the messages the server sends that are never logged
(`ticker`, `hold`, `closed`) and what happens only in a browser (`client/capture.js`: the pen and the pointer, taps,
what is open). Everything else a replay needs is the page's log and a run of the same fold, which is why the
`margin` messages are not kept. One file beside the page's log, `<page>.capture.lines`; switched per page by a file
`<page>.capture.on` (`./stevinctl capture on|off`). Off, nothing here runs. It never touches the log, the fold or a mark."""

from __future__ import annotations

import json
import time
from pathlib import Path

from server.paths import inside


def marker(pages_root: Path, board: str, page: str) -> Path:
    return inside(pages_root, board, f"{page}.capture.on")


def path(pages_root: Path, board: str, page: str) -> Path:
    return inside(pages_root, board, f"{page}.capture.lines")


def is_on(pages_root: Path, board: str, page: str) -> bool:
    return bool(pages_root) and marker(pages_root, board, page).exists()


def switch(pages_root: Path, board: str, page: str, on: bool, manifest: dict | None = None) -> None:
    m = marker(pages_root, board, page)
    if on:
        m.parent.mkdir(parents=True, exist_ok=True)
        m.write_text("")
    if manifest is not None:
        note(pages_root, board, page, "manifest", manifest, force=True)
    if not on:
        m.unlink(missing_ok=True)


def note(pages_root: Path, board: str, page: str, kind: str, body: dict, *, force: bool = False) -> None:
    if not force and not is_on(pages_root, board, page):
        return
    line = json.dumps({"ts": int(time.time() * 1000), "kind": kind, "body": body}, separators=(",", ":"), ensure_ascii=False)
    with path(pages_root, board, page).open("a") as f:
        f.write(line + "\n")


def unlogged(ev: dict) -> bool:
    """A message to the page's sockets that no log holds and no fold can give back."""
    return "seq" not in ev or ev.get("type") in ("ticker", "hold", "closed")


def manifest(root: Path) -> dict:
    """What a replay must rebuild: the commit whose client and fold drew the page, whether the tree was clean, the models."""
    import subprocess
    from server.config import load_config, model_defaults
    run = lambda *a: subprocess.run(a, cwd=root, capture_output=True, text=True).stdout.strip()
    agents = load_config().get("agents") or {}
    return {"commit": run("git", "rev-parse", "HEAD"), "dirty": run("git", "status", "--porcelain", "--", "client", "server", "agents", "kernel"),
            "defaults": model_defaults(agents), "efforts": agents.get("efforts") or {}}


def main(argv: list[str]) -> int:
    """./stevinctl capture on|off|status <board> <page>"""
    from server.config import ROOT
    if len(argv) != 3 or argv[0] not in ("on", "off", "status"):
        print("./stevinctl capture on|off|status <board> <page>")
        return 2
    verb, board, page = argv
    root = ROOT / "server" / "pages"
    if verb != "status":
        switch(root, board, page, verb == "on", {"at": verb, **manifest(ROOT)})
    p = path(root, board, page)
    print(f"{board}/{page}: capture {'on' if is_on(root, board, page) else 'off'}, {p.stat().st_size if p.exists() else 0} bytes in {p}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
