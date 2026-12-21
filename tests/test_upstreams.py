"""The proxy's upstreams (proxy/upstreams.py, proxy/broker.py): a model id's prefix names its upstream, each call is put
in the form its upstream takes, a call that cannot be metered is refused before it leaves, consent is asked per
upstream, and the catalogue is every upstream's at once."""
import importlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from pathlib import Path

from proxy import upstreams as ups
from server.config import upstreams as config_upstreams

# What OpenAI's own API accepts in a chat request: anything else is answered 400 (unrecognized request argument)
STRICT = {"model", "messages", "max_completion_tokens", "temperature", "stream", "stream_options", "tools", "tool_choice",
          "reasoning_effort", "prompt_cache_key"}


def strict_upstream(name):
    class Handler(BaseHTTPRequestHandler):
        hits: list = []
        canned = None                   # (status, body): the next calls' answer, as a service's refusal would be

        def do_GET(self):
            blob = json.dumps({"data": [{"id": "Qwen/Qwen3-32B"}, {"id": "gpt-5"}]}).encode()
            self._send(200, blob)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            Handler.hits.append((self.path, body, self.headers.get("Authorization")))
            if Handler.canned:
                return self._send(*Handler.canned)
            extra = sorted(set(body) - STRICT)
            if extra:
                return self._send(400, json.dumps({"error": {"message": f"Unrecognized request argument supplied: {extra[0]}"}}).encode())
            for m in body.get("messages") or []:
                if set(m) - {"role", "content", "tool_calls", "tool_call_id", "name"}:
                    return self._send(400, b'{"error": {"message": "unknown message field"}}')
            self._send(200, json.dumps({"model": body["model"], "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                                        "usage": {"prompt_tokens": 1000, "completion_tokens": 2000}}).encode())

        def _send(self, code, blob):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

        def log_message(self, *a):
            pass
    Handler.__name__ = name
    return Handler


class OpenRouterLike(BaseHTTPRequestHandler):
    hits: list = []

    def do_GET(self):
        blob = json.dumps({"data": [{"id": "deepseek/deepseek-v4.1-flash", "pricing": {"prompt": "0.0000003", "completion": "0.0000012"}}]}).encode()
        self._send(200, blob)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        OpenRouterLike.hits.append((self.path, body))
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in ({"choices": [{"delta": {"content": "ok"}}]},
                          {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.25}}):
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True
            return
        self._send(200, json.dumps({"model": body["model"], "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                                    "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.5}}).encode())

    def _send(self, code, blob):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def log_message(self, *a):
        pass


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---- the pure parts ----

def mk(**kw):
    return ups.Upstreams([ups.Upstream("openrouter", "https://openrouter.ai/api/v1", "k", default=True),
                          ups.Upstream("local", "http://10.0.0.5:8000/v1", "", kind="vllm", controlled=True, **kw),
                          ups.Upstream("oai", "https://api.openai.com/v1", "k2", kind="openai")])


def test_a_prefix_names_the_upstream_and_only_a_configured_name_is_a_prefix():
    u = mk()
    assert [(x.name, m) for x, m in [u.route("local:Qwen/Qwen3-32B"), u.route("oai:gpt-5"), u.route("deepseek/deepseek-v4.1-flash"),
                                     u.route("openai/gpt-5:online"), u.route("qwen3:32b"), u.route("nope:x/y")]] == [
        ("local", "Qwen/Qwen3-32B"), ("oai", "gpt-5"), ("openrouter", "deepseek/deepseek-v4.1-flash"),
        ("openrouter", "openai/gpt-5:online"), ("openrouter", "qwen3:32b"), ("openrouter", "nope:x/y")]
    assert u.default.name == "openrouter" and u.by_name["local"].prefix == "" and u.by_name["oai"].host == "api.openai.com"


def test_the_kind_follows_the_url_unless_the_table_says_it():
    assert ups.kind_of({"url": "https://openrouter.ai/api/v1"}) == "openrouter"
    assert ups.kind_of({"url": "http://x:8000/v1"}) == "generic"
    assert ups.kind_of({"url": "http://x:8000/v1", "kind": "SGLang"}) == "sglang"
    assert ups.kind_of({"url": "http://x", "kind": "made-up"}) == "generic"


OR_BODY = {"model": "oai:gpt-5", "messages": [{"role": "assistant", "content": [{"type": "text", "text": "x", "cache_control": {"type": "ephemeral"}}],
                                               "reasoning_details": [{"type": "reasoning.encrypted", "data": "…"}], "reasoning": "…"}],
           "max_tokens": 100, "temperature": 0.2, "reasoning": {"effort": "high"}, "provider": {"sort": "throughput"},
           "session_id": "abc", "stream": True, "stream_options": {"include_usage": True}}


def test_adapt_puts_an_openrouter_request_in_openais_form():
    u = mk()
    out = ups.adapt(u.by_name["oai"], OR_BODY, "gpt-5")
    assert out["model"] == "gpt-5" and out["reasoning_effort"] == "high" and out["prompt_cache_key"] == "abc"
    assert out["max_completion_tokens"] == 100 and set(out) <= STRICT
    assert out["messages"][0] == {"role": "assistant", "content": [{"type": "text", "text": "x"}]}
    assert ups.adapt(u.by_name["oai"], {**OR_BODY, "reasoning": {"enabled": False}}, "gpt-5").get("reasoning_effort") is None


def test_adapt_leaves_openrouter_as_it_is_and_strips_a_self_hosted_servers_request():
    u = mk()
    assert ups.adapt(u.default, OR_BODY, "x/y") == {**OR_BODY, "model": "x/y"}
    out = ups.adapt(u.by_name["local"], {**OR_BODY, "chat_template_kwargs": {"thinking": False}}, "Qwen/Qwen3-32B")
    assert "reasoning" not in out and "provider" not in out and "session_id" not in out and out["max_tokens"] == 100
    assert out["chat_template_kwargs"] == {"thinking": False}           # the endpoint's own reasoning_off_body stays


def test_a_temperature_reaches_openrouter_only():
    """OpenAI's and Anthropic's own APIs refuse the whole call when a current model is sent a temperature (OpenRouter
    drops it): every agent's call failed there, and a lasso said "no claim written"."""
    u = ups.Upstreams([ups.Upstream("openrouter", "https://openrouter.ai/api/v1", "k", default=True),
                       ups.Upstream("oai", "https://api.openai.com/v1", "k2", kind="openai"),
                       ups.Upstream("ant", "https://api.anthropic.com/v1", "k3", kind="anthropic"),
                       ups.Upstream("local", "http://10.0.0.5:8000/v1", "", kind="vllm", controlled=True)])
    body = {"model": "m", "messages": [], "temperature": 0.2}
    assert ups.adapt(u.default, body, "m")["temperature"] == 0.2
    for name in ("oai", "ant", "local"):
        assert "temperature" not in ups.adapt(u.by_name[name], body, "m"), name


def test_the_model_list_is_asked_for_with_the_header_each_kind_reads():
    """Anthropic's model list refuses a bearer token (HTTP 401) though its chat endpoint takes one: the proxy's catalogue
    was empty for it, so the page showed its calls at $0 and took its models for OpenRouter's."""
    assert ups.list_headers("anthropic", "k") == {"x-api-key": "k", "anthropic-version": "2023-06-01"}
    assert ups.list_headers("openai", "k") == {"Authorization": "Bearer k"}
    assert ups.list_headers("openrouter", "k") == {"Authorization": "Bearer k"}
    assert ups.list_headers("vllm", "") == {}


def test_what_an_upstream_cannot_do_is_said_not_done_without():
    u = mk()
    assert "web search is not available" in ups.refusal(u.by_name["local"], {"plugins": [{"id": "web"}]}, "v1/chat/completions")
    assert "Responses API" in ups.refusal(u.by_name["oai"], {}, "v1/responses")
    assert ups.refusal(u.default, {"plugins": [{"id": "web"}]}, "v1/responses") is None


def test_stated_prices_are_per_million_and_a_catalogue_entry_names_its_upstream():
    u = mk(prices={"default": [0, 0], "Qwen/Qwen3-32B": [0.2, 0.6], "bad": "x"})
    local = u.by_name["local"]
    assert local.stated_price("Qwen/Qwen3-32B") == pytest.approx((2e-7, 6e-7)) and local.stated_price("other") == (0, 0)
    assert "bad" not in local.prices
    e = ups.stevin_entry(local, {"id": "Qwen/Qwen3-32B"})
    assert e["id"] == "local:Qwen/Qwen3-32B" and e["stevin"] == {"upstream": "local", "kind": "vllm", "controlled": True}
    assert float(e["pricing"]["prompt"]) == pytest.approx(2e-7)
    assert ups.stevin_entry(u.default, {"id": "a/b", "pricing": {"prompt": "1"}})["id"] == "a/b"


def test_the_configuration_lists_every_upstream_with_key_files_only():
    cfg = {"proxy": {"upstream": "openrouter"},
           "upstream": {"openrouter": {"url": "https://openrouter.ai/api/v1", "api_key_file": "/k/or"},
                        "local": {"url": "http://h:8000/v1", "kind": "vllm", "controlled": True, "api_key_file": "",
                                  "prices": {"default": [0, 0]}},
                        "oai": {"url": "https://api.openai.com/v1"}, "bad:name": {"url": "http://x"}}}
    out = config_upstreams(cfg)
    assert out["default"] == "openrouter" and sorted(out["upstreams"]) == ["local", "oai", "openrouter"]
    assert out["upstreams"]["local"]["key_file"] == "" and out["upstreams"]["oai"]["key_file"].endswith("/.apikeys/oai")
    assert out["upstreams"]["openrouter"]["kind"] == "openrouter" and out["upstreams"]["oai"]["kind"] == "generic"


# ---- through the proxy ----

@pytest.fixture
def proxy(monkeypatch, tmp_path):
    OpenRouterLike.hits = []
    strict = strict_upstream("Strict")
    strict.hits = []
    a, b = serve(OpenRouterLike), serve(strict)
    (tmp_path / "key").write_text("sk-local\n")
    spec = {"default": "openrouter", "upstreams": {
        "openrouter": {"url": f"http://127.0.0.1:{a.server_port}/api/v1", "kind": "openrouter", "key_file": ""},
        "oai": {"url": f"http://127.0.0.1:{b.server_port}/v1", "kind": "openai", "key_file": str(tmp_path / "key"),
                "prices": {"gpt-5": [1.25, 10]}},
        "local": {"url": f"http://127.0.0.1:{b.server_port}/v1", "kind": "vllm", "controlled": True, "key_file": ""}}}
    (tmp_path / "ups.json").write_text(json.dumps(spec))
    consent = tmp_path / "consent.toml"
    consent.write_text("[consent]\nmodels = true\nweb_research = true\n")
    monkeypatch.setenv("UPSTREAMS_FILE", str(tmp_path / "ups.json"))
    monkeypatch.delenv("UPSTREAM", raising=False)
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("CONSENT_FILE", str(consent))
    sys.modules.pop("proxy.broker", None)
    broker = importlib.import_module("proxy.broker")
    broker.STATE.add_app("agents")
    token = broker.STATE.apps["agents"]["token"]
    px = serve(broker.ProxyHandler)

    def call(path, body=None, method="POST"):
        req = urllib.request.Request(f"http://127.0.0.1:{px.server_port}/agents/{path}",
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    call.port = px.server_port
    yield call, broker, strict, consent
    px.shutdown(); a.shutdown(); b.shutdown()
    sys.modules.pop("proxy.broker", None)


def used(broker):
    return broker.STATE.apps["agents"]["used"]


def test_each_call_goes_to_its_upstream_in_its_form_and_is_charged(proxy):
    call, broker, strict, _ = proxy
    code, _r = call("v1/chat/completions", {"model": "deepseek/deepseek-v4.1-flash", "messages": [], "provider": {"sort": "throughput"}})
    assert code == 200 and OpenRouterLike.hits[-1][1]["provider"] == {"sort": "throughput"}     # OpenRouter's own fields kept
    assert used(broker)["cost"] == pytest.approx(0.5)
    # the same request to OpenAI's API: the fields it would refuse are put as it takes them, and the stated price charged
    code, r = call("v1/chat/completions", {**OR_BODY, "stream": False})
    assert code == 200, r
    path, body, auth = strict.hits[-1]
    assert path == "/v1/chat/completions" and body["model"] == "gpt-5" and auth == "Bearer sk-local"
    assert used(broker)["cost"] == pytest.approx(0.5 + 1000 * 1.25e-6 + 2000 * 10e-6)


def slow_record(monkeypatch, broker, seconds=0.3):
    """Every charge takes `seconds`: a reply sent before its charge reaches the caller with the cost not yet counted."""
    record = broker.STATE.record

    def slow(*a, **kw):
        time.sleep(seconds)
        return record(*a, **kw)
    monkeypatch.setattr(broker.STATE, "record", slow)


def test_a_call_is_charged_before_its_caller_has_the_reply(proxy, monkeypatch):
    call, broker, _strict, _ = proxy
    slow_record(monkeypatch, broker)
    code, _r = call("v1/chat/completions", {"model": "deepseek/deepseek-v4.1-flash", "messages": []})
    assert code == 200 and used(broker)["cost"] == pytest.approx(0.5)


def test_a_streamed_call_is_charged_before_its_caller_reads_done(proxy, monkeypatch):
    call, broker, _strict, _ = proxy
    slow_record(monkeypatch, broker)
    token = broker.STATE.apps["agents"]["token"]
    req = urllib.request.Request(f"http://127.0.0.1:{call.port}/agents/v1/chat/completions",
                                 data=json.dumps({"model": "deepseek/deepseek-v4.1-flash", "messages": [], "stream": True}).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    lines = []
    with urllib.request.urlopen(req, timeout=5) as r:
        for raw in r:
            lines.append(raw.strip())
            if raw.strip() == b"data: [DONE]":
                assert used(broker)["cost"] == pytest.approx(0.25)    # read at [DONE], as the agents' client stops there
                break
    assert lines[-1] == b"data: [DONE]" and not any(b"usage" in x for x in lines)   # the usage asked for is stripped


def test_a_model_with_no_price_through_an_upstream_that_reports_none_is_refused_before_it_leaves(proxy):
    call, broker, strict, _ = proxy
    n = len(strict.hits)
    code, r = call("v1/chat/completions", {"model": "local:Qwen/Qwen3-32B", "messages": []})
    assert code == 402 and "no price for the model 'Qwen/Qwen3-32B'" in r["error"]["message"]
    assert "[upstream.local.prices]" in r["error"]["message"] and len(strict.hits) == n
    broker.UPS.by_name["local"].prices = ups.per_token({"default": [0, 0]})       # stated: free, on the author's machine
    code, r = call("v1/chat/completions", {"model": "local:Qwen/Qwen3-32B", "messages": []})
    assert code == 200 and strict.hits[-1][1]["model"] == "Qwen/Qwen3-32B"


def test_a_model_the_service_does_not_list_is_refused_as_not_offered_not_as_unpriced(proxy):
    # a page's model from before a switch of service: the advice to state a price would be for a model that is not there
    import time
    call, broker, strict, _ = proxy
    n = len(strict.hits)
    broker._CATALOGUE["local"] = (time.monotonic(), [{"id": "Qwen/Qwen3-32B"}])
    try:
        code, r = call("v1/chat/completions", {"model": "local:anthropic/claude-opus-5.5", "messages": []})
        assert code == 402 and r["error"]["message"].startswith("broker: the model service 'local' does not offer the model 'anthropic/claude-opus-5.5'")
        assert "choose the page's models again" in r["error"]["message"] and "prices" not in r["error"]["message"]
        code, r = call("v1/chat/completions", {"model": "local:Qwen/Qwen3-32B", "messages": []})      # listed: its price is asked for
        assert code == 402 and "no price for the model 'Qwen/Qwen3-32B'" in r["error"]["message"] and len(strict.hits) == n
    finally:
        broker._CATALOGUE.pop("local", None)


def test_no_credit_is_recognised_in_each_services_words(proxy):
    from types import SimpleNamespace as NS
    broker = proxy[1]
    ant, oai, orr = NS(kind="anthropic"), NS(kind="openai"), NS(kind="openrouter")
    low = b'{"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."}}'
    assert broker.no_credit(ant, 400, low).startswith("Your credit balance is too low")
    assert broker.no_credit(oai, 429, b'{"error":{"message":"You exceeded your current quota.","type":"insufficient_quota","code":"insufficient_quota"}}') == "You exceeded your current quota."
    assert broker.no_credit(orr, 402, b'{"error":{"code":402,"message":"Insufficient credits"}}') == "Insufficient credits"
    assert broker.no_credit(oai, 429, b'{"error":{"message":"Rate limit reached","type":"requests"}}') is None    # too fast, not broke
    assert broker.no_credit(ant, 400, b'{"error":{"message":"max_tokens: too large"}}') is None
    assert broker.no_credit(oai, 402, b'{}') is None                       # a 402 means no credit on OpenRouter only


def test_a_service_that_says_the_account_has_no_credit_is_said_so_until_it_answers_again(proxy):
    call, broker, strict, _ = proxy
    strict.canned = (429, json.dumps({"error": {"message": "You exceeded your current quota.", "type": "insufficient_quota"}}).encode())
    try:
        for stream in (False, True):        # a streamed call's refusal is read whole as well
            code, r = call("v1/chat/completions", {"model": "oai:gpt-5", "messages": [], "stream": stream})
            assert code == 429 and r["error"]["type"] == "no_credit", r
            assert r["error"]["message"] == ("broker: the model service 'oai' says the account has no credit: add credit at "
                                             "platform.openai.com, then ask again. It said: You exceeded your current quota.")
        state = broker.STATE.snapshot()["noCredit"]
        assert list(state) == ["oai"] and state["oai"]["site"] == "platform.openai.com" and state["oai"]["since"]
    finally:
        strict.canned = None
    assert call("v1/chat/completions", {"model": "oai:gpt-5", "messages": []})[0] == 200
    assert broker.STATE.snapshot()["noCredit"] == {}


def test_consent_is_asked_per_upstream(proxy):
    call, broker, strict, consent = proxy
    broker.UPS.by_name["local"].prices = ups.per_token({"default": [0, 0]})
    consent.write_text("[consent]\nmodels = false\n")
    assert call("v1/chat/completions", {"model": "deepseek/deepseek-v4.1-flash", "messages": []})[0] == 403
    assert call("v1/chat/completions", {"model": "oai:gpt-5", "messages": []})[0] == 403
    assert call("v1/chat/completions", {"model": "local:Qwen/Qwen3-32B", "messages": []})[0] == 200    # on the author's machine


def test_web_search_and_the_responses_api_are_refused_where_the_upstream_has_none(proxy):
    call, _broker, strict, _ = proxy
    n = len(strict.hits)
    code, r = call("v1/chat/completions", {"model": "oai:gpt-5", "messages": [], "plugins": [{"id": "web"}]})
    assert code == 400 and "web search is not available" in r["error"]["message"]
    code, r = call("v1/responses", {"model": "oai:gpt-5", "input": []})
    assert code == 400 and "Responses API" in r["error"]["message"] and len(strict.hits) == n


def test_the_catalogue_is_every_upstreams_and_the_upstreams_are_listed_without_keys(proxy):
    call, _broker, _strict, consent = proxy
    code, r = call("v1/models", method="GET")
    ids = {e["id"]: e for e in r["data"]}
    assert code == 200 and {"deepseek/deepseek-v4.1-flash", "oai:gpt-5", "oai:Qwen/Qwen3-32B", "local:Qwen/Qwen3-32B"} <= set(ids)
    assert ids["oai:gpt-5"]["stevin"]["kind"] == "openai" and float(ids["oai:gpt-5"]["pricing"]["completion"]) == pytest.approx(1e-5)
    consent.write_text("[consent]\nmodels = false\n")                   # only what is on the author's machines is asked
    code, r = call("v1/models", method="GET")
    assert code == 200 and {e["stevin"]["upstream"] for e in r["data"]} == {"local"}
    code, r = call("v1/stevin/upstreams", method="GET")
    assert code == 200 and [u["name"] for u in r["data"]] == ["openrouter", "oai", "local"]
    assert "sk-local" not in json.dumps(r) and r["data"][1]["capabilities"]["web"] is False


def test_the_agents_ask_openrouters_api_and_cut_slow_streams_only_on_an_openrouter_upstream(monkeypatch):
    from agents import llm
    from agents.ledger import Ledger
    monkeypatch.setattr(llm, "_UPSTREAM", {"openai/gpt-6-luna": {"upstream": "openrouter", "kind": "openrouter"},
                                           "lite:openai/gpt-6-luna": {"upstream": "lite", "kind": "generic"},
                                           "openai/gpt-oss-120b": {"upstream": "router", "kind": "generic"}})
    cfg = {"url": "http://127.0.0.1:9/agents/v1"}
    on = llm.LLM({**cfg, "model": "openai/gpt-6-luna"}, {}, Ledger())
    assert on.responses() and on.slow_floor() == llm.SLOW_TOKENS_PER_S
    # a router whose default upstream is not OpenRouter, with an id that looks like one of OpenAI's: Chat Completions, no cut
    off = llm.LLM({**cfg, "model": "openai/gpt-oss-120b"}, {}, Ledger())
    assert not off.responses() and off.slow_floor() == 0.0
    assert not llm.LLM({**cfg, "model": "lite:openai/gpt-6-luna"}, {}, Ledger()).responses()
    assert llm.LLM({**cfg, "model": "openai/gpt-oss-120b", "slow_tokens_per_s": 30}, {}, Ledger()).slow_floor() == 30.0


def test_the_consent_panel_names_every_upstream_a_model_may_go_to():
    from server.consent import outside
    cfg = {"proxy": {"upstream": "openrouter"},
           "upstream": {"openrouter": {"url": "https://openrouter.ai/api/v1"},
                        "local": {"url": "http://10.0.0.5:8000/v1", "controlled": True},
                        "oai": {"url": "https://api.openai.com/v1"}},
           "agents": {"genius": {"url": "http://127.0.0.1:8402/agents/v1", "model": "a/b", "controlled": False,
                                 "machine": "openrouter.ai (cloud, via proxy)"}}}
    row = next(r for r in outside(cfg, {}) if r["component"] == "models")
    assert row["outside"] == ["openrouter.ai (cloud, via proxy)", "oai: api.openai.com (outside, via proxy)"]
    assert row["own"] == ["local: 10.0.0.5"]


def test_the_key_files_of_the_model_services_are_listed_for_stevinctl(tmp_path, monkeypatch):
    # ./stevinctl start restarts the proxy when one of them changed since it started
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    spec = tmp_path / "upstreams.json"
    spec.write_text(json.dumps({"default": "a", "upstreams": {"a": {"key_file": "~/.apikeys/a"}, "local": {"key_file": ""},
                                                             "b": {"key_file": "/k/b"}}}))
    assert ups.key_files(spec) == [str(tmp_path / "home/.apikeys/a"), "/k/b"]
    assert ups.key_files(tmp_path / "none.json") == []
    r = subprocess.run([sys.executable, "-m", "proxy.upstreams", "key-files", str(spec)], capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parent.parent, env={**os.environ, "HOME": str(tmp_path / "home")})
    assert r.returncode == 0 and r.stdout.split() == [str(tmp_path / "home/.apikeys/a"), "/k/b"]
