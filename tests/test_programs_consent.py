"""Consent to MCP (R-263, server/consent.py, server/external.py): the component and the boards a program may reach, as
stored, and the door that decides at every request of a program's route, for every program, `stevin-mcp` included."""

import json
from pathlib import Path

import pytest

from conftest import as_program
from mcpserver import service, tools
from server import consent as cs
from server.app import make_app

X = "/api/external"
ROOT = Path(__file__).resolve().parent.parent


def write_consent(path: Path, on: bool = True, boards=(), all_boards=False, new_boards=False) -> None:
    path.write_text("[consent]\n" + "".join(f"{c} = true\n" for c in cs.COMPONENTS if c != "mcp") + f"mcp = {'true' if on else 'false'}\n"
                    + "[mcp]\nboards = [" + ", ".join(json.dumps(b) for b in boards) + "]\n"
                    + f"all_boards = {'true' if all_boards else 'false'}\nnew_boards = {'true' if new_boards else 'false'}\n")


@pytest.fixture
def consent_file(tmp_path, monkeypatch):
    p = tmp_path / "consent.toml"
    monkeypatch.setenv("CONSENT_FILE", str(p))
    write_consent(p, all_boards=True, new_boards=True)
    return p


# ---- the stored consent -----------------------------------------------------------------------------------------------

def test_explicit_consent_starts_from_nothing(tmp_path):
    """A file that never named MCP, or none at all: the component off, no board ticked, neither All nor New boards."""
    assert cs.programs(tmp_path / "none.toml") == {"boards": [], "allBoards": False, "newBoards": False}
    assert cs.load(tmp_path / "none.toml")["mcp"] is False
    old = tmp_path / "old.toml"
    old.write_text("[consent]\nmodels = true\n")
    assert cs.load(old)["mcp"] is False and cs.programs(old) == {"boards": [], "allBoards": False, "newBoards": False}
    assert not cs.available(cs.access(old), "t")
    bad = tmp_path / "bad.toml"
    bad.write_text("[consent]\nmcp = true\n[mcp]\nboards = \"t\"\nall_boards = \"yes\"\n")      # of the wrong shape: nothing
    assert cs.programs(bad) == {"boards": [], "allBoards": False, "newBoards": False} and not cs.available(cs.access(bad), "t")


def test_the_selection_is_saved_with_consent_and_logged(tmp_path):
    p = tmp_path / "consent.toml"
    cs.save({"literature": True}, path=p, who="gear", domains=["arxiv.org"])
    cs.save({"mcp": True}, path=p, who="gear", mcp={"tick": "algebra"})
    cs.save({}, path=p, who="gear", mcp={"tick": "--x"})                       # no board's name: dropped
    cs.save({}, path=p, who="gear", mcp={"newBoards": True})
    assert cs.programs(p) == {"boards": ["algebra"], "allBoards": False, "newBoards": True}
    assert cs.load(p)["literature"] and cs.paper_domains(p) == ["arxiv.org"]     # what else the file holds is kept
    acc = cs.access(p)
    assert cs.available(acc, "algebra") and not cs.available(acc, "topology")
    cs.save({}, path=p, who="gear", mcp={"allBoards": True})
    assert cs.available(cs.access(p), "topology")
    cs.save({"mcp": False}, path=p, who="gear")
    assert not cs.available(cs.access(p), "algebra") and cs.programs(p)["boards"] == ["algebra"]    # the selection is kept
    cs.save({}, path=p, who="gear", mcp={"untick": "algebra", "allBoards": False})
    assert cs.programs(p) == {"boards": [], "allBoards": False, "newBoards": True}
    log = [json.loads(line) for line in p.with_suffix(".jsonl").read_text().splitlines()]
    assert {"added": ["algebra"]} == log[1]["changed"]["mcpBoards"] and log[1]["changed"]["mcp"] is True
    assert log[-1]["changed"]["mcpBoards"] == {"allBoards": False, "removed": ["algebra"]}
    # a tier leaves MCP as it is, and so does any other change
    cs.save({"mcp": True}, path=p, who="gear")
    cs.save(cs.TIERS[3], path=p, who="tier")
    assert cs.load(p)["mcp"] is True
    cs.save(cs.TIERS[1], path=p, who="tier")
    assert cs.load(p)["mcp"] is True and "mcp" not in cs.TIERS[1]


