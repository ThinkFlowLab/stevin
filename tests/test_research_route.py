"""The research fetch route (R-275, proxy/research.py): who may ask it, what a URL may carry, which addresses it reaches, and
that every refusal says its reason to the one who asked, at the first URL and at every redirect. A fake site and a fake name
service, so nothing leaves; one test reads a page over a real socket on this machine."""

import json
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from proxy import egress, research
from proxy.research import Refused, Target, engine, reachable
from server import consent

ROOT = Path(__file__).resolve().parent.parent
CFG = tomllib.loads((ROOT / "config" / "egress.toml").read_text())
PAGE = ({"content-type": "text/html; charset=utf-8"}, b"<p>a lemma</p>")


class Site:
    """Answers per URL: (status, headers, body), 200 and a page where none is given; what was asked, and at which address."""

    def __init__(self):
        self.answers, self.asked, self.names = {}, [], {}

    def resolve(self, host, port):
        return self.names.get(host, ["93.184.216.34"])

    def ask(self, t, address, *, headers, timeout, max_bytes):
        self.asked.append((t.url, address))
        a = self.answers.get(t.url, (200, *PAGE))
        if isinstance(a, Exception):
            raise a
        return a


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


@pytest.fixture
def route(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "ROOT", tmp_path)
    for v in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(v, raising=False)
    clock, site = Clock(), Site()
    gw = egress.Gateway({**CFG, "gateway": {**CFG["gateway"], "log": "egress.jsonl", "cache": "cache"}}, "t", clock=clock, sleep=clock.sleep,
                        server_token="server-token", research_token="research-token")
    monkeypatch.setattr(research, "own_network", lambda ip: False)
    gw.research = research.Research(gw, resolver=site.resolve, ask=site.ask)
    return gw, site, clock


def read(gw, url, caller="research"):
    status, _ctype, body, final = gw.research.fetch(url, caller, "job-1")
    return (status, body, final) if status == 200 else (status, json.loads(body), final)


def log_of(tmp_path):
    return [json.loads(line) for line in (tmp_path / "egress.jsonl").read_text().splitlines()]


def test_a_page_is_read_and_the_whole_url_logged(route, tmp_path):
    gw, site, _ = route
    url = "https://www.math.example.org/~a/notes.html?lang=en"
    assert read(gw, url + "#sec-2") == (200, b"<p>a lemma</p>", url)              # a fragment is never sent
    assert site.asked == [(url, "93.184.216.34")]
    line = log_of(tmp_path)[-1]
    assert line["url"] == url and line["caller"] == "research" and line["job"] == "job-1" and line["bytes"] == 14
    assert line["possibleSearch"] is True                                         # a query string may be a site's own search
    read(gw, "https://www.math.example.org/plain.html")
    assert "possibleSearch" not in log_of(tmp_path)[-1]
    assert gw.stats()["hosts"] == {"www.math.example.org": 2} and gw.stats()["requests"]["research"] == 2


LONG = "a" * 161


@pytest.mark.parametrize("url, reason, more", [
    ("ftp://example.org/a", "scheme", {}), ("file:///etc/passwd", "scheme", {}), ("https://example.org:8443/a", "scheme", {}),
    ("https://u:p@example.org/a", "url", {}), ("https://example.org/a b", "url", {}), ("", "url", {}), (None, "url", {}),
    ("http://127.0.0.1/a", "address", {}), ("http://[::1]/a", "address", {}), ("http://localhost/a", "address", {}), ("http://2130706433/", "address", {}),
    ("https://example.org/" + "a" * 600, "url-length", {"limit": 500, "length": 620}),
    ("https://example.org/é" + "é" * 99, "url-length", {"limit": 500, "length": 620}),      # as it is sent, percent-encoded
    ("https://example.org/s?q=" + LONG, "query-length", {"limit": 160, "length": 163}),
    ("https://www.google.com/search?q=lemma", "search-page", {}), ("https://www.google.co.uk//%73earch?q=x", "search-page", {}),
    ("https://scholar.google.com/scholar?q=x", "search-page", {}), ("https://html.duckduckgo.com/html/?q=x", "search-page", {}),
    ("https://www.bing.com/search?q=x", "search-page", {}), ("https://api.openalex.org/works?search=x", "search-page", {}),
    ("https://arxiv.org/abs/2401.12345", "own-route", {}), ("https://new.arxiv.org./abs/1", "own-route", {}),
    ("https://raw.githubusercontent.com/a/b/main/C.lean", "own-route", {}), ("https://api.semanticscholar.org/graph", "own-route", {}),
    ("https://dn1.ca.archive.org/x", "own-route", {}), ("https://leansearch.net/search", "own-route", {}),
])
def test_what_is_refused_says_its_reason_and_nothing_is_sent(route, tmp_path, url, reason, more):
    gw, site, _ = route
    status, said, _ = read(gw, url)
    assert status in (400, 403) and said["refused"] is True and said["reason"] == reason and said["error"], said
    assert {k: said[k] for k in more} == more
    assert reason in research.REASONS and (reason != "own-route" or said["use"])
    assert site.asked == [] and log_of(tmp_path)[-1]["sent"] is False and log_of(tmp_path)[-1]["reason"] == reason
    assert gw.stats()["hosts"] == {}


