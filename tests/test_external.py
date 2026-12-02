"""A program as a client of the workspace (server/external.py, R-259 to R-261): its token and its routes, what it may
write and what it may never write, and rows read as records."""

import json

import pytest

from conftest import as_driver, as_program
from server import external
from server.app import make_app
from server.schema import AGENTS, EXTERNAL, SCHEMA, external_refusal
from server.store import validate

X = "/api/external"


@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path)


async def page_of(client, board="t"):
    r = await client.post(f"{X}/boards/{board}/pages", headers=as_program(client))
    assert r.status == 201, await r.text()
    return (await r.json())["page"]


async def write(client, kind, text, board="t", page="1", **more):
    return await client.post(f"{X}/pages/{board}/{page}/rows", json={"kind": kind, "text": text, **more}, headers=as_program(client))


def boards_on(tmp_path):
    return [p.name for p in tmp_path.iterdir() if p.is_dir()]


def log_of(tmp_path, board="t", page="1"):
    return [json.loads(line) for line in (tmp_path / board / f"{page}.jsonl").read_text().splitlines()][1:]


def test_a_program_writes_three_types_and_nothing_a_mark_rests_on():
    """The schema is where it is said (R-259, R-262): a text, a request, an adopt, an offered proof; never a statement, a signature, a
    certificate, a citation, a setting or a halt, which the agents' socket or the mathematician's page writes."""
    assert {n for n, e in SCHEMA.items() if EXTERNAL in e.writers} == {"text", "request", "adopt", "offer"}
    for t in ("statement", "signature", "certificate", "citation", "breakdown", "setting", "halt", "claim", "search", "forget"):
        assert external_refusal(t), t
        assert validate({"type": t, "id": "x", "via": "external", "client": "tester", "claimId": "c"}), t
    assert AGENTS in SCHEMA["certificate"].writers and EXTERNAL not in SCHEMA["certificate"].writers
    # the marker names its program
    ok = {"type": "request", "id": "rq", "claimId": "c", "verb": "ideas", "via": "external", "client": "tester"}
    assert validate(ok) is None
    assert "names the program" in validate({**ok, "client": "Not A Name"}) and "names the program" in validate({k: v for k, v in ok.items() if k != "client"})


async def test_the_routes_take_the_programs_token_from_this_machine_only(aiohttp_client, app, monkeypatch):
    client = await aiohttp_client(app)
    assert (await client.get(f"{X}/boards")).status == 403
    assert (await client.get(f"{X}/boards", headers={**as_driver(client), "X-Stevin-Client": "tester"})).status == 403    # the drivers' token is not it
    assert (await client.get(f"{X}/boards", headers={"Authorization": "Bearer wrong", "X-Stevin-Client": "tester"})).status == 403
    r = await client.get(f"{X}/boards", headers={"Authorization": f"Bearer {app['external_token']}"})
    assert r.status == 400 and "name the program" in (await r.json())["error"]
    assert (await client.get(f"{X}/boards", headers=as_program(client))).status == 200
    # and the program's token opens nothing of the page drivers'
    r = await client.get("/ws?board=t&page=1&author=agents", headers={"Authorization": f"Bearer {app['external_token']}"})
    assert r.status == 403
    assert (await client.put("/api/pages/t/1/papers/p1/pages", json={}, headers=as_program(client))).status in (400, 403, 404)
    monkeypatch.setattr("server.app.loopback_peer", lambda request: False)      # the same token from another machine
    assert (await client.get(f"{X}/boards", headers=as_program(client))).status == 403


