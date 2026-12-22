"""The real page against the real workspace server, driven by input events: the server runs here on an empty
pages directory with no recogniser, Windows Chrome loads `/?board=t&page=1&drive=<name>`, and client/probe/drive-<name>.js
presses, drags and types on the page, then reports in the title. Marked `browser`."""

import asyncio
import html
import itertools
import json
import socket
import subprocess
import threading
import time
import urllib.request

import pytest
from aiohttp import web

from browser_check import CHROME_ARGS, need_chrome
from server.app import make_app

DRIVER_TOKEN = "browser-suite-drivers-token"    # the probes' sockets pose as the page's driver with it (client/probe/drive.js)

pytestmark = pytest.mark.browser


HEARD = []                                  # what the fake speech endpoint was sent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        return s.getsockname()[1]


async def fake_transcriptions(request):
    form = await request.post()
    HEARD.append(len(form["file"].file.read()))
    return web.json_response({"text": " for all n in N, is n squared plus n even?"})


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    need_chrome()
    pages = tmp_path_factory.mktemp("pages")
    port, asr_port = free_port(), free_port()
    loop = asyncio.new_event_loop()
    asr = web.Application()
    asr.router.add_post("/v1/audio/transcriptions", fake_transcriptions)
    asr_runner = web.AppRunner(asr)
    loop.run_until_complete(asr_runner.setup())
    loop.run_until_complete(web.TCPSite(asr_runner, "127.0.0.1", asr_port).start())
    app = make_app(pages_root=pages, recogniser={}, speech_cfg={"url": f"http://127.0.0.1:{asr_port}/v1", "model": "fake-whisper"},
                   agent_token=DRIVER_TOKEN)
    # a hosted installation whose operator set a notice of their own (R-117)
    notice = tmp_path_factory.mktemp("site") / "notice.html"
    notice.write_text("<strong>All data</strong> you put in is visible to the test operator, who <strong>will</strong> use it.")
    app["instance"] = {**app["instance"], "notice": str(notice), "public_origin": "https://front.example"}
    # a fake metering proxy for the hold: it answers the hold report and takes release and budget
    from server import spending as sp
    hold = {"held": None, "daily": 30.0}

    async def report(_r):
        return web.json_response({"held": hold["held"], "daily_usd": hold["daily"], "spent_today": 4.0, "since_checkpoint": 0.0,
                                  "hold": True, "hold_percent": 10.0, "left_today": 26.0, "left_before_hold": 3.0})

    async def verb(r):
        v = r.match_info["verb"]
        if v == "release":
            hold["held"] = None
        if v == "budget_usd":
            hold["daily"] = float((await r.json())["budget_usd"])
        return web.json_response({"ok": True})
    proxy = web.Application()
    proxy.router.add_get("/api/apps/agents/hold", report)
    proxy.router.add_post("/api/apps/agents/{verb}", verb)
    proxy_port = free_port()
    proxy_runner = web.AppRunner(proxy)
    loop.run_until_complete(proxy_runner.setup())
    loop.run_until_complete(web.TCPSite(proxy_runner, "127.0.0.1", proxy_port).start())
    token = pages / "admin-token"
    token.write_text("t")
    app["spend_proxy"] = sp.Proxy({"admin_url": f"http://127.0.0.1:{proxy_port}", "admin_token_file": str(token), "application": "agents"})
    app["checkpoints"] = sp.Checkpoints(app["spend_proxy"])

    class NoGateway:                           # a page's paper by URL: nothing leaves this test, and the fetch fails
        def fetch_url(self, url):
            return {"status": 404, "error": "not found"}

        def paper(self, *a):
            return {"status": 404, "error": "not found"}

        def fetch_page(self, url, timeout=0):      # a page's source (R-289)
            return {"status": 404, "error": "not found"}

        def repo(self, *a, **k):
            return {"status": 404, "error": "not found"}
    app["papers_io"]["egress"] = NoGateway()
    # a stevin-mcp that answers its open /info, on a port of its own: the gear's MCP section shows it running (R-263)
    info = web.Application()
    info.router.add_get("/info", lambda _r: web.json_response({"name": "stevin-mcp"}))
    mcp_port = free_port()
    info_runner = web.AppRunner(info)
    loop.run_until_complete(info_runner.setup())
    loop.run_until_complete(web.TCPSite(info_runner, "127.0.0.1", mcp_port).start())
    (pages / "mcp.token").write_text("t\n")
    app["config"] = {**app["config"], "mcp": {"port": mcp_port, "token_file": str(pages / "mcp.token")}}
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port).start())
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    yield port
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)


