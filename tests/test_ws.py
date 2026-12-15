import json
from server.migrate import CURRENT

import asyncio
import pytest

from server.app import make_app
from conftest import as_driver


@pytest.fixture
def app(tmp_path, tmp_path_factory):
    app = make_app(pages_root=tmp_path)
    # a run directory of its own, never the checkout's .run: a kernel this checkout runs would make a test's kernel
    # read as starting (`local_kernel_starting`), and the drivers' pid files there are not the test's
    app["run_dir"] = tmp_path_factory.mktemp("run")
    return app


def stroke(i):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "1", "author": "a", "t0": 1000 + i,
            "pointerId": 1, "pointerType": "pen", "tool": "pen", "colour": "graphite",
            "points": [[1.0, 2.0, 0.5, 0, 0, 0], [3.0, 4.0, 0.6, 0, 0, 16]]}


async def test_round_trip_and_reload(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    hello = await ws.receive_json()
    assert {k: v for k, v in hello.items() if k != "commit"} == {"type": "hello", "board": "t", "page": "1", "seq": 0}   # and the commit (R-143)

    await ws.send_json(stroke(1))
    ack = await ws.receive_json()
    assert ack == {"type": "ack", "id": "s-1", "seq": 1}

    await ws.send_json({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "a", "t0": 5, "strokeIds": ["s-1"]})
    ack = await ws.receive_json()
    assert ack == {"type": "ack", "id": "e-1", "seq": 2}

    r = await client.get("/api/pages/t/1")
    state = await r.json()
    assert state["strokes"] == [] and state["seq"] == 2

    r = await client.get("/api/pages/t/1/export")
    lines = [json.loads(l) for l in (await r.text()).splitlines()]
    assert lines[0] == {"type": "format", "id": "format", "version": CURRENT}            # the log names its format first
    assert [(l["type"], l["seq"]) for l in lines[1:]] == [("stroke", 1), ("erase", 2)]
    await ws.close()


async def test_broadcast_to_second_socket(aiohttp_client, app):
    client = await aiohttp_client(app)
    a = await client.ws_connect("/ws?board=t&page=1")
    b = await client.ws_connect("/ws?board=t&page=1")
    await a.receive_json(); await b.receive_json()
    await a.send_json(stroke(7))
    assert (await a.receive_json())["type"] == "ack"
    got = await b.receive_json()
    assert got["type"] == "stroke" and got["id"] == "s-7" and got["seq"] == 1
    await a.close(); await b.close()


async def test_errors(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_str("not json")
    assert (await ws.receive_json())["reason"] == "not JSON"
    await ws.send_json({"type": "stroke", "id": "x", "points": []})
    assert "without points" in (await ws.receive_json())["reason"]
    await ws.send_json(dict(stroke(1), page="2"))
    assert "another page" in (await ws.receive_json())["reason"]
    r = await client.get("/api/pages/t/1")
    assert (await r.json())["seq"] == 0
    r = await client.get("/api/pages/..%2Fx/1")
    assert r.status in (400, 404)
    await ws.close()


async def test_recognise_route_with_fake_recogniser(aiohttp_client, app, monkeypatch):
    import server.app as sa

    calls = []

    async def fake(kind, png, cfg, session=None, *, prompt=None):
        calls.append((kind, len(png), cfg["model"]))
        return {"kind": kind, "latex": "x + y", "text": "x + y", "description": "Diagram: a box", "model": cfg["model"],
                "machine": cfg["machine"], "seconds": 0.42, "raw": "x + y"}

    monkeypatch.setattr(sa, "recognise", fake)
    app["recogniser"] = {"url": "http://127.0.0.1:1/v1", "model": "m-one", "machine": "test-box", "prompt": "unified"}
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(stroke(1)); await ws.receive_json()
    await ws.send_json(stroke(2)); await ws.receive_json()

    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["s-1", "s-2"]})
    assert r.status == 200, await r.text()
    ev = await r.json()
    # the grouping still says what the ink looks like; one prompt reads it, whatever that kind is
    assert ev["type"] == "recognition" and ev["kind"] == "expression" and ev["prompt"] == "unified"
    assert ev["text"] == "x + y" and ev["description"] == "Diagram: a box"
    assert ev["model"] == "m-one" and ev["machine"] == "test-box" and ev["seq"] == 3
    assert set(ev["strokeIds"]) == {"s-1", "s-2"} and ev["render"]["width"] > 0
    assert calls and calls[0][0] == "unified" and calls[0][1] > 100
    got = await ws.receive_json()                       # broadcast to the page's sockets
    assert got["type"] == "recognition" and got["id"] == ev["id"]
    state = await (await client.get("/api/pages/t/1")).json()
    assert [x["id"] for x in state["recognitions"]] == [ev["id"]]

    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["s-1"], "kind": "diagram"})
    assert (await r.json())["kind"] == "diagram" and calls[-1][0] == "unified"   # the override labels the ink, not the model
    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["nope"]})
    assert r.status == 404
    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["s-1"], "kind": "scribble"})
    assert r.status == 400

    async def broken(kind, png, cfg, session=None, *, prompt=None):
        return {"error": "tunnel down", "seconds": 0.1}
    monkeypatch.setattr(sa, "recognise", broken)
    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["s-1"]})
    assert r.status == 502 and "tunnel down" in (await r.json())["error"]

    await ws.close()


async def test_recognise_without_a_recogniser_says_so(aiohttp_client, tmp_path):
    client = await aiohttp_client(make_app(pages_root=tmp_path, recogniser={}))
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(stroke(1)); await ws.receive_json()
    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["s-1"]})
    assert r.status == 503 and "no recogniser" in (await r.json())["error"]
    await ws.close()


async def test_restore_broadcast_carries_strokes(aiohttp_client, app):
    client = await aiohttp_client(app)
    a = await client.ws_connect("/ws?board=t&page=1")
    b = await client.ws_connect("/ws?board=t&page=1")
    await a.receive_json(); await b.receive_json()
    await a.send_json(stroke(3)); await a.receive_json(); await b.receive_json()
    await a.send_json({"type": "erase", "id": "e-3", "board": "t", "page": "1", "author": "a", "t0": 1, "strokeIds": ["s-3"]})
    await a.receive_json(); await b.receive_json()
    await a.send_json({"type": "restore", "id": "u-3", "board": "t", "page": "1", "author": "a", "t0": 2, "strokeIds": ["s-3"]})
    assert (await a.receive_json())["type"] == "ack"
    got = await b.receive_json()
    assert got["type"] == "restore" and [s["id"] for s in got["strokes"]] == ["s-3"] and got["strokes"][0]["points"]
    await a.close(); await b.close()


