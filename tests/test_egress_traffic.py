"""The gateway's traffic control: Retry-After, jittered backoff, the breaker, the cache, the daily cap, one request
in flight per service. A fake upstream, an injected clock, and sleeps that only move that clock: nothing leaves, nothing waits."""

import io
import json
import threading
import urllib.error
from email.message import Message

import pytest

from proxy import egress
from proxy.egress import Gateway, retry_after_seconds

URL = "https://api.zbmath.org/v1/document/_search?search_string=x"


class Clock:
    def __init__(self):
        self.now, self.slept = 1_800_000_000.0, []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.slept.append(round(s, 3))
        self.now += s


class Upstream:
    """Answers from a script: an int status (with optional headers) or a body; counts what was really sent."""

    def __init__(self, *answers):
        self.answers, self.sent, self.in_flight, self.overlap = list(answers), [], 0, False

    def open(self, req, timeout=None):
        self.in_flight += 1
        self.overlap |= self.in_flight > 1
        try:
            self.sent.append(req.full_url)
            a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(a, tuple) or isinstance(a, int):
                code, headers = a if isinstance(a, tuple) else (a, {})
                h = Message()
                for k, v in headers.items():
                    h[k] = v
                raise urllib.error.HTTPError(req.full_url, code, "refused", h, io.BytesIO(b""))
            return Reply(a)
        finally:
            self.in_flight -= 1


class Reply(io.BytesIO):
    status = 200

    def __init__(self, body):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = "application/json; charset=utf-8"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def gateway(tmp_path, monkeypatch, upstream, **svc):
    monkeypatch.setattr(egress, "ROOT", tmp_path)
    cfg = {"gateway": {"user_agent": "test", "log": "egress.jsonl", "cache": "cache", "max_retry_after_s": 30, "breaker_failures": 3, "max_per_day": 300},
           "services": {"zbmath": {"hosts": ["api.zbmath.org"], "min_interval_s": 2.0, "retries": 1, "content_types": ["application/json"],
                                   "breaker_pause_s": 120, **svc}}}
    clock = Clock()
    return Gateway(cfg, "t", clock=clock, sleep=clock.sleep, rng=lambda: 0.5, opener=upstream), clock


def log_of(tmp_path):
    return [json.loads(l) for l in (tmp_path / "egress.jsonl").read_text().splitlines()]


def test_retry_after_is_obeyed_to_the_second_and_a_long_one_pauses_without_sleeping(tmp_path, monkeypatch):
    up = Upstream((429, {"Retry-After": "7"}), b'{"result": []}')
    gw, clock = gateway(tmp_path, monkeypatch, up)
    status, _, body = gw.fetch("zbmath", "search", URL, "x")
    assert status == 200 and body == b'{"result": []}' and clock.slept == [7.0] and len(up.sent) == 2
    assert log_of(tmp_path)[-1]["attempts"] == 2 and gw.stats()["requests"] == {"zbmath": 2}               # the retry counts towards the day
    # a server that asks for ten minutes is not waited for: the service is paused, and the next caller is told at once
    up = Upstream((503, {"Retry-After": "600"}), b"{}")
    gw, clock = gateway(tmp_path / "b", monkeypatch, up)
    assert gw.fetch("zbmath", "search", URL, "x")[0] == 503 and clock.slept == [] and len(up.sent) == 1
    status, _, body = gw.fetch("zbmath", "search", URL + "y", "y")
    said = json.loads(body)
    assert status == 503 and said["paused"] and "paused until" in said["error"] and len(up.sent) == 1 and clock.slept == []
    assert 590 <= gw.stats()["paused"]["zbmath"] <= 600
    clock.now += 601
    assert gw.fetch("zbmath", "search", URL + "z", "z")[0] == 200                                           # the pause ends by itself
    assert retry_after_seconds("Wed, 21 Oct 2065 07:28:00 GMT", 3_023_335_620.0) == 60.0 and retry_after_seconds("soon", 0) is None and retry_after_seconds(None, 0) is None