def test_starting_stevin_mcp_turns_the_component_on(consent_file, capsys):
    write_consent(consent_file, on=False, boards=["algebra"])
    assert cs.main(["mcp-started", "./stevinctl mcp start"]) == 0
    said = capsys.readouterr().out
    assert cs.load()["mcp"] is True and cs.programs()["boards"] == ["algebra"]
    assert "MCP is on" in said and "1 ticked board" in said and "may not make new boards" in said   # a selection made is kept
    assert json.loads(consent_file.with_suffix(".jsonl").read_text().splitlines()[-1])["who"] == "./stevinctl mcp start"
    # ./stevinctl calls it for `mcp start` by hand only: a start with the services leaves consent as it is, since the
    # process starts with them by default and the gear's check-mark is its switch (R-264)
    ctl = (ROOT / "stevinctl").read_text()
    assert 'mcp_consent "./stevinctl mcp start"' in ctl and ctl.count("mcp_consent ") == 1
    assert "if mcp_wanted || alive mcp; then start_one mcp || failed=1; fi" in ctl
    assert "server.consent mcp-started" in ctl
    cs.main(["show"])
    assert "MCP boards: algebra; new boards not allowed" in capsys.readouterr().out


def test_starting_stevin_mcp_with_nothing_opened_opens_every_board_and_says_so(consent_file, capsys):
    write_consent(consent_file, on=False)
    assert cs.main(["mcp-started", "./stevinctl mcp start"]) == 0
    said = capsys.readouterr().out
    assert cs.access() == {"on": True, "boards": [], "allBoards": True, "newBoards": True} and cs.available(cs.access(), "algebra")
    assert "All boards and New boards are ticked" in said and "untick them in the gear's Services tab" in said
    assert json.loads(consent_file.with_suffix(".jsonl").read_text().splitlines()[-1])["changed"] == {
        "mcp": True, "mcpBoards": {"allBoards": True, "newBoards": True}}
    # what the gear narrowed afterwards holds at the next start, whoever starts it
    cs.save({}, who="gear", mcp={"allBoards": False, "tick": "algebra"})
    cs.mcp_started("./stevinctl start ([mcp] autostart)")
    assert cs.programs() == {"boards": ["algebra"], "allBoards": False, "newBoards": True}
    # and with no consent file at all
    consent_file.unlink()
    cs.mcp_started("test")
    assert cs.programs() == {"boards": [], "allBoards": True, "newBoards": True}


def test_a_zones_lock_on_mcp_is_not_lifted_by_starting_it(consent_file, tmp_path, monkeypatch):
    z = tmp_path / "zone.toml"
    z.write_text('[zone]\nname = "z"\nlocked_off = ["mcp"]\n')
    monkeypatch.setenv("STEVIN_ZONE", str(z))
    assert "MCP stays off" in cs.mcp_started("test") and cs.load()["mcp"] is False


# ---- the door ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path / "pages")


async def made(client, board):
    r = await client.post(f"{X}/boards/{board}/pages", headers=as_program(client))
    assert r.status == 201, await r.text()
    r = await client.post(f"{X}/pages/{board}/1/rows", json={"kind": "claim", "text": "2 + 2 = 4."}, headers=as_program(client))
    assert r.status == 201, await r.text()


def routes(board):
    pg = f"{X}/pages/{board}/1"
    return [("GET", f"{X}/boards/{board}", None), ("POST", f"{X}/boards/{board}/pages", None), ("GET", pg, None),
            ("POST", pg + "/rows", {"kind": "claim", "text": "x"}), ("GET", pg + "/rows/c1", None),
            ("POST", pg + "/rows/c1/requests", {"verb": "ideas"}), ("POST", pg + "/rows/c1/adopt", {"reply": "r", "item": "s1"}),
            ("POST", pg + "/rows/c1/proofs", {"lean": "theorem x : True := trivial"}), ("POST", pg + "/jobs/rq-1/stop", None),
            ("GET", pg + "/changes?since=0", None), ("GET", pg + "/claims.md", None), ("GET", pg + "/archive", None),
            ("GET", pg + "/report.zip", None)]


