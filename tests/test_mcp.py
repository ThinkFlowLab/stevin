"""`stevin-mcp` (mcpserver/, R-263): the protocol's messages over one endpoint, with and without a handshake, the token and the origin check,
the list of tools and what is not on it, and every tool through a real workspace server's routes for a program."""

import asyncio
import json

import pytest

from mcpserver import service, tools
from server.app import make_app as workspace_app

TOOLS = ["stevin_status", "page_list", "page_create", "page_read", "row_write", "row_request", "row_read", "row_adopt", "job_stop",
         "page_changes", "page_export", "formalise", "mathlib_search", "lean_compile", "row_offer_proof", "archive_recheck"]


class Mcp:
    """A client of the protocol, as plain JSON-RPC over the endpoint."""

    def __init__(self, client, token):
        self.client, self.headers, self.n = client, {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}, 0

    async def rpc(self, method, params=None, **headers):
        self.n += 1
        r = await self.client.post("/mcp", json={"jsonrpc": "2.0", "id": self.n, "method": method, **({"params": params} if params is not None else {})},
                                   headers={**self.headers, **headers})
        assert r.status == 200 and r.content_type == "application/json", (r.status, await r.text())
        got = await r.json()
        assert got["jsonrpc"] == "2.0" and got["id"] == self.n
        return got

    async def call(self, name, **args):
        """A tool's (structured content, isError)."""
        got = (await self.rpc("tools/call", {"name": name, "arguments": args}))["result"]
        assert json.loads(got["content"][0]["text"]) == got["structuredContent"]       # the same, as text
        assert len(got["content"][0]["text"]) < 5_000_000
        return got["structuredContent"], got["isError"]

    async def ok(self, name, **args):
        data, err = await self.call(name, **args)
        assert not err, data
        return data


@pytest.fixture
async def mcp(aiohttp_client, aiohttp_server, tmp_path):
    """A workspace server on a port of its own, and `stevin-mcp` as its client."""
    pages = tmp_path / "pages"
    ws = await aiohttp_server(workspace_app(pages_root=pages, kernel_url="http://127.0.0.1:1"))
    root = tmp_path / "install"
    (root / ".run").mkdir(parents=True)
    (root / ".run" / "external.token").write_text(ws.app["external_token"] + "\n")
    app = service.make_app({"server": {"port": ws.port}, "mcp": {"token_file": ".run/mcp.token", "client": "sd-agent"}}, root)
    client = await aiohttp_client(app)
    m = Mcp(client, (root / ".run" / "mcp.token").read_text().strip())
    m.app, m.pages, m.root, m.workspace = app, pages, root, ws.app
    return m


def log_of(pages, board, page="1"):
    return [json.loads(line) for line in (pages / board / f"{page}.jsonl").read_text().splitlines()][1:]


async def test_the_endpoint_takes_this_machines_token_holders_only(mcp):
    c = mcp.client
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert (await c.post("/mcp", json=body)).status == 401
    assert (await c.post("/mcp", json=body, headers={"Authorization": "Bearer wrong"})).status == 401
    # the workspace's own tokens are not this server's
    assert (await c.post("/mcp", json=body, headers={"Authorization": f"Bearer {mcp.workspace['external_token']}"})).status == 401
    assert (await c.post("/mcp", json=body, headers=mcp.headers)).status == 200
    # a foreign page in a browser on this computer, and a name made to resolve here
    assert (await c.post("/mcp", json=body, headers={**mcp.headers, "Origin": "https://evil.example"})).status == 403
    assert (await c.post("/mcp", json=body, headers={**mcp.headers, "Host": "evil.example"})).status == 403
    assert (await c.get("/files/ex-1-ab/archive.zip")).status == 404           # no key: nothing said about what exists
    for path in ("/mcp", "/files/../mcp"):                                    # every other route keeps the token
        assert (await c.post(path, json=body)).status == 401
    info = await (await c.get("/info")).json()                   # open, and says nothing a token would protect
    assert info["name"] == "stevin-mcp" and info["endpoint"] == "/mcp" and info["tools"] == 16
    import stat
    assert stat.S_IMODE((mcp.root / ".run" / "mcp.token").stat().st_mode) == 0o600


