"""Switching between users' links in one browser: the front's real Caddyfile in a real Caddy, two real workspace servers
behind it, and headless Chrome driven over its DevTools protocol: one user's own link and a page, a colleague's link in
another tab, then back to the first tab and link. Every tab must stay on its own installation: no request of one
person's board may reach the other person's server, and nothing may fail.

Caddy is the release hosted/caddy-install.sh pins, fetched by scripts/caddy-local.sh. Marked `browser`; skipped without
Chrome or without network for Caddy's first fetch."""

import asyncio
import importlib.util
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web

from browser_check import CHROME_ARGS, need_chrome
from server.app import make_app

pytestmark = pytest.mark.browser
ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("front", ROOT / "hosted" / "front.py")
front = importlib.util.module_from_spec(spec)
spec.loader.exec_module(front)

TA, TB = "A" * 43, "B" * 43


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def caddy_binary() -> str:
    r = subprocess.run([str(ROOT / "scripts" / "caddy-local.sh")], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        pytest.skip(f"no local Caddy: {r.stderr.strip()[-200:]}")
    return r.stdout.strip().splitlines()[-1]


def local_caddyfile(cfg: dict, tmp: Path) -> str:
    """The front's Caddyfile as front.py writes it, with the two paths only the front has moved into `tmp`."""
    text = front.caddyfile(cfg)
    text = text.replace(f"admin unix/{front.ADMIN_SOCKET}|0600", f"admin unix/{tmp}/admin.sock|0600")
    return text.replace("/var/log/caddy/stevin.log", str(tmp / "stevin.log"))


@pytest.fixture(scope="module")
def front_and_servers(tmp_path_factory):
    need_chrome()
    caddy = caddy_binary()
    tmp = tmp_path_factory.mktemp("front")
    seen = {"a": [], "b": []}                      # (path, board, status) of every request each server answered
    loop = asyncio.new_event_loop()
    ports = {}
    runners = []
    for name in ("a", "b"):
        app = make_app(pages_root=tmp_path_factory.mktemp(f"pages-{name}"), recogniser={})

        @web.middleware
        async def record(request, handler, name=name):
            try:
                resp = await handler(request)
            except web.HTTPException as e:
                seen[name].append((request.path, request.query.get("board") or request.match_info.get("board"), e.status))
                raise
            board = request.query.get("board") or request.match_info.get("board")
            seen[name].append((request.path, board, resp.status))
            return resp
        app.middlewares.insert(0, record)
        ports[name] = free_port()
        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        loop.run_until_complete(web.TCPSite(runner, "127.0.0.1", ports[name]).start())
        runners.append(runner)
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    fport = free_port()
    cfg = {"front": {"host": f"http://localhost:{fport}", "worker": "127.0.0.1"},
           "users": {"a": {"token": TA, "port": ports["a"]}, "b": {"token": TB, "port": ports["b"]}}}
    (tmp / "Caddyfile").write_text(local_caddyfile(cfg, tmp))
    env = {**os.environ, "HOME": str(tmp), "XDG_DATA_HOME": str(tmp / "data"), "XDG_CONFIG_HOME": str(tmp / "config")}
    proc = subprocess.Popen([caddy, "run", "--adapter", "caddyfile", "--config", str(tmp / "Caddyfile")], env=env,
                            stdout=subprocess.DEVNULL, stderr=open(tmp / "caddy.err", "w"))
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", fport), 0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise AssertionError((tmp / "caddy.err").read_text()[-1000:])
    yield f"http://localhost:{fport}", seen
    proc.terminate()
    proc.wait(10)
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)