def test_a_search_engine_is_refused_and_a_page_of_the_same_name_is_not():
    pages = CFG["services"]["research"]["search_pages"]
    assert not engine("cloud.google.com", "/docs", pages) and not engine("notgoogle.com", "/search", pages)
    assert engine("www.google.fr", "/search", pages) and engine("search.brave.com", "/search", pages)


def test_every_host_with_a_route_of_its_own_is_refused_in_every_subdomain(route):
    gw, _, _ = route
    for name, svc in CFG["services"].items():
        for h in svc.get("hosts") or []:
            for host in (h.lstrip("."), "new." + h.lstrip(".")):
                with pytest.raises(Refused) as e:
                    gw.research.check(f"https://{host}/")
                assert e.value.body["reason"] == "own-route", (name, host)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.2.3", "192.168.1.4", "172.16.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                                     "224.0.0.1", "::1", "fe80::1%eth0", "fd00::1", "::ffff:10.0.0.1", "64:ff9b::a00:1", "2002:a00:1::", "x"])
def test_no_private_address_is_reached(address, monkeypatch):
    monkeypatch.setattr(research, "own_network", lambda ip: False)
    assert reachable(address) is False


def test_a_public_address_is_reached_unless_it_is_this_computers_own(monkeypatch):
    monkeypatch.setattr(research, "own_network", lambda ip: str(ip) == "8.8.4.4")
    assert reachable("8.8.8.8") and reachable("2606:4700::1111") and not reachable("8.8.4.4")


def test_a_name_with_one_private_address_is_refused(route):
    gw, site, _ = route
    site.names["rebind.example.org"] = ["93.184.216.34", "10.0.0.1"]
    status, said, _ = read(gw, "https://rebind.example.org/a")
    assert status == 403 and said["reason"] == "address" and site.asked == []


def test_every_check_is_made_again_at_a_redirect(route):
    gw, site, _ = route
    site.names["inside.example.org"] = ["192.168.0.7"]
    for to, reason in [("http://inside.example.org/a", "address"), ("https://www.google.com/search?q=x", "search-page"),
                       ("https://arxiv.org/abs/1", "own-route"), ("/s?q=" + LONG, "query-length"), ("ftp://example.org/x", "scheme")]:
        site.asked.clear()
        site.answers["https://example.org/a"] = (302, {"location": to}, b"")
        status, said, _ = read(gw, "https://example.org/a")
        assert said["reason"] == reason and said["redirectedTo"].endswith(to) and len(site.asked) == 1, said
    site.answers["https://example.org/a"] = (301, {"location": "/b"}, b"")
    assert read(gw, "https://example.org/a") == (200, b"<p>a lemma</p>", "https://example.org/b")


def test_a_circle_of_redirects_ends(route):
    gw, site, _ = route
    site.answers["https://example.org/a"] = (302, {"location": "/a"}, b"")
    status, said, _ = read(gw, "https://example.org/a")
    assert status == 502 and said["reason"] == "redirects" and len(site.asked) == 6


def test_it_needs_the_consent_at_each_request_and_names_a_zones_lock(route, tmp_path, monkeypatch):
    gw, site, _ = route
    site.answers["https://example.org/a"] = (302, {"location": "/b"}, b"")
    real = site.ask

    def withdrawn(t, address, **kw):                # taken back while the first request is under way
        consent.save({"web_research": False})
        return real(t, address, **kw)
    gw.research.ask = withdrawn
    status, said, _ = read(gw, "https://example.org/a")
    assert status == 403 and said["reason"] == "consent" and said["component"] == "web_research" and len(site.asked) == 1
    assert "→ Web research." in said["error"]
    zone = tmp_path / "zone.toml"
    zone.write_text('[zone]\nname = "the zone"\nlocked_off = ["web_research"]\n')
    monkeypatch.setenv("STEVIN_ZONE", str(zone))
    assert read(gw, "https://example.org/b")[1]["reason"] == "zone" and len(site.asked) == 1


def test_a_host_that_refuses_is_paused_and_another_is_not(route):
    gw, site, clock = route
    site.answers["https://busy.example.org/a"] = (429, {"retry-after": "120"}, b"")
    status, said, _ = read(gw, "https://busy.example.org/a")
    assert status == 429 and "HTTP 429" in said["error"]
    status, said, _ = read(gw, "https://busy.example.org/b")
    assert status == 503 and said["reason"] == "paused" and 0 < said["retryAfter"] <= 120 and len(site.asked) == 1
    assert read(gw, "https://example.org/a")[0] == 200
    clock.now += 121
    assert read(gw, "https://busy.example.org/b")[0] == 200


