"""`stevin-mcp`: Stevin as a server of the Model Context Protocol (R-263, doc/spec/7-platform/mcp.md).

A process of its own (`./stevinctl mcp start`, `uv run python -m mcpserver.service`), on the loopback address only,
with a token of its own (`[mcp] token_file`, `.run/mcp.token`). It is one more client of the workspace server, through
the routes of a program that is a client (`server/external.py`), and of the kernel service for a compile; it holds
neither the page drivers' token nor a model's key, and reads no page's log itself.

The transport is the protocol's Streamable HTTP in its plainest form: one endpoint, `POST /mcp`, takes one JSON-RPC
message and answers a request with one JSON object (`application/json`); a notification is answered 202; a GET or a
DELETE of the endpoint is 405, since the server opens no stream and sends nothing unasked. Nothing is kept between
calls, so a restart of this process loses nothing but its own running jobs.

Both eras of the protocol are spoken on the one endpoint (`VERSIONS`). A request that carries its protocol version
in `params._meta` is the stateless protocol (`MODERN`): `server/discover`, `tools/list`, `tools/call`,
with the request's headers (`MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name`) checked against its body, and every
result marked complete. An `initialize` opens the handshake of the revisions before it (`LEGACY`: `initialize`, `ping`,
`tools/list`, `tools/call`); it starts no session here either, because nothing a later call does depends on it.

An exported file is fetched by its address alone, as a client's plain download does: the address holds the export's
key (192 bits from `secrets`), valid while the export is kept (a day) and for its files alone; a wrong or expired key
is 404, as a missing file is, so that the answer says nothing about what exists.

A request's `Host` and `Origin` are checked as the workspace server checks its own (`server/origin.py`): a foreign
page in a browser on the same computer is answered 403.

    POST /mcp                     server/discover | tools/list | tools/call; initialize | ping (JSON-RPC 2.0)
    GET  /files/{key}/{name}      a file `page_export` made: the export's key is the permission, no token
    GET  /info                    what this is; open, as the other services' /info

The tools are in `mcpserver/tools.py`. A tool's result is its structured content, and the same JSON as text for a
client that reads only text. A refusal is a tool error with its reason (`isError`), which the model that called can act
on; a protocol error is kept for a message that is not the protocol's.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import tomllib
from pathlib import Path

from aiohttp import web

from mcpserver import tools
from server import bearer
from server import origin as page_origin
from server.config import choose_kernel, load_config, mathlib_rev
from server.store import program_name

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("stevin.mcp")
MODERN = ("2026-07-28",)                                # the revisions without a handshake: the version travels in every request
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")     # the revisions opened by `initialize`; the first is offered to a client that names another
VERSIONS = MODERN + LEGACY
PROTOCOL_VERSION = "io.modelcontextprotocol/protocolVersion"
CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
SERVER_INFO = "io.modelcontextprotocol/serverInfo"
HEADER_MISMATCH, UNSUPPORTED_VERSION = -32020, -32022     # the protocol's own error codes
LIST_TTL_MS = 3_600_000                                 # the list of tools changes only with this server's code
NAME = "stevin-mcp"
BODY_MAX = 4 * 1024 * 1024
INSTRUCTIONS = (
    "Stevin is a mathematician's workspace: rows of a page (claims, definitions, assumptions, questions, notes), each with a mark that "
    "only Stevin computes: proved (its Lean kernel accepted a proof of the statement the person signed), refuted, known (a verbatim "
    "passage of the literature), or open. Work in this order: page_create; row_write the definitions, assumptions and claims; "
    "row_request formalise; tell the person to open the page's url, read the statement back and sign it (no tool signs); row_request "
    "prove, or row_offer_proof with a Lean proof of your own; page_changes to follow the work (it never waits longer than ten seconds: "
    "ask again); row_read for the result; page_export for the archive. Every row read is a record with the stable id "
    "stevin:<board>/<page>/<ref> and the seq it was read at: cite that. An open row is not evidence. Work started here spends the "
    "installation's daily limit and stops at a hold, which only the person lifts. Only the boards the person has opened to programs in "
    "Stevin's settings (the gear, Services, MCP) exist for you; a refusal that says so is for the person to act on.")


def version() -> str:
    try:
        return tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "0"


def _error(mid, code: int, message: str, status: int = 200) -> web.Response:
    return web.json_response({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}, status=status)


def _result(mid, result: dict) -> web.Response:
    return web.json_response({"jsonrpc": "2.0", "id": mid, "result": result})


def tool_result(data: dict, *, error: bool = False) -> dict:
    """A tool's answer: its structured content, and the same as text for a client that reads only text."""
    text = json.dumps(data, ensure_ascii=False)
    if len(text) > tools.RESULT_CHARS:
        data = {"error": f"the result is {len(text)} characters, more than a tool returns: page_export hands the page over as files"}
        text, error = json.dumps(data), True
    return {"content": [{"type": "text", "text": text}], "structuredContent": data, "isError": error}