async def test_margin_pushed_to_every_socket_after_claim_events(aiohttp_client, app):
    client = await aiohttp_client(app)
    a = await client.ws_connect("/ws?board=t&page=1")
    b = await client.ws_connect("/ws?board=t&page=1")
    await a.receive_json(); await b.receive_json()
    await a.send_json(stroke(1)); await a.receive_json(); await b.receive_json()
    base = {"board": "t", "page": "1", "author": "conjecturer", "t0": 1}
    await a.send_json({"type": "claim", "id": "c-1", "strokeIds": ["s-1"], "prose": "arc", "short": "arc", "kind": "claim", **base})
    assert (await a.receive_json())["type"] == "ack"
    m = await a.receive_json()                      # the sender gets the fold too, so its own tap shows at once
    assert m["type"] == "margin" and m["seq"] == 2 and m["claims"][0]["marks"] == ["open"] and "strokes" not in m and m["agents"] == 0
    assert (await b.receive_json())["type"] == "claim"
    assert (await b.receive_json())["type"] == "margin"
    # a question on the recognition, answered from the other socket: both see it open, then closed
    store = app["pages"].store("t", "1")
    store.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 9, "strokeIds": ["s-1"],
                  "kind": "expression", "text": "Are", "model": "m", "machine": "b", "seconds": 0.1})
    # a question is the agents' (server/schema.py): asked from their socket, seen on both pages
    agents = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    assert (await a.receive_json())["agents"] == 1 and (await b.receive_json())["agents"] == 1     # the agents arrived
    await agents.send_json({"type": "question", "id": "q-1", "claimId": "", "recognitionId": "r-1", "text": "Are or Arc?", "options": ["Are", "Arc"], **base})
    assert (await a.receive_json())["type"] == "question"
    assert (await a.receive_json())["recognitions"][0]["openQuestion"]["id"] == "q-1"
    await b.receive_json(); await b.receive_json()
    await b.send_json({"type": "answer", "id": "an-1", "questionId": "q-1", "choice": 1, "board": "t", "page": "1", "author": "author1", "t0": 2})
    await b.receive_json()
    assert (await b.receive_json())["recognitions"][0]["openQuestion"] is None
    assert (await a.receive_json())["type"] == "answer"
    assert (await a.receive_json())["recognitions"][0]["openQuestion"] is None
    await a.send_json({"type": "request", "id": "rq-1", "claimId": "c-1", "verb": "prove", "board": "t", "page": "1", "author": "author1", "t0": 3})
    await a.receive_json()
    assert (await a.receive_json())["claims"][0]["smallPrint"] == "prove requested · waiting for the agents"
    await a.close(); await b.close(); await agents.close()


async def test_status_route(aiohttp_client, app, monkeypatch):
    import server.app as sa

    async def info(url):
        return {"kernel": "Lean 4", "toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib_rev": "abcdef0123456789", "machine": "wsl-box",
                "where": "laptop", "comparator": {"tag": "v4.33.0-rc2", "present": True}, "nanoda": {"enabled": True}, "landrun": {"real": False}}
    monkeypatch.setattr(sa, "kernel_info", info)
    app["proxy_cfg"] = {}
    app["models"] = sa.models_from_config({"upstream": {"openrouter": {"url": "https://openrouter.ai/api/v1"}},
                                           "agents": {"critic": {"model": "m", "machine": "cloud box"}, "formaliser": {"model": "m"},
                                                      "efforts": {"sheet": "medium", "toolkit": "medium"}},
                                           "recogniser": {"model": "qwen", "machine": "gpu (A40)"}})
    client = await aiohttp_client(app)
    d = await (await client.get("/api/status")).json()
    assert d["kernel"]["available"] and d["kernel"]["toolchain"].endswith("v4.33.0-rc2") and d["kernel"]["comparator_tag"] == "v4.33.0-rc2"
    assert d["kernel"]["machine"] == "wsl-box" and d["kernel"]["where"] == "laptop" and d["kernel"]["nanoda"] is True
    assert d["models"] == [{"role": "critic", "model": "m", "machine": "cloud box"},
                           {"role": "formaliser", "model": "m", "machine": "openrouter.ai (cloud, via proxy)"},
                           {"role": "recogniser", "model": "qwen", "machine": "gpu (A40)"}]
    assert d["budget"] == {"available": False, "reason": "proxy not configured"}

    async def down(url):
        return None
    monkeypatch.setattr(sa, "kernel_info", down)
    d = await (await client.get("/api/status")).json()
    assert d["kernel"]["available"] is False and "not answering" in d["kernel"]["reason"]