def test_without_the_header_the_backoff_is_jittered_and_other_refusals_are_not_asked_again(tmp_path, monkeypatch):
    up = Upstream(429, b"{}")
    gw, clock = gateway(tmp_path, monkeypatch, up, retries=1)
    gw.rng = lambda: 0.0
    assert gw.fetch("zbmath", "search", URL, "x")[0] == 200 and clock.slept == [2.0]                        # 2 s · 2^1 · (0.5 + 0.0)
    for rng, expected in ((0.999, 5.996), (0.5, 4.0)):
        up = Upstream(429, b"{}")
        gw, clock = gateway(tmp_path / str(rng), monkeypatch, up)
        gw.rng = lambda r=rng: r
        gw.fetch("zbmath", "search", URL, "x")
        assert clock.slept == [expected]                                                                    # never below half, never above one and a half
    for code in (400, 403, 406):                       # arXiv's 406 was retried for 43 s, 41 times out of 44, to no avail
        up = Upstream(code)
        gw, clock = gateway(tmp_path / str(code), monkeypatch, up, retries=3)
        assert gw.fetch("zbmath", "search", URL, "x")[0] == code and len(up.sent) == 1 and clock.slept == []


def test_the_breaker_opens_after_failures_in_a_row_sends_nothing_while_open_and_doubles(tmp_path, monkeypatch):
    up = Upstream(406)
    gw, clock = gateway(tmp_path, monkeypatch, up, retries=0)
    for i in range(3):
        gw.fetch("zbmath", "search", f"{URL}{i}", str(i))
    assert len(up.sent) == 3 and round(gw.stats()["paused"]["zbmath"]) == 120
    for i in range(5):                                  # a storm of callers while it is open: none of them reaches the network
        status, _, body = gw.fetch("zbmath", "search", f"{URL}s{i}", "s")
        assert status == 503 and json.loads(body)["paused"]
    assert len(up.sent) == 3 and [e.get("sent") for e in log_of(tmp_path)[-5:]] == [False] * 5
    clock.now += 121
    gw.fetch("zbmath", "search", URL + "again", "again")                                                    # still failing: the pause doubles
    assert len(up.sent) == 4 and round(gw.stats()["paused"]["zbmath"]) == 240
    clock.now += 241
    up.answers = [b"{}"]
    assert gw.fetch("zbmath", "search", URL + "ok", "ok")[0] == 200 and gw.failures["zbmath"] == 0 and "zbmath" not in gw.stats()["paused"]
    up.answers = [500]
    for i in range(3):
        gw.fetch("zbmath", "search", f"{URL}t{i}", "t")
    assert round(gw.stats()["paused"]["zbmath"]) == 120                                                      # a success forgave the past


def test_the_same_question_is_asked_once_and_the_day_has_a_cap(tmp_path, monkeypatch):
    up = Upstream(b'{"result": [1]}')
    gw, clock = gateway(tmp_path, monkeypatch, up, max_per_day=2)
    a = gw.fetch("zbmath", "search", URL, "x")
    b = gw.fetch("zbmath", "search", URL, "x")
    assert a[2] == b[2] and len(up.sent) == 1 and b[1].endswith(egress.CACHED_MARK) and not a[1].endswith(egress.CACHED_MARK)
    assert gw.stats()["cached"] == 1 and log_of(tmp_path)[-1]["cached"] is True and log_of(tmp_path)[-1]["sent"] is False
    clock.now += 31 * 86400                                                                                  # a search grows stale in a month
    gw.day = "never"
    gw.fetch("zbmath", "search", URL, "x")
    assert len(up.sent) == 2
    gw.fetch("zbmath", "search", URL + "2", "x2")
    status, _, body = gw.fetch("zbmath", "search", URL + "3", "x3")
    assert status == 429 and json.loads(body)["capped"] and len(up.sent) == 3
    assert gw.fetch("zbmath", "search", URL, "x")[0] == 200                                                  # the cache still answers at the cap
    gw.counts = {}
    gw.fetch("zbmath", "abstract", URL + "id", "id")
    clock.now += 400 * 86400
    gw.day = "never"
    gw.fetch("zbmath", "abstract", URL + "id", "id")                                                         # a record by its identifier is kept for good
    assert up.sent.count(URL + "id") == 1