CALLS = itertools.count()


def drive(port: int, name: str, page, board: str = "t") -> dict:
    """The page `<board>/<page>-<call>-<attempt>` driven by drive-<name>.js; with no page, the welcome page. A fresh page
    for every call and every attempt, so that a test run again against the same server (`--repeat`) starts on an empty
    page. A `page` that is called makes the page of a call's attempt and gives its name (a page the server must write
    first, such as a tutor page)."""
    dom = ""
    call = next(CALLS)
    for attempt in range(6):     # WSL forwards a new port to Windows a moment after it opens
        at = page(f"{call}-{attempt}") if callable(page) else f"{page}-{call}-{attempt}"
        url = (f"http://localhost:{port}/?board={board}&page={at}&drive={name}&driverToken={DRIVER_TOKEN}" if page
               else f"http://localhost:{port}/?drive={name}")
        dom = subprocess.run([*CHROME_ARGS, "--window-size=1600,1000",
                              "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",      # a microphone that beeps
                              # the budget is virtual time, from the page's start to the driver's report: the longest
                              # drivers use 10 to 18 s of it on a fast machine, so a slow runner needs room; once the
                              # report is in, Chrome runs out the rest at no cost (the file takes as long with 20 s as 60)
                              "--virtual-time-budget=60000", "--dump-dom", url], capture_output=True, text=True, timeout=180).stdout
        title = html.unescape(dom.split("<title>", 1)[1].split("</title>", 1)[0]) if "<title>" in dom else ""
        if title.startswith("{"):
            return json.loads(title)
        time.sleep(0.5)
    raise AssertionError(f"the driver did not report within its budget of virtual time: {dom[-500:]}")


def test_keyboard_and_mouse(server):
    r = drive(server, "keyboard-mouse", "1")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 10, r


def test_a_tutor_page_s_lesson_and_the_chair_beside_it(server):
    """R-283, R-284: the lesson in the margin as the syllabus's sections, and the Chair's own conversation beside it."""
    def tutor_page(attempt):
        req = urllib.request.Request(f"http://127.0.0.1:{server}/api/boards/lesson/pages", method="POST",
                                     data=json.dumps({"kind": "tutor", "subject": "groups"}).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())["page"]
    r = drive(server, "tutor-lesson", tutor_page, board="lesson")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 6, r


def test_the_shape_tools_and_the_rectangular_lasso(server):
    r = drive(server, "shape-tools", "11")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 10, r


def test_the_text_tool(server):
    r = drive(server, "text", "2")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 15, r


def test_typeset_objects_erased_read_and_edited(server):
    r = drive(server, "edit", "3")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 14, r


def test_a_formula_copied_from_the_margin_and_the_chair(server):
    r = drive(server, "copy", "34")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 11, r


def test_the_chairs_panel(server):
    r = drive(server, "chair", "4")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 6, r


def test_voice(server):
    r = drive(server, "voice", "5")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 8, r
    # a WAV with samples reached the endpoint. Not its length: under headless Chrome's virtual time the 1.5 s hold passes in
    # far less real time, so the fake microphone records a few tens of milliseconds
    assert HEARD and all(n > 44 for n in HEARD)