async def test_board_pages_new_and_delete(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    assert (await (await client.get("/api/boards/t")).json()) == {"board": "t", "pages": []}
    r = await client.post("/api/boards/t/pages")
    assert r.status == 201 and (await r.json())["page"] == "1"
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(stroke(1)); await ws.receive_json()
    r = await client.post("/api/boards/t/pages")
    assert (await r.json())["page"] == "2"
    pages = (await (await client.get("/api/boards/t")).json())["pages"]
    assert [(p["page"], p["strokes"], p["seq"]) for p in pages] == [("1", 1, 1), ("2", 0, 0)]
    assert pages[0]["bytes"] > 0 and pages[0]["modified"]
    # a tenth page sorts after the second
    for _ in range(8):
        await client.post("/api/boards/t/pages")
    assert [p["page"] for p in (await (await client.get("/api/boards/t")).json())["pages"]][-2:] == ["9", "10"]

    r = await client.delete("/api/pages/t/1")
    d = await r.json()
    assert r.status == 200 and d["trash"].startswith("t/.trash/1-") and d["trash"].endswith(".jsonl")
    got = await ws.receive_json()                                   # the open socket learns first
    assert got == {"type": "closed", "board": "t", "page": "1", "reason": "page deleted"}
    assert (await ws.receive()).type.name in ("CLOSE", "CLOSING", "CLOSED")
    assert (tmp_path / "t" / ".trash").is_dir() and not (tmp_path / "t" / "1.jsonl").exists()
    names = [p["page"] for p in (await (await client.get("/api/boards/t")).json())["pages"]]
    assert "1" not in names and len(names) == 9
    state = await (await client.get("/api/pages/t/1")).json()      # a fresh, empty page 1 if asked for again
    assert state["strokes"] == [] and state["seq"] == 0
    r = await client.delete("/api/pages/t/1")                        # opened by the GET above: a store exists, no file
    assert r.status == 200 and (await r.json())["trash"] is None
    assert (await client.delete("/api/pages/t/1")).status == 404
    assert (await client.delete("/api/pages/t/none")).status == 404


async def test_server_starts_a_driver_at_the_first_lasso_or_tap(aiohttp_client, app):
    spawned = []

    class FakeProc:
        returncode = None
        def terminate(self): self.returncode = -15
        async def wait(self): return self.returncode

    async def fake_spawn(app_, board, page, since):
        spawned.append((board, page, since > 0))
        return FakeProc()

    async def acked(ws, ev):                                        # send and wait for this event's own ack (broadcasts queue up too)
        await ws.send_json(ev)
        while True:
            m = await ws.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m

    app["autostart"] = True
    app["spawn_driver"] = fake_spawn
    client = await aiohttp_client(app)
    a = await client.ws_connect("/ws?board=t&page=1"); await a.receive_json()
    await acked(a, stroke(1))
    assert spawned == []                                            # opening a page and writing on it start nothing
    tap = {"type": "request", "id": "rq-1", "claimId": "c-x", "verb": "prove", "board": "t", "page": "1", "author": "w", "t0": 1}
    await acked(a, tap)
    assert spawned == [("t", "1", True)]                            # the first tap does, with the tap's clock
    b = await client.ws_connect("/ws?board=t&page=1"); await b.receive_json()
    await acked(b, dict(tap, id="rq-2"))
    assert len(spawned) == 1                                        # one driver per page, however many browsers
    agent = await client.ws_connect("/ws?board=t&page=2&author=agents", headers=as_driver(client)); await agent.receive_json()
    c = await client.ws_connect("/ws?board=t&page=2"); await c.receive_json()
    await acked(c, dict(tap, id="rq-3", page="2"))
    assert len(spawned) == 1                                        # page 2 already has agents on it
    app["pages"].drivers[("t", "1")].returncode = 0                 # the driver went idle and exited
    await acked(a, dict(tap, id="rq-4"))
    assert len(spawned) == 2                                        # the next tap brings it back
    # a driver whose session is just over takes this tap while it is on its way out: the server looks once more, shortly
    app["driver_recheck_s"] = 0.05
    await acked(a, dict(tap, id="rq-5"))
    assert len(spawned) == 2
    app["pages"].drivers[("t", "1")].returncode = 0
    await asyncio.sleep(0.3)
    assert len(spawned) == 3 and spawned[-1] == ("t", "1", True)    # a fresh session for that very tap
    assert (await (await client.get("/api/status")).json())["agents_autostart"] is True
    await a.close(); await b.close(); await c.close(); await agent.close()


async def test_a_lasso_is_read_and_its_region_lives_on_the_page(aiohttp_client, app):
    """The browser sends the lasso only: the region waits, recognising, until the Conjecturer's reading of the image
    arrives (no recogniser; sent here on the agents' socket), and every socket follows the region through its
    states; forget, order, move and a stale-making stroke push the margin, other strokes do not."""
    import asyncio

    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client)); await agent.receive_json()
    a = await client.ws_connect("/ws?board=t&page=1"); await a.receive_json()
    b = await client.ws_connect("/ws?board=t&page=1"); await b.receive_json()

    async def until(ws, pred, n=40):
        for _ in range(n):
            m = await asyncio.wait_for(ws.receive_json(), 5)
            if pred(m):
                return m
        raise AssertionError("never arrived")

    base = {"board": "t", "page": "1", "author": "a", "t0": 1}
    await a.send_json(stroke(1)); await until(a, lambda m: m.get("type") == "ack")
    lasso = {"type": "lasso", "id": "l-1", **base, "polygon": [[-10, -10], [200, -10], [200, 50], [-10, 50]], "strokeIds": ["s-1"], "region": True}
    await a.send_json(lasso)
    m = await until(b, lambda m: m.get("type") == "margin")
    assert [(g["lassoId"], g["state"]) for g in m["regions"]] == [("l-1", "recognising")]
    await agent.send_json({"type": "recognition", "id": "r-1", **base, "author": "conjecturer", "lassoId": "l-1", "strokeIds": ["s-1"],
                           "kind": "group", "text": "hello", "description": "Diagram: a box", "model": "m-one", "machine": "the page's model"})
    m = await until(b, lambda m: m.get("type") == "margin" and m["regions"] and m["regions"][0]["state"] != "recognising")
    g = m["regions"][0]
    assert g["state"] == "conjecturing" and g["recognitionId"] == "r-1"
    assert m["recognitions"][0]["lassoId"] == "l-1" and m["recognitions"][0]["description"] == "Diagram: a box"

    # a stroke elsewhere pushes no margin; one touching the region makes it stale and does
    await a.send_json(dict(stroke(2), id="s-far", points=[[500.0, 500.0, 0.5, 0, 0, 0]]))
    await until(a, lambda m: m.get("type") == "ack" and m["id"] == "s-far")
    await a.send_json(dict(stroke(3), id="s-in", points=[[300.0, 20.0, 0.5, 0, 0, 0], [150.0, 20.0, 0.5, 0, 0, 16]]))
    m = await until(b, lambda m: m.get("type") == "margin")          # the first margin b sees after s-far is s-in's
    assert m["regions"][0]["state"] == "stale" and m["regions"][0]["staleBy"] == "s-in"
    await a.send_json({"type": "erase", "id": "e-undo", **base, "strokeIds": ["s-in"]})     # undo: the region is fresh again
    m = await until(b, lambda m: m.get("type") == "margin")
    assert m["regions"][0]["state"] == "conjecturing" and m["regions"][0]["staleBy"] is None
    await a.send_json({"type": "restore", "id": "u-redo", **base, "strokeIds": ["s-in"]})   # redo: stale again
    m = await until(b, lambda m: m.get("type") == "margin")
    assert m["regions"][0]["state"] == "stale"

    for ev in ({"type": "order", "id": "o-1", **base, "rows": ["region:l-1"]},
               {"type": "move", "id": "m-1", **base, "lassoId": "l-1", "strokeIds": ["s-1"], "dx": 5, "dy": 0},
               {"type": "forget", "id": "f-1", **base, "lassoId": "l-1"}):
        await a.send_json(ev)
        got = await until(b, lambda m, t=ev["type"]: m.get("type") == t)      # the event itself, for the other tab
        assert got["id"] == ev["id"]
        m = await until(b, lambda m: m.get("type") == "margin")
    assert m["regions"] == [] and m["order"] == ["region:l-1"]
    await a.close(); await b.close(); await agent.close()


async def test_a_failed_reading_is_recorded_on_its_region(aiohttp_client, app):
    """A reading the Conjecturer could not make ends as a recognition with the error, so the region stops showing work."""
    import asyncio

    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1"); await ws.receive_json()
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client)); await agent.receive_json()
    await ws.send_json(stroke(1)); await ws.receive_json()
    await ws.send_json({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "a", "t0": 1,
                        "polygon": [[-10, -10], [200, -10], [200, 50]], "strokeIds": ["s-1"], "region": True})
    await agent.send_json({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "conjecturer", "t0": 2, "lassoId": "l-1",
                           "strokeIds": ["s-1"], "kind": "group", "error": "the Conjecturer could not read it: 502"})
    for _ in range(20):
        m = await asyncio.wait_for(ws.receive_json(), 5)
        if m.get("type") == "margin" and m["regions"] and m["regions"][0]["state"] == "done":
            break
    g = m["regions"][0]
    assert g["placeholder"] and g["error"].startswith("the Conjecturer could not read it") and m["recognitions"] == []
    await ws.close(); await agent.close()