async def test_the_protocols_messages(mcp):
    got = (await mcp.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}))["result"]
    assert got["protocolVersion"] == "2025-06-18" and got["capabilities"] == {"tools": {"listChanged": False}}
    assert got["serverInfo"]["name"] == "stevin-mcp" and "no tool signs" in got["instructions"]
    # a revision this server does not speak is answered with the newest it does; the client decides
    assert (await mcp.rpc("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}))["result"]["protocolVersion"] == service.LEGACY[0]
    assert (await mcp.rpc("ping"))["result"] == {}
    c = mcp.client
    r = await c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=mcp.headers)
    assert r.status == 202 and await r.text() == ""
    assert (await c.post("/mcp", json={"jsonrpc": "2.0", "id": 9, "result": {}}, headers=mcp.headers)).status == 202
    assert (await mcp.rpc("resources/list"))["error"]["code"] == -32601
    assert (await mcp.rpc("tools/call", {"name": "chair_say", "arguments": {}}))["error"]["code"] == -32602
    r = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={**mcp.headers, "MCP-Protocol-Version": "1999-01-01"})
    assert r.status == 400 and (await r.json())["error"]["data"]["supported"] == list(service.VERSIONS)
    r = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers={**mcp.headers, "MCP-Protocol-Version": "2025-06-18"})
    assert r.status == 200 and "resultType" not in (await r.json())["result"]
    assert (await c.post("/mcp", data=b"not json", headers=mcp.headers)).status == 400
    assert (await c.post("/mcp", json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}], headers=mcp.headers)).status == 400
    # no stream and no session
    r = await c.get("/mcp", headers={**mcp.headers, "Accept": "text/event-stream"})
    assert r.status == 405 and r.headers["Allow"] == "POST"
    assert (await c.delete("/mcp", headers=mcp.headers)).status == 405


