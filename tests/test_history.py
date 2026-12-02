"""The page's history in git's words: commits, tags, branches and resets in the page's own log (R-156 to
R-159). Fast."""

import pytest

from server import history
from server.app import make_app
from server.store import fold
from conftest import as_driver


def ev(seq, **kw):
    return {"board": "t", "page": "1", "author": "w", "t0": seq, "seq": seq, "ts": 1000 * seq, **kw}


def stroke(seq, sid, **kw):
    return ev(seq, type="stroke", id=sid, points=[[0, 0, 0.5, 0, 0, 0], [4, 4, 0.5, 0, 0, 8]], **kw)


def test_a_commit_s_state_is_the_branch_folded_up_to_its_seq():
    evs = [stroke(1, "s1"), stroke(2, "s2"), ev(3, type="commit", id="k1", upTo=2), stroke(4, "s3")]
    assert [s["id"] for s in fold(history.visible(evs, upto=2))["strokes"]] == ["s1", "s2"]
    assert [s["id"] for s in fold(history.visible(evs))["strokes"]] == ["s1", "s2", "s3"]
    h = fold(evs)["history"]
    assert h["branch"] == "main" and h["branches"][0]["commits"][0]["id"] == "k1" and h["branches"][0]["commits"][0]["tag"] is None


def test_a_tag_names_a_commit_and_may_be_changed_or_removed():
    evs = [ev(1, type="commit", id="k1", upTo=0), ev(2, type="tag", id="g1", commitId="k1", phrase="before the box certificates"),
           ev(3, type="tag", id="g2", commitId="k1", phrase="Mandelbrot via escape radius", text="the radius 2 argument")]
    tag = fold(evs)["history"]["branches"][0]["commits"][0]["tag"]
    assert tag["phrase"] == "Mandelbrot via escape radius" and tag["text"] == "the radius 2 argument"
    evs.append(ev(4, type="tag", id="g3", commitId="k1", removed=True))
    assert fold(evs)["history"]["branches"][0]["commits"][0]["tag"] is None


@pytest.mark.parametrize("bad, why", [
    ({"type": "commit", "id": "k", "upTo": -1}, "fixes the log"),
    ({"type": "tag", "id": "g", "commitId": "k", "phrase": ""}, "short phrase"),
    ({"type": "tag", "id": "g", "commitId": "k", "phrase": "x" * 81}, "short phrase"),
    ({"type": "branch", "id": "b", "name": "", "fromCommit": "k"}, "needs a name"),
    ({"type": "reset", "id": "r"}, "goes back to a commit"),
])
def test_history_events_are_validated(bad, why):
    assert why in (history.validate(bad) or "")


def test_a_branch_is_its_parent_up_to_the_fork_then_its_own():
    evs = [stroke(1, "s1"), ev(2, type="commit", id="k1", upTo=1), stroke(3, "s2"),
           ev(4, type="branch", id="b1", name="escape radius", fromCommit="k1"),
           stroke(5, "s3", branch="escape radius"), stroke(6, "s4")]
    main = [s["id"] for s in fold(history.visible(evs, "main"))["strokes"]]
    side = [s["id"] for s in fold(history.visible(evs, "escape radius"))["strokes"]]
    assert main == ["s1", "s2", "s4"] and side == ["s1", "s3"]
    names = [b["name"] for b in fold(evs)["history"]["branches"]]
    assert names == ["main", "escape radius"]


def test_page_level_events_are_on_every_branch():
    evs = [ev(1, type="commit", id="k1", upTo=0), ev(2, type="branch", id="b1", name="x", fromCommit="k1"),
           ev(3, type="setting", id="st", key="effort", value="low", branch="x")]
    assert fold(history.visible(evs, "main"))["settings"] == {"effort": "low"}


def test_a_reset_discards_what_came_after_and_a_commit_never_changes():
    evs = [stroke(1, "s1"), ev(2, type="commit", id="k1", upTo=1), stroke(3, "s2"), ev(4, type="commit", id="k2", upTo=3),
           stroke(5, "s3")]
    d = history.dropped_by_reset(evs, "main", "k1")
    assert d["strokes"] == 2 and history.drops_line(d) == "drops 0 rows and 2 strokes"
    evs.append(ev(6, type="reset", id="r1", toCommit="k1"))
    evs.append(stroke(7, "s4"))
    assert [s["id"] for s in fold(history.visible(evs))["strokes"]] == ["s1", "s4"]
    assert [s["id"] for s in fold(history.visible(evs, upto=3))["strokes"]] == ["s1", "s2"]      # k2 as it was
    commits = fold(evs)["history"]["branches"][0]["commits"]
    assert [c["id"] for c in commits] == ["k2", "k1"] and commits[0].get("discarded") and not commits[1].get("discarded")