def test_the_days_cap_is_each_callers_own(route):
    gw, _, _ = route
    gw.research.svc["max_per_day"] = 2
    try:
        assert [read(gw, "https://example.org/a")[0] for _ in range(3)] == [200, 200, 429]
        assert read(gw, "https://example.org/a")[1]["reason"] == "capped" and read(gw, "https://example.org/a", "page")[0] == 200
    finally:
        gw.research.svc["max_per_day"] = 1000


def test_a_large_page_a_strange_kind_and_no_answer_are_said(route):
    gw, site, _ = route
    cap = CFG["services"]["research"]["max_bytes"]
    site.answers["https://example.org/big"] = (200, PAGE[0], b"x" * (cap + 1))
    site.answers["https://example.org/zip"] = (200, {"content-type": "application/zip"}, b"PK")
    site.answers["https://example.org/gone"] = (404, {}, b"")
    site.answers["https://example.org/down"] = TimeoutError("not finished after 60 s")
    big, kind = read(gw, "https://example.org/big")[1], read(gw, "https://example.org/zip")[1]
    assert big["reason"] == "too-large" and big["limit"] == cap and kind["reason"] == "content-type" and "application/zip" in kind["error"]
    assert read(gw, "https://example.org/gone")[:2] == (404, {"error": "example.org answered HTTP 404"})
    assert read(gw, "https://example.org/down")[0] == 504


def test_nothing_is_read_through_a_web_proxy(route, monkeypatch):
    gw, site, _ = route
    monkeypatch.setenv("https_proxy", "http://proxy.example:3128")
    assert read(gw, "https://example.org/a")[1]["reason"] == "web-proxy" and site.asked == []


def test_only_the_two_callers_tokens_open_it_and_the_client_passes_the_reason_on(route, monkeypatch):
    from corpus.egress import Egress
    gw, site, _ = route
    srv = ThreadingHTTPServer(("127.0.0.1", 0), egress.handler_for(gw))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        def get(url, **headers):
            q = urllib.parse.urlencode({"service": "research", "url": url})
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{base}/fetch?{q}", headers={"Authorization": "Bearer t", **headers}), timeout=30) as r:
                    return r.status, r.read(), r.headers.get("X-Upstream-Url")
            except urllib.error.HTTPError as e:
                return e.code, e.read(), None
        monkeypatch.delenv("https_proxy", raising=False)
        assert get("https://example.org/a")[0] == 401 and get("https://example.org/a", **{"X-Research-Token": "server-token"})[0] == 401
        assert site.asked == []
        assert get("https://example.org/a", **{"X-Research-Token": "research-token"}) == (200, b"<p>a lemma</p>", "https://example.org/a")
        assert get("https://example.org/a", **{"X-Server-Token": "server-token"})[0] == 200
        said, hook = [], consent.REFUSED.set(lambda c, what: said.append(c))
        try:
            client = Egress(base, "t")
            r = client.get("/fetch", {"service": "research", "url": "https://example.org/s?q=" + LONG}, headers={"X-Research-Token": "research-token"})
            assert r["refused"] and (r["reason"], r["limit"], r["length"]) == ("query-length", 160, 163) and said == []
            consent.save({"web_research": False})
            r = client.get("/fetch", {"service": "research", "url": "https://example.org/a"}, headers={"X-Research-Token": "research-token"})
            assert r["reason"] == "consent" and said == ["web_research"]                # the Chair's notice is written from it
        finally:
            consent.REFUSED.reset(hook)
    finally:
        srv.shutdown()


class Slow(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        body = b"a page of " + self.headers["Host"].encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body) + (5 if self.path == "/short" else 0)))
        self.end_headers()
        if self.path == "/drip":
            try:
                for _ in range(600):                # a byte now and then, for ever: no socket's own timeout ends it
                    self.wfile.write(b"x")
                    time.sleep(0.1)
            except OSError:
                return
        self.wfile.write(body)


def test_the_connection_goes_to_the_address_that_was_checked_and_ends_in_its_time(monkeypatch):
    """Over a real socket: the name is never looked up again, the Host is the name's, a page that breaks off is an error and
    not a short page, and one that drips is ended."""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def get(path, timeout=30, cap=1000):
            t = Target(f"http://no-such-name.example{path}", 500)
            t.port = srv.server_address[1]
            return research.ask(t, "127.0.0.1", headers={"User-Agent": "stevin"}, timeout=timeout, max_bytes=cap)
        status, headers, body = get("/a")
        assert status == 200 and headers["content-type"] == "text/plain" and body == b"a page of no-such-name.example"
        assert len(get("/a", cap=4)[2]) == 5                                       # one byte past the cap, to know it
        with pytest.raises(ConnectionError, match="broke off"):
            get("/short")
        with pytest.raises(TimeoutError, match="not finished"):
            get("/drip", timeout=1.0)
    finally:
        srv.shutdown()
