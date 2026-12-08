"""The kernel's and the sandbox's own token (server/bearer.py, a hosted installation)."""

from aiohttp import web

from server import bearer


async def ok(request):
    return web.json_response({"ok": True})


def app_with(table, root):
    app = web.Application(middlewares=[bearer.middleware(table, root)])
    app.router.add_get("/info", ok)
    app.router.add_post("/compile", ok)
    return app


async def test_no_token_file_configured_is_open(aiohttp_client, tmp_path):
    client = await aiohttp_client(app_with({}, tmp_path))
    assert (await client.post("/compile")).status == 200


async def test_token_required_except_info(aiohttp_client, tmp_path):
    (tmp_path / "k.token").write_text("s3cret\n")
    table = {"token_file": "k.token"}
    client = await aiohttp_client(app_with(table, tmp_path))
    assert (await client.get("/info")).status == 200
    assert (await client.post("/compile")).status == 401
    assert (await client.post("/compile", headers={"Authorization": "Bearer other"})).status == 401
    assert (await client.post("/compile", headers=bearer.headers(table, tmp_path))).status == 200


async def test_configured_but_missing_file_fails_closed(aiohttp_client, tmp_path):
    client = await aiohttp_client(app_with({"token_file": "missing.token"}, tmp_path))
    r = await client.post("/compile", headers={"Authorization": "Bearer "})
    assert r.status == 401 and "stevinctl start" in (await r.json())["error"]