async def _send(ws, e):
    await ws.send_json({"board": "t", "page": "1", "author": "w", "t0": 1, **e})
    while True:
        m = await ws.receive_json()
        if m.get("type") in ("ack", "error") and m.get("id") == e["id"]:
            return m


async def test_a_commit_is_fixed_by_the_server_and_opens_read_only(aiohttp_client, tmp_path):
    client = await aiohttp_client(make_app(pages_root=tmp_path))
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    st = {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "colour": "graphite",
          "points": [[1.0, 2.0, 0.5, 0, 0, 0], [3.0, 4.0, 0.6, 0, 0, 16]]}
    assert (await _send(ws, st))["type"] == "ack"
    assert (await _send(ws, {"type": "commit", "id": "k1", "upTo": 999}))["type"] == "ack"       # the sender's upTo is not taken
    assert (await _send(ws, {**st, "id": "s2"}))["type"] == "ack"
    assert (await _send(ws, {"type": "tag", "id": "g1", "commitId": "k1", "phrase": "one stroke"}))["type"] == "ack"
    assert (await _send(ws, {"type": "tag", "id": "g2", "commitId": "nope", "phrase": "x"}))["type"] == "error"
    now = await (await client.get("/api/pages/t/1")).json()
    k = now["history"]["branches"][0]["commits"][0]
    assert k["id"] == "k1" and k["upTo"] == 1 and k["tag"]["phrase"] == "one stroke" and len(now["strokes"]) == 2
    then = await (await client.get("/api/pages/t/1?commit=k1")).json()
    assert then["commit"] == "k1" and [s["id"] for s in then["strokes"]] == ["s1"]
    assert (await client.get("/api/pages/t/1?commit=zzz")).status == 404
    # an agent does not commit on its own
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await agent.receive_json()
    assert (await _send(agent, {"type": "commit", "id": "k2", "upTo": 0}))["type"] == "error"
    await ws.close()
    await agent.close()


async def test_a_branch_s_socket_writes_to_its_working_copy_and_main_does_not_see_it(aiohttp_client, tmp_path):
    client = await aiohttp_client(make_app(pages_root=tmp_path))
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    st = {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen", "colour": "graphite",
          "points": [[1.0, 2.0, 0.5, 0, 0, 0], [3.0, 4.0, 0.6, 0, 0, 16]]}
    await _send(ws, st)
    await _send(ws, {"type": "commit", "id": "k1", "upTo": 0})
    assert (await _send(ws, {"type": "branch", "id": "b1", "name": "radius", "fromCommit": "k1"}))["type"] == "ack"
    assert (await _send(ws, {"type": "branch", "id": "b2", "name": "radius", "fromCommit": "k1"}))["type"] == "error"   # taken
    side = await client.ws_connect("/ws?board=t&page=1&branch=radius")
    await side.receive_json()
    assert (await _send(side, {**st, "id": "s2"}))["type"] == "ack"
    await _send(ws, {**st, "id": "s3"})
    main = await (await client.get("/api/pages/t/1")).json()
    branch = await (await client.get("/api/pages/t/1?branch=radius")).json()
    assert [s["id"] for s in main["strokes"]] == ["s1", "s3"] and [s["id"] for s in branch["strokes"]] == ["s1", "s2"]
    assert branch["history"]["branch"] == "radius"
    log = (await (await client.get("/api/pages/t/1/export?branch=radius")).text()).splitlines()
    assert any('"s2"' in l for l in log) and not any('"s3"' in l for l in log)
    bad = await client.ws_connect("/ws?board=t&page=1&branch=nope")
    assert (await bad.receive_json())["type"] == "error"
    d = await (await client.get("/api/pages/t/1/reset?to=k1")).json()
    assert d["strokes"] == 1 and d["line"] == "drops 0 rows and 1 stroke"
    for s in (ws, side, bad):
        await s.close()