def test_two_callers_never_overlap_on_one_service_and_keep_their_distance(tmp_path, monkeypatch):
    up = Upstream(b"{}")
    gw, clock = gateway(tmp_path, monkeypatch, up)
    threads = [threading.Thread(target=gw.fetch, args=("zbmath", "search", f"{URL}{i}", str(i))) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(up.sent) == 6 and not up.overlap and clock.slept == [2.0] * 5


def test_nothing_found_is_an_answer_and_is_cached_for_a_week(tmp_path, monkeypatch):
    up = Upstream(404)
    gw, clock = gateway(tmp_path, monkeypatch, up)
    assert gw.fetch("zbmath", "search", URL, "x")[0] == 404 and gw.fetch("zbmath", "search", URL, "x")[0] == 404
    assert len(up.sent) == 1 and gw.failures.get("zbmath", 0) == 0                 # zbMATH says 404 for "no results": not a failure
    clock.now += 8 * 86400
    gw.fetch("zbmath", "search", URL, "x")
    assert len(up.sent) == 2


def test_a_service_outside_is_asked_only_with_consent_and_a_withdrawal_holds_at_once(tmp_path, monkeypatch):
    """Invariant 6: literature search is a check-mark; without it nothing is sent, the cache still answers."""
    import os
    consent = tmp_path / "consent.toml"
    monkeypatch.setenv("CONSENT_FILE", str(consent))
    up = Upstream(b'{"result": [1]}')
    gw, _ = gateway(tmp_path, monkeypatch, up, controlled=False, component="literature")
    status, _, body = gw.fetch("zbmath", "search", URL, "x")
    assert status == 403 and json.loads(body)["refused"] and json.loads(body)["component"] == "literature" and up.sent == []
    assert json.loads(body)["reason"] == "consent" and "→ Literature search." in json.loads(body)["error"]
    assert log_of(tmp_path)[-1]["sent"] is False
    consent.write_text("[consent]\nliterature = true\n")
    assert gw.fetch("zbmath", "search", URL, "x")[0] == 200 and len(up.sent) == 1
    consent.write_text("[consent]\nliterature = false\n")
    os.utime(consent, ns=(1, 1))
    assert gw.fetch("zbmath", "search", URL + "2", "x2")[0] == 403 and len(up.sent) == 1
    assert gw.fetch("zbmath", "search", URL, "x")[0] == 200                     # a cached answer leaves nothing
    gw2, _ = gateway(tmp_path / "s", monkeypatch, up, controlled=False, component="setup")
    (tmp_path / "s").mkdir(exist_ok=True)
    assert gw2.fetch("zbmath", "search", URL + "3", "x3")[0] == 200             # a manual refresh is not a consent


def test_a_posted_search_carries_only_the_checked_keywords_and_is_cached_by_its_body(tmp_path, monkeypatch):
    """LeanSearch: the gateway writes the JSON body from the checked query; the same query is asked once."""
    bodies = []

    class Up(Upstream):
        def open(self, req, timeout=None):
            bodies.append((req.get_method(), req.data, req.headers.get("Content-type")))
            return super().open(req, timeout)
    up = Up(b'[[{"result": {"name": ["Nat", "add_comm"]}, "distance": 0.2}]]')
    gw, _ = gateway(tmp_path, monkeypatch, up)
    svc = {"hosts": ["leansearch.net"], "search": "https://leansearch.net/search", "search_json": '{"query": [{q}], "num_results": {max}}',
           "component": "mathlib_search", "content_types": ["application/json"], "min_interval_s": 10.0}
    gw.cfg["services"]["leansearch"] = svc
    cfg = {**gw.cfg, "gateway": {**gw.cfg["gateway"], "max_query_chars": 160}}
    url, why = egress.build_url(cfg, "leansearch", "search", q='commutative addition', n=3)
    assert why is None and url == "https://leansearch.net/search"
    assert egress.build_url(cfg, "leansearch", "search", q="x $\\sum$", n=3)[0] is None, "the alphabet still holds"
    body = egress.post_body(svc, "commutative addition", 30)
    assert json.loads(body) == {"query": ["commutative addition"], "num_results": 10}
    for _ in range(2):
        status, _, answer = gw.fetch("leansearch", "search", url, "commutative addition", body)
        assert status == 200 and b"add_comm" in answer
    assert len(bodies) == 1 and bodies[0][0] == "POST" and bodies[0][1] == body and bodies[0][2] == "application/json"


def test_a_pause_says_what_the_service_answered(tmp_path, monkeypatch):
    from proxy.egress import pause_reason
    up = Upstream(500)
    gw, clock = gateway(tmp_path, monkeypatch, up, retries=0)
    for i in range(3):
        gw.fetch("zbmath", "search", f"{URL}{i}", str(i))
    assert gw.stats()["pausedWhy"] == {"zbmath": "it answered HTTP 500"}
    clock.now += 121
    assert gw.stats()["pausedWhy"] == {}                                                                    # over with the pause
    assert pause_reason(504, "URLError: <urlopen error timed out>") == "it did not answer (URLError: <urlopen error timed out>)"
    assert pause_reason(502, "unexpected content type 'text/html'") == "unexpected content type 'text/html'"
    assert pause_reason(429, None) == "it answered HTTP 429 (too many requests)"