async def test_the_protocol_without_a_handshake(mcp):
    """The stateless revision: every request names its version in its body and its headers, there is no initialize, and
    every result is complete and names the server."""
    c = mcp.client
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": {"name": "Science Discovery", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}

    async def post(method, params=None, *, name=None, version="2026-07-28", said=None, **drop):
        headers = {**mcp.headers, "MCP-Protocol-Version": version, "Mcp-Method": said or method, **({"Mcp-Name": name} if name else {})}
        for h in drop:
            headers.pop(h.replace("_", "-"), None)
        r = await c.post("/mcp", json={"jsonrpc": "2.0", "id": "a", "method": method, "params": {**(params or {}), "_meta": meta}}, headers=headers)
        return r.status, await r.json()

    status, got = await post("server/discover")
    d = got["result"]
    assert status == 200 and d["resultType"] == "complete" and d["supportedVersions"] == list(service.VERSIONS) and d["capabilities"] == {"tools": {}}
    assert d["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "stevin-mcp" and d["ttlMs"] > 0 and d["cacheScope"] == "private" and d["instructions"]
    status, got = await post("tools/list")
    assert status == 200 and [t["name"] for t in got["result"]["tools"]] == TOOLS and got["result"]["resultType"] == "complete" and got["result"]["ttlMs"] > 0
    status, got = await post("tools/call", {"name": "page_create", "arguments": {"board": "sd"}}, name="page_create")
    res = got["result"]
    assert status == 200 and res["resultType"] == "complete" and res["structuredContent"]["page"] == "1" and res["isError"] is False
    # the client's own name of itself is the name on the record
    await post("tools/call", {"name": "row_write", "arguments": {"board": "sd", "page": "1", "kind": "claim", "text": "x"}}, name="row_write")
    assert log_of(mcp.pages, "sd")[-1]["type"] == "claim" and log_of(mcp.pages, "sd")[-2]["client"] == "science-discovery"
    # a name a header cannot carry comes encoded
    status, got = await post("tools/call", {"name": "page_list", "arguments": {}}, name="=?base64?cGFnZV9saXN0?=")
    assert status == 200 and got["result"]["structuredContent"]["boards"][0]["board"] == "sd"
    # headers and body must say the same, and none may be missing
    for kw in ({"name": "page_read"}, {"said": "tools/list", "name": "page_create"}, {"version": "2025-11-25", "name": "page_create"}, {}):
        status, got = await post("tools/call", {"name": "page_create", "arguments": {"board": "other"}}, **kw)
        assert status == 400 and got["error"]["code"] == -32020 and "Header mismatch" in got["error"]["message"], kw
    status, got = await post("tools/list", Mcp_Method=True)
    assert status == 400 and got["error"]["code"] == -32020
    assert not (mcp.pages / "other").exists()
    # a version this server does not speak: said with the ones it does
    meta["io.modelcontextprotocol/protocolVersion"] = "2031-01-01"
    status, got = await post("tools/list", version="2031-01-01")
    assert status == 400 and got["error"] == {"code": -32022, "message": "Unsupported protocol version",
                                              "data": {"supported": list(service.VERSIONS), "requested": "2031-01-01"}}
    meta["io.modelcontextprotocol/protocolVersion"] = "2026-07-28"
    # what this revision took out, and what this server does not offer, is not found
    for gone in ("initialize", "ping", "resources/list", "subscriptions/listen"):
        status, got = await post(gone)
        assert status == 404 and got["error"]["code"] == -32601, gone
    status, got = await post("tools/call", {"name": "chair_say", "arguments": {}}, name="chair_say")
    assert got["error"]["code"] == -32602


async def test_the_tools_are_these_and_none_signs_or_lifts_a_hold(mcp):
    listed = (await mcp.rpc("tools/list"))["result"]["tools"]
    assert [t["name"] for t in listed] == TOOLS
    for t in listed:
        assert t["inputSchema"]["type"] == "object" and set(t["inputSchema"]["required"]) <= set(t["inputSchema"]["properties"]), t["name"]
        assert t["description"] and t["title"] and not any(w in t["name"] for w in ("sign", "hold", "consent", "chair", "mark", "limit"))
    # everything a tool does on a page is a route of a program that is a client: nothing else is in the module
    src = (tools.ROOT / "mcpserver" / "tools.py").read_text() + (tools.ROOT / "mcpserver" / "service.py").read_text()
    assert "/api/external" in src
    for other in ("/api/consent", "/api/hold", "/api/spending", "/api/storage", "/ws", "agents.token", "/certify", "/challenges", "api_key"):
        assert other not in src, other
    assert len(json.dumps(listed)) < 40_000


async def test_a_page_through_the_tools(mcp):
    made = await mcp.ok("page_create", board="sd")
    assert made["board"] == "sd" and made["page"] == "1" and made["url"].endswith("/?board=sd&page=1")
    row = (await mcp.ok("row_write", board="sd", page="1", kind="claim", text="Every group of prime order is cyclic."))["row"]
    assert row["id"] == "stevin:sd/1/c1" and row["type"] == "stevin.row" and row["writtenBy"] == "program:sd-agent" and row["marks"] == ["open"]
    await mcp.ok("row_write", board="sd", page=1, kind="note", text="Finite groups only.", about=["c1"])      # a page given as a number
    read = await mcp.ok("page_read", board="sd", page="1")
    assert [r["ref"] for r in read["rows"]] == ["c1", "n1"] and all(r["seq"] == read["seq"] for r in read["rows"])
    assert (await mcp.ok("page_list"))["boards"][0]["board"] == "sd" and (await mcp.ok("page_list", board="sd"))["pages"][0]["page"] == "1"
    job = (await mcp.ok("row_request", board="sd", page="1", row="c1", verb="formalise"))["job"]
    assert job["verb"] == "formalise" and job["row"] == "stevin:sd/1/c1"
    ev = log_of(mcp.pages, "sd")[-1]
    assert ev["type"] == "request" and ev["via"] == "external" and ev["client"] == "sd-agent"       # the name of [mcp] client
    whole = await mcp.ok("row_read", board="sd", page="1", row="c1")
    assert whole["jobs"][0]["id"] == job["id"] and whole["certificate"] is None
    got = await mcp.ok("page_changes", board="sd", page="1", since=read["seq"])
    assert [e["type"] for e in got["events"]] == ["request"] and got["rows"][0]["ref"] == "c1"
    assert (await mcp.ok("page_changes", board="sd", page="1", since=got["seq"], wait_s=0.3))["events"] == []
    assert (await mcp.ok("job_stop", board="sd", page="1", job=job["id"]))["stopped"] == job["id"]
    # a client that names itself writes under that name
    await mcp.rpc("tools/call", {"name": "row_write", "arguments": {"board": "sd", "page": "1", "kind": "question", "text": "Why?"}}, **{"X-Stevin-Client": "ScienceDiscovery"})
    assert log_of(mcp.pages, "sd")[-1]["client"] == "sciencediscovery"
    # refusals come back as the tool's error, with the workspace's own reason
    data, err = await mcp.call("row_request", board="sd", page="1", row="c1", verb="prove")
    assert err and "not signed" in data["error"] and data["status"] == 409 and data["url"].endswith("page=1")
    data, err = await mcp.call("row_offer_proof", board="sd", page="1", row="c1", lean="theorem t : True := trivial")
    assert err and "not signed" in data["error"]
    data, err = await mcp.call("row_request", board="sd", page="1", row="c1", verb="sign")
    assert err and "a verb is one of" in data["error"]
    data, err = await mcp.call("page_read", board="--help", page="1")
    assert err and "starts with a letter or a digit" in data["error"]
    data, err = await mcp.call("page_read", board="nowhere", page="1")
    assert err and data["status"] == 404 and not (mcp.pages / "nowhere").exists()
    data, err = await mcp.call("row_write", board="sd", page="1")
    assert err and data["error"] == "row_write needs kind, text"
    data, err = await mcp.call("row_adopt", board="sd", page="1", row="c1", reply="rp-none", item="s1")
    assert err and "no reply" in data["error"]


async def test_an_export_is_files_to_fetch_never_inline(mcp):
    await mcp.ok("page_create", board="sd")
    await mcp.ok("row_write", board="sd", page="1", kind="claim", text="2 + 2 = 4.")
    got = await mcp.ok("page_export", board="sd", page="1")
    assert got["status"] == "done" and got["export"].startswith("ex-") and [f["what"] for f in got["files"]] == ["archive", "claims"]
    for f in got["files"]:
        assert f["status"] == "ready" and f["bytes"] > 0 and len(f["sha256"]) == 64 and "path" not in f
        r = await mcp.client.get(f["url"].split("/", 3)[-1].join(["/", ""]))               # a plain GET, no header
        body = await r.read()
        assert r.status == 200 and len(body) == f["bytes"]
    assert str(mcp.root) not in json.dumps(got) and got["export"] not in json.dumps(got["files"])     # the key is not the id
    assert body.decode().startswith("# Claims on `sd/1`")
    assert len(json.dumps(got)) < 3000                               # addresses and hashes, never the files
    assert (await mcp.ok("page_export", job=got["job"]))["export"] == got["export"]      # asked again
    assert (await mcp.client.get("/files/ex-1-ab/../../mcp.token", headers=mcp.headers)).status in (400, 404)
    data, err = await mcp.call("page_export", board="sd", page="9")
    assert err and data["status"] == 404
    data, err = await mcp.call("page_export", board="sd", page="1", what=["everything"])
    assert err and "what lists" in data["error"]


async def test_formalise_writes_a_row_and_asks_the_formaliser(mcp):
    got = await mcp.ok("formalise", text="For every natural number n, n + 0 = n.")
    assert got["row"]["id"] == "stevin:scratch/1/c1" and got["job"]["verb"] == "formalise" and "page_changes" in got["next"]
    assert (got["board"], got["page"]) == ("scratch", "1") and got["url"].endswith("/?board=scratch&page=1")
    again = await mcp.ok("formalise", text="A natural number is even when it is twice another.", kind="definition", defines="even")
    assert again["row"]["id"] == "stevin:scratch/2/d1" and again["url"].endswith("page=2")     # one statement per page
    assert [e["verb"] for e in log_of(mcp.pages, "scratch", "2") if e["type"] == "request"] == ["formalise"]
    # a board named: a new page of it, never the mathematician's newest
    await mcp.ok("page_create", board="mine")
    await mcp.ok("row_write", board="mine", page="1", kind="claim", text="The mathematician's own claim.")
    got = await mcp.ok("formalise", text="Every prime is at least 2.", board="mine")
    assert got["row"]["id"] == "stevin:mine/2/c1" and [e["type"] for e in log_of(mcp.pages, "mine")].count("request") == 0
    # a page named: written there
    got = await mcp.ok("formalise", text="Every prime above 2 is odd.", board="mine", page="1")
    assert got["row"]["id"] == "stevin:mine/1/c2" and got["page"] == "1"
    data, err = await mcp.call("formalise", text="Why?", kind="question")
    assert err and "what the Formaliser states" in data["error"]


async def test_a_compile_is_asked_of_the_kernel_and_asked_about_again(mcp):
    gate = asyncio.Event()
    asked = []

    class Kernel:
        async def compile(self, source, names, timeout_s=None):
            asked.append((source, names, timeout_s))
            if "slow" in source:
                await gate.wait()
            bad = "sorry" in source
            return {"messages": [{"severity": "error", "line": 3, "col": 2, "text": "unsolved goals\n⊢ 0 < x + 1"}] if bad else [],
                    "axioms": {n: ["propext"] for n in names}, "seconds": 4.2, "machine": "here"}

    async def kernel():
        return Kernel()
    mcp.app["kernel"] = kernel
    got = await mcp.ok("lean_compile", source="theorem t : True := trivial", names=["t"])
    assert got["status"] == "done" and got["ok"] is True and got["axioms"] == {"t": ["propext"]} and got["compileSeconds"] == 4.2
    assert asked == [("theorem t : True := trivial", ["t"], 120.0)]
    got = await mcp.ok("lean_compile", source="theorem t : 0 < x + 1 := by sorry")
    assert got["ok"] is False and got["messages"][0]["text"].endswith("⊢ 0 < x + 1")
    # a compile that outlasts the wait is a job, asked about again with the same tool
    got = await mcp.ok("lean_compile", source="-- slow", wait_s=0.05)
    assert got["status"] == "running" and got["job"].startswith("compile-")
    assert (await mcp.ok("lean_compile", job=got["job"], wait_s=0.05))["status"] == "running"
    gate.set()
    assert (await mcp.ok("lean_compile", job=got["job"]))["status"] == "done"
    data, err = await mcp.call("lean_compile", job="compile-none")
    assert err and "no compile job" in data["error"]
    data, err = await mcp.call("lean_compile")
    assert err and "source is text" in data["error"]
    # the kernel runs no compile under 5 seconds: a shorter clock is refused, not taken as 5
    data, err = await mcp.call("lean_compile", source="theorem t : True := trivial", timeout_s=4)
    assert err and data["error"].endswith("timeout_s is the compile's own clock, 5 to 300 seconds")
    asked.clear()
    assert (await mcp.ok("lean_compile", source="theorem t5 : True := trivial", timeout_s=5))["status"] == "done"
    assert asked == [("theorem t5 : True := trivial", [], 5.0)]
    # a compile under way is stopped by naming it
    gate.clear()
    got = await mcp.ok("lean_compile", source="-- slow again", wait_s=0.05)
    assert (await mcp.ok("job_stop", job=got["job"]))["stopped"] == got["job"]
    assert (await mcp.ok("lean_compile", job=got["job"]))["status"] == "stopped"


async def test_mathlib_search_returns_what_the_index_holds(mcp, monkeypatch):
    from kernel import mathlib_index as mi
    from search import client as services
    decl = {"name": "Nat.add_zero", "kind": "theorem", "module": "Init.Core", "line": 1, "statement": "theorem Nat.add_zero (n : ℕ) : n + 0 = n", "doc": "adding zero"}
    monkeypatch.setattr(mi, "available", lambda db=None: True)
    monkeypatch.setattr(mi, "status", lambda db=None: {"rev": "abc"})
    monkeypatch.setattr(mi, "get", lambda name, db=None: decl if name == "Nat.add_zero" else None)
    monkeypatch.setattr(mi, "near", lambda name, typ=None, k=3, db=None: [])
    monkeypatch.setattr(mi, "by_title", lambda title, db=None: [])
    monkeypatch.setattr(mi, "search", lambda q, k=8, kinds=("theorem", "lemma"), db=None: [decl])

    async def loogle(query, *, expect_rev, cfg=None):
        return {"hits": [{"name": "Nat.add_zero"}, {"name": "Not.in_this_mathlib"}]}

    async def leansearch(query, *, expect_rev, k=8, cfg=None):
        return {"error": "LeanSearch is not answering (TimeoutError)"}
    monkeypatch.setattr(services, "loogle", loogle)
    monkeypatch.setattr(services, "leansearch", leansearch)
    got = await mcp.ok("mathlib_search", query="add zero")
    assert got["mode"] == "words" and got["mathlibRev"] == "abc" and got["hits"] == [{k: decl[k] for k in ("name", "kind", "module", "statement", "doc")} | {"source": "index"}]
    assert (await mcp.ok("mathlib_search", query="Nat.add_zero", mode="name"))["hits"][0]["name"] == "Nat.add_zero"
    got = await mcp.ok("mathlib_search", query="_ + 0 = _", mode="pattern")
    assert [h["name"] for h in got["hits"]] == ["Nat.add_zero"] and got["hits"][0]["source"] == "loogle"     # a hit the index does not hold is left out
    got = await mcp.ok("mathlib_search", query="adding zero changes nothing", mode="meaning")
    assert got["hits"] == [] and got["notes"] == ["LeanSearch: LeanSearch is not answering (TimeoutError)"]
    data, err = await mcp.call("mathlib_search", query="x", mode="everything")
    assert err and "mode one of" in data["error"]


async def test_a_recheck_is_a_job_on_an_archive_this_server_exported(mcp, monkeypatch):
    seen = []

    async def recheck(ctx, zip_path, fetch):
        seen.append((zip_path.name, fetch))
        return {"ok": True, "archive": str(zip_path), "pairs": []}
    monkeypatch.setattr(tools, "_recheck", recheck)
    await mcp.ok("page_create", board="sd")
    await mcp.ok("row_write", board="sd", page="1", kind="claim", text="2 + 2 = 4.")
    got = await mcp.ok("archive_recheck", board="sd", page="1")
    assert got["status"] == "done" and got["ok"] is True and seen == [("archive.zip", ("sd", "1"))]
    exported = await mcp.ok("page_export", board="sd", page="1", what=["archive"])
    got = await mcp.ok("archive_recheck", export=exported["export"])
    assert got["ok"] is True and seen[-1] == ("archive.zip", None)
    for bad in ("ex-1-ab", "../../etc"):
        data, err = await mcp.call("archive_recheck", export=bad)
        assert err and "no archive in the export" in data["error"]
    data, err = await mcp.call("archive_recheck", board="sd", page="7")
    assert err and data["status"] == 404


async def test_a_client_named_after_a_writer_of_the_record_writes_under_the_configured_name(mcp, tmp_path):
    """R-259: a name an agent, the server or the mathematician writes under is passed over, as one of the wrong shape is."""
    await mcp.ok("page_create", board="sd")
    for name in ("chair", "Genius", "server", "mathematician"):
        await mcp.rpc("tools/call", {"name": "row_write", "arguments": {"board": "sd", "page": "1", "kind": "note", "text": name}}, **{"X-Stevin-Client": name})
        ev = log_of(mcp.pages, "sd")[-2]
        assert ev["type"] == "text" and ev["client"] == ev["author"] == "sd-agent", (name, ev["client"])
    root = tmp_path / "other"
    (root / ".run").mkdir(parents=True)
    assert service.make_app({"mcp": {"client": "critic"}}, root)["client"] == "mcp"
    assert service.make_app({"mcp": {"client": "ada"}, "instance": {"author": "Ada"}}, root)["client"] == "mcp"
    assert service.make_app({"mcp": {"client": "sd-agent"}}, root)["client"] == "sd-agent"


async def test_the_same_work_is_one_job_and_more_than_the_bound_is_refused_at_once(mcp):
    gate = asyncio.Event()
    asked = []

    class Kernel:
        async def compile(self, source, names, timeout_s=None):
            asked.append(source)
            await gate.wait()
            return {"messages": [], "axioms": {}, "seconds": 1.0}

    async def kernel():
        return Kernel()
    mcp.app["kernel"] = kernel
    first = await mcp.ok("lean_compile", source="-- one", wait_s=0)
    assert (await mcp.ok("lean_compile", source="-- one", wait_s=0))["job"] == first["job"]       # the same source: the same job
    jobs = [first["job"]] + [(await mcp.ok("lean_compile", source=f"-- {i}", wait_s=0))["job"] for i in range(2, 5)]
    data, err = await mcp.call("lean_compile", source="-- five", wait_s=0)
    assert err and data["running"] == jobs and f"with job: {jobs[0]}" in data["error"] and "at most 4 compile" in data["error"]
    await asyncio.sleep(0.05)
    assert asked == ["-- one", "-- 2", "-- 3", "-- 4"]                                            # nothing queued
    gate.set()
    assert (await mcp.ok("lean_compile", job=jobs[0]))["status"] == "done"
    assert (await mcp.ok("lean_compile", source="-- five", wait_s=1))["status"] == "done"

    # one re-check at a time: the same page asked again is the running job; another page is refused with its id
    stuck = asyncio.Event()

    async def recheck(ctx, zip_path, fetch):
        await stuck.wait()
        return {"ok": True}
    tools_recheck, tools._recheck = tools._recheck, recheck
    try:
        for b in ("sd", "other"):
            await mcp.ok("page_create", board=b)
        got = await mcp.ok("archive_recheck", board="sd", page="1", wait_s=0)
        assert (await mcp.ok("archive_recheck", board="sd", page="1", wait_s=0))["job"] == got["job"]
        data, err = await mcp.call("archive_recheck", board="other", page="1", wait_s=0)
        assert err and data["running"] == [got["job"]] and f"ask archive_recheck again with job: {got['job']}" in data["error"]
        stuck.set()
        assert (await mcp.ok("archive_recheck", job=got["job"]))["status"] == "done"
    finally:
        tools._recheck = tools_recheck


def test_the_jobs_table_keeps_a_bounded_number_of_finished_jobs(monkeypatch):
    monkeypatch.setattr(tools, "JOBS_KEPT", 3)

    async def run():
        jobs = tools.Jobs()

        async def nothing():
            return {}
        ids = []
        for i in range(10):
            ids.append(jobs.start("compile", i, nothing, "lean_compile"))
            await asyncio.sleep(0)
        assert len(jobs.kept) <= 4 and ids[-1] in jobs.kept and ids[0] not in jobs.kept
    asyncio.run(run())


STAND_IN = """
import os, signal, subprocess, sys, time
if "ignore" in sys.argv[0]:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)       # a re-check that will not stop: inherited by its child
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(sys.argv[1] + ".pids", "w").write(f"{os.getpid()} {child.pid}")
time.sleep(120)
"""


def _gone(pid: int) -> bool:
    try:
        state = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return True
    return state in ("Z", "X")


async def _pids(zip_path):
    pids = zip_path.parent / "archive.zip.pids"
    for _ in range(200):
        if pids.exists() and pids.read_text():
            return [int(x) for x in pids.read_text().split()]
        await asyncio.sleep(0.05)
    raise AssertionError("the stand-in never started")


@pytest.mark.parametrize("name", ["stand_in.py", "stand_in_ignore.py"])
async def test_a_stopped_recheck_leaves_no_process_behind(mcp, monkeypatch, tmp_path, name):
    """A stand-in for kernel.recheck that spawns a child and sleeps; one of them ignores SIGTERM, so the group is killed."""
    script = tmp_path / name
    script.write_text(STAND_IN)
    monkeypatch.setattr(tools, "RECHECK_CMD", [tools.sys.executable, str(script)])
    monkeypatch.setattr(tools, "RECHECK_GRACE_S", 0.5)
    monkeypatch.setattr(tools, "STOP_WAIT_S", 5.0)
    zip_path = mcp.root / ".run" / "mcp-files" / "ex-1-ab" / "archive.zip"
    zip_path.parent.mkdir(parents=True)
    zip_path.write_bytes(b"not a zip")
    (zip_path.parent / tools.BOARD_FILE).write_text("sd\n")          # the board it was exported from
    got = await mcp.ok("archive_recheck", export="ex-1-ab", wait_s=0)
    pids = await _pids(zip_path)
    assert not any(_gone(p) for p in pids)
    assert (await mcp.ok("job_stop", job=got["job"]))["stopped"] == got["job"]
    assert all(_gone(p) for p in pids), pids                                  # the re-check and its child, before "stopped"
    assert (await mcp.ok("archive_recheck", job=got["job"]))["status"] == "stopped"
    assert not zip_path.with_suffix(".recheck.json").exists()


async def test_a_recheck_that_hangs_ends_on_its_clock_and_says_so(mcp, monkeypatch, tmp_path):
    script = tmp_path / "stand_in_ignore.py"
    script.write_text(STAND_IN)
    monkeypatch.setattr(tools, "RECHECK_CMD", [tools.sys.executable, str(script)])
    monkeypatch.setattr(tools, "RECHECK_PAIR_S", 1.0)
    monkeypatch.setattr(tools, "RECHECK_GRACE_S", 0.5)
    zip_path = mcp.root / ".run" / "mcp-files" / "ex-1-ab" / "archive.zip"
    zip_path.parent.mkdir(parents=True)
    zip_path.write_bytes(b"not a zip")
    (zip_path.parent / tools.BOARD_FILE).write_text("sd\n")          # the board it was exported from
    got = await mcp.ok("archive_recheck", export="ex-1-ab", wait_s=0)
    pids = await _pids(zip_path)
    got = await mcp.ok("archive_recheck", job=got["job"], wait_s=10)
    assert got["status"] == "failed" and "did not end within its clock of 1 s" in got["error"]
    assert all(_gone(p) for p in pids), pids


async def test_the_server_ending_stops_a_recheck_and_a_cut_download_leaves_no_part(mcp, monkeypatch, tmp_path):
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN)
    monkeypatch.setattr(tools, "RECHECK_CMD", [tools.sys.executable, str(script)])
    zip_path = mcp.root / ".run" / "mcp-files" / "ex-1-ab" / "archive.zip"
    zip_path.parent.mkdir(parents=True)
    zip_path.write_bytes(b"not a zip")
    (zip_path.parent / tools.BOARD_FILE).write_text("sd\n")          # the board it was exported from
    await mcp.ok("archive_recheck", export="ex-1-ab", wait_s=0)
    pids = await _pids(zip_path)
    await mcp.app["jobs"].close()
    assert all(_gone(p) for p in pids), pids

    # a download stopped half-way leaves no .part to be served or found
    from aiohttp import web
    started, release = asyncio.Event(), asyncio.Event()

    async def slow(request):
        r = web.StreamResponse()
        await r.prepare(request)
        await r.write(b"x" * 1000)
        started.set()
        await release.wait()
        return r
    app = web.Application()
    app.router.add_get("/api/external/slow", slow)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    dest = tmp_path / "archive.zip"
    task = asyncio.ensure_future(tools.Workspace(f"http://127.0.0.1:{port}", tmp_path / "none").download("/slow", "t", dest))
    await started.wait()
    await asyncio.sleep(0.1)
    assert (tmp_path / "archive.zip.part").exists()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    release.set()
    await runner.cleanup()
    assert not (tmp_path / "archive.zip.part").exists() and not dest.exists()


