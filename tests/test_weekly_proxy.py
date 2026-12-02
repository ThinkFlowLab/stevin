"""The weekly key budget in the real proxy, against a fake OpenRouter that
charges a dollar a call and answers GET /api/v1/key and /api/v1/credits from one shared account, the way every
installation on one key sees the same figures."""

import calendar
import importlib.util
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

MON = calendar.timegm((2026, 11, 2, 0, 0, 0))
H = 3600


class Key:
    """The account behind the key: what was spent, what OpenRouter shows of it (it lags until `publish`), the wallet."""
    limit, reset, spent, shown, wallet, hits = 100.0, "weekly", 0.0, 0.0, 1000.0, 0


class OpenRouter(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Key.spent += 1.0
        Key.hits += 1
        self.reply({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 1.0}})

    def do_GET(self):
        if self.path.endswith("/v1/key"):
            self.reply({"data": {"limit": Key.limit, "limit_reset": Key.reset, "limit_remaining": Key.limit - Key.shown,
                                 "usage_weekly": Key.shown, "effective_budget": {"resets_at": "2026-11-09T00:00:00.000Z"}}})
        elif self.path.endswith("/v1/credits"):
            self.reply({"data": {"total_credits": Key.wallet, "total_usage": Key.shown}})
        else:
            self.send_response(404); self.end_headers()

    def reply(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Install:
    """One installation's proxy on the shared key: its own module, state and settings."""

    def __init__(self, n, up, tmp, monkeypatch, clock, share=None):
        d = tmp / f"install{n}"
        d.mkdir()
        (d / "consent.toml").write_text("[consent]\nmodels = true\n")
        self.spending = d / "spending.toml"
        self.spending.write_text("[spending]\ndaily_usd = 30.0\nhold = false\n")
        for k, v in {"UPSTREAM": f"http://127.0.0.1:{up.server_port}/api", "API_TOKEN": "test-not-a-key",
                     "STATE_PATH": str(d / "state.json"), "CONSENT_FILE": str(d / "consent.toml"),
                     "SPENDING_FILE": str(self.spending), "PART_SHARE": str(share or "")}.items():
            monkeypatch.setenv(k, v)
        spec = importlib.util.spec_from_file_location(f"broker_{n}", Path(__file__).parent.parent / "proxy" / "broker.py")
        self.b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.b)
        self.b.NOW = clock
        self.b.STATE.add_app("agents")
        self.token = self.b.STATE.apps["agents"]["token"]
        self.px = serve(self.b.ProxyHandler)

    def settings(self, text):
        self.spending.write_text("[spending]\n" + text + "\n")
        st = os.stat(self.spending)
        os.utime(self.spending, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    def read(self):
        assert self.b.KEY.read(self.b.SPENDING.get())

    def call(self):
        before = self.b.STATE.apps["agents"]["used"]["requests"]
        req = urllib.request.Request(f"http://127.0.0.1:{self.px.server_port}/agents/v1/chat/completions", data=b'{"model": "m", "messages": []}',
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        for _ in range(400):
            if self.b.STATE.apps["agents"]["used"]["requests"] > before:
                break
            import time; time.sleep(0.005)
        return code

    def calls(self, n):
        return [self.call() for _ in range(n)]

    def hold(self):
        return self.b.STATE.hold_report("agents", self.b.SPENDING.get())


@pytest.fixture
def world(monkeypatch, tmp_path):
    Key.limit, Key.reset, Key.spent, Key.shown, Key.wallet, Key.hits = 100.0, "weekly", 0.0, 0.0, 1000.0, 0
    up = serve(OpenRouter)
    now = [MON + 60]
    made = []

    def install(share=None):
        i = Install(len(made), up, tmp_path, monkeypatch, lambda: now[0], share)
        made.append(i)
        return i

    def publish():
        Key.shown = Key.spent

    yield install, now, publish
    for i in made:
        i.px.shutdown()
    up.shutdown()


def test_a_part_holds_at_its_allowance_and_the_boundary_makes_it_past(world):
    install, now, publish = world
    a = install()
    a.read()
    h = a.hold()
    assert h["mode"] == "weekly" and h["weekly"]["part"] == "Monday morning" and h["left_today"] == 10.0
    assert a.calls(11) == [200] * 10 + [423] and Key.hits == 10
    assert a.hold()["held"]["reason"] == "part"
    a.b.STATE.release("agents")
    assert a.calls(1) == [423]                                   # continue at a spent part: held again at once
    now[0] = MON + 12 * H + 60                                   # Monday afternoon
    publish(); a.read()
    assert a.hold()["held"]["reason"] == "past_part"             # the morning's hold, its part gone: nothing lifts it
    assert a.calls(1) == [423]
    a.b.STATE.release("agents")
    assert a.hold()["left_today"] == 10.0 and a.calls(1) == [200]


def test_taking_from_the_week_raises_this_part_only(world):
    install, now, publish = world
    a = install()
    a.read()
    assert a.calls(11)[-1] == 423
    a.b.KEY.take(a.hold()["weekly"]["part_start"], 3.0)
    a.b.STATE.release("agents")
    assert a.calls(4) == [200, 200, 200, 423]
    now[0] = MON + 12 * H + 60
    publish(); a.read()
    a.b.STATE.release("agents")
    assert a.hold()["weekly"]["part_usd"] == 7.0                 # the day's $20 less the morning's $13


def test_two_installations_on_one_key_share_the_part(world):
    install, now, publish = world
    a, b = install(), install()
    a.read(); b.read()
    assert a.calls(6) == [200] * 6
    publish(); b.read()                                          # b sees a's $6 once OpenRouter shows it
    assert b.hold()["left_today"] == 4.0
    assert b.calls(5) == [200] * 4 + [423] and Key.hits == 10


def test_this_proxy_counts_its_own_calls_before_openrouter_shows_them(world):
    install, now, publish = world
    a = install()
    a.read()
    a.calls(4)
    a.read()                                                     # OpenRouter still shows nothing spent
    assert a.hold()["weekly"]["spent_part"] == 4.0 and a.hold()["left_today"] == 6.0


def test_a_key_without_a_weekly_limit_keeps_the_daily_rules(world):
    install, now, publish = world
    Key.reset = None
    a = install()
    a.settings("daily_usd = 2.0\nhold = false")
    a.read()
    assert a.hold()["mode"] == "daily"
    assert a.calls(3) == [200, 200, 423] and a.hold()["held"]["reason"] == "daily"


def test_the_wallet_and_the_key_hold_the_week(world):
    install, now, publish = world
    Key.wallet = 2.0
    a = install()
    a.read()
    assert a.hold()["left_today"] == 2.0
    assert a.calls(3) == [200, 200, 423] and a.hold()["held"]["reason"] == "week"


def test_the_share_is_of_today_s_allowance(world):
    install, now, publish = world
    a = install()
    a.settings("hold = true\nhold_percent = 10")                 # 10% of Monday's $20: $2
    a.read()
    assert a.hold()["left_before_hold"] == 2.0
    assert a.calls(3) == [200, 200, 423] and a.hold()["held"]["reason"] == "share"


def test_the_markers_are_read_from_the_settings(world):
    install, now, publish = world
    a = install()
    a.settings("hold = false\nday_marker_utc = 7\nsplit_marker_utc = 14")
    now[0] = MON + 86400 + 6 * H                                 # Tuesday 06:00: still Monday's afternoon with the day at 07:00
    a.read()
    assert a.hold()["weekly"]["part"] == "Monday afternoon"
    a.settings("hold = false\nday_marker_utc = 14\nsplit_marker_utc = 7")   # refused: the defaults stay
    assert a.hold()["weekly"]["part"] == "Tuesday morning"


def test_an_account_on_a_shared_key_is_held_at_its_share_of_the_part(world):
    """The registry's part_share: one account cannot spend the whole part; the others on the key still can; the shares
    may add up to more than the part."""
    install, now, publish = world
    a, b = install(0.3), install(0.8)
    a.read(); b.read()
    assert a.hold()["weekly"]["own_usd"] == 3.0 and a.hold()["left_today"] == 3.0     # 30% of Monday morning's $10
    assert a.calls(4) == [200, 200, 200, 423] and a.hold()["held"]["reason"] == "cap"
    publish(); b.read()
    assert b.hold()["left_today"] == 7.0                         # the part's $10 less a's $3; b's own $8 is not the bound
    assert b.calls(8) == [200] * 7 + [423] and b.hold()["held"]["reason"] == "part" and Key.hits == 10


def test_a_cap_hold_is_lifted_only_by_continue_once_its_part_has_passed(world):
    install, now, publish = world
    a = install(0.3)
    a.read()
    a.calls(4)
    now[0] = MON + 12 * H + 60                                   # Monday afternoon
    publish(); a.read()
    assert a.hold()["held"]["reason"] == "past_part"
    a.b.STATE.release("agents")
    assert a.hold()["weekly"]["own_spent"] == 0.0 and a.hold()["weekly"]["own_usd"] == 5.1   # 30% of the day's $20 less $3
    assert a.calls(1) == [200]


def test_the_share_survives_a_restart_of_the_proxy(world):
    install, now, publish = world
    a = install(0.3)
    a.read()
    a.calls(2)
    assert a.b.KeyBudget(a.b.KEY.path).own == a.b.KEY.own and sum(a.b.KEY.own.values()) == 2.0


def test_without_a_share_nothing_is_capped(world):
    install, now, publish = world
    a = install()
    a.read()
    assert "own_usd" not in a.hold()["weekly"] and a.calls(10) == [200] * 10