async def answer(client, method, path, body):
    r = await client.request(method, path, json=body, headers=as_program(client))
    return r.status, (await r.json())["error"] if r.content_type == "application/json" and r.status >= 400 else None


async def test_with_mcp_off_every_route_refuses(aiohttp_client, app, consent_file):
    client = await aiohttp_client(app)
    await made(client, "algebra")
    write_consent(consent_file, on=False, all_boards=True, new_boards=True)
    for method, path, body in routes("algebra") + [("GET", f"{X}/status", None), ("GET", f"{X}/boards", None),
                                                    ("GET", f"{X}/mathlib?q=group", None), ("POST", f"{X}/boards/fresh/pages", None)]:
        status, error = await answer(client, method, path, body)
        assert status == 403 and error == cs.MCP_OFF, (path, status, error)
    assert not (app["pages"].root / "fresh").exists()
    # turned on again in the gear: the next request is let through, no restart
    write_consent(consent_file, on=True, boards=["algebra"])
    assert (await client.get(f"{X}/pages/algebra/1", headers=as_program(client))).status == 200


async def test_a_board_not_open_is_answered_as_one_that_is_not_there(aiohttp_client, app, consent_file):
    client = await aiohttp_client(app)
    await made(client, "algebra")
    await made(client, "secret")
    write_consent(consent_file, boards=["algebra", "gone"])
    for (method, path, body), (_, other, _) in zip(routes("secret"), routes("nosuch")):
        hidden, missing = await answer(client, method, path, body), await answer(client, method, other, body)
        assert hidden[0] == missing[0] == 404, (path, hidden, missing)
        assert hidden[1].replace("secret", "?") == missing[1].replace("nosuch", "?"), (hidden, missing)
        assert "open to programs" in hidden[1]
    assert app["pages"].page_names("secret") == ["1"] and not (app["pages"].root / "nosuch").exists()
    listed = await (await client.get(f"{X}/boards", headers=as_program(client))).json()
    assert [b["board"] for b in listed["boards"]] == ["algebra"] and set(listed) == {"boards"}
    archived = await (await client.get(f"{X}/boards?archived=1", headers=as_program(client))).json()
    assert [b["board"] for b in archived["boards"]] == ["algebra"]          # never the archived list
    assert (await client.get(f"{X}/pages/algebra/1", headers=as_program(client))).status == 200
    # the status names no board, and says what is in force
    st = await (await client.get(f"{X}/status", headers=as_program(client))).json()
    assert st["consent"]["mcp"] == {"on": True, "allBoards": False, "newBoards": False, "boardsOpen": 1,
                                    "where": "the gear's Services tab in Stevin, section MCP"}
    assert "secret" not in json.dumps(st) and "algebra" not in json.dumps(st)
    # All boards: every board, from the next request
    write_consent(consent_file, boards=["algebra"], all_boards=True)
    listed = await (await client.get(f"{X}/boards", headers=as_program(client))).json()
    assert sorted(b["board"] for b in listed["boards"]) == ["algebra", "secret"]
    assert (await client.get(f"{X}/pages/secret/1/rows/c1", headers=as_program(client))).status == 200
    # unticked again: closed at once
    write_consent(consent_file, boards=["algebra"])
    assert (await client.get(f"{X}/pages/secret/1/rows/c1", headers=as_program(client))).status == 404


