"""client/shapes.js, straighten and shapes, checked in headless Chrome: the laptop has no Node, and the
geometry must be the one the page runs. Marked `browser`: it needs the Windows Chrome that ./stevinctl shot uses. The checks
live in client/probe/shapes-check.html; this serves client/ and the recorded handwriting and reads the page's title."""

import html
import json
import shutil
import subprocess
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from browser_check import CHROME_ARGS, need_chrome
HAND = ROOT / "tests" / "fixtures" / "ink" / "handwriting-sum-free-16.json"
SQUARES = ROOT / "tests" / "fixtures" / "ink" / "squares-sum-free-16.json"
pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    need_chrome()
    root = tmp_path_factory.mktemp("web")
    shutil.copytree(ROOT / "client", root / "client")
    shutil.copy(HAND, root / "hand.json")
    shutil.copy(SQUARES, root / "squares.json")

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("0.0.0.0", 0), partial(Quiet, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://localhost:{srv.server_address[1]}/client/probe/shapes-check.html?hand=/hand.json&squares=/squares.json"
        # WSL forwards a new port to Windows a moment after it opens: until then Chrome shows its own error page
        for attempt in range(6):
            dom = subprocess.run([*CHROME_ARGS, "--virtual-time-budget=8000", "--dump-dom", url],
                                 capture_output=True, text=True, timeout=60).stdout
            title = html.unescape(dom.split("<title>", 1)[1].split("</title>", 1)[0]) if "<title>" in dom else ""
            if title.startswith("{"):
                return json.loads(title)
            time.sleep(0.5)
    finally:
        srv.shutdown()
    raise AssertionError(f"the check page did not report: {dom[-500:]}")


NAMES = [l.strip().split("check('", 1)[1].split("'", 1)[0] for l in (ROOT / "client" / "probe" / "shapes-check.html").read_text().splitlines()
         if l.strip().startswith("check('")]


@pytest.mark.parametrize("name", NAMES)
def test_shapes(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]


def test_handwriting_is_no_shape(results):
    """None of the recorded handwritten questions is a shape, whether written at zoom 1 or 2: a letter held at
    its end must stay a letter."""
    r = results["handwriting_at_px_1"]
    assert r["strokes"] > 300
    # at zoom 1, at most 1.5 %: three of 314 distinct strokes, parentheses as arcs (the first count, "five of 473",
    # held strokes twice where two rows shared them); they snap only when the pen is held still at their end
    assert r["fits"] <= 0.015 * r["strokes"], r
    r2 = results["handwriting_at_px_0.77"]                    # at zoom 1.3, the most the author wrote at (median 0.7)
    assert r2["fits"] <= 0.03 * r2["strokes"], r2


def test_handwriting_scratches_out_nothing(results):
    """No handwritten stroke of the recorded questions, with its real neighbours, would erase one of them if written with
    scratch-out on (client/scratch.js): a scribble erases only ink lying mostly inside it."""
    for px in ("1", "0.77"):
        r = results[f"scratch_at_px_{px}"]
        assert r["erasing"] == 0, r
