"""The gateway's ways for a page's papers: arXiv's source and Crossref's record by DOI from templates, and
/fetch, a paper by its URL, for the workspace server's own token only and only from a host the author allowed."""

import io
import json
import os
import threading
import urllib.error
import urllib.request
from email.message import Message
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from proxy import egress
from proxy.egress import Gateway, build_url, handler_for, load_config, url_problem
from server import consent

CFG = load_config()


def test_source_and_work_are_built_from_templates():
    assert build_url(CFG, "arxiv", "source", ident="2502.08624") == ("https://arxiv.org/e-print/2502.08624", None)
    assert build_url(CFG, "crossref", "work", ident="10.4007/annals.2026.203.1.1") == ("https://api.crossref.org/works/10.4007/annals.2026.203.1.1", None)
    for bad in ("10.1/../../x?y", "https://evil.example", "not-a-doi"):
        url, _ = build_url(CFG, "crossref", "work", ident=bad)
        assert url is None or url.startswith("https://api.crossref.org/works/10."), bad
    assert build_url(CFG, "papers", "search", q="x")[0] is None, "the papers service has no template: only /fetch"


@pytest.mark.parametrize("url, ok", [("https://www.math.example.org/~a/notes.pdf", True), ("http://x.org/a.pdf", False),
                                     ("https://x.org:8443/a", False), ("https://u:p@x.org/a", False), ("https://10.0.0.1/a", False),
                                     ("https://[::1]/a", False), ("file:///etc/passwd", False), ("https://x.org/" + "a" * 2000, False)])
def test_what_url_may_be_fetched(url, ok):
    assert (url_problem(url) is None) == ok


class Reply(io.BytesIO):
    status = 200

    def __init__(self, body, ctype):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = ctype

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Upstream:
    def __init__(self):
        self.sent = []

    def open(self, req, timeout=None):
        self.sent.append(req.full_url)
        return Reply(b"%PDF-1.4 a paper", "application/pdf")


@pytest.fixture
def gw(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "ROOT", tmp_path)
    cfg = {**CFG, "gateway": {**CFG["gateway"], "log": "egress.jsonl", "cache": "cache"}}
    up = Upstream()
    g = Gateway(cfg, "agent-token", opener=up, server_token="server-token", sleep=lambda s: None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(g))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield g, up, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def get(base, path, **headers):
    req = urllib.request.Request(base + path, headers={"Authorization": "Bearer agent-token", **headers})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_fetch_is_the_servers_and_only_from_an_allowed_host(gw):
    g, up, base = gw
    path = "/fetch?service=papers&url=" + urllib.request.quote("https://www.math.example.org/notes.pdf", safe="")
    status, body = get(base, path)
    assert status == 401 and "workspace server only" in json.loads(body)["error"], "an agent's token is not enough"
    status, body = get(base, path, **{"X-Server-Token": "server-token"})
    assert status == 403 and json.loads(body)["ask"] == "www.math.example.org" and up.sent == []
    consent.save({}, domains=["www.math.example.org"])
    status, body = get(base, path, **{"X-Server-Token": "server-token"})
    assert status == 200 and body.startswith(b"%PDF") and up.sent == ["https://www.math.example.org/notes.pdf"]
    status, body = get(base, "/fetch?service=arxiv&url=https://arxiv.org/pdf/1", **{"X-Server-Token": "server-token"})
    assert status == 400, "no fetch by URL on a service with fixed hosts"


def test_fetch_needs_the_literature_consent_too(gw):
    g, up, base = gw
    consent.save({"literature": False}, domains=["www.math.example.org"])
    path = "/fetch?service=papers&url=" + urllib.request.quote("https://www.math.example.org/b.pdf", safe="")
    status, body = get(base, path, **{"X-Server-Token": "server-token"})
    assert status == 403 and "Literature search" in json.loads(body)["error"] and up.sent == []


def test_a_redirect_leaves_only_for_another_allowed_host():
    h = egress.SameService({"hosts": ["a.example.org"]})
    with pytest.raises(urllib.error.HTTPError) as e:
        h.redirect_request(None, None, 302, "Found", {}, "https://cdn.example.net/x.pdf")
    assert "cdn.example.net" in str(e.value.reason)


def test_the_domains_outlive_every_other_change_of_consent(tmp_path):
    f = tmp_path / "consent.toml"
    consent.save({"literature": True}, path=f, domains=["Www.Math.Example.org", "not a host", "127.0.0.1"])
    assert consent.paper_domains(f) == ["www.math.example.org"]
    consent.save(consent.TIERS[3], path=f)
    assert consent.paper_domains(f) == ["www.math.example.org"] and consent.load(f)["literature"] is False
    log = [json.loads(l) for l in f.with_suffix(".jsonl").read_text().splitlines()]
    assert log[0]["changed"]["paperDomains"] == {"added": ["www.math.example.org"], "removed": []}


# ---- works out of copyright: the Internet Archive by template, a page a web search found by its URL ----

def test_the_archive_is_asked_by_template_and_its_downloads_come_from_hosts_under_it():
    url, why = build_url(CFG, "archive", "search", q="creator:(plateau) AND year:(1873)", n=10)
    assert why is None and url.startswith("https://archive.org/advancedsearch.php?q=creator%3A%28plateau%29%20AND%20year%3A%281873%29&")
    assert build_url(CFG, "archive", "source", ident="statiqueexprime00platgoog")[0] == \
        "https://archive.org/download/statiqueexprime00platgoog/statiqueexprime00platgoog_text.pdf"
    assert build_url(CFG, "archive", "pdf", ident="../etc/passwd")[0] is None
    svc = CFG["services"]["archive"]
    assert egress.host_allowed(svc, "https://dn710907.ca.archive.org/0/items/x/x.pdf")       # the download's redirect
    assert not egress.host_allowed(svc, "https://archive.org.evil.example/x") and not egress.host_allowed(svc, "https://notarchive.org/x")
    assert not egress.host_allowed(svc, "http://archive.org/x")


def test_a_page_a_web_search_found_is_fetched_with_the_agents_token_under_the_web_consent(gw):
    g, up, base = gw
    path = "/fetch?service=web&url=" + urllib.request.quote("https://fr.wikisource.org/wiki/Statique", safe="")
    status, body = get(base, path)
    assert status == 200 and up.sent == ["https://fr.wikisource.org/wiki/Statique"], "any https host, the agents' own token"
    for bad in ("http://x.org/a.pdf", "https://10.0.0.1/a", "https://u:p@x.org/a"):
        status, _ = get(base, "/fetch?service=web&url=" + urllib.request.quote(bad, safe=""))
        assert status == 400, bad
    consent.save({"web": False})
    status, body = get(base, path.replace("Statique", "Autre"))
    assert status == 403 and "Web search and downloads" in json.loads(body)["error"] and len(up.sent) == 1
    svc = CFG["services"]["web"]
    assert egress.host_allowed(svc, "https://upload.wikimedia.org/a.pdf") and not egress.host_allowed(svc, "http://upload.wikimedia.org/a.pdf")