async def test_a_new_board_needs_new_boards_and_is_ticked_at_its_creation(aiohttp_client, app, consent_file):
    client = await aiohttp_client(app)
    await made(client, "secret")
    write_consent(consent_file, boards=[])
    hidden = await answer(client, "POST", f"{X}/boards/secret/pages", None)
    missing = await answer(client, "POST", f"{X}/boards/fresh/pages", None)
    assert hidden[0] == missing[0] == 404 and hidden[1].replace("secret", "?") == missing[1].replace("fresh", "?")
    assert "New boards" in missing[1] and not (app["pages"].root / "fresh").exists()
    write_consent(consent_file, boards=[], new_boards=True)
    r = await client.post(f"{X}/boards/fresh/pages", headers=as_program(client))
    assert r.status == 201 and (await r.json())["page"] == "1"
    assert cs.programs()["boards"] == ["fresh"]
    # it is the program's to use; a second page on it needs no New boards
    write_consent(consent_file, boards=cs.programs()["boards"])
    assert (await client.post(f"{X}/boards/fresh/pages", headers=as_program(client))).status == 201
    assert (await client.post(f"{X}/pages/fresh/2/rows", json={"kind": "claim", "text": "1 = 1."}, headers=as_program(client))).status == 201
    # a board there is, not open: never made available by a program's new page
    write_consent(consent_file, boards=["fresh"], new_boards=True)
    status, error = await answer(client, "POST", f"{X}/boards/secret/pages", None)
    assert status == 409 and "choose another name" in error and app["pages"].page_names("secret") == ["1"]
    assert cs.programs()["boards"] == ["fresh"]


async def test_the_gear_shows_the_boards_there_are_and_ticks_them(aiohttp_client, app, consent_file):
    client = await aiohttp_client(app)
    await made(client, "algebra")
    await made(client, "topology")
    write_consent(consent_file, boards=["topology", "gone"])
    d = await (await client.get("/api/consent")).json()
    assert [r["component"] for r in d["rows"]][-1] == "mcp" and d["rows"][-1]["consented"] is True
    assert sorted((b["board"], b["ticked"]) for b in d["mcp"]["boards"]) == [("algebra", False), ("topology", True)]
    assert d["mcp"]["allBoards"] is False and d["mcp"]["newBoards"] is False
    r = await client.put("/api/consent/mcp", json={"board": "algebra", "on": True})
    assert r.status == 200 and {b["board"]: b["ticked"] for b in (await r.json())["mcp"]["boards"]} == {"algebra": True, "topology": True}
    assert cs.programs()["boards"] == ["algebra", "topology"]           # the ticked board that is gone is dropped with the change
    assert (await client.get(f"{X}/pages/algebra/1", headers=as_program(client))).status == 200
    for body in ({"board": "nosuch", "on": True}, {"allBoards": "yes"}, {"board": "algebra"}, {}, {"allBoards": True, "newBoards": True}):
        assert (await client.put("/api/consent/mcp", json=body)).status == 400, body
    assert (await (await client.put("/api/consent/mcp", json={"allBoards": True})).json())["mcp"]["allBoards"] is True
    assert (await (await client.put("/api/consent/mcp", json={"newBoards": True})).json())["mcp"]["newBoards"] is True
    # the component's own check-mark, as every other one
    r = await client.put("/api/consent", json={"mcp": False})
    assert r.status == 200 and cs.load()["mcp"] is False
    assert (await client.get(f"{X}/boards", headers=as_program(client))).status == 403
    # an archived board is no longer ticked
    write_consent(consent_file, boards=["algebra", "topology"])
    assert (await client.post("/api/boards/topology/archive")).status == 200
    assert cs.programs()["boards"] == ["algebra"]


def test_stevin_mcp_starts_with_the_services_by_default():
    """`[mcp] autostart` is on in the shipped configuration (R-263): consent, not the process, is the switch."""
    import tomllib
    assert tomllib.loads((ROOT / "config" / "endpoints.toml").read_text())["mcp"]["autostart"] is True