async def test_the_benchs_reading_waits_for_a_recogniser_that_is_not_answering_yet(aiohttp_client, app, monkeypatch):
    """The recogniser is the bench's only: its route, with no lasso, still waits for a box that is loading."""
    import server.app as sa

    calls, probes = [], []

    async def loading(kind, png, cfg, session=None, *, prompt=None):
        calls.append(kind)
        if len(calls) == 1:                  # a model server still loading its weights: ssh hangs up at once
            return {"error": "ServerDisconnectedError: Server disconnected", "seconds": 0.01, "unreachable": True}
        return {"kind": kind, "latex": None, "text": "hello", "description": None, "model": cfg["model"],
                "machine": cfg["machine"], "seconds": 0.2, "raw": "hello"}

    async def health(cfg):
        probes.append(1)
        return {"ok": len(probes) > 1}
    monkeypatch.setattr(sa, "recognise", loading)
    monkeypatch.setattr(sa, "health", health)
    app["recogniser"] = {"url": "http://127.0.0.1:1/v1", "model": "m", "machine": "box", "prompt": "unified"}
    app["recog_poll_s"] = 0.01
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1"); await ws.receive_json()
    await ws.send_json(stroke(1)); await ws.receive_json()
    r = await client.post("/api/pages/t/1/recognise", json={"strokeIds": ["s-1"]})
    body = await r.json()
    assert r.status == 200 and body["text"] == "hello" and len(calls) == 2 and len(probes) == 2
    await ws.close()


async def test_the_status_says_a_kernel_testing_its_walls_is_starting_not_unreachable(aiohttp_client, app, monkeypatch, tmp_path):
    """The installation's own kernel answers only after its self-test (R-63): its live process makes it starting."""
    import os
    import server.app as sa

    async def none(url):
        return None
    monkeypatch.setattr(sa, "kernel_info", none)
    app["kernel_urls"] = ["http://127.0.0.1:8600"]
    app["run_dir"] = tmp_path / "run"                                  # not the checkout's own .run
    client = await aiohttp_client(app)
    assert not (await (await client.get("/api/status")).json())["kernel"].get("starting")      # no process: unreachable
    app["run_dir"].mkdir(parents=True)
    (app["run_dir"] / "kernel.pid").write_text(str(os.getpid()))
    d = (await (await client.get("/api/status")).json())["kernel"]
    assert d["starting"] is True and d["available"] is False and "walls" in d["reason"]
    assert not sa.local_kernel_starting(app["run_dir"], "http://10.0.0.5:8600")                # another machine's kernel


async def test_status_says_when_the_recogniser_is_not_answering(aiohttp_client, app, monkeypatch):
    import server.app as sa

    async def health(cfg):
        return {"ok": False, "error": "ClientConnectorError: refused"}
    monkeypatch.setattr(sa, "health", health)
    app["recogniser"] = {"url": "http://127.0.0.1:1/v1", "model": "m", "machine": "box", "prompt": "unified"}
    client = await aiohttp_client(app)
    d = await (await client.get("/api/status")).json()
    assert d["recogniser"] == {"available": False, "model": "m", "machine": "box", "url": "http://127.0.0.1:1/v1",
                               "reason": "ClientConnectorError: refused"}