def client_of(request: web.Request, meta: dict | None = None) -> str:
    """The name this program has on a page's record: `X-Stevin-Client` when the client sends one, else the name it
    gives of itself in a request of the stateless protocol, else `[mcp] client`. A name an agent, the server or the
    mathematician writes under is passed over, as a name of the wrong shape is (R-259)."""
    said = (meta or {}).get(CLIENT_INFO)
    for named in (request.headers.get("X-Stevin-Client"), said.get("name") if isinstance(said, dict) else None):
        if isinstance(named, str):
            named = re.sub(r"[^a-z0-9._-]+", "-", named.strip().lower()).lstrip("._-")[:40]
            if program_name(named, request.app["person"]):
                return named
    return request.app["client"]


async def call_tool(request: web.Request, params: dict, meta: dict | None = None) -> dict:
    name, args = params.get("name"), params.get("arguments")
    tool = tools.TOOLS.get(name) if isinstance(name, str) else None
    if tool is None:
        raise LookupError(f"Unknown tool: {name}")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return tool_result({"error": "arguments is an object"}, error=True)
    missing = [k for k in tool.required if args.get(k) is None]
    if missing:
        return tool_result({"error": f"{name} needs {', '.join(missing)}"}, error=True)
    from server import consent
    if not consent.access()["on"]:              # the door is closed: no tool works, a compile of the caller's own text included
        return tool_result({"error": consent.MCP_OFF, "consent": {"mcp": False}}, error=True)
    app = request.app
    ctx = tools.Context(ws=app["workspace"], client=client_of(request, meta), jobs=app["jobs"], files=app["files"],
                        files_url=f"{request.scheme}://{request.host}/files", kernel=app["kernel"])
    try:
        return tool_result(await tool.run(ctx, args))
    except tools.Refused as e:
        return tool_result({"error": e.reason, **e.more}, error=True)
    except Exception as e:  # noqa: BLE001  (a tool that fails says so to its caller; the traceback is this server's)
        log.exception("tool %s failed", name)
        return tool_result({"error": f"{name} failed: {type(e).__name__}: {tools.private(' '.join(str(e).split()))[:200]}"}, error=True)


def _header_name(value: str | None) -> str | None:
    """A header's value as the body would have it: plain, or the protocol's `=?base64?…?=` for what a header cannot carry."""
    if value is not None and value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2]).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
    return value


def _unsupported(mid, requested) -> web.Response:
    return web.json_response({"jsonrpc": "2.0", "id": mid, "error": {"code": UNSUPPORTED_VERSION, "message": "Unsupported protocol version",
                                                                    "data": {"supported": list(VERSIONS), "requested": requested}}}, status=400)


async def stateless(request: web.Request, mid, method: str, params: dict, meta: dict) -> web.Response:
    """A request of the protocol without a handshake (`MODERN`): its version is its own, its headers say what its body
    says, and its result is complete and names this server."""
    asked, stated = request.headers.get("MCP-Protocol-Version"), meta.get(PROTOCOL_VERSION)
    if stated is not None and stated not in MODERN:
        return _unsupported(mid, stated)
    said = {"MCP-Protocol-Version": (asked, stated), "Mcp-Method": (request.headers.get("Mcp-Method"), method),
            **({"Mcp-Name": (_header_name(request.headers.get("Mcp-Name")), params.get("name"))} if method == "tools/call" else {})}
    for header, (got, body) in said.items():
        if got != body:
            return _error(mid, HEADER_MISMATCH, f"Header mismatch: {header} header value {got!r} does not match body value {body!r}", 400)
    own = {"resultType": "complete", "_meta": {SERVER_INFO: {"name": NAME, "title": "Stevin", "version": request.app["version"]}}}
    if method == "server/discover":
        return _result(mid, {**own, "supportedVersions": list(VERSIONS), "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS,
                             "ttlMs": LIST_TTL_MS, "cacheScope": "private"})
    if method == "tools/list":
        return _result(mid, {**own, "tools": [t.listed() for t in tools.TOOLS.values()], "ttlMs": LIST_TTL_MS, "cacheScope": "private"})
    if method == "tools/call":
        try:
            return _result(mid, {**own, **await call_tool(request, params, meta)})
        except LookupError as e:
            return _error(mid, -32602, str(e))
    return _error(mid, -32601, f"Method not found: {method}", 404)


