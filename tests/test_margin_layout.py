"""The margin's layout in headless Chrome (client/probe/margin-check.html): the resize handle stays on the margin's edge,
its bar in the middle, however many rows scroll past, never scrolling away with the rows; only the grip
drags, beside the rows' scroll bar and never over it. Marked
`browser`: it needs the Windows Chrome that ./stevinctl shot uses."""

import html
import json
import subprocess
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from browser_check import CHROME_ARGS, need_chrome
PROBE = ROOT / "client" / "probe" / "margin-check.html"
pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results():
    need_chrome()

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("0.0.0.0", 0), partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://localhost:{srv.server_address[1]}/client/probe/margin-check.html"
        # WSL forwards a new port to Windows a moment after it opens: until then Chrome shows its own error page
        for attempt in range(6):
            dom = subprocess.run([*CHROME_ARGS, "--window-size=1200,800",
                                  "--virtual-time-budget=8000", "--dump-dom", url], capture_output=True, text=True, timeout=60).stdout
            title = html.unescape(dom.split("<title>", 1)[1].split("</title>", 1)[0]) if "<title>" in dom else ""
            if title.startswith("{"):
                return json.loads(title)
            time.sleep(0.5)
    finally:
        srv.shutdown()
    raise AssertionError(f"the check page did not report: {dom[-500:]}")


NAMES = [n for hand in ("right", "left") for n in (f"the_rows_overfill_the_margin_{hand}_hand",
                                                   f"the_handle_is_the_grip_at_the_top_{hand}_hand",
                                                   f"the_grip_leaves_the_scroll_bar_free_{hand}_hand",
                                                   f"the_handle_stays_centred_when_the_rows_scroll_{hand}_hand")]


@pytest.mark.parametrize("name", NAMES)
def test_margin_layout(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
