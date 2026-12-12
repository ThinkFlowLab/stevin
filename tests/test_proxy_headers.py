"""What the metering proxy writes into its replies' headers (proxy/broker.py): no header line of the upstream's own, and
the admin cookie only ever the admin token."""

import http.client
import importlib
import socket
import sys
import threading
import urllib.request

import pytest


@pytest.fixture
def broker(monkeypatch, tmp_path):
    (tmp_path / "ups.json").write_text('{"default": "or", "upstreams": {"or": {"url": "http://127.0.0.1:9/api/v1", '
                                       '"kind": "openrouter", "key_file": ""}}}')
    monkeypatch.setenv("UPSTREAMS_FILE", str(tmp_path / "ups.json"))
    monkeypatch.delenv("UPSTREAM", raising=False)
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("ADMIN_TOKEN", "the-admin-token")
    sys.modules.pop("proxy.broker", None)
    yield importlib.import_module("proxy.broker")
    sys.modules.pop("proxy.broker", None)


def folded_reply() -> http.client.HTTPResponse:
    """A reply from a server that folds one header over two lines, read by http.client as the proxy reads it."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def answer():
        c, _ = srv.accept()
        c.recv(65536)
        c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nX-Folded: a\r\n Set-Cookie: x=1\r\n"
                  b"Server: up\r\nContent-Length: 2\r\n\r\n{}")
        c.close()
    threading.Thread(target=answer, daemon=True).start()
    conn = http.client.HTTPConnection("127.0.0.1", srv.getsockname()[1], timeout=5)
    conn.request("GET", "/")
    return conn.getresponse()


def test_a_folded_header_is_passed_on_unfolded(broker):
    resp = folded_reply()
    assert any("\n" in v for _, v in resp.getheaders())           # why: http.client keeps the fold's line break
    kept = broker.relayed_headers(resp)
    assert [k for k, _ in kept] == ["Content-Type", "X-Folded"], kept       # Content-Length and Server are the proxy's own
    assert dict(kept)["X-Folded"] == "a  Set-Cookie: x=1" and not any("\r" in k + v or "\n" in k + v for k, v in kept)


def test_the_admin_cookie_is_set_only_to_the_admin_token(broker):
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), broker.AdminHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/"

    def cookie(query, sent=None):
        req = urllib.request.Request(base + query, headers={"Cookie": f"broker_admin={sent}"} if sent else {})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.headers.get("Set-Cookie")
    try:
        assert cookie("?t=the-admin-token").startswith("broker_admin=the-admin-token;")
        assert cookie("?t=something-else", sent="the-admin-token") is None     # authorised by the cookie: it stays
        assert cookie("", sent="the-admin-token") is None
    finally:
        srv.shutdown()