def test_the_consent_panel(server):
    r = drive(server, "consent", "6")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 4, r


@pytest.fixture(scope="module")
def speechless(tmp_path_factory):
    """A server whose model service offers no speech model: setup wrote `[speech] unavailable` (server/install.py)."""
    need_chrome()
    port = free_port()
    loop = asyncio.new_event_loop()
    app = make_app(pages_root=tmp_path_factory.mktemp("pages"), recogniser={}, agent_token=DRIVER_TOKEN,
                   speech_cfg={"url": "http://127.0.0.1:1/v1", "model": "openai/gpt-transcribe", "via_proxy": True,
                               "controlled": False,
                               "unavailable": "the speech model is unavailable at anthropic (it has no speech recognition)"})
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port).start())
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    yield port
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)


@pytest.fixture(scope="module")
def released(tmp_path_factory):
    """A server whose daily check found 2027.01-rc1, for an installation at 2026.12-rc1 (R-268)."""
    from server import releases
    need_chrome()
    port = free_port()
    loop = asyncio.new_event_loop()
    app = make_app(pages_root=tmp_path_factory.mktemp("pages"), recogniser={}, agent_token=DRIVER_TOKEN)
    root = tmp_path_factory.mktemp("root")
    (root / "pyproject.toml").write_text('[project]\nversion = "2026.12rc1"\n')
    app["git_root"], app["run_dir"], app["wsl"] = root, tmp_path_factory.mktemp("run"), False
    releases.write_state(app["run_dir"], {"at": 1.0, "releases": [
        {"tag_name": "2027.01-rc1", "draft": False, "prerelease": True, "html_url": "https://github.com/o/s/releases/tag/2027.01-rc1"}]})
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port).start())
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    yield port
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)


@pytest.fixture(scope="module")
def asking():
    """A server with a stand-in for a paired device's request (R-231): POST /test/ask {components} is what the door
    records when a device turns a component on; a real device needs the door's network and certificate."""
    import tempfile
    need_chrome()
    port = free_port()
    loop = asyncio.new_event_loop()
    app = make_app(pages_root=__import__("pathlib").Path(tempfile.mkdtemp()), recogniser={}, agent_token=DRIVER_TOKEN)

    async def ask(request):
        request.app["consent_pending"][:] = [{"components": (await request.json())["components"], "device": "d1", "at": time.time()}]
        return web.json_response({"ok": True})
    app.router.add_post("/test/ask", ask)
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port).start())
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    yield port
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)


def test_an_open_page_follows_a_consent_asked_for_on_a_device(asking):
    r = drive(asking, "consent-ask", "1")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 5, r


def test_the_updated_notice_names_the_release(server):
    r = drive(server, "updated", "1")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 3, r


def test_the_notice_of_a_later_release(released):
    r = drive(released, "release", "1")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 4, r


def test_talk_is_greyed_when_the_model_service_has_no_speech_model(speechless):
    r = drive(speechless, "speech-off", "1")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 2, r


def test_the_gear_s_providers(server, monkeypatch):
    """The Models tab's Providers: a scan's and a learned exclusion with their reasons, the check-mark, and Probe again."""
    from agents import provider_scan
    from server import providers as P

    async def passes(model, provider, kind, n, *, root, who, say):
        for _ in range(n):
            came = P.probed(model, provider, kind, "answered", n, root=root, who=who)
        return came
    monkeypatch.setattr(provider_scan, "ask_probe", passes)
    root = P.ROOT                                   # this test's own list (tests/conftest.py)
    (root / "config").mkdir(exist_ok=True)
    P.write_scan({"lab/open-27b": {"scanned": "2020-01-01", "probes": ["T1"], "providers": {
        "fineco": {"text": {"verdict": "passed", "asked": 9, "answered": 9}, "image": {"verdict": "passed", "asked": 3, "answered": 3}},
        "scanbad": {"text": {"verdict": "excluded", "why": "runaway 5 of 9", "asked": 9, "answered": 4}},
        "muteco": {"image": {"verdict": "excluded", "why": "silent 3 of 3", "asked": 3, "answered": 0}}}}}, root)
    for _ in range(2):
        P.failed("lab/open-27b", "LearnedCo", "text", "an empty reply", root=root)
    for _ in range(2):                              # a probe of a provider a scan left out, failed
        P.probed("lab/open-27b", "muteco", "image", "silent", 9, root=root)
    r = drive(server, "providers", "32")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 5, r
    assert P.ignored("lab/open-27b", "text", root) == ["learnedco"]
    assert [json.loads(l)["what"] for l in P.log_file(root).read_text().splitlines()][-1] == "probe passed"