async def test_adopt_makes_the_server_write_the_claim(app, aiohttp_client):
    """R-55: a step of a reply becomes a claim by one tap; the server writes it, open, with the reply's own text."""
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m

    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "cq", "strokeIds": ["s1"], "prose": "is it concentrated?", "short": "concentrated", "kind": "question"})
    await send(agent, {"type": "reply", "id": "rp1", "claimId": "cq", "mode": "answer", "outcome": "answered", "restated": "is D concentrated?",
                       "short": "Yes.", "rounds": 1, "steps": [{"kind": "claim", "label": "derived", "text": "Var D = sum of covariances", "hypotheses": ["A finite"]}],
                       "further": [{"kind": "question", "text": "for which A is it large?"}], "objections": []})
    assert (await send(ws, {"type": "adopt", "id": "ad0", "claimId": "cq", "replyId": "rp1", "item": "s7"}))["reason"] == "the reply has no s7"
    ack = await send(ws, {"type": "adopt", "id": "ad1", "claimId": "cq", "replyId": "rp1", "item": "s1"})
    assert ack["type"] == "ack" and ack["claimIds"] == ["c-rp1-s1"]          # the row it wrote, for ctrl+z
    assert (await send(ws, {"type": "adopt", "id": "ad2", "claimId": "cq", "replyId": "rp1", "item": "s1"}))["reason"] == "already adopted"
    assert (await send(ws, {"type": "adopt", "id": "ad3", "claimId": "cq", "replyId": "rp1", "item": "fa"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    q, step, idea = state["claims"]
    assert step["id"] == "c-rp1-s1" and step["prose"] == "Var D = sum of covariances" and step["kind"] == "claim" and step["author"] == "server"
    assert step["marks"] == ["open"] and step["smallPrint"].startswith("proposed by the Genius · step 1") and step["strokeIds"] == ["s1"]
    assert step["sketch"]["hypotheses"] == ["A finite"] and "recognitionId" not in step
    assert idea["kind"] == "question" and idea["short"] == "concentrated-fa" and idea["smallPrint"].startswith("proposed by the Genius · idea a")
    assert q["record"]["replies"]["answer"]["steps"][0]["adopted"]["claimId"] == "c-rp1-s1"
    whole = await (await client.get("/api/pages/t/1/events/rp1")).json()
    assert whole["type"] == "reply" and (await client.get("/api/pages/t/1/events/nope")).status == 404
    # a binned adopted claim may be adopted again: the forget is a tombstone on its id, so the new claim takes the next one
    # (never refused as "already adopted" with no such row standing, which makes the tap seem dead)
    assert (await send(ws, {"type": "forget", "id": "f1", "claimId": "c-rp1-s1"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    assert [c["id"] for c in state["claims"]] == ["cq", "c-rp1-fa"] and "adopted" not in state["claims"][0]["record"]["replies"]["answer"]["steps"][0]
    assert (await send(ws, {"type": "adopt", "id": "ad4", "claimId": "cq", "replyId": "rp1", "item": "s1"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    again = next(c for c in state["claims"] if c["id"] == "c-rp1-s1-2")
    assert again["prose"] == "Var D = sum of covariances" and again["marks"] == ["open"]
    assert state["claims"][0]["record"]["replies"]["answer"]["steps"][0]["adopted"]["claimId"] == "c-rp1-s1-2"
    assert (await send(ws, {"type": "adopt", "id": "ad5", "claimId": "cq", "replyId": "rp1", "item": "s1"}))["reason"] == "already adopted"


async def test_an_adopted_step_is_a_row_of_its_own_kind(app, aiohttp_client):
    """A step that defines is adopted as a definition, a worked instance as an example, with the verbs of its kind;
    a step logged before steps had kinds is a claim, as it always was."""
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m

    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "cq", "strokeIds": ["s1"], "prose": "is f injective?", "short": "injective", "kind": "question"})
    assert (await send(agent, {"type": "reply", "id": "rp1", "claimId": "cq", "mode": "answer", "outcome": "answered", "restated": "is f injective?",
                               "short": "Yes.", "rounds": 1, "objections": [], "further": [{"kind": "definition", "text": "Call f tame if ..."}],
                               "steps": [{"kind": "definition", "label": "defined", "text": "Let $f(n) = n^2 + 1$.", "hypotheses": []},
                                         {"kind": "example", "label": "derived", "text": "For example $f(2) = 5$.", "hypotheses": ["step 1"]},
                                         {"kind": "claim", "label": "derived", "text": "$f$ is increasing on the naturals.", "hypotheses": ["$f(n) = n^2 + 1$"]}]}))["type"] == "ack"
    for n, item in enumerate(("s1", "s2", "s3", "fa")):
        assert (await send(ws, {"type": "adopt", "id": f"ad{n}", "claimId": "cq", "replyId": "rp1", "item": item}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    rows = {c["id"]: c for c in state["claims"]}
    d, e, c, f = rows["c-rp1-s1"], rows["c-rp1-s2"], rows["c-rp1-s3"], rows["c-rp1-fa"]
    assert (d["kind"], d["buttons"], d["ref"][0]) == ("definition", ["formalise", "ideas", "literature"], "d")
    assert e["kind"] == "example" and "check my example" in e["buttons"] and "formalise" in e["buttons"]
    assert c["kind"] == "claim" and c["buttons"][:2] == ["formalise", "prove"]
    assert f["kind"] == "definition" and "prove" not in f["buttons"]
    steps = rows["cq"]["record"]["replies"]["answer"]["steps"]
    assert [s["kind"] for s in steps] == ["definition", "example", "claim"] and "(definition, defined)" in d["sketch"]["argument"]


async def test_the_library_shows_its_shelves(app, aiohttp_client, tmp_path, monkeypatch):
    import json as _json
    from corpus import fetch, index
    idx = tmp_path / "index"
    idx.mkdir()
    (idx / "9999.0001.json").write_text(_json.dumps({"id": "9999.0001", "title": "T", "authors": "A", "year": 2020, "pages": [],
                                                       "added": {"by": "librarian", "at": "2026-09-17 12:00", "query": "k"}}))
    for mod in (index, fetch):
        monkeypatch.setattr(mod, "INDEX", idx)
    client = await aiohttp_client(app)
    papers = (await (await client.get("/api/corpus")).json())["papers"]
    assert papers == [{"id": "9999.0001", "title": "T", "authors": "A", "year": 2020, "shelf": {"by": "librarian", "at": "2026-09-17 12:00", "query": "k"}}]
    assert (await client.post("/api/corpus/9999.0001/keep")).status in (404, 405), "the shelf of the mathematician's is retired (2026-10-13)"


async def test_a_passage_found_on_a_literature_tap_becomes_a_known_row_of_its_own(app, aiohttp_client, tmp_path, monkeypatch):
    """What the Librarian finds is stated as the source states it, in a row the server writes, `known`;
    the tapped row keeps its mark and points to it. One row per passage; the forgotten never come back; old pages keep theirs."""
    import json as _json
    from corpus import index
    monkeypatch.setattr(index, "INDEX", tmp_path)
    text = "Theorem 1.1. Every set of n nonzero integers contains a sum-free subset of size greater than n/3."
    (tmp_path / "p.json").write_text(_json.dumps({"id": "p", "title": "Sum-free sets", "authors": "Alon, Kleitman", "year": 1990, "pages": [
        {"page": 1, "text": text, "paragraphs": [{"i": 0, "start": 0, "end": len(text), "text": text}]}]}))
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m

    async def claims():
        return {c["id"]: c for c in (await (await client.get("/api/pages/t/1")).json())["claims"]}

    def cite(i, claim_id, rq, **kw):
        return {"type": "citation", "id": i, "claimId": claim_id, "requestId": rq, "paperId": "p", "authors": "Alon, Kleitman", "year": 1990,
                "locator": {"page": 1, "paragraph": 0}, "passage": text[13:], "polarity": "states", "verified": False,     # the server decides
                "sense": {"first": "states", "second": "states", "agreed": True, "why": "same"},
                "restated": "Every set of $n$ nonzero integers contains a sum-free subset of size greater than $n/3$.",
                "restatedSense": {"second": "states", "agreed": True, "why": "faithful"}, "typeset": True, "fromCitationId": "forged", **kw}

    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "c1", "strokeIds": ["s1"], "prose": "a sum-free third exists", "short": "third", "kind": "claim"})
    await send(agent, {"type": "claim", "id": "c2", "strokeIds": ["s1"], "prose": "can one always take a third?", "short": "third-q", "kind": "question"})
    await send(ws, {"type": "request", "id": "rq1", "claimId": "c1", "verb": "literature"})
    assert (await send(agent, cite("ci1", "c1", "rq1")))["type"] == "ack"
    await send(agent, {"type": "literature", "id": "lt1", "claimId": "c1", "requestId": "rq1", "found": ["ci1"], "searched": [{"where": "shelf", "query": "sum-free", "hits": 1}]})
    cs = await claims()
    row = next(c for c in cs.values() if c.get("proposedBy") == "librarian")
    assert row["author"] == "server" and row["id"].startswith("c-lit-") and row["short"] == "lit-alon-1990" and row["strokeIds"] == ["s1"]
    assert row["prose"].startswith("Every set of $n$") and row["kind"] == "claim" and row["sourceClaimId"] == "c1" and "literature" not in row["buttons"]
    assert row["marks"] == ["known"] and row["smallPrint"] == "from the literature · Alon, Kleitman 1990 · typeset by the Librarian"
    copy = row["record"]["citations"][0]
    assert copy["fromCitationId"] == "ci1" and copy["passage"] == text[13:] and copy["typeset"] is True and not copy.get("requestId")
    tapped = cs["c1"]
    assert tapped["marks"] == ["open"] and tapped["smallPrint"] == "stated in the literature: Alon, Kleitman 1990"
    assert tapped["record"]["citations"][0].get("fromCitationId") is None and tapped["record"]["citations"][0].get("typeset") is None      # the forged words were dropped
    assert tapped["record"]["literature"][0]["rows"] == [{"claimId": row["id"], "ref": "c2", "short": "lit-alon-1990", "marks": ["known"], "smallPrint": row["smallPrint"]}]

    # a second tap, from the question, finds the same passage: no second row, the question points to the one that stands
    await send(ws, {"type": "request", "id": "rq2", "claimId": "c2", "verb": "literature"})
    await send(agent, cite("ci2", "c2", "rq2"))
    await send(agent, {"type": "literature", "id": "lt2", "claimId": "c2", "requestId": "rq2", "found": ["ci2"], "searched": []})
    cs = await claims()
    assert sum(1 for c in cs.values() if c.get("proposedBy") == "librarian") == 1
    assert cs["c2"]["marks"] == ["open"] and cs["c2"]["smallPrint"] == "answered in the literature: Alon, Kleitman 1990"
    assert cs["c2"]["record"]["literature"][0]["rows"][0]["claimId"] == row["id"]

    # binning the tapped row leaves the literature's row known: its citation is its own
    await send(ws, {"type": "forget", "id": "fg1", "claimId": "c1"})
    cs = await claims()
    assert "c1" not in cs and cs[row["id"]]["marks"] == ["known"]
    # a forgotten row does not come back: a new tap writes its successor under the next id
    await send(ws, {"type": "forget", "id": "fg2", "claimId": row["id"]})
    await send(agent, cite("ci3", "c2", "rq2"))
    cs = await claims()
    again = [c for c in cs.values() if c.get("proposedBy") == "librarian"]
    assert [c["id"] for c in again] == [row["id"] + "-2"] and again[0]["marks"] == ["known"]

    # no row: a restatement the second reader did not accept, a passage that is not verbatim, a citation that answers no tap
    await send(agent, cite("ci4", "c2", "rq2", locator={"page": 1, "paragraph": 0}, passage=text[:40], restatedSense={"second": "neither", "agreed": False, "why": "drops nonzero"}))
    await send(agent, cite("ci5", "c2", "rq2", passage="Every set has a large sum-free subset, as is well known to all."))
    cs = await claims()
    assert len([c for c in cs.values() if c.get("proposedBy") == "librarian"]) == 1
    # a page from before today: a citation without requestId still marks its own claim, as the log always said
    await send(agent, {"type": "claim", "id": "c3", "strokeIds": ["s1"], "prose": "an old claim", "short": "old", "kind": "claim"})
    await send(agent, {k: v for k, v in cite("ci6", "c3", None).items() if k not in ("requestId", "restated", "restatedSense")})
    cs = await claims()
    assert cs["c3"]["marks"] == ["known"] and cs["c3"]["smallPrint"] == "Alon, Kleitman 1990"


async def test_a_reference_entry_becomes_a_row_in_its_own_words_and_the_server_says_what_kind_of_source_it_is(app, aiohttp_client, tmp_path, monkeypatch):
    """No model's words under the mark: the server copies the entry's stored text, and it alone says a source is a reference."""
    import json as _json
    from corpus import index, names
    monkeypatch.setattr(index, "INDEX", tmp_path / "papers")
    (tmp_path / "papers").mkdir()
    src = tmp_path / "pw.json"
    src.write_text(_json.dumps({"dataset": {"theorems": [{"id": 1165, "title": "Bolzano-Weierstrass Theorem", "contents": [
        "Every [[Definition:Bounded Sequence|bounded sequence]] of real numbers has a convergent subsequence."]}], "definitions": [], "others": []}}))
    names.build(src, None, tmp_path / "names.sqlite", log=lambda *_: None)
    monkeypatch.setattr(names, "DB", tmp_path / "names.sqlite")
    paper = "Theorem 2. Every bounded sequence of reals has a convergent subsequence, as Weierstrass showed."
    (tmp_path / "papers" / "p.json").write_text(_json.dumps({"id": "p", "title": "T", "authors": "W", "year": 1880, "pages": [
        {"page": 1, "text": paper, "paragraphs": [{"i": 0, "start": 0, "end": len(paper), "text": paper}]}]}))
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m
    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "c1", "strokeIds": ["s1"], "prose": "bounded sequences have limit points", "short": "bw", "kind": "claim"})
    quote = "bounded sequence of real numbers has a convergent subsequence"
    await send(agent, {"type": "citation", "id": "ci1", "claimId": "c1", "requestId": "rq1", "paperId": "pw:1165", "title": "Bolzano-Weierstrass Theorem",
                       "authors": "ProofWiki", "locator": {"page": 1, "paragraph": 0}, "passage": quote, "polarity": "states", "verified": False,
                       "restated": "words of a model that must not be used",
                       "sense": {"first": "states", "second": "states", "agreed": True, "why": "the theorem says it of every bounded sequence"}})
    # the same from a paper, with a forged claim to be a reference and no accepted restatement: no row
    await send(agent, {"type": "citation", "id": "ci2", "claimId": "c1", "requestId": "rq1", "paperId": "p", "authors": "W", "year": 1880, "sourceKind": "reference",
                       "locator": {"page": 1, "paragraph": 0}, "passage": paper[11:60], "polarity": "states", "verified": False})
    cs = (await (await client.get("/api/pages/t/1")).json())["claims"]
    rows = [c for c in cs if c.get("proposedBy") == "librarian"]
    assert len(rows) == 1 and rows[0]["short"] == "lit-bolzano-weierstrass"
    assert rows[0]["prose"] == "Every bounded sequence of real numbers has a convergent subsequence." and rows[0]["marks"] == ["known"]
    assert rows[0]["smallPrint"] == "from the literature · ProofWiki · Bolzano-Weierstrass Theorem"
    copy = rows[0]["record"]["citations"][0]
    assert copy["sourceKind"] == "reference" and copy["typeset"] is False and "CC BY-SA" in copy["licence"] and copy["url"].endswith("/Bolzano-Weierstrass_Theorem")
    # nothing was restated, so the row shows the Critic's reading of the passage against the tapped row, not "null"
    assert copy["sense"] == {"first": "states", "second": "states", "agreed": True, "why": "the theorem says it of every bounded sequence",
                             "read": "against the row it was found for"}
    forged = next(c for c in cs if c["id"] == "c1")["record"]["citations"]
    assert [c.get("sourceKind") for c in forged] == ["reference", None]


async def test_broadcast_survives_a_socket_opening_during_a_send():
    """A driver's socket joining while the tablet's broadcast awaits a send changes the set's size; neither handler
    dies."""
    from server.app import Pages, broadcast
    pages = Pages(None)
    got = []

    class Peer:
        closed = False
        def __init__(self, name): self.name = name
        async def send_json(self, ev):
            got.append(self.name)
            pages.sockets[("t", "1")].add(Peer(f"{self.name}+"))      # another socket opens meanwhile
    pages.sockets[("t", "1")] = {Peer("a")}
    await broadcast(pages, "t", "1", {"type": "x"})
    assert got == ["a"]


async def test_agent_count_undone_when_the_opening_fails(aiohttp_client, app, monkeypatch):
    """When the opening push raises, the count goes down again: else `agents` stays 1 with no driver, and no driver is
    ever started for the page again."""
    import server.app as sa
    real = sa.push_margin
    async def boom(app, store):
        raise RuntimeError("Set changed size during iteration")
    monkeypatch.setattr(sa, "push_margin", boom)
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await agent.receive()                                  # hello, then the server's handler fails and closes
    await agent.receive()
    monkeypatch.setattr(sa, "push_margin", real)
    for _ in range(50):
        if app["pages"].agent_count("t", "1") == 0:
            break
        await asyncio.sleep(0.01)
    assert app["pages"].agent_count("t", "1") == 0
    await agent.close()


async def test_a_dead_agent_connection_does_not_keep_a_page_without_a_driver(aiohttp_client, app):
    """The agents on a page are the agent sockets still connected: one whose handler died without its finally counts for
    nothing, so the next tap starts a driver."""
    spawned = []

    class FakeProc:
        returncode = None
        def terminate(self): self.returncode = -15
        async def wait(self): return self.returncode

    async def fake_spawn(app_, board, page, since):
        spawned.append((board, page))
        return FakeProc()

    class Dead:                                                     # a request whose connection has gone
        transport = None

    app["autostart"] = True
    app["spawn_driver"] = fake_spawn
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client)); await agent.receive_json()
    assert (await (await client.get("/api/pages/t/1")).json())["agents"] == 1
    await agent.close()
    for _ in range(50):
        if app["pages"].agent_count("t", "1") == 0:
            break
        await asyncio.sleep(0.01)
    assert app["pages"].agent_count("t", "1") == 0
    app["pages"].agents[("t", "1")] = {object(): Dead()}            # left behind, as the old count was
    assert (await (await client.get("/api/pages/t/1")).json())["agents"] == 0
    a = await client.ws_connect("/ws?board=t&page=1"); await a.receive_json()
    await a.send_json({"type": "request", "id": "rq-1", "claimId": "c-x", "verb": "prove", "board": "t", "page": "1",
                       "author": "w", "t0": 1})
    while (await a.receive_json()).get("id") != "rq-1":
        pass
    assert spawned == [("t", "1")]
    await a.close()


async def test_formalise_plan_adopts_the_steps_first_and_then_records_the_tap(app, aiohttp_client):
    """R-90: "formalise plan" on a reply adopts every claim and definition step not adopted yet, in the
    reply's order and exactly as an adopt tap would, before the request stands; a reply of fewer than two claim steps
    is no plan."""
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m

    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "cc", "strokeIds": ["s1"], "prose": "x^2+y^2 >= 2xy", "short": "amgm", "kind": "claim"})
    steps = [{"kind": "definition", "label": "defined", "text": "let d = x - y"}, {"kind": "claim", "label": "derived", "text": "d^2 >= 0"},
             {"kind": "example", "label": "derived", "text": "x=1, y=1"}, {"kind": "claim", "label": "derived", "text": "x^2+y^2-2xy = d^2"}]
    await send(agent, {"type": "reply", "id": "rp1", "claimId": "cc", "mode": "ideas", "outcome": "answered", "restated": "r", "short": "s",
                       "rounds": 1, "steps": steps, "further": [], "objections": []})
    await send(agent, {"type": "reply", "id": "rp2", "claimId": "cc", "mode": "answer", "outcome": "answered", "restated": "r", "short": "s",
                       "rounds": 1, "steps": steps[:2], "further": [], "objections": []})
    assert (await send(ws, {"type": "adopt", "id": "ad1", "claimId": "cc", "replyId": "rp1", "item": "s4"}))["type"] == "ack"
    assert (await send(ws, {"type": "request", "id": "rq0", "claimId": "cc", "verb": "formalise plan"}))["type"] == "error", "no reply named"
    assert (await send(ws, {"type": "request", "id": "rq1", "claimId": "cc", "verb": "formalise plan", "replyId": "rp2"}))["reason"] \
        == "a plan is a reply with at least two claim steps"
    assert (await send(ws, {"type": "request", "id": "rq2", "claimId": "cc", "verb": "formalise plan", "replyId": "rp1"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    assert [(c["id"], c["kind"]) for c in state["claims"]] == [("cc", "claim"), ("c-rp1-s4", "claim"), ("c-rp1-s1", "definition"), ("c-rp1-s2", "claim")]
    events = [json.loads(l) for l in (await (await client.get("/api/pages/t/1/export")).text()).splitlines()]
    kinds = [e["type"] for e in events]
    assert kinds.index("request") > max(i for i, e in enumerate(events) if e.get("id") == "c-rp1-s2"), "the rows stand before the tap"
    assert state["claims"][0]["record"]["requests"][-1] == {"id": "rq2", "verb": "formalise plan", "author": "x", "t0": 1, "replyId": "rp1"}

    # a Stop on the plan's job: accepted without the reply, and it adopts nothing, not even the steps forgotten
    # meanwhile; never refused for want of a replyId with the button saying nothing
    assert (await send(ws, {"type": "forget", "id": "f1", "claimId": "c-rp1-s1"}))["type"] == "ack"
    assert (await send(ws, {"type": "request", "id": "rq3", "claimId": "cc", "verb": "formalise plan", "stop": True}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    assert [c["id"] for c in state["claims"]] == ["cc", "c-rp1-s4", "c-rp1-s2"]
    assert state["claims"][0]["record"]["requests"][-1] == {"id": "rq3", "verb": "formalise plan", "author": "x", "t0": 1, "replyId": None, "stop": True}
    assert (await send(ws, {"type": "request", "id": "rq4", "claimId": "cc", "verb": "answer", "stop": True}))["type"] == "ack", \
        "a question's own answer, which no tap starts, can be stopped"
    assert (await send(ws, {"type": "request", "id": "rq5", "claimId": "cc", "verb": "answer"}))["type"] == "error", "but not tapped"
    assert (await send(ws, {"type": "request", "id": "rq6", "claimId": "cc", "verb": "ideas", "stop": "yes"}))["type"] == "error"


async def test_re_formalize_on_a_refuted_row_writes_a_new_row_and_keeps_the_refuted_one(app, aiohttp_client):
    """A refuted row stays the record of what was refuted; Re-formalize formalises a new row in its place."""
    from server.negation import negation
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m
    lean = "import Mathlib\n\ntheorem claim_ones (n : ℕ) (hn : 1 ≤ n) : 2 ≤ n := by\n  sorry\n"
    steps = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "cc", "strokeIds": ["s1"], "prose": "every n ≥ 1 is at least 2", "short": "ones", "kind": "claim"})
    await send(ws, {"type": "request", "id": "rq0", "claimId": "cc", "verb": "reformalise"})       # not refuted: the ordinary kind
    await send(agent, {"type": "statement", "id": "st1", "claimId": "cc", "name": "COnesV1", "theorem": "claim_ones", "lean": lean, "readback": "r"})
    await send(ws, {"type": "signature", "id": "sg1", "claimId": "cc", "statementId": "st1", "signer": "x"})
    await send(agent, {"type": "negation", "id": "ng1", "claimId": "cc", "negationOf": "st1", "name": "COnesV1Neg", "theorem": "claim_ones_neg",
                       "lean": negation(lean, "claim_ones")})
    await send(agent, {"type": "certificate", "id": "ce1", "claimId": "cc", "statementId": "ng1", "steps": steps, "axioms": ["propext"],
                       "seconds": {"comparator": 1.0}, "solution": "theorem claim_ones_neg … := by\n  intro h; have := h 1 le_rfl; omega"})
    state = await (await client.get("/api/pages/t/1")).json()
    assert [c["id"] for c in state["claims"]] == ["cc"] and state["claims"][0]["marks"] == ["refuted"]
    assert (await send(ws, {"type": "request", "id": "rq1", "claimId": "cc", "verb": "reformalise"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    old, new = state["claims"]
    assert old["marks"] == ["refuted"] and old["smallPrint"].endswith(f"formalised again as {new['ref']}")
    assert new["id"] == "cc-r2" and new["prose"] == old["prose"] and new["reformulates"] == "cc" and new["strokeIds"] == ["s1"]
    assert new["smallPrint"].startswith(f"formalises {old['ref']} again")
    assert [(r["id"], r["verb"]) for r in new["record"]["requests"]] == [("rq1", "formalise")], "the tap asks for the new row's statement"
    assert [r["verb"] for r in old["record"]["requests"]] == ["reformalise"], "only the ordinary Re-formalize stays on the old row"


async def test_a_refuted_row_has_one_successor_at_a_time(app, aiohttp_client):
    """A second Re-formalize tap on a refuted row writes no second new row."""
    from server.negation import negation
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m
    lean = "import Mathlib\n\ntheorem claim_ones (n : ℕ) (hn : 1 ≤ n) : 2 ≤ n := by\n  sorry\n"
    steps = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
    await send(ws, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
    await send(agent, {"type": "claim", "id": "cc", "strokeIds": ["s1"], "prose": "p", "short": "ones", "kind": "claim"})
    await send(agent, {"type": "statement", "id": "st1", "claimId": "cc", "name": "COnesV1", "theorem": "claim_ones", "lean": lean, "readback": "r"})
    await send(ws, {"type": "signature", "id": "sg1", "claimId": "cc", "statementId": "st1", "signer": "x"})
    await send(agent, {"type": "negation", "id": "ng1", "claimId": "cc", "negationOf": "st1", "name": "COnesV1Neg", "theorem": "claim_ones_neg",
                       "lean": negation(lean, "claim_ones")})
    await send(agent, {"type": "certificate", "id": "ce1", "claimId": "cc", "statementId": "ng1", "steps": steps, "axioms": ["propext"], "seconds": {}})
    assert (await send(ws, {"type": "request", "id": "rq1", "claimId": "cc", "verb": "reformalise"}))["type"] == "ack"
    again = await send(ws, {"type": "request", "id": "rq2", "claimId": "cc", "verb": "reformalise"})
    assert again["type"] == "error" and "already formalised again as c2" in again["reason"]
    assert [c["id"] for c in (await (await client.get("/api/pages/t/1")).json())["claims"]] == ["cc", "cc-r2"]


async def test_an_output_is_kept_once_and_only_an_agent_keeps_one(app, aiohttp_client):
    """An output's id is its hash, so the same output read twice is kept once."""
    from agents.views import output_event
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m

    out = output_event("y" * 2000, "row", "")
    assert (await send(ws, out))["type"] == "error"
    first, again = await send(agent, out), await send(agent, out)
    assert first["type"] == again["type"] == "ack" and again.get("kept") is True
    events = [json.loads(l) for l in (await (await client.get("/api/pages/t/1/export")).text()).splitlines() if l.strip()]
    assert sum(1 for e in events if e.get("type") == "output") == 1
    assert (await (await client.get(f"/api/pages/t/1/events/{out['id']}")).json())["text"] == "y" * 2000


async def test_a_row_the_chair_writes_may_be_as_long_as_typed_ink(app, aiohttp_client):
    """The server does not refuse a Chair's row over 500 characters and end the turn."""
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    assert (await agent.receive_json())["type"] == "hello"

    async def send(ev):
        await agent.send_json({"board": "t", "page": "1", "author": "chair", "t0": 1, **ev})
        while True:
            m = await agent.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m
    long = "Let $x_1,\\dots,x_n$ be reals with $\\sum x_i = 0$. " * 18
    ok = await send({"type": "text", "id": "t-long", "via": "chair-ask", "chairId": "ch-1", "source": long, "rowKind": "claim"})
    assert ok["type"] == "ack", ok
    too = await send({"type": "text", "id": "t-too", "via": "chair-ask", "chairId": "ch-1", "source": "y" * 4500, "rowKind": "claim"})
    assert too["type"] == "error" and "4000" in too["reason"]


async def test_a_driver_started_by_a_signature_gets_the_signatures_clock(aiohttp_client, app, monkeypatch):
    """"Sign and prove" with no driver running. The server's own `ready` (challenge already frozen) is appended before
    the driver is started; given that event's clock, later than the signature, the driver would never take it. The driver
    is given the clock of the event that called for it."""
    import time
    from server import app as app_mod
    spawned = []

    class FakeProc:
        returncode = None
        def terminate(self): self.returncode = -15
        async def wait(self): return self.returncode

    async def fake_spawn(app_, board, page, since, **kw):
        spawned.append(since)
        return FakeProc()

    async def on_signature(app_, store, ev):        # the `ready` as the real one writes it when the kernel answers 409 at once
        time.sleep(0.005)
        store.append({"type": "search", "id": "se-ready", "board": "t", "page": "1", "author": "server", "t0": 1,
                      "claimId": ev["claimId"], "statementId": ev["statementId"], "status": "ready", "turn": 0, "maxTurns": 0})
    real_after = app_mod.after_append

    async def after_append(*a, **kw):
        await asyncio.sleep(0.05)                   # the task above runs here
        return await real_after(*a, **kw)
    monkeypatch.setattr(app_mod, "on_signature", on_signature)
    monkeypatch.setattr(app_mod, "after_append", after_append)
    app["autostart"] = True
    app["spawn_driver"] = fake_spawn
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (ws, agent):
        assert (await s.receive_json())["type"] == "hello"

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "author": "x", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                return m
    await send(ws, stroke(1))
    await send(agent, {"type": "claim", "id": "cc", "strokeIds": ["s-1"], "prose": "p", "short": "p", "kind": "claim"})
    await send(agent, {"type": "statement", "id": "st1", "claimId": "cc", "name": "CPV1", "theorem": "claim_p",
                       "lean": "import Mathlib\n\ntheorem claim_p : True := by\n  sorry\n", "readback": "r"})
    await agent.close()
    for _ in range(50):
        if app["pages"].agent_count("t", "1") == 0:
            break
        await asyncio.sleep(0.01)
    await send(ws, {"type": "signature", "id": "sg1", "claimId": "cc", "statementId": "st1", "signer": "x", "prove": True})
    for _ in range(50):
        if spawned:
            break
        await asyncio.sleep(0.01)
    state = await (await client.get("/api/pages/t/1")).json()
    sig = state["claims"][0]["record"]["signature"]
    assert sig["prove"] is True and sig["ts"], "the fold keeps what the driver needs to take the signature up"
    assert spawned == [sig["ts"]], (spawned, sig["ts"])
    await ws.close()


async def test_a_rows_stop_is_a_halt_naming_the_row_and_nothing_wider(aiohttp_client, app):
    """The row's Stop sends a `halt` with its claimId; a halt of the whole page stays the hold's."""
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json({"type": "halt", "id": "ha-1", "board": "t", "page": "1", "author": "a", "claimId": "c-1", "reason": "the row's Stop"})
    assert (await ws.receive_json()) == {"type": "ack", "id": "ha-1", "seq": 1}
    await ws.send_json({"type": "halt", "id": "ha-2", "board": "t", "page": "1", "author": "a", "reason": "all"})
    m = await ws.receive_json()
    while m.get("type") not in ("ack", "error"):
        m = await ws.receive_json()
    assert m["type"] == "error" and "names its row" in m["reason"]
    await ws.close()


async def test_the_page_cannot_write_an_agents_record(aiohttp_client, app):
    """A socket writes only the types declared for it (R-239): a certificate from the page is refused, not logged."""
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json({"type": "certificate", "id": "ce-x", "claimId": "c1", "statementId": "st1", "steps": [], "accepted": False,
                        "board": "t", "page": "1", "author": "kernel", "t0": 1})
    m = await ws.receive_json()
    assert m["type"] == "error" and "an agent's record" in m["reason"]
    assert not any(e.get("id") == "ce-x" for e in app["pages"].store("t", "1").events)
    await ws.close()
