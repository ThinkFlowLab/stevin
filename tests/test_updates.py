"""Updates while the mathematician is away (R-143): /api/idle, /api/changes and the commit in the hello."""

import os
import subprocess
import sys
import time

from server import updates
from server.store import PageStore
from conftest import as_driver, running

B = {"board": "t", "page": "1"}


def pen(sid):
    return {"type": "stroke", "id": sid, **B, "pointerId": 1, "pointerType": "pen", "tool": "pen", "colour": "graphite",
            "points": [[10, 20, 0.5, 0, 0, 0], [20, 20, 0.5, 0, 0, 16]]}


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


def repo(tmp_path, n):
    """A repository with n commits, "c1" … "cn"; the short hashes, oldest first."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    out = []
    for i in range(1, n + 1):
        git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", f"c{i}")
        out.append(git(root, "rev-parse", "--short=12", "HEAD"))
    return root, out


def test_the_changes_since_the_last_notice_dismissed_add_up_newest_first(tmp_path):
    root, c = repo(tmp_path, 4)
    assert updates.changes(root, c[1], c[3]) == {"subjects": ["c4", "c3"], "more": 0}     # two updates while away: one notice
    assert updates.changes(root, c[3], c[3]) == {"subjects": [], "more": 0}
    assert updates.changes(root, c[3], c[1]) == {"subjects": [], "more": 0}              # not an ancestor: the version only
    assert updates.changes(root, None, c[3]) == {"subjects": [], "more": 0}
    assert updates.changes(root, "nothex!", c[3]) == {"subjects": [], "more": 0}


def test_more_than_thirty_are_counted_not_listed(tmp_path):
    root, c = repo(tmp_path, 35)
    d = updates.changes(root, c[0], c[-1])
    assert len(d["subjects"]) == 30 and d["more"] == 4 and d["subjects"][0] == "c35"


def test_an_installation_without_a_seen_commit_starts_at_its_own(tmp_path):
    updates.first_seen(tmp_path, "abcdef123456")
    assert updates.read_seen(tmp_path) == "abcdef123456"
    updates.first_seen(tmp_path, "0123456789ab")              # kept: only the first start writes it
    assert updates.read_seen(tmp_path) == "abcdef123456"


def test_a_chair_answer_not_yet_come_is_work():
    assert updates.chair_pending({"thread": [{"type": "say"}]})
    assert not updates.chair_pending({"thread": [{"type": "say"}, {"type": "chair"}]})
    assert not updates.chair_pending({"thread": [{"type": "say"}, {"type": "stop"}]})
    assert not updates.chair_pending({"thread": []})


async def test_the_changes_route_lists_until_the_running_version_is_dismissed(aiohttp_client, tmp_path):
    from server.app import make_app
    root, c = repo(tmp_path, 3)
    app = make_app(pages_root=tmp_path / "pages")
    app["git_root"], app["run_dir"], app["commit"] = root, tmp_path / "run", c[2]
    updates.write_seen(app["run_dir"], c[0])
    client = await aiohttp_client(app)
    d = await (await client.get("/api/changes")).json()
    assert d == {"commit": c[2], "seen": c[0], "subjects": ["c3", "c2"], "more": 0, "release": None}
    assert (await client.post("/api/changes", json={"commit": c[1]})).status == 409     # a notice read before a later update
    d = await (await client.post("/api/changes", json={"commit": c[2]})).json()
    assert d["seen"] == c[2] and d["subjects"] == []


def test_the_running_commit_is_named_by_its_release_with_the_address_of_its_notes(tmp_path):
    root, c = repo(tmp_path, 3)
    (root / "config").mkdir()
    (root / "config" / "indexes.toml").write_text('repo = "o/s"\ntag = "2027.01-rc1"\n')
    assert updates.release_at(root, c[2]) is None                                 # between releases: no name
    git(root, "tag", "2027.01-rc1", c[2])
    git(root, "tag", "not-a-release", c[2])
    assert updates.release_at(root, c[2]) == {"tag": "2027.01-rc1", "url": "https://github.com/o/s/releases/tag/2027.01-rc1"}
    git(root, "tag", "2027.01", c[2])                                             # the final on the same commit wins
    assert updates.release_at(root, c[2])["tag"] == "2027.01"
    assert updates.release_at(root, c[1]) is None and updates.release_at(root, None) is None
    (root / "config" / "indexes.toml").unlink()                                   # no repository named: the name, no link
    assert updates.release_at(root, c[2]) == {"tag": "2027.01", "url": ""}


async def test_after_an_update_to_a_release_the_changes_name_it(aiohttp_client, tmp_path):
    from server.app import make_app
    root, c = repo(tmp_path, 3)
    (root / "config").mkdir()
    (root / "config" / "indexes.toml").write_text('repo = "o/s"\n')
    git(root, "tag", "2026.12-rc2", c[2])
    app = make_app(pages_root=tmp_path / "pages")
    app["git_root"], app["run_dir"], app["commit"] = root, tmp_path / "run", c[2]
    updates.write_seen(app["run_dir"], c[0])
    d = await (await (await aiohttp_client(app)).get("/api/changes")).json()
    assert d["release"] == {"tag": "2026.12-rc2", "url": "https://github.com/o/s/releases/tag/2026.12-rc2"}
    assert d["subjects"] == ["c3", "c2"]


async def test_idle_counts_from_the_mathematicians_last_action_and_names_the_pages_at_work(aiohttp_client, tmp_path):
    from server.app import make_app
    run = tmp_path / "run"
    run.mkdir()
    st = PageStore(tmp_path / "pages", "t", "1")
    st.append(pen("s-1"))
    st.append({"type": "claim", "id": "c-1", **B, "strokeIds": ["s-1"], "recognitionId": "r-0", "prose": "p holds", "short": "p", "kind": "claim"})
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "c-1", "agent": "Formaliser", "lane": "formal", "text": "compiling"})
    app = make_app(pages_root=tmp_path / "pages")
    app["run_dir"], app["commit"] = run, "abcdef123456"
    client = await aiohttp_client(app)
    app["last_action"][0] = time.time() - 700
    d = await (await client.get("/api/idle")).json()
    assert d["commit"] == "abcdef123456" and d["idleS"] >= 700 and d["busy"] == []       # no driver: nothing at work

    alive = running(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "agents.driver"]))
    try:
        (run / "agents-t-1.pid").write_text(str(alive.pid))
        d = await (await client.get("/api/idle")).json()
        assert d["busy"] == [{"board": "t", "page": "1", "why": ["work"]}]
        st2 = app["pages"].store("t", "1")
        st2.append({"type": "progress", "id": "pg-2", **B, "claimId": "c-1", "agent": "Formaliser", "lane": "formal", "text": "done", "done": True})
        assert (await (await client.get("/api/idle")).json())["busy"] == []                # the lane closed: a driver idling is no job
    finally:
        alive.kill()
    (run / "agents-t-1.pid").write_text(str(os.getpid()))                             # a number that is not a driver
    assert (await (await client.get("/api/idle")).json())["busy"] == []

    async with client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client)) as ws:            # an agent's event is no action
        await ws.receive_json()
        await ws.send_json({"type": "progress", "id": "pg-3", **B, "claimId": "c-1", "agent": "Critic", "lane": "critic", "text": "x", "done": True})
        await ws.receive_json()
    assert (await (await client.get("/api/idle")).json())["idleS"] >= 700
    async with client.ws_connect("/ws?board=t&page=1") as ws:                         # the mathematician's is
        hello = await ws.receive_json()
        assert hello["type"] == "hello" and hello["commit"] == "abcdef123456"
        await ws.send_json(pen("s-2"))
        assert (await ws.receive_json()).get("type") == "ack"
    assert (await (await client.get("/api/idle")).json())["idleS"] < 5


def test_the_updaters_verdict():
    assert updates.verdict("000", "", 10) == (True, "the server does not answer")
    assert not updates.verdict("404", '{"error": "not found"}', 10)[0]          # older than /api/idle: never on a guess
    assert not updates.verdict("502", "bad gateway", 10)[0]
    assert updates.verdict("200", '{"idleS": 300, "busy": []}', 10) == (False, "last action 5 min ago")
    assert updates.verdict("200", '{"idleS": 900, "busy": []}', 10) == (True, "idle 15 min, nothing at work")
    ok, why = updates.verdict("200", '{"idleS": 900, "busy": [{"board": "calc", "page": "1", "why": ["work"]}]}', 10)
    assert not ok and why == "at work on calc/1 (work)"
    r = subprocess.run([sys.executable, "-I", "server/updates.py", "verdict", "10", "200"], input='{"idleS": 900, "busy": []}',
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "idle 15 min, nothing at work"