def test_kernel_recheck_turns_sigterm_into_stopping_its_runs(tmp_path):
    """What `_end` sends first: kernel.recheck cancels its work on SIGTERM (so its Lean runs are stopped by their own
    code), writes no result and ends with 143."""
    import signal
    import subprocess
    import sys
    script = tmp_path / "run.py"
    script.write_text(f"import asyncio, sys\nsys.path.insert(0, {str(tools.ROOT)!r})\nimport kernel.recheck as r\n"
                      "async def hang(*a, **k):\n    print('ready', flush=True)\n    try:\n        await asyncio.sleep(60)\n    finally:\n"
                      f"        open({str(tmp_path / 'cleaned')!r}, 'w').write('yes')\n"
                      "r.recheck = hang\nsys.exit(r.main(['x.zip', '--out', sys.argv[1]]))\n")
    out = tmp_path / "result.json"
    p = subprocess.Popen([sys.executable, str(script), str(out)], cwd=tools.ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert p.stdout.readline().strip() == b"ready"
    p.send_signal(signal.SIGTERM)
    said = p.communicate(timeout=20)[0].decode()
    assert p.returncode == 143 and "stopped" in said, said
    assert (tmp_path / "cleaned").read_text() == "yes" and not out.exists()


async def test_an_exported_file_is_fetched_by_its_key_alone_for_a_day(mcp):
    import os
    import time
    await mcp.ok("page_create", board="sd")
    await mcp.ok("row_write", board="sd", page="1", kind="claim", text="2 + 2 = 4.")
    got = await mcp.ok("page_export", board="sd", page="1", what=["claims"])
    url = "/" + got["files"][0]["url"].split("/", 3)[-1]
    key = url.split("/")[2]
    assert len(key) == 32 and (await mcp.client.get(url)).status == 200
    other = await mcp.ok("page_export", board="sd", page="1", what=["archive", "claims"])
    other_key = other["files"][0]["url"].split("/")[-2]
    assert other_key != key
    # a wrong key, another export's key for a name it holds not, a name outside the set: 404, never 401 or 403
    for bad in (f"/files/{'A' * 32}/claims.md", f"/files/{key[:-1]}{'B' if key[-1] != 'B' else 'C'}/claims.md", f"/files/{key}/archive.zip",
                f"/files/{key}/.key", f"/files/{got['export']}/claims.md"):
        assert (await mcp.client.get(bad)).status == 404, bad
    # past a day the key opens nothing, even before the sweep removes the files; the sweep removes them
    folder = mcp.root / ".run" / "mcp-files" / got["export"]
    old = time.time() - tools.EXPORT_KEPT_S - 60
    os.utime(folder, (old, old))
    assert (await mcp.client.get(url)).status == 404
    tools._sweep(folder.parent)
    assert not folder.exists() and (await mcp.client.get(url)).status == 404
    assert (await mcp.client.get("/" + other["files"][1]["url"].split("/", 3)[-1])).status == 200


async def test_no_hostname_or_local_path_travels_in_a_result(mcp, monkeypatch, tmp_path):
    import socket
    from pathlib import Path
    home, host = str(Path.home()), socket.gethostname()

    class Kernel:
        async def compile(self, source, names, timeout_s=None):
            return {"messages": [{"severity": "error", "line": 1, "col": 0, "text": f"file not found: {tools.ROOT}/kernel/lean/X.olean on {host}"}],
                    "axioms": {}, "seconds": 1.0, "machine": host}

    async def kernel():
        return Kernel()
    mcp.app["kernel"] = kernel
    got = await mcp.ok("lean_compile", source="import X")
    assert "machine" not in got and host not in json.dumps(got) and home not in json.dumps(got)
    assert got["messages"][0]["text"] == "file not found: <stevin>/kernel/lean/X.olean on this machine"
    script = tmp_path / "talk.py"
    script.write_text(f"""import json, sys
print("environment: graded by the kept earlier environment in {home}/lean on {host}")
json.dump({{"ok": True, "manifest_problems": [], "pairs": [{{"name": "a", "steps": [{{"name": "comparator", "ok": False,
          "detail": "{tools.ROOT}/kernel/lean/Solutions/a.lean: error"}}]}}], "versions_here": {{"toolchain": "v4", "machine": "{host}"}}}},
          open(sys.argv[3], "w"))
print("written: " + sys.argv[3])
""")
    monkeypatch.setattr(tools, "RECHECK_CMD", [tools.sys.executable, str(script)])
    zip_path = mcp.root / ".run" / "mcp-files" / "ex-1-ab" / "archive.zip"
    zip_path.parent.mkdir(parents=True)
    zip_path.write_bytes(b"not a zip")
    (zip_path.parent / tools.BOARD_FILE).write_text("sd\n")          # the board it was exported from
    got = await mcp.ok("archive_recheck", export="ex-1-ab", wait_s=10)
    said = json.dumps(got)
    assert got["status"] == "done" and got["export"] == "ex-1-ab" and "archive" not in got and got["versionsHere"] == {"toolchain": "v4"}
    assert home not in said and str(mcp.root) not in said and host not in said, said
    assert "~/lean on this machine" in got["log"] and got["pairs"][0]["steps"][0]["detail"].startswith("<stevin>/kernel")