class Chrome:
    """Headless Chrome with its DevTools protocol: tabs, navigation and an expression's value, nothing more."""

    def __init__(self, profile: Path):
        self.proc = subprocess.Popen([*CHROME_ARGS, "--remote-debugging-port=0",
                                      f"--user-data-dir={profile}", "--no-first-run", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 60      # Chrome writes it once it listens: a second here, longer on a busy runner
        while not (port_file.exists() and port_file.read_text().strip()):
            if self.proc.poll() is not None:
                raise AssertionError(f"Chrome exited with {self.proc.returncode} before it wrote {port_file.name}")
            if time.monotonic() > deadline:
                self.proc.kill()
                raise AssertionError(f"Chrome did not write {port_file.name} within 60 s")
            time.sleep(0.05)
        self.port = int(port_file.read_text().split()[0])
        self.n = 0

    async def tab(self, session, url: str):
        async with session.put(f"http://127.0.0.1:{self.port}/json/new?about:blank") as r:
            info = await r.json()
        ws = await session.ws_connect(info["webSocketDebuggerUrl"], max_msg_size=0)
        await self.call(ws, "Page.enable")
        await self.go(ws, url)
        return ws

    async def call(self, ws, method: str, **params):
        self.n += 1
        await ws.send_json({"id": self.n, "method": method, "params": params})
        while True:
            msg = await ws.receive_json(timeout=30)
            if msg.get("id") == self.n:
                return msg.get("result", {})

    async def go(self, ws, url: str):
        await self.call(ws, "Page.navigate", url=url)
        await asyncio.sleep(1.5)

    async def reload(self, ws):
        await self.call(ws, "Page.reload")
        await asyncio.sleep(1.5)

    async def eval(self, ws, expr: str):
        r = await self.call(ws, "Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    def close(self):
        self.proc.terminate()
        self.proc.wait(10)


def test_switching_links_keeps_every_tab_on_its_own_installation(front_and_servers, tmp_path):
    base, seen = front_and_servers
    chrome = Chrome(tmp_path / "profile")

    async def scenario():
        async with aiohttp.ClientSession() as s:
            mine = await chrome.tab(s, f"{base}/k/{TA}")                  # my link: my welcome page
            await chrome.go(mine, await chrome.eval(mine, "new URL('./?board=alpha&page=1', location.href).href"))
            mine_url = await chrome.eval(mine, "location.href")
            theirs = await chrome.tab(s, f"{base}/k/{TB}")                # the link made for a colleague, to test it
            await chrome.go(theirs, await chrome.eval(theirs, "new URL('./?board=beta&page=1', location.href).href"))
            await chrome.reload(mine)                                      # back to my own tab
            await chrome.go(mine, f"{base}/k/{TA}")                        # and to my own link
            await chrome.go(mine, mine_url)                                # and to my page, from history or a bookmark
            await chrome.reload(theirs)                                    # and the colleague's tab, again
            return mine_url, await chrome.eval(mine, "location.href"), await chrome.eval(theirs, "location.href")

    try:
        mine_url, at_mine, at_theirs = asyncio.run(scenario())
    finally:
        chrome.close()
    logins = [(k, r) for k in seen for r in seen[k] if r[0].startswith("/k/")]
    assert not logins, f"a link reached a workspace server, token and all: {logins[:4]}"
    wrong = [r for r in seen["b"] if r[1] == "alpha"] + [r for r in seen["a"] if r[1] == "beta"]
    assert not wrong, f"a tab's requests reached the other person's server: {wrong[:8]}"
    failed = [(k, r) for k in seen for r in seen[k] if r[2] >= 400]
    assert not failed, failed[:8]
    assert any(r[0] == "/ws" and r[1] == "alpha" for r in seen["a"]), "my page never opened its socket on my server"
    assert any(r[0] == "/ws" and r[1] == "beta" for r in seen["b"]), "the colleague's page never opened its socket"
    assert at_mine == mine_url and "board=alpha" in at_mine, at_mine
    assert "board=beta" in at_theirs, at_theirs


def test_the_doors_answers(front_and_servers):
    """What the front answers by itself, without a browser: the old cookie, the bare address, a wrong cookie, a wrong link."""
    import urllib.error
    import urllib.request
    base, _ = front_and_servers

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            return None
    opener = urllib.request.build_opener(NoRedirect)

    def get(path, cookie=None):
        req = urllib.request.Request(base + path, headers={"Cookie": cookie} if cookie else {})
        try:
            r = opener.open(req, timeout=10)
        except urllib.error.HTTPError as e:
            return e.code, e.headers
        return r.status, r.headers
    st, h = get(f"/k/{TA}")
    assert st == 303 and h["Location"] == "/a/", (st, h)
    assert [c for c in h.get_all("Set-Cookie")] == [f"stevin={TA}; Path=/a/; Max-Age={front.COOKIE_DAYS * 86400}; HttpOnly; Secure; SameSite=Lax"]
    assert get("/?board=alpha&page=3", f"stevin={TA}")[1]["Location"] == "/a/?board=alpha&page=3"   # an old bookmark
    assert get("/api/boards", f"stevin={TA}")[0] == 200                  # a page loaded before the update, at the root
    assert get("/api/boards")[0] == 403
    assert get("/a")[1]["Location"] == "/a/"
    assert get("/a/", f"stevin={TA}")[0] == 200
    assert get("/a/", f"stevin={TB}")[0] == 403                          # another user's cookie does not open it
    assert get("/a/probe/ping", f"stevin={TA}")[0] == 403
    assert get("/k/" + "C" * 43, f"stevin={TA}")[0] == 403               # a link nobody has: refused, not sent on
    assert get("/a/", f"stevin={TB}; stevin={TA}")[0] == 200             # both cookies, as a browser sends them under /a/
