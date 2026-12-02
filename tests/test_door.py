"""The door of a basic install (server/door.py, doc/spec/7-platform/door.md): nothing but the pairing page to an unpaired
device, a link good once and for five minutes, a cookie per device that can be taken off, Origin and a CSRF token on
every request that changes something, consent turned on from a device only once confirmed on the computer, the
response headers on every page, and an authority that vouches for the door alone."""

import base64
import json
import subprocess

import pytest

import server.app as app_mod
from server import door
from server.app import make_app

# a WebSocket handshake's nonce: RFC 6455's sample, made here so that no scanner reads it as a key
NONCE = base64.b64encode(b"the sample nonce").decode()
REMOTE = "X-Test-Remote"          # the tests' stand-in for a peer on the network: the test client is always loopback
HOST = "192.0.2.7:8766"
ORIGIN = "https://192.0.2.7:8766"


@pytest.fixture
def door_app(tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "loopback_peer", lambda request: request.headers.get(REMOTE) is None)
    monkeypatch.setattr(door, "addresses", lambda: ["192.0.2.7"])
    monkeypatch.setattr(app_mod.consent, "consent_path", lambda: tmp_path / "consent.toml")
    a = make_app(pages_root=tmp_path / "pages", recogniser={}, kernel_url="http://127.0.0.1:1")
    a["instance"] = {}
    a["door"] = door.Door(tmp_path / "door-devices.json")
    a["door_names"] = frozenset()
    a["door_port"] = 8766
    return a


def remote(extra=None, *, origin=True, cookie=None, csrf=None):
    h = {REMOTE: "1", "Host": HOST}
    if origin:
        h["Origin"] = ORIGIN
    if cookie:
        h["Cookie"] = f"{door.COOKIE}={cookie}"
    if csrf:
        h[door.CSRF_HEADER] = csrf
    return {**h, **(extra or {})}


