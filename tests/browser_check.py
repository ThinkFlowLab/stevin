"""Run a check page of client/probe/ in headless Chrome (`CHROME`: the Windows one under WSL, else one on the PATH), and
read its result. The laptop has no
Node, so client modules are checked in the page's own engine. A check page reports a JSON object as its title:
{check: null | "why it failed", ...}. `files` are copied beside client/ and served from the same origin."""

import html
import json
import os
import shutil
import subprocess
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WINDOWS_CHROME = Path("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe")


def find_chrome() -> Path:
    """The Chrome the browser suite drives: $STEVIN_CHROME, the Windows one under WSL (what ./stevinctl shot uses), or a Chrome or
    Chromium on the PATH. A path that does not exist when none is found, so a test skips."""
    if os.environ.get("STEVIN_CHROME"):
        return Path(os.environ["STEVIN_CHROME"])
    if WINDOWS_CHROME.exists():
        return WINDOWS_CHROME
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if found := shutil.which(name):
            return Path(found)
    return WINDOWS_CHROME


CHROME = find_chrome()
# The words every run of it starts with. $STEVIN_CHROME_NO_SANDBOX=1 (CI's runners) turns Chrome's own sandbox off: a
# runner of our own is confined by bwrap, inside which that sandbox cannot start, and the pages are this repository's own.
CHROME_ARGS = [str(CHROME), "--headless=new", "--disable-gpu",
               *(["--no-sandbox"] if os.environ.get("STEVIN_CHROME_NO_SANDBOX") == "1" else [])]
SKIP = f"no Chrome on this machine ({os.uname().nodename}): neither {WINDOWS_CHROME} nor google-chrome or chromium on the PATH"


def need_chrome() -> None:
    """Skip when this machine has no Chrome; fail when $STEVIN_CHROME names one that is not there, since a run that
    named its Chrome (CI's) meant to test, and a suite of skips would read as a pass."""
    if CHROME.exists():
        return
    if os.environ.get("STEVIN_CHROME"):
        pytest.fail(f"STEVIN_CHROME names {CHROME}, which does not exist")
    pytest.skip(SKIP)


def check_names(page: str) -> list[str]:
    """The names of the `check('…', …)` lines of a check page, so each is a test of its own."""
    return [l.strip().split("check('", 1)[1].split("'", 1)[0] for l in (ROOT / "client" / "probe" / page).read_text().splitlines()
            if l.strip().removeprefix("await ").startswith("check('")]


def run_check_page(tmp: Path, page: str, query: str = "", files: dict | None = None) -> dict:
    need_chrome()
    shutil.copytree(ROOT / "client", tmp / "client")
    for name, src in (files or {}).items():
        shutil.copy(src, tmp / name)

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("0.0.0.0", 0), partial(Quiet, directory=str(tmp)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    dom = ""
    try:
        url = f"http://localhost:{srv.server_address[1]}/client/probe/{page}{'?' + query if query else ''}"
        # WSL forwards a new port to Windows a moment after it opens: until then Chrome shows its own error page
        for _ in range(6):
            dom = subprocess.run([*CHROME_ARGS, "--virtual-time-budget=8000", "--dump-dom", url],
                                 capture_output=True, text=True, timeout=60).stdout
            title = html.unescape(dom.split("<title>", 1)[1].split("</title>", 1)[0]) if "<title>" in dom else ""
            if title.startswith("{"):
                return json.loads(title)
            time.sleep(0.5)
    finally:
        srv.shutdown()
    raise AssertionError(f"the check page did not report: {dom[-500:]}")
