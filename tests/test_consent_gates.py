"""Invariant 6 enforced where traffic leaves: the proxy forwards a model or speech call
only with consent, the gateway a service's request only with consent, and a withdrawal holds from the next request
without a restart. Nothing refused ever reaches the upstream."""

import importlib
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class Upstream(BaseHTTPRequestHandler):
    hits: list = []

    def do_POST(self):
        Upstream.hits.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0}}).encode()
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


@pytest.fixture
def proxy(monkeypatch, tmp_path):
    up = serve(Upstream)
    Upstream.hits = []
    consent = tmp_path / "consent.toml"
    monkeypatch.setenv("UPSTREAM", f"http://127.0.0.1:{up.server_port}/api")
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("CONSENT_FILE", str(consent))
    sys.modules.pop("proxy.broker", None)
    broker = importlib.import_module("proxy.broker")
    broker.STATE.add_app("agents")
    token = broker.STATE.apps["agents"]["token"]
    px = serve(broker.ProxyHandler)

    def call(path, data=b'{"model": "m", "messages": []}'):
        req = urllib.request.Request(f"http://127.0.0.1:{px.server_port}/agents/{path}", data=data,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    yield call, consent
    px.shutdown(); up.shutdown()
    sys.modules.pop("proxy.broker", None)


_LAST_MTIME = [0]


def set_consent(path, **kw):
    path.write_text("[consent]\n" + "".join(f"{k} = {'true' if v else 'false'}\n" for k, v in kw.items()))
    st = os.stat(path)
    # a new mtime whatever the clock's grain: later than the last one set here, since two writes within one tick of the
    # file clock got the same bumped time and the withdrawal went unseen (one run in a few)
    _LAST_MTIME[0] = max(st.st_mtime_ns, _LAST_MTIME[0]) + 1_000_000
    os.utime(path, ns=(st.st_atime_ns, _LAST_MTIME[0]))


def test_the_proxy_forwards_only_what_is_consented_and_a_withdrawal_holds_at_once(proxy):
    call, consent = proxy
    code, text = call("v1/chat/completions")                            # no file: nothing consented
    assert code == 403 and "consent: models" in text and Upstream.hits == []
    set_consent(consent, models=True)
    assert call("v1/chat/completions")[0] == 200 and Upstream.hits == ["/api/v1/chat/completions"]
    code, text = call("v1/audio/transcriptions")                        # speech is its own check-mark
    assert code == 403 and "consent: speech" in text
    set_consent(consent, models=False, speech=True)                     # withdrawn: the very next call is refused
    assert call("v1/chat/completions")[0] == 403
    assert call("v1/audio/transcriptions")[0] == 200
    assert Upstream.hits == ["/api/v1/chat/completions", "/api/v1/audio/transcriptions"]


def test_web_search_needs_the_check_mark_of_web_research(proxy):
    call, consent = proxy
    web = b'{"model": "m", "messages": [], "plugins": [{"id": "web", "max_results": 5}]}'
    online = b'{"model": "m:online", "messages": []}'
    set_consent(consent, models=True, web_research=True)
    assert call("v1/chat/completions", web)[0] == 200
    set_consent(consent, models=True, web=True)                         # not named, whatever its older name says: off
    n = len(Upstream.hits)
    for body in (web, online):
        code, text = call("v1/chat/completions", body)
        error = json.loads(text)["error"]
        assert code == 403 and "consent: web search" in error["message"]
        assert (error["type"], error["component"], error["reason"]) == ("consent", "web_research", "consent")      # typed (R-107)
    assert len(Upstream.hits) == n and call("v1/chat/completions")[0] == 200     # a plain call still goes


# ---- the hold ----

class Costly(Upstream):
    """Every reply costs a dollar."""

    def do_POST(self):
        Upstream.hits.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 1.0}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def costly(monkeypatch, tmp_path):
    up = serve(Costly)
    Upstream.hits = []
    (tmp_path / "consent.toml").write_text("[consent]\nmodels = true\n")
    spending = tmp_path / "spending.toml"
    monkeypatch.setenv("UPSTREAM", f"http://127.0.0.1:{up.server_port}/api")
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("CONSENT_FILE", str(tmp_path / "consent.toml"))
    monkeypatch.setenv("SPENDING_FILE", str(spending))
    sys.modules.pop("proxy.broker", None)
    broker = importlib.import_module("proxy.broker")
    broker.STATE.add_app("agents")
    token = broker.STATE.apps["agents"]["token"]
    px = serve(broker.ProxyHandler)

    def call():
        req = urllib.request.Request(f"http://127.0.0.1:{px.server_port}/agents/v1/chat/completions", data=b'{"model": "m", "messages": []}',
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def hold():
        req = urllib.request.Request(f"http://127.0.0.1:{px.server_port}/agents/hold", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    def calls(n):
        """n calls, each waited for until the proxy has charged it (it charges just after it has answered)."""
        out = []
        for _ in range(n):
            before = broker.STATE.apps["agents"]["used"]["requests"]
            out.append(call()[0])
            for _ in range(200):
                if broker.STATE.apps["agents"]["used"]["requests"] > before:
                    break
                import time; time.sleep(0.005)
        return out
    yield broker, calls, hold, spending
    px.shutdown(); up.shutdown()
    sys.modules.pop("proxy.broker", None)


def test_the_agents_are_held_at_the_share_since_the_last_checkpoint_and_continue_from_zero(costly):
    broker, calls, hold, spending = costly
    spending.write_text("[spending]\ndaily_usd = 30.0\nhold = true\nhold_percent = 10\n")      # the line: $3
    assert calls(3) == [200, 200, 200]
    assert calls(1) == [423] and len(Upstream.hits) == 3       # $3 spent since the checkpoint: held, nothing forwarded
    assert hold()["held"]["reason"] == "share"
    broker.STATE.checkpoint("agents")                           # an action does not lift a hold
    assert calls(1) == [423]
    broker.STATE.release("agents")                              # continue: from zero
    h = hold()
    assert h["held"] is None and h["since_checkpoint"] == 0 and h["left_before_hold"] == 3.0 and h["spent_today"] == 3.0
    assert calls(4) == [200, 200, 200, 423] and len(Upstream.hits) == 6
    broker.STATE.release("agents")
    calls(1)
    broker.STATE.checkpoint("agents")                           # an action before the line starts the count again
    assert calls(3) == [200, 200, 200] and hold()["since_checkpoint"] == 3.0


def test_the_daily_limit_holds_and_the_hold_can_be_turned_off(costly):
    broker, calls, hold, spending = costly
    spending.write_text("[spending]\ndaily_usd = 2.0\nhold = false\n")
    assert calls(3) == [200, 200, 423]
    assert hold()["held"]["reason"] == "daily" and broker.STATE.apps["agents"]["budget_usd"] == 2.0
    broker.STATE.release("agents")
    assert calls(1) == [423]                                    # still at the limit: held again until it is raised
    broker.STATE.release("agents")
    spending.write_text("[spending]\ndaily_usd = 5.0\nhold = false\n")
    st = os.stat(spending); os.utime(spending, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert calls(1) == [200] and hold()["left_today"] == 2.0


def test_a_new_day_lifts_no_hold_and_keeps_the_count_since_the_last_action(costly):
    """A new day zeroes the day's spending only; a hold stays until continue, and the count since the mathematician's
    last action is kept, or the agents would go on unattended at midnight until the share held them again."""
    broker, calls, hold, spending = costly
    app = broker.STATE.apps["agents"]

    def midnight():
        app["period_start"] -= 86400                            # the period began a day earlier: the next call rolls over

    spending.write_text("[spending]\ndaily_usd = 2.0\nhold = false\n")
    assert calls(3) == [200, 200, 423] and hold()["held"]["reason"] == "daily"
    midnight()
    assert calls(1) == [423] and len(Upstream.hits) == 2        # the daily hold stays, nothing forwarded
    h = hold()
    assert h["held"]["reason"] == "past_daily" and h["spent_today"] == 0
    broker.STATE.release("agents")                              # continue lifts it; today's limit is whole again
    assert calls(1) == [200]

    spending.write_text("[spending]\ndaily_usd = 30.0\nhold = true\nhold_percent = 10\n")      # the line: $3
    st = os.stat(spending); os.utime(spending, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    broker.STATE.release("agents")
    assert calls(4) == [200, 200, 200, 423] and hold()["held"]["reason"] == "share"
    midnight()
    assert calls(1) == [423] and hold()["held"]["reason"] == "share"   # the share's hold stays too
    broker.STATE.release("agents")

    assert calls(2) == [200, 200]                               # $2 since continue, then midnight: the count goes on
    midnight()
    assert hold()["since_checkpoint"] == 2.0 and hold()["spent_today"] == 0
    assert calls(2) == [200, 423]


def test_a_hold_the_workspace_asks_for_holds_every_call_until_released(costly):
    """The storage budget holds the agents' calls through the proxy, as money does."""
    broker, calls, hold, spending = costly
    spending.write_text("[spending]\ndaily_usd = 30.0\nhold = true\nhold_percent = 10\n")
    assert calls(1) == [200]
    broker.STATE.hold_for("agents", "storage")
    assert calls(1) == [423] and hold()["held"]["reason"] == "storage"
    broker.STATE.hold_for("agents", "other")                    # one hold at a time: the first reason stands
    assert hold()["held"]["reason"] == "storage"
    broker.STATE.release("agents")
    assert calls(1) == [200]


class Responses(BaseHTTPRequestHandler):
    """A Responses API stream as OpenRouter sends it: the usage only in its last event, response.completed."""
    seen: list = []

    def do_POST(self):
        Responses.seen.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
        events = [{"type": "response.created", "response": {"model": "openai/gpt-6-luna"}},
                  {"type": "response.output_text.delta", "delta": "Hello"},
                  {"type": "response.completed", "response": {"model": "openai/gpt-6-luna", "usage": {
                      "input_tokens": 843, "output_tokens": 56, "input_tokens_details": {"cached_tokens": 800}, "cost": 0.0001123}}}]
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_a_streamed_responses_call_is_metered_from_its_completed_event(monkeypatch, tmp_path):
    up = serve(Responses)
    Responses.seen = []
    (tmp_path / "consent.toml").write_text("[consent]\nmodels = true\n")
    monkeypatch.setenv("UPSTREAM", f"http://127.0.0.1:{up.server_port}/api")
    monkeypatch.setenv("API_TOKEN", "test-not-a-key")
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("CONSENT_FILE", str(tmp_path / "consent.toml"))
    sys.modules.pop("proxy.broker", None)
    broker = importlib.import_module("proxy.broker")
    broker.STATE.add_app("agents")
    token = broker.STATE.apps["agents"]["token"]
    px = serve(broker.ProxyHandler)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{px.server_port}/agents/v1/responses",
                                     data=json.dumps({"model": "openai/gpt-6-luna", "input": "hi", "stream": True}).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            text = r.read().decode()
        assert "response.completed" in text and '"usage"' in text      # passed through untouched
        assert "stream_options" not in Responses.seen[0]                # nothing of Chat Completions asked of it
        import time
        for _ in range(200):
            if broker.STATE.apps["agents"]["used"]["requests"]:
                break
            time.sleep(0.005)
        used = broker.STATE.apps["agents"]["used"]
        assert used["input"] == 843 and used["output"] == 56 and abs(used["cost"] - 0.0001123) < 1e-9 and used["cached"] == 800 and not used["unmetered"], used
    finally:
        px.shutdown(); up.shutdown()
        sys.modules.pop("proxy.broker", None)


def test_the_zones_own_model_needs_no_consent_and_its_lock_holds_for_any_other(proxy, tmp_path):
    """In a restricted zone, the zone's lock keeps `models` off, yet the proxy must not refuse the zone's own model
    ("consent: models may not leave this computer"). An upstream on a machine the author controls
    (`controlled = true` in its [upstream.<name>]) is no call outside: no consent is asked.
    And for an upstream that is not, the zone's lock holds in the proxy too, whatever a consent file says."""
    call, consent = proxy
    broker = sys.modules["proxy.broker"]
    zone = tmp_path / "zone.toml"
    zone.write_text('[zone]\nname = "z"\nlocked_off = ["models", "speech"]\n')
    broker.ZONE_PATH = str(zone)
    set_consent(consent, models=True)                                   # written by hand: models on
    code, text = call("v1/chat/completions")
    assert code == 403 and "consent: models" in text and Upstream.hits == []
    broker.UPS.default.controlled = True                                # the zone's own model
    assert call("v1/chat/completions")[0] == 200 and Upstream.hits == ["/api/v1/chat/completions"]
    zone.unlink()                                                       # no zone: as before
    broker.UPS.default.controlled = False
    assert call("v1/chat/completions")[0] == 200