async def paired(client, label="tablet"):
    """A device paired the way a tablet is: a link asked for on the computer, claimed from the network."""
    d = await (await client.post("/api/door/pairing")).json()
    secret = d["urls"][0].split("#", 1)[1]
    r = await client.post("/api/door/claim", json={"secret": secret, "label": label}, headers=remote())
    assert r.status == 200, await r.text()
    cookie = r.headers["Set-Cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    value = cookie.split(";", 1)[0].split("=", 1)[1]
    me = await (await client.get("/api/me", headers=remote(cookie=value))).json()
    return value, me["csrf"], secret


@pytest.mark.parametrize("path", ["/", "/api/status", "/api/boards", "/app.js", "/api/consent"])
async def test_an_unpaired_device_reaches_nothing_but_the_pairing_page(aiohttp_client, door_app, path):
    client = await aiohttp_client(door_app)
    r = await client.get(path, headers=remote(origin=False), allow_redirects=False)
    assert r.status == 401
    r = await client.get("/", headers=remote(origin=False, extra={"Accept": "text/html"}), allow_redirects=False)
    assert r.status == 302 and r.headers["Location"] == "/pair"
    for open_path in ("/pair", "/pair.js"):
        assert (await client.get(open_path, headers=remote(origin=False))).status == 200


async def test_an_unpaired_socket_is_refused(aiohttp_client, door_app):
    client = await aiohttp_client(door_app)
    r = await client.get("/ws?board=b&page=1", headers=remote(extra={"Upgrade": "websocket", "Connection": "Upgrade",
                                                                        "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": NONCE}))
    assert r.status == 401


async def test_this_computer_is_not_concerned_by_the_door(aiohttp_client, door_app):
    client = await aiohttp_client(door_app)
    assert (await client.get("/api/boards")).status == 200
    assert "csrf" not in await (await client.get("/api/me")).json()


async def test_a_link_admits_one_device_once_and_its_secret_is_kept_only_as_a_hash(aiohttp_client, door_app, tmp_path):
    client = await aiohttp_client(door_app)
    cookie, _csrf, secret = await paired(client)
    assert (await client.get("/api/boards", headers=remote(cookie=cookie))).status == 200
    again = await client.post("/api/door/claim", json={"secret": secret, "label": "x"}, headers=remote())
    assert again.status == 403 and "spent or has expired" in (await again.json())["error"]
    stored = (tmp_path / "door-devices.json").read_text()
    assert secret not in stored and cookie.split(".", 1)[1] not in stored
    assert all(secret not in json.dumps(v) for v in door_app["door"].links)


async def test_a_link_expires_after_five_minutes(tmp_path):
    t = [1000.0]
    d = door.Door(tmp_path / "devices.json", clock=lambda: t[0])
    s, secs = d.new_link()
    assert secs == 300 and len(s) >= 32                      # 192 bits, base64
    t[0] += 301
    assert d.claim(s, "late", "198.51.100.9") == (None, "this link is spent or has expired: ask for a new one on the computer (./stevinctl door pair)")


async def test_repeated_failed_claims_are_limited(tmp_path):
    d = door.Door(tmp_path / "devices.json")
    for _ in range(door.CLAIMS_PER_MINUTE):
        assert d.claim("guess", "x", "198.51.100.9")[0] is None
    s, _ = d.new_link()
    value, why = d.claim(s, "x", "198.51.100.9")
    assert value is None and "too many tries" in why
    assert d.claim(s, "x", "198.51.100.10")[0] is not None           # another address is not held up


async def test_pairing_is_asked_for_on_the_computer_only(aiohttp_client, door_app):
    client = await aiohttp_client(door_app)
    cookie, csrf, _ = await paired(client)
    r = await client.post("/api/door/pairing", headers=remote(cookie=cookie, csrf=csrf))
    assert r.status == 403


async def test_a_change_from_a_device_needs_origin_and_its_own_csrf_token(aiohttp_client, door_app):
    client = await aiohttp_client(door_app)
    cookie, csrf, _ = await paired(client)
    other_cookie, other_csrf, _ = await paired(client, "phone")
    body = json.dumps({"web": False})
    ok = await client.put("/api/consent", data=body, headers=remote(cookie=cookie, csrf=csrf))
    assert ok.status == 200, await ok.text()
    assert (await client.put("/api/consent", data=body, headers=remote(cookie=cookie))).status == 403                       # no token
    assert (await client.put("/api/consent", data=body, headers=remote(cookie=cookie, csrf=other_csrf))).status == 403      # another device's
    assert (await client.put("/api/consent", data=body, headers=remote(cookie=cookie, csrf=csrf, origin=False))).status == 403
    foreign = remote(cookie=cookie, csrf=csrf, extra={"Origin": "https://evil.example"})
    assert (await client.put("/api/consent", data=body, headers=foreign)).status == 403


async def test_a_taken_off_device_reaches_nothing(aiohttp_client, door_app):
    client = await aiohttp_client(door_app)
    cookie, _csrf, _ = await paired(client)
    did = cookie.split(".", 1)[0]
    devices = (await (await client.get("/api/door")).json())["devices"]
    assert [d["label"] for d in devices] == ["tablet"]
    assert (await (await client.delete(f"/api/door/devices/{did}")).json())["revoked"] is True
    assert (await client.get("/api/boards", headers=remote(cookie=cookie))).status == 401


async def test_a_consent_turned_on_from_a_device_waits_for_the_computer(aiohttp_client, door_app):
    client = await aiohttp_client(door_app)
    cookie, csrf, _ = await paired(client)
    r = await client.put("/api/consent", data=json.dumps({"models": True}), headers=remote(cookie=cookie, csrf=csrf))
    assert r.status == 202 and (await r.json())["pending"] == ["models"]
    assert app_mod.consent.load().get("models") is not True
    # the device cannot confirm it, however it asks
    assert (await client.post("/api/consent/confirm", json={}, headers=remote(cookie=cookie, csrf=csrf))).status == 403
    r = await client.post("/api/consent/confirm", json={})              # the computer's own browser
    assert r.status == 200 and app_mod.consent.load().get("models") is True


@pytest.mark.parametrize("path", ["/", "/pair", "/api/boards"])
async def test_every_page_carries_the_security_headers(aiohttp_client, door_app, path):
    client = await aiohttp_client(door_app)
    r = await client.get(path)
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("script-src", 1)[1].split(";")[0]
    assert "frame-ancestors 'none'" in csp and "connect-src 'self'" in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Referrer-Policy"] == "no-referrer"


def test_the_gate_as_a_table():
    g = lambda **kw: door.gate(**{"local": False, "path": "/api/x", "method": "GET", "device": "d", "origin": ORIGIN,
                                   "csrf_ok": True, "websocket": False, **kw})
    assert g() is None and g(local=True, device=None) is None
    assert g(device=None)[0] == 401 and g(path="/pair", device=None) is None
    assert g(method="POST", csrf_ok=False)[0] == 403 and g(method="POST", origin=None)[0] == 403
    assert g(websocket=True, origin=None)[0] == 403 and g(websocket=True) is None
    assert g(path="/api/door/claim", device=None, method="POST", origin=None)[0] == 403


def openssl(*args):
    return subprocess.run(["openssl", *args], capture_output=True, text=True)


def test_the_authority_vouches_for_the_door_alone(tmp_path):
    tls = tmp_path / "tls"
    door.certificates(["192.0.2.7"], ["laptop.example"], tls)
    assert (tls / "ca.key").stat().st_mode & 0o077 == 0
    assert openssl("verify", "-CAfile", str(tls / "ca.crt"), str(tls / "server.crt")).returncode == 0
    # a certificate the same key signs for another site is refused by the constraint
    other = tmp_path / "other"
    other.mkdir()
    (other / "ext").write_text("subjectAltName=DNS:bank.example\n")
    assert openssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", str(other / "k"),
                   "-out", str(other / "csr"), "-subj", "/CN=bank.example").returncode == 0
    assert openssl("x509", "-req", "-in", str(other / "csr"), "-CA", str(tls / "ca.crt"), "-CAkey", str(tls / "ca.key"),
                   "-CAcreateserial", "-out", str(other / "crt"), "-days", "2", "-extfile", str(other / "ext")).returncode == 0
    bad = openssl("verify", "-CAfile", str(tls / "ca.crt"), str(other / "crt"))
    assert bad.returncode != 0 and "permitted subtree violation" in (bad.stdout + bad.stderr).lower()
    # an address the door no longer has: a new authority, which the tablet installs again
    assert "a new authority" in door.certificates(["192.0.2.8"], ["laptop.example"], tls)
    assert "certificates unchanged" == door.certificates(["192.0.2.8"], ["laptop.example"], tls)


def test_the_door_s_choice_is_kept_and_names_are_checked(tmp_path):
    p = tmp_path / "door.toml"
    door.save({"on": True, "names": ["laptop.example", "bad name", "-x"]}, p)
    assert door.load(p) == {"on": True, "names": ["laptop.example"]}
    assert door.load(tmp_path / "missing.toml") == {"on": False, "names": []}


def test_a_listed_address_goes_into_the_certificate_as_an_address(tmp_path):
    tls = tmp_path / "tls"
    door.certificates(["172.20.1.2"], ["192.168.137.1"], tls)        # WSL's own, and the hotspot's on the Windows side
    san = openssl("x509", "-in", str(tls / "server.crt"), "-noout", "-ext", "subjectAltName").stdout
    assert "IP Address:192.168.137.1" in san and "DNS:192.168.137.1" not in san
