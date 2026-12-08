"""Only the page this server served, and its own page drivers, reach the workspace server (server/origin.py): a foreign
website in the mathematician's browser, a rebound DNS name, a browser on this computer posing as the drivers."""

import aiohttp
import pytest

from conftest import as_driver
from server import bearer
from server.app import make_app
from server.origin import allowed_names, driver_token_ok, host_problem, origin_problem

NAMES = frozenset({"stevin.example"})


def app_at(tmp_path, **instance):
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    app["instance"] = instance                      # a computer's own: no public_origin
    return app


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765", "198.51.100.7:8766", "192.0.2.10",
                                  "stevin.example", "Stevin.Example.:443"])
def test_this_servers_names(host):
    assert host_problem(host, NAMES) is None


@pytest.mark.parametrize("host", [None, "", "evil.example:8765", "127.0.0.1.evil.example", "localhost.evil.example",
                                  "stevin.example.evil.example", "x:notaport"])
def test_other_names_refused(host):
    assert host_problem(host, NAMES) is not None


@pytest.mark.parametrize("origin, host", [
    (None, "127.0.0.1:8765"),                                      # no Origin: not a browser's foreign request
    ("http://127.0.0.1:8765", "127.0.0.1:8765"),
    ("http://localhost:8765", "localhost:8765"),
    ("https://198.51.100.7:8766", "198.51.100.7:8766"),          # the tablet over the door
    ("https://stevin.example", "stevin.example"),                  # through the front: Host without its default port
    ("https://stevin.example:443", "stevin.example"),
    ("http://[::1]:8765", "[::1]:8765"),
])
def test_same_origin(origin, host):
    assert origin_problem(origin, host) is None


@pytest.mark.parametrize("origin, host", [
    ("https://evil.example", "127.0.0.1:8765"),
    ("http://localhost:3000", "localhost:8765"),                   # another server on this computer
    ("http://127.0.0.1:8765", "localhost:8765"),                   # another name is another origin
    ("null", "127.0.0.1:8765"),                                    # a sandboxed paper, a file
    ("", "127.0.0.1:8765"),
    ("chrome-extension://abc", "127.0.0.1:8765"),
    ("https://stevin.example", "127.0.0.1:8765"),
])
def test_foreign_origin(origin, host):
    assert origin_problem(origin, host) == "foreign origin"


def test_names_from_config():
    assert allowed_names({"names": ["Laptop.local."]}, {"public_origin": "https://front.example/x"}) == {"laptop.local", "front.example"}
    assert allowed_names(None, None) == frozenset()


def test_driver_token():
    assert driver_token_ok("Bearer s3cret", "s3cret")
    assert not driver_token_ok("Bearer other", "s3cret")
    assert not driver_token_ok(None, "s3cret") and not driver_token_ok("Bearer ", "") and not driver_token_ok("Bearer x", None)


def test_token_file_is_the_accounts_alone(tmp_path):
    p = tmp_path / ".run" / "agents.token"
    t = bearer.ensure(p)
    assert len(t) >= 40 and (p.stat().st_mode & 0o777) == 0o600
    assert bearer.ensure(p) == t                                   # stable across restarts: a running driver keeps it
    assert bearer.agents_headers(p) == {"Authorization": f"Bearer {t}"}
    assert bearer.agents_headers(tmp_path / "missing") == {}


async def test_a_foreign_website_cannot_open_a_laptops_page(aiohttp_client, tmp_path):
    """The defect: with no public_origin (a laptop, Tier 2), a foreign origin opened the page's socket and wrote to it."""
    client = await aiohttp_client(app_at(tmp_path))
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect("/ws?board=t&page=1", origin="https://evil.example")
    assert e.value.status == 403
    assert not (tmp_path / "t").exists(), "a refused socket creates no page"
    ws = await client.ws_connect("/ws?board=t&page=1", origin=f"http://127.0.0.1:{client.port}")     # the page itself
    assert (await ws.receive_json())["type"] == "hello"


async def test_a_rebound_name_is_refused(aiohttp_client, tmp_path):
    """DNS rebinding: a foreign name resolving to this machine; the browser sends that name as Host and as Origin."""
    client = await aiohttp_client(app_at(tmp_path))
    for path in ("/", "/api/boards", "/api/consent"):
        r = await client.get(path, headers={"Host": f"evil.example:{client.port}"})
        assert r.status == 403, path
    with pytest.raises(aiohttp.WSServerHandshakeError):
        await client.ws_connect("/ws?board=t&page=1", origin=f"http://evil.example:{client.port}",
                                headers={"Host": f"evil.example:{client.port}"})


async def test_a_name_of_this_computers_own_is_allowed(aiohttp_client, tmp_path):
    app = app_at(tmp_path)
    app["config"] = {**app["config"], "server": {"names": ["laptop.local"]}}
    client = await aiohttp_client(app)
    r = await client.get("/api/boards", headers={"Host": f"laptop.local:{client.port}", "Origin": f"http://laptop.local:{client.port}"})
    assert r.status == 200


@pytest.mark.parametrize("method, path, body", [
    ("PUT", "/api/consent", {"models": True}),
    ("PUT", "/api/consent/domains", {"add": "evil.example"}),
    ("POST", "/api/pages/t/1/reports", {"action": "write"}),
])
async def test_state_changing_routes_refuse_a_foreign_origin(aiohttp_client, tmp_path, method, path, body):
    client = await aiohttp_client(app_at(tmp_path))
    r = await client.request(method, path, json=body, headers={"Origin": "https://evil.example"})
    assert r.status == 403 and "foreign origin" in await r.text()


async def test_a_browser_on_this_computer_is_not_the_drivers(aiohttp_client, tmp_path):
    """The mathematician's browser is a loopback peer too: without the drivers' token it is not one of them."""
    client = await aiohttp_client(app_at(tmp_path))
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect("/ws?board=t&page=1&author=agents")
    assert e.value.status == 403
    with pytest.raises(aiohttp.WSServerHandshakeError):
        await client.ws_connect("/ws?board=t&page=1&author=agents", headers={"Authorization": "Bearer guess"})
    ws = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    assert (await ws.receive_json())["type"] == "hello"
    r = await client.put("/api/pages/t/1/papers/pa-1/pages", json={}, headers={"X-JM-Author": "agents"})
    assert r.status == 403, "the old header alone is not the drivers'"