def test_the_hold_bar_and_the_spending_settings(server, monkeypatch, tmp_path):
    monkeypatch.setenv("SPENDING_FILE", str(tmp_path / "spending.toml"))
    r = drive(server, "hold", "7")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 6, r


def test_copy_to_another_page_and_the_verbs_line_one_height(server):
    """Copy to… lists the board's other pages and copies the row there, on a research row and a row the tutor wrote;
    every button of the verbs line is as tall as Copy to…, at the margin's width and narrow."""
    r = drive(server, "copy-to", "41")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 6, r


def test_margin_edits_undone_and_outputs_outdated(server):
    r = drive(server, "margin-undo", "9")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 6, r


def test_the_rows_handle_and_bin_on_opposite_edges(server):
    """A drag begun beside the handle never lands on the bin and forgets the row."""
    r = drive(server, "row-handle", "19")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 7, r


def test_ink_under_the_pointer_in_either_hand(server):
    """The writing hand's switch moves the paper without resizing it; ink and the wheel's zoom follow the pointer."""
    r = drive(server, "hand", "26")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) == 6, r


def test_a_tap_on_a_region_brings_its_rows_into_view(server):
    """Nothing opens on the paper: the region's first row at the margin's top, every row of it flickering; a figure's program on its row."""
    r = drive(server, "region-tap", "23")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 7, r


def test_the_warning_signs_log_link(server):
    r = drive(server, "fault-link", "12")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 4, r


def test_the_shorter_status_strip(server):
    r = drive(server, "strip", "10")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 8, r


def test_the_empty_margin_says_how_to_start(server):
    r = drive(server, "start", "13")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 6, r


def test_the_welcome_page(server):
    r = drive(server, "welcome", None)
    assert all(v is None for v in r.values()), r


def test_the_papers_panel(server):
    r = drive(server, "papers", "14")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 7, r


def test_a_source_proposed_tapped_and_listed(server):
    r = drive(server, "sources", "15")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 7, r


def test_the_tutor_button_opens_a_tutor_page(server):
    r = drive(server, "tutor", "16")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 6, r


def test_the_report_button_shows_its_wait(server):
    r = drive(server, "report", "15")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 4, r


def test_the_export_button_saves_the_archive_or_says_why(server):
    """The Export link shows its wait, and a failure such as a 500 is said, never silent."""
    r = drive(server, "export", "33")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 4, r


def test_the_history_and_a_reviewed_change(server):
    """Commit with a tag; a clash, the pending page, Prove held; Revise, the page
    read-only, Cancel keeping the change; Sign in the review and Accept."""
    r = drive(server, "history", "21")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 5, r


def test_the_toolbar_on_one_row_and_the_gear_in_tabs(server):
    r = drive(server, "toolbar", "14")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 8, r


def test_the_models_on_the_toolbar(server):
    r = drive(server, "models", "31")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 8, r


def test_insert_space_moves_a_region_with_its_ink(server):
    """A line in a loop's margin, above its ink, moves the ink and its region together."""
    r = drive(server, "insert-space", "25")
    failed = {k: v for k, v in r.items() if v is not None}
    assert not failed, failed
    assert len(r) >= 5, r