async def test_a_mistyped_argument_never_makes_a_board(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    for name in ("--help", "-h", ".hidden", "_x", "a b"):
        r = await client.post(f"{X}/boards/{name}/pages", headers=as_program(client))
        assert r.status in (400, 404), name
        assert (await client.get(f"{X}/pages/{name}/1", headers=as_program(client))).status in (400, 404), name
    assert boards_on(tmp_path) == []
    # reading a page that does not exist makes none, on disk or in memory
    assert (await client.get(f"{X}/pages/t/1", headers=as_program(client))).status == 404
    assert (await write(client, "claim", "x")).status == 404
    assert app["pages"].page_names("t") == [] and boards_on(tmp_path) == []
    # a tutor page is the mathematician's to open
    r = await client.post(f"{X}/boards/t/pages", json={"kind": "tutor", "subject": "groups"}, headers=as_program(client))
    assert r.status == 400 and boards_on(tmp_path) == []
    made = await (await client.post(f"{X}/boards/t/pages", headers=as_program(client))).json()
    assert made["page"] == "1" and made["url"].endswith("/?board=t&page=1")
    listed = await (await client.get(f"{X}/boards/t", headers=as_program(client))).json()
    assert [p["page"] for p in listed["pages"]] == ["1"]


async def test_a_typed_row_stands_on_ink_and_says_a_program_wrote_it(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_of(client)
    ws = await client.ws_connect("/ws?board=t&page=1")
    assert (await ws.receive_json())["type"] == "hello"
    r = await write(client, "claim", "Every group of prime order is cyclic.")
    assert r.status == 201, await r.text()
    row = (await r.json())["row"]
    assert row["id"] == "stevin:t/1/c1" and row["type"] == "stevin.row" and row["ref"] == "c1" and row["kind"] == "claim"
    assert row["text"] == "Every group of prime order is cyclic." and row["marks"] == ["open"] and row["writtenBy"] == "program:tester"
    assert row["statement"] is None and row["signer"] is None and row["seq"] == 2 and row["url"].endswith("/?board=t&page=1")
    assert row["verbs"] == ["formalise", "prove", "ideas", "literature", "attack", "test"]
    text, claim = log_of(tmp_path)
    # the program's own event: typed text the server laid out, marked as a program's
    assert text["type"] == "text" and text["via"] == "external" and text["client"] == "tester" and text["author"] == "tester" and len(text["strokes"]) > 10
    # the row is the server's, on that ink (R-9), and says whose words it is
    assert claim["type"] == "claim" and claim["author"] == "server" and claim["proposedBy"] == "external" and claim["client"] == "tester"
    assert claim["strokeIds"] and all(s.startswith(text["id"] + ".") for s in claim["strokeIds"]) and "chairId" not in claim
    state = await (await client.get("/api/pages/t/1")).json()
    c = state["claims"][0]
    assert c["smallPrint"].startswith("written by the program tester") and c["record"]["proposed"] == {"by": "external", "replyId": None, "item": None, "client": "tester"}
    assert state["regions"][0]["claimIds"] == [c["id"]]              # a region of its own, as the Chair's typed row is
    # the page's sockets saw both events and the margin
    seen = [await ws.receive_json() for _ in range(3)]
    assert [m["type"] for m in seen] == ["text", "claim", "margin"]
    # the other kinds; a second claim does not land on the first one's ink
    for kind, said, ref in (("definition", "A group is cyclic when one element generates it.", "d1"), ("assumption", "Let p be a prime.", "a1"),
                            ("question", "Is every group of order 4 cyclic?", "q1"), ("note", "Work over finite groups only.", "n1"),
                            ("claim", "Every cyclic group is abelian.", "c2")):
        got = await (await write(client, kind, said, **({"defines": "cyclic group"} if kind == "definition" else {}))).json()
        assert got["row"]["ref"] == ref and got["row"]["kind"] == kind, got
    boxes = [e["box"] for e in log_of(tmp_path) if e["type"] == "text"]
    assert all(a["y1"] <= b["y0"] or b["y1"] <= a["y0"] or a["x1"] <= b["x0"] or b["x1"] <= a["x0"] for i, a in enumerate(boxes) for b in boxes[i + 1:])
    assert (await write(client, "exercise", "x")).status == 400 and (await write(client, "claim", "  ")).status == 400
    listed = await (await client.get(f"{X}/pages/t/1", headers=as_program(client))).json()
    assert [r["ref"] for r in listed["rows"]] == ["c1", "d1", "a1", "q1", "n1", "c2"] and listed["seq"] == 12
    assert all(r["seq"] == 12 and r["id"] == f"stevin:t/1/{r['ref']}" for r in listed["rows"])
    assert next(r for r in listed["rows"] if r["ref"] == "n1")["verbs"] == [] and next(r for r in listed["rows"] if r["ref"] == "a1")["verbs"] == ["formalise"]
    md = await (await client.get(f"{X}/pages/t/1/claims.md", headers=as_program(client))).text()
    assert md.startswith("# Claims on `t/1`") and "Every cyclic group is abelian." in md


async def test_no_socket_passes_for_a_program_and_a_program_is_never_the_mathematician(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_of(client)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"
    for s in (ws, agent):
        await s.send_json({"type": "request", "id": "rq-forged", "board": "t", "page": "1", "claimId": "c", "verb": "ideas", "via": "external", "client": "tester"})
        while True:
            m = await s.receive_json()
            if m.get("id") == "rq-forged":
                break
        assert m["type"] == "error" and "never from a socket" in m["reason"]
    assert log_of(tmp_path) == []


async def test_a_request_returns_a_job_at_once_and_starts_the_driver(aiohttp_client, app, tmp_path):
    spawned, touched = [], []

    class FakeProc:
        returncode = None
        def terminate(self): self.returncode = -15
        async def wait(self): return self.returncode

    async def fake_spawn(app_, board, page, since):
        spawned.append((board, page, since > 0))
        return FakeProc()

    app["autostart"], app["spawn_driver"] = True, fake_spawn
    app["checkpoints"].touch = lambda: touched.append(1)
    client = await aiohttp_client(app)
    await page_of(client)
    await write(client, "claim", "2 + 2 = 4.")
    await write(client, "note", "Keep it elementary.")
    rows = f"{X}/pages/t/1/rows"
    r = await client.post(f"{rows}/c1/requests", json={"verb": "formalise"}, headers=as_program(client))
    assert r.status == 202, await r.text()
    job = (await r.json())["job"]
    assert job["verb"] == "formalise" and job["row"] == "stevin:t/1/c1" and job["id"].startswith("rq-")
    ev = log_of(tmp_path)[-1]
    assert ev["type"] == "request" and ev["id"] == job["id"] and ev["verb"] == "formalise" and ev["via"] == "external" and ev["client"] == "tester"
    assert ev["seen"] == {"statementId": None, "lanes": []}     # it saw no job on the lane: the driver never takes it for a Stop (R-76, R-201)
    assert spawned == [("t", "1", True)]
    assert touched == []                     # a program's request is no action of the mathematician: the hold's checkpoint stays (R-108)
    # test is the page's "test examples"
    r = await client.post(f"{rows}/c1/requests", json={"verb": "test"}, headers=as_program(client))
    assert r.status == 202 and log_of(tmp_path)[-1]["verb"] == "test examples"
    # the row in full names its jobs
    whole = await (await client.get(f"{rows}/c1", headers=as_program(client))).json()
    assert [j["id"] for j in whole["jobs"]][0] == job["id"] and whole["jobs"][0]["ended"] is False and whole["certificate"] is None
    assert whole["costs"] == {"spent": None, "jobs": []} and whole["evidence"] == [] and whole["id"] == "stevin:t/1/c1"
    # Prove before the signature is refused (invariant 3), as is a verb the row does not take, and one nobody knows
    r = await client.post(f"{rows}/c1/requests", json={"verb": "prove"}, headers=as_program(client))
    assert r.status == 409 and "not signed" in (await r.json())["error"]
    r = await client.post(f"{rows}/n1/requests", json={"verb": "ideas"}, headers=as_program(client))
    assert r.status == 409 and (await r.json())["verbs"] == []
    for verb in ("sign", "verify", "reformalise", "formalise plan", None):
        assert (await client.post(f"{rows}/c1/requests", json={"verb": verb}, headers=as_program(client))).status == 400
    assert (await client.post(f"{rows}/c9/requests", json={"verb": "ideas"}, headers=as_program(client))).status == 404
    # a lane at work on the row takes no second request: on the page that would be its Stop
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await agent.send_json({"type": "progress", "id": "pg1", "board": "t", "page": "1", "claimId": whole["claimId"], "agent": "Genius", "lane": "genius", "text": "thinking"})
    while (await agent.receive_json()).get("id") != "pg1":
        pass
    r = await client.post(f"{rows}/c1/requests", json={"verb": "ideas"}, headers=as_program(client))
    assert r.status == 409 and (await r.json())["running"] == [{"lane": "genius", "agent": "Genius", "text": "thinking"}]
    await agent.close()
    n = len(log_of(tmp_path))
    # a job is stopped by naming it; the Stop is the page's own, naming the tap it cancels
    r = await client.post(f"{X}/pages/t/1/jobs/{job['id']}/stop", headers=as_program(client))
    assert r.status == 202 and (await r.json())["stopped"] == job["id"]
    stop = log_of(tmp_path)[-1]
    assert stop["stop"] is True and stop["cancels"] == job["id"] and stop["verb"] == "formalise" and stop["via"] == "external" and len(log_of(tmp_path)) == n + 1
    assert (await client.post(f"{X}/pages/t/1/jobs/rq-none/stop", headers=as_program(client))).status == 404
    # while a hold is on, nothing is asked for: the mathematician lifts it
    async def held():
        return {"held": {"reason": "spending"}}
    app["spend_proxy"].hold = held
    r = await client.post(f"{rows}/c1/requests", json={"verb": "literature"}, headers=as_program(client))
    assert r.status == 409 and "hold" in (await r.json())["error"] and len(log_of(tmp_path)) == n + 1


async def test_a_step_is_adopted_and_the_changes_say_so(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_of(client)
    q = (await (await write(client, "question", "Is D concentrated?")).json())["row"]
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    assert (await agent.receive_json())["type"] == "hello"
    await agent.send_json({"type": "reply", "id": "rp1", "board": "t", "page": "1", "author": "genius", "claimId": q["claimId"], "mode": "answer",
                           "outcome": "answered", "restated": "is D concentrated?", "short": "Yes.", "rounds": 1,
                           "steps": [{"kind": "claim", "label": "derived", "text": "Var D is a sum of covariances", "hypotheses": []}],
                           "further": [], "objections": []})
    while (await agent.receive_json()).get("id") != "rp1":
        pass
    since = q["seq"]
    got = await (await client.get(f"{X}/pages/t/1/changes?since={since}", headers=as_program(client))).json()
    assert [e["type"] for e in got["events"]] == ["reply"] and got["events"][0]["ref"] == "q1" and got["events"][0]["short"] == "Yes."
    assert got["seq"] == since + 1 and got["more"] is False and [r["ref"] for r in got["rows"]] == ["q1"]
    whole = await (await client.get(f"{X}/pages/t/1/rows/q1", headers=as_program(client))).json()
    assert whole["answers"][0]["steps"][0]["item"] == "s1"
    r = await client.post(f"{X}/pages/t/1/rows/q1/adopt", json={"reply": "rp1", "item": "s1"}, headers=as_program(client))
    assert r.status == 201, await r.text()
    row = (await r.json())["row"]
    assert row["text"] == "Var D is a sum of covariances" and row["kind"] == "claim" and row["writtenBy"] == "genius"
    adopt, claim = log_of(tmp_path)[-2:]
    assert adopt["type"] == "adopt" and adopt["via"] == "external" and adopt["client"] == "tester" and claim["adoptedBy"] == "tester"
    r = await client.post(f"{X}/pages/t/1/rows/q1/adopt", json={"reply": "rp1", "item": "s1"}, headers=as_program(client))
    assert r.status == 409 and (await r.json())["error"] == "already adopted"
    assert (await client.post(f"{X}/pages/t/1/rows/q1/adopt", json={"reply": "rp1", "item": "sign"}, headers=as_program(client))).status == 400
    got = await (await client.get(f"{X}/pages/t/1/changes?since={since + 1}", headers=as_program(client))).json()
    assert [(e["type"], e.get("client")) for e in got["events"]] == [("adopt", "tester"), ("claim", None)]
    # nothing new: the answer comes within the wait, empty, and never later
    import time
    t0 = time.monotonic()
    got = await (await client.get(f"{X}/pages/t/1/changes?since={got['seq']}&wait=0.5", headers=as_program(client))).json()
    assert got["events"] == [] and got["rows"] == [] and 0.4 < time.monotonic() - t0 < 3
    assert external.WAIT_MAX_S <= 10
    assert (await client.get(f"{X}/pages/t/1/changes?since=999", headers=as_program(client))).status == 400


def test_a_proved_rows_record_carries_what_a_citation_needs():
    """R-261: the sentence, the Lean statement and its read-back, who signed, and the certificate with the environment
    that graded it; `accepted` is derived from the steps again."""
    from server.store import fold
    ev = lambda seq, **e: {"board": "t", "page": "1", "seq": seq, "ts": 1000 + seq, "t0": 1000 + seq, **e}
    steps = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_kernel")]
    events = [ev(1, type="stroke", id="s1", points=[[0, 0, .5, 0, 0, 0], [5, 5, .5, 0, 0, 9]]),
              ev(2, type="claim", id="c", strokeIds=["s1"], prose="2 + 2 = 4", short="two", kind="claim", author="conjecturer"),
              ev(3, type="statement", id="st", claimId="c", name="two", theorem="Page.two", lean="theorem two : 2 + 2 = 4 := by sorry", readback="two and two make four"),
              ev(4, type="signature", id="sg", claimId="c", statementId="st", signer="Ada"),
              ev(5, type="certificate", id="ce", claimId="c", statementId="st", steps=steps, axioms=["propext"], solution="theorem two : 2 + 2 = 4 := by norm_num",
                 env={"toolchain": "leanprover/lean4:v4.99.0", "mathlibRev": "abc"}, machine="here", accepted=False),
              ev(6, type="breakdown", id="bd", claimId="c", certificateId="ce", text="By arithmetic.")]

    class Store:
        seq, board, page = 6, "t", "1"
        def __init__(self): self.events = events
        def evidence(self, cid): return []
    c = fold(events)["claims"][0]
    c.update(board="t", page="1")
    got = external.full(c, Store())
    assert got["id"] == "stevin:t/1/c1" and got["marks"] == ["proved"] and got["signer"] == "Ada" and got["writtenBy"] == "mathematician"
    assert got["statement"] == {"id": "st", "theorem": "Page.two", "lean": "theorem two : 2 + 2 = 4 := by sorry", "readback": "two and two make four", "signed": True}
    cert = got["certificate"]
    assert cert["accepted"] is True and cert["env"] == {"toolchain": "leanprover/lean4:v4.99.0", "mathlibRev": "abc"} and cert["axioms"] == ["propext"]
    assert cert["solution"].endswith("norm_num") and len(cert["solutionSha"]) == 16 and got["breakdown"] == "By arithmetic."
    # a statement written again after the signature is not the signed one: the record says so
    events.append(ev(7, type="statement", id="st2", claimId="c", name="two", theorem="Page.two", lean="theorem two : 2 + 2 = 5 := by sorry", readback="five"))
    c = fold(events)["claims"][0]
    c.update(board="t", page="1")
    assert external.record(c, 7)["statement"]["signed"] is False and external.record(c, 7)["signer"] is None


async def test_what_a_row_names_is_its_kinds_and_of_its_shape(aiohttp_client, app, tmp_path):
    """A definition's `defines` is one name, an assumption's `fixes` a list of names, a note's `about` a list of rows of
    the page (R-260): anything else is refused with what is expected, and nothing is written."""
    client = await aiohttp_client(app)
    await page_of(client)
    assert (await write(client, "claim", "Every cyclic group is abelian.")).status == 201
    n = len(log_of(tmp_path))
    for kind, more, said in (("note", {"about": 5}, "about is a note's"),
                             ("assumption", {"fixes": "x"}, "fixes is an assumption's"),
                             ("assumption", {"fixes": ["n", 7]}, "fixes is an assumption's"),
                             ("assumption", {"fixes": ["x" * 41]}, "at most 40"),
                             ("definition", {"defines": 7}, "defines is a definition's"),
                             ("definition", {"defines": "  "}, "defines is a definition's"),
                             ("claim", {"defines": "group"}, "defines is a definition's"),
                             ("claim", {"about": {"a": 1}, "fixes": [1, 2]}, "is a"),
                             ("note", {"about": ["c9"]}, "c9 is not on it"),
                             ("note", {"about": ["c1", "c4.2"]}, "c4.2 is not on it")):
        r = await write(client, kind, "Some text.", **more)
        assert r.status == 400 and said in (await r.json())["error"], (kind, more, r.status, await r.text())
    assert len(log_of(tmp_path)) == n
    # what each kind does take, as it is written
    assert (await write(client, "definition", "A group is cyclic when one element generates it.", defines=" cyclic   group ")).status == 201
    assert (await write(client, "assumption", "Let G be a group of order n.", fixes=["G", "n"])).status == 201
    assert (await write(client, "note", "Over finite groups only.", about=["c1", "c1.2"])).status == 201
    text_d, claim_d, text_a, claim_a, text_n, claim_n = log_of(tmp_path)[n:]
    assert text_d["defines"] == claim_d["defines"] == "cyclic group"
    assert text_a["fixes"] == claim_a["fixes"] == ["G", "n"] and text_n["about"] == claim_n["about"] == ["c1", "c1.2"]
    # the record's own check refuses such a shape on the typed text as on the row
    base = {k: v for k, v in text_a.items() if k not in ("seq", "ts")}
    assert validate(base) is None
    assert "fixes" in validate({**base, "fixes": "x"}) and "defines" in validate({**base, "defines": 7}) and "about" in validate({**base, "about": 5})


async def test_a_bad_shape_reaches_an_mcp_caller_as_the_tools_refusal(aiohttp_client, aiohttp_server, tmp_path):
    from mcpserver import service
    ws = await aiohttp_server(make_app(pages_root=tmp_path / "pages"))
    root = tmp_path / "install"
    (root / ".run").mkdir(parents=True)
    (root / ".run" / "external.token").write_text(ws.app["external_token"])
    mcp = await aiohttp_client(service.make_app({"server": {"port": ws.port}, "mcp": {"token_file": ".run/mcp.token"}}, root))
    headers = {"Authorization": f"Bearer {(root / '.run' / 'mcp.token').read_text().strip()}", "Accept": "application/json"}

    async def call(name, **args):
        r = await mcp.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, headers=headers)
        assert r.status == 200
        return (await r.json())["result"]
    assert not (await call("page_create", board="sd"))["isError"]
    for name, args in (("row_write", {"kind": "note", "text": "n", "about": 5}), ("row_write", {"kind": "assumption", "text": "a", "fixes": "x"}),
                       ("formalise", {"kind": "definition", "text": "d", "defines": 7})):
        got = await call(name, board="sd", page="1", **args)
        assert got["isError"] and got["structuredContent"]["status"] == 400 and " is a" in got["structuredContent"]["error"], got


def test_the_reserved_names_are_every_name_the_record_is_written_under():
    """Every name the code writes as an event's author, or a row's proposer, and every model role, is one no program takes."""
    import re
    from pathlib import Path
    from agents import driver
    from server import config, figures, install, lessons
    from server.schema import RESERVED_AUTHORS
    from server.store import CLIENT_NAME
    root = Path(__file__).resolve().parent.parent
    written = set()
    for d in ("server", "agents", "kernel", "recog", "corpus"):
        for f in (root / d).rglob("*.py"):
            written |= set(re.findall(r"""["'](?:author|proposedBy)["']:\s*["']([A-Za-z][A-Za-z _-]*)["']""", f.read_text()))
            written |= set(re.findall(r"""author=["']([A-Za-z][A-Za-z _-]*)["']""", f.read_text()))
    named = (written | set(lessons.AGENTS) | set(lessons.ROLE_AGENT) | set(lessons.ROLE_AGENT.values()) | set(driver.AGENT_OF_ROLE)
             | set(driver.AGENT_OF_LANE.values()) | set(config.CRITIC_ROLES + config.CHEAP_ROLES + config.OWN_MODEL_ROLES)
             | set(install.AGENTS_ROLES + install.PROVER_ROLES) | set(figures.FIGURE_AUTHORS))
    names = {n.lower() for n in named if CLIENT_NAME.match(n.lower())}
    assert names and names <= RESERVED_AUTHORS, names - RESERVED_AUTHORS


async def test_a_program_never_names_itself_after_a_writer_of_the_record(aiohttp_client, app, tmp_path):
    """R-259: a program cannot pass as an agent, the server or the mathematician, at its routes or in the record."""
    app["instance"] = {"author": "Ada"}
    client = await aiohttp_client(app)
    await page_of(client)
    for name in ("chair", "server", "genius", "critic", "formaliser", "conjecturer", "librarian", "experimenter", "kernel", "agents",
                 "browser", "mathematician", "script", "copy", "ada"):
        r = await client.get(f"{X}/pages/t/1", headers=as_program(client, name))
        assert r.status == 400 and "not the name of an agent" in (await r.json())["error"], name
        r = await client.post(f"{X}/pages/t/1/rows", json={"kind": "claim", "text": "x"}, headers=as_program(client, name))
        assert r.status == 400, name
    assert log_of(tmp_path) == []
    assert (await client.get(f"{X}/pages/t/1", headers=as_program(client, "chair-bot"))).status == 200
    ok = {"type": "request", "id": "rq", "claimId": "c", "verb": "ideas", "via": "external", "client": "tester", "author": "tester"}
    assert validate(ok) is None
    assert "own name" in validate({**ok, "client": "chair", "author": "chair"}) and "own name" in validate({**ok, "author": "chair"})
    row = {"type": "claim", "id": "c", "strokeIds": ["s"], "prose": "p", "short": "ext-claim", "author": "server", "proposedBy": "external"}
    assert validate({**row, "client": "tester"}) is None and "names the program" in validate({**row, "client": "genius"})


async def test_a_request_is_decided_on_the_page_as_it_stands_at_the_write(aiohttp_client, app, tmp_path):
    """Invariant 9: what lands on the page while the hold is asked is seen by the request's gates. Here a job starts on
    the Genius's lane meanwhile; the program's Ideas is refused as a second tap on that lane would be."""
    client = await aiohttp_client(app)
    await page_of(client)
    cid = (await (await write(client, "claim", "2 + 2 = 4.")).json())["row"]["claimId"]
    store = app["pages"].store("t", "1")

    async def hold_while_a_job_starts():
        store.append({"type": "progress", "id": "pg-meanwhile", "board": "t", "page": "1", "author": "genius", "claimId": cid,
                      "agent": "Genius", "lane": "genius", "text": "thinking"})
        return {}
    app["spend_proxy"].hold = hold_while_a_job_starts
    r = await client.post(f"{X}/pages/t/1/rows/c1/requests", json={"verb": "ideas"}, headers=as_program(client))
    assert r.status == 409 and "lane is at work" in (await r.json())["error"], await r.text()
    assert [e["type"] for e in log_of(tmp_path)][-1] == "progress"