async def test_the_gear_shows_stevin_mcp_and_copies_its_token_on_the_computer_only(aiohttp_client, aiohttp_server, app, tmp_path, monkeypatch):
    """GET /api/mcp: running or not, by its open /info, and the address; GET /api/mcp/token: on the computer itself only,
    never cached, 404 before the server wrote it (R-263)."""
    from aiohttp import web
    token = tmp_path / "mcp.token"
    info = web.Application()
    info.router.add_get("/info", lambda request: web.json_response({"name": "stevin-mcp"}))
    fake = await aiohttp_server(info)
    app["config"] = {**app["config"], "mcp": {"port": fake.port, "token_file": str(token)}}
    client = await aiohttp_client(app)
    d = await (await client.get("/api/mcp")).json()
    assert d == {"running": True, "url": f"http://127.0.0.1:{fake.port}/mcp", "here": True}
    assert (await client.get("/api/mcp/token")).status == 404                  # not written yet
    token.write_text("t0ken\n")
    r = await client.get("/api/mcp/token")
    assert r.status == 200 and await r.text() == "t0ken" and "no-store" in r.headers["Cache-Control"]
    # a browser that is not the computer's own (a paired device, the front) sees the address but not the token
    import server.app as srv
    monkeypatch.setattr(srv, "loopback_peer", lambda request: False)
    assert (await (await client.get("/api/mcp")).json())["here"] is False
    r = await client.get("/api/mcp/token")
    assert r.status == 403 and "t0ken" not in await r.text()
    # nothing listening on its port: not running
    await fake.close()
    assert (await (await client.get("/api/mcp")).json())["running"] is False


# ---- stevin-mcp passes the door's refusals on --------------------------------------------------------------------------

@pytest.fixture
async def mcp(aiohttp_client, aiohttp_server, tmp_path, consent_file):
    from test_mcp import Mcp
    pages = tmp_path / "pages"
    ws = await aiohttp_server(make_app(pages_root=pages, kernel_url="http://127.0.0.1:1"))
    root = tmp_path / "install"
    (root / ".run").mkdir(parents=True)
    (root / ".run" / "external.token").write_text(ws.app["external_token"] + "\n")
    app = service.make_app({"server": {"port": ws.port}, "mcp": {"token_file": ".run/mcp.token", "client": "sd-agent"}}, root)
    m = Mcp(await aiohttp_client(app), (root / ".run" / "mcp.token").read_text().strip())
    m.pages, m.root = pages, root
    return m


async def test_the_tools_refuse_as_the_door_does(mcp, consent_file):
    await mcp.ok("page_create", board="sd")
    await mcp.ok("row_write", board="sd", page="1", kind="claim", text="2 + 2 = 4.")
    got = await mcp.ok("page_export", board="sd", page="1", what=["claims"])
    url = "/" + got["files"][0]["url"].split("/", 3)[-1]
    assert (await mcp.client.get(url)).status == 200
    # the board unticked: every tool on it is refused as for a board that is not there, and its export's key opens nothing
    write_consent(consent_file, boards=[])
    data, err = await mcp.call("page_read", board="sd", page="1")
    assert err and data["status"] == 404 and "open to programs" in data["error"]
    assert (await mcp.ok("page_list"))["boards"] == []
    assert (await mcp.client.get(url)).status == 404
    data, err = await mcp.call("archive_recheck", export=got["export"])
    assert err and "no archive in the export" in data["error"]
    # formalise without a page: on scratch, which needs New boards when it is not open
    data, err = await mcp.call("formalise", text="Every prime above 2 is odd.")
    assert err and "New boards" in data["error"] and not (mcp.pages / "scratch").exists()
    write_consent(consent_file, boards=[], new_boards=True)
    assert (await mcp.ok("formalise", text="Every prime above 2 is odd."))["board"] == "scratch"
    assert cs.programs()["boards"] == ["scratch"]
    # MCP off: every tool refuses, a compile of the caller's own text included, and so does every key
    write_consent(consent_file, on=False, all_boards=True)
    for name, args in (("stevin_status", {}), ("page_list", {}), ("lean_compile", {"source": "example : True := trivial"}),
                       ("mathlib_search", {"query": "group"})):
        data, err = await mcp.call(name, **args)
        assert err and data["error"] == cs.MCP_OFF, name
    assert (await mcp.client.get(url)).status == 404
    write_consent(consent_file, on=True, boards=["sd"])
    assert (await mcp.client.get(url)).status == 200                  # on again, the export's day not over