async def endpoint(request: web.Request) -> web.Response:
    try:
        msg = json.loads(await request.text())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error(None, -32700, "the body is not JSON", 400)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _error(None, -32600, "the body is one JSON-RPC 2.0 message (no batch)", 400)
    method, mid = msg.get("method"), msg.get("id")
    if not isinstance(method, str) or "id" not in msg:      # a notification, or a response of the handshake's era: taken, nothing to say
        return web.Response(status=202)
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    asked = request.headers.get("MCP-Protocol-Version")
    if asked is not None and asked not in VERSIONS:
        return _unsupported(mid, asked)
    if PROTOCOL_VERSION in meta or asked in MODERN:
        return await stateless(request, mid, method, params, meta)
    # the handshake's era: `initialize` first, by the client's own rule; nothing here depends on it
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return _result(mid, {"protocolVersion": wanted if wanted in LEGACY else LEGACY[0],
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": {"name": NAME, "title": "Stevin", "version": request.app["version"]},
                             "instructions": INSTRUCTIONS})
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": [t.listed() for t in tools.TOOLS.values()]})
    if method == "tools/call":
        try:
            return _result(mid, await call_tool(request, params))
        except LookupError as e:
            return _error(mid, -32602, str(e))
    return _error(mid, -32601, f"Method not found: {method}")


async def no_stream(request: web.Request) -> web.Response:
    """No stream is offered and no session is kept: the protocol's answer to a GET or a DELETE of the endpoint."""
    return web.Response(status=405, headers={"Allow": "POST"})


async def file_route(request: web.Request) -> web.StreamResponse:
    key, name = request.match_info["key"], request.match_info["name"]
    names = {n for n, _, _ in tools.EXPORT_FILES.values()}
    folder = tools.export_of(request.app["files"], key) if name in names else None
    path = folder / name if folder is not None else None
    if path is None or not path.is_file():
        raise web.HTTPNotFound(text="no such file")
    mime = next(m for n, m, _ in tools.EXPORT_FILES.values() if n == name)
    return web.FileResponse(path, headers={"Content-Type": mime, "Content-Disposition": f'attachment; filename="{name}"'})


async def info(request: web.Request) -> web.Response:
    return web.json_response({"name": NAME, "version": request.app["version"], "endpoint": "/mcp", "protocol": list(VERSIONS),
                              "tools": len(tools.TOOLS)})


def make_app(cfg: dict, root: Path = ROOT) -> web.Application:
    """The server from the merged configuration: `[mcp]` (its token file, the name it writes under, the re-checks it
    runs at once), `[server] port` for the workspace it is a client of."""
    table = {"token_file": ".run/mcp.token", **(cfg.get("mcp") or {})}
    bearer.ensure(bearer.token_path(table, root))
    token = bearer.middleware(table, root)

    @web.middleware
    async def token_or_key(request: web.Request, handler):
        """Every route behind the token but an exported file's, whose address holds its key (`file_route`)."""
        if request.method in ("GET", "HEAD") and request.path.startswith("/files/"):
            return await handler(request)
        return await token(request, handler)
    app = web.Application(client_max_size=BODY_MAX, middlewares=[page_origin.middleware(lambda _app: frozenset()), token_or_key])
    client = str(table.get("client") or "mcp")
    app["person"] = (cfg.get("instance") or {}).get("author")      # who works here: a name no program takes
    app["client"] = client if program_name(client, app["person"]) else "mcp"
    app["version"] = version()
    app["workspace"] = tools.Workspace(f"http://127.0.0.1:{int((cfg.get('server') or {}).get('port', 8765))}", root / ".run" / "external.token")
    app["jobs"] = tools.Jobs(at_once={**tools.AT_ONCE, "recheck": max(1, int(table.get("rechecks", 1)))})
    app["files"] = root / ".run" / "mcp-files"

    async def kernel():
        """The kernel a compile goes to: the first consent allows now that answers (invariant 6, server/consent.py)."""
        from agents.kernel_client import KernelClient
        from server import consent
        now = load_config(root)
        urls = consent.allowed_urls(now, "kernel")
        if not urls:
            raise tools.Refused(str(consent.Off("kernel", "not allowed outside, and nothing on a machine you control is configured")))
        url = urls[0] if len(urls) == 1 else (await choose_kernel(urls, mathlib_rev(now)))[0]
        return KernelClient(url, headers=bearer.headers(now.get("kernel", {}), root))
    app["kernel"] = kernel

    async def close(app_):
        await app_["jobs"].close()
    app.on_cleanup.append(close)
    app.router.add_post("/mcp", endpoint)
    app.router.add_route("GET", "/mcp", no_stream)
    app.router.add_route("DELETE", "/mcp", no_stream)
    app.router.add_get("/files/{key}/{name}", file_route)
    app.router.add_get("/info", info)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    from server import stevinlog
    stevinlog.install("mcp")
    cfg = load_config()
    table = cfg.get("mcp") or {}
    port = int(table.get("port", 8620))
    log.info("%s on http://127.0.0.1:%d/mcp (the token: %s)", NAME, port, table.get("token_file", ".run/mcp.token"))
    web.run_app(make_app(cfg), host="127.0.0.1", port=port, print=None, handler_cancellation=True)


if __name__ == "__main__":
    main()
