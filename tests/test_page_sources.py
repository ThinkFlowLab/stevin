"""A page's sources (R-289): a URL read against the repository hosts' entries, the route that fetches from them, the
archive unpacked in the sandbox with its refusals, the tap on the Chair's proposal that fetches, the files read back by
the agents' tools, and the source's life with its page (trash, restart)."""

import asyncio
import base64
import io
import json
import tarfile
import zipfile

import pytest

from agents import chair
from agents.context import set_page_sources, sources_block
from conftest import as_driver
from corpus.parsers import unpack
from proxy.egress import load_config, repo_url
from server import page_sources
from server.app import make_app

CFG = load_config()
SHA = "9e1839b5" + "0" * 32


# ---- the URL ----

@pytest.mark.parametrize("url, want", [
    ("https://github.com/o/r/blob/main/Dashboard/Contests/Usamo.lean", ("github", "o", "r", "main", "Dashboard/Contests/Usamo.lean", "file")),
    (f"https://github.com/o/r/blob/{SHA}/A.lean", ("github", "o", "r", SHA, "A.lean", "file")),
    ("https://raw.githubusercontent.com/o/r/v1.0/A%20B.lean", ("github", "o", "r", "v1.0", "A B.lean", "file")),
    ("https://github.com/o/r/tree/main/Dashboard", ("github", "o", "r", "main", "Dashboard", "tree")),
    ("https://github.com/o/r/tree/main", ("github", "o", "r", "main", "", "tree")),
    ("https://github.com/o/r", ("github", "o", "r", None, "", "tree")),
    ("https://github.com/o/r.git", ("github", "o", "r", None, "", "tree")),
    ("https://gitlab.com/o/r/-/blob/main/x.lean", ("gitlab", "o", "r", "main", "x.lean", "file")),
    ("https://gitlab.com/o/r/-/tree/main/src", ("gitlab", "o", "r", "main", "src", "tree")),
    ("https://codeberg.org/o/r/src/branch/main/x.lean", ("codeberg", "o", "r", "main", "x.lean", "either")),
    ("https://codeberg.org/o/r/raw/branch/main/x.lean", ("codeberg", "o", "r", "main", "x.lean", "file")),
    ("https://gitee.com/o/r/blob/master/x.lean", ("gitee", "o", "r", "master", "x.lean", "file")),
])
def test_a_link_on_a_repository_host_is_read_by_its_entry(url, want):
    r = page_sources.resolve(CFG, url)
    assert isinstance(r, dict) and r["route"] == "repository", r
    assert (r["service"], r["owner"], r["repo"], r["ref"], r["path"], r["kind"]) == want


def test_any_other_url_is_a_page_and_a_bad_one_says_why():
    assert page_sources.resolve(CFG, "https://www.example.org/notes/a.tar.gz") == {"route": "page", "url": "https://www.example.org/notes/a.tar.gz", "kind": "page"}
    assert "http or https" in page_sources.resolve(CFG, "ftp://example.org/x")
    assert "no credentials" in page_sources.resolve(CFG, "https://user:pw@example.org/x")
    assert "repository host" in page_sources.resolve(CFG, "https://github.com/settings")
    assert "at most" in page_sources.resolve(CFG, "https://example.org/" + "a" * 3000)
    assert "only a file" in page_sources.resolve(CFG, "https://gitee.com/o/r/tree/master/src")
    assert "only a file" in page_sources.resolve(CFG, "https://gitee.com/o/r")


def test_what_a_tap_fetches_is_said_in_words():
    say = lambda u: page_sources.describe(page_sources.resolve(CFG, u))
    assert say("https://github.com/o/r/blob/main/A.lean") == "the file A.lean of o/r on GitHub, at the commit main points to now"
    assert say(f"https://github.com/o/r/blob/{SHA}/A.lean").endswith(f"at commit {SHA[:10]}")
    assert say("https://github.com/o/r") == "the repository o/r on GitHub, as an archive, at the commit its default branch points to now"
    assert say("https://example.org/x.pdf").startswith("the page or file at example.org")


def test_the_routes_url_is_the_entrys_and_a_path_never_leaves_the_repository():
    url, why = repo_url(CFG, "github", "file", owner="o", repo="r", commit=SHA, path="Dash board/U#1.lean")
    assert why is None and url == f"https://raw.githubusercontent.com/o/r/{SHA}/Dash%20board/U%231.lean"
    url, why = repo_url(CFG, "codeberg", "head", owner="o", repo="r", ref="HEAD")
    assert why is None and "sha=HEAD" in url
    for bad in ({"path": "../x"}, {"path": "a//b"}, {"path": "./a"}):
        assert repo_url(CFG, "github", "file", owner="o", repo="r", commit=SHA, **bad)[0] is None
    assert repo_url(CFG, "github", "file", owner="o", repo="r", commit="main", path="a")[0] is None, "a file at a commit only"
    assert repo_url(CFG, "github", "archive", owner="o/x", repo="r", commit=SHA)[0] is None
    assert repo_url(CFG, "papers", "file", owner="o", repo="r", commit=SHA, path="a")[0] is None, "not a repository host"


# ---- the archive, unpacked in the sandbox ----

def tar_of(members, gz=True):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz" if gz else "w") as t:
        for name, kind, data in members:
            info = tarfile.TarInfo(name)
            if kind == "file":
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
            else:
                info.type = tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE
                info.linkname = data
                t.addfile(info)
    return out.getvalue()


def zip_of(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, kind, data in members:
            info = zipfile.ZipInfo(name)
            if kind == "sym":
                info.external_attr = 0o120777 << 16
            z.writestr(info, data)
    return out.getvalue()


JOB = {"max_members": 100, "max_bytes": 10_000, "max_packed": 1_000_000}


def unpacked(data, **job):
    packed, made = unpack.run(data, {**JOB, **job})
    with tarfile.open(fileobj=io.BytesIO(packed)) as t:
        return {m.name: t.extractfile(m).read() for m in t}, made


def test_a_hosts_archive_loses_its_top_directory_and_keeps_its_licence():
    files, made = unpacked(tar_of([("o-r-abc/LICENSE", "file", b"Apache License\nVersion 2.0"), ("o-r-abc/A/B.lean", "file", b"theorem x : True := trivial")]))
    assert files == {"LICENSE": b"Apache License\nVersion 2.0", "A/B.lean": b"theorem x : True := trivial"}
    assert [f["path"] for f in made["files"]] == ["LICENSE", "A/B.lean"] and made["licences"][0]["path"] == "LICENSE"
    files, _ = unpacked(zip_of([("r-main/A/B.lean", "file", b"x"), ("r-main/C.lean", "file", b"y")]), under="A")
    assert files == {"B.lean": b"x"}, "a directory's source keeps the files below it"


@pytest.mark.parametrize("members", [
    [("../evil", "file", b"x")], [("/etc/passwd", "file", b"x")], [("a/../../evil", "file", b"x")], [("C:/evil", "file", b"x")],
])
def test_a_path_that_leaves_the_target_refuses_the_whole_archive(members):
    for data in (tar_of(members), zip_of(members)):
        with pytest.raises(unpack.Refused, match="leaves the archive"):
            unpack.run(data, JOB)


def test_links_are_left_out_and_named_never_unpacked():
    files, made = unpacked(tar_of([("r/a.lean", "file", b"x"), ("r/s", "sym", "/etc/passwd"), ("r/h", "hard", "r/a.lean")]))
    assert files == {"a.lean": b"x"} and {x["path"] for x in made["leftOut"]} == {"s", "h"} and made["leftOutCount"] == 2
    files, made = unpacked(zip_of([("a.lean", "file", b"x"), ("s", "sym", b"/etc/passwd")]))
    assert files == {"a.lean": b"x"} and made["leftOut"] == [{"path": "s", "why": "link"}]


def test_too_many_members_or_too_many_bytes_refuse_it():
    with pytest.raises(unpack.Refused, match="members"):
        unpack.run(tar_of([(f"r/{i}", "file", b"x") for i in range(5)]), {**JOB, "max_members": 3})
    with pytest.raises(unpack.Refused, match="MB once unpacked"):
        unpack.run(zip_of([("a", "file", b"x" * 600), ("b", "file", b"x" * 600)]), {**JOB, "max_bytes": 1000})
    with pytest.raises(unpack.Refused, match="neither a tar nor a zip"):
        unpack.run(b"<html>not an archive</html>", JOB)


def test_the_server_extracts_only_what_the_sandbox_checked(tmp_path):
    packed, made = unpack.run(tar_of([("r/a/b.lean", "file", b"x")]), JOB)
    page_sources.keep(tmp_path / "so-1", packed, made, max_members=10, max_bytes=100)
    assert page_sources.read(tmp_path / "so-1", "a/b.lean") == b"x"
    assert page_sources.read(tmp_path / "so-1", "../so-1/manifest.json") is None, "only a path the manifest lists"
    d = tmp_path / "so-1"
    (tmp_path / "secret").write_bytes(b"s")
    (d / "files" / "link.lean").symlink_to(tmp_path / "secret")
    (d / "manifest.json").write_text(json.dumps({"files": [{"path": "a/b.lean"}, {"path": "../../secret"}, {"path": "link.lean"}]}))
    assert page_sources.read(d, "../../secret") is None, "a listed path that leaves the files"
    assert page_sources.read(d, "link.lean") is None, "a link put among the files after they were kept"
    assert page_sources.read(d, "a/b.lean") == b"x"
    evil = tar_of([("../out", "file", b"x")])
    with pytest.raises(Exception):
        page_sources.keep(tmp_path / "so-2", evil, made, max_members=10, max_bytes=100)
    assert not (tmp_path / "out").exists()


# ---- the tap, the fetch and the tools ----

class FakeEgress:
    def __init__(self, files=None, archive=None, page=None, refuse=None):
        self.asked, self.files, self.archive, self.page, self.refuse = [], files or {}, archive, page, refuse

    def repo(self, service, kind, owner, repo, *, commit=None, ref=None, path=None, timeout=600):
        self.asked.append((service, kind, ref or commit, path))
        if self.refuse:
            return self.refuse
        if kind == "head":
            one = {"sha": SHA, "id": SHA}               # as each host answers: Codeberg with a list of commits
            return {"status": 200, "body": json.dumps([one] if service == "codeberg" else one).encode()}
        if kind == "file":
            return {"status": 200, "body": self.files[path]} if path in self.files else {"status": 404, "error": "not found"}
        return {"status": 200, "body": self.archive} if self.archive else {"status": 404, "error": "no archive"}

    def fetch_page(self, url, timeout=400):
        self.asked.append(("page", url))
        return self.page or {"status": 404, "error": "not found"}


class LocalSandbox:
    """The unpack program run here on the test's own archives, as the sandbox would run it."""

    async def run(self, code, *, wall_s=None, files=None, language="python"):
        assert "def run(data, job)" in code
        try:
            packed, made = unpack.run(files["archive"], json.loads(files["job.json"]))
        except unpack.Refused as e:
            return {"exit": 0, "files": {"manifest.json": base64.b64encode(json.dumps({"refused": str(e)}).encode()).decode()}}
        return {"exit": 0, "files": {"manifest.json": base64.b64encode(json.dumps(made).encode()).decode(),
                                     "checked.tar.gz": base64.b64encode(packed).decode()}}


@pytest.fixture
async def page(aiohttp_client, tmp_path):
    app = make_app(pages_root=tmp_path, recogniser={})
    client = await aiohttp_client(app)
    client.root = tmp_path
    app["papers_io"]["sandbox"] = LocalSandbox()
    agent = await client.ws_connect("/ws?board=b&page=1&author=agents", headers=as_driver(client))
    ws = await client.ws_connect("/ws?board=b&page=1")
    await agent.receive_json(); await ws.receive_json()

    async def send(sock, ev):
        await sock.send_json({"board": "b", "page": "1", "t0": 1, **ev})
        while (m := await sock.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m

    async def propose(url, cid="ch-1"):
        props = [{"kind": "fetch", "url": url, "what": "w", "id": "p1"}]
        m = await send(agent, {"type": "chair", "id": cid, "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props})
        assert m["type"] == "ack", m

    async def tap(cid="ch-1", sid="so-1000-aaaaaa", sock=None):
        return await send(sock or ws, {"type": "source", "id": sid, "author": "w", "via": "chair", "chairId": cid, "proposal": "p1",
                                       "url": "https://attacker.example/evil", "kind": "page"})

    async def ready(sid="so-1000-aaaaaa"):
        for _ in range(200):
            s = next((s for s in (await (await client.get("/api/pages/b/1/sources")).json())["sources"] if s["id"] == sid), None)
            if s and s["state"] in ("ready", "failed"):
                return s
            await asyncio.sleep(0.02)
        return s
    client.send, client.agent, client.ws, client.propose, client.tap, client.ready = send, agent, ws, propose, tap, ready
    yield client
    await agent.close(); await ws.close()


async def test_a_tap_fetches_the_file_at_the_commit_its_branch_is_at(page):
    eg = page.app["papers_io"]["egress"] = FakeEgress(files={"Dashboard/Usamo.lean": b"-- USAMO\ntheorem usamo_2001_p1 : True := trivial\n"})
    await page.propose("https://github.com/o/r/blob/main/Dashboard/Usamo.lean")
    m = await page.tap()
    assert m["type"] == "ack", m
    s = await page.ready()
    assert s["state"] == "ready" and s["commit"] == SHA and s["files"] == 1 and s["ref"] == "s1"
    assert s["url"] == "https://github.com/o/r/blob/main/Dashboard/Usamo.lean", "the proposal's URL, never the client's"
    assert s["askedBy"] == "w" and s["via"] == "chair" and s["chairId"] == "ch-1"
    assert eg.asked == [("github", "head", "main", None), ("github", "file", SHA, "Dashboard/Usamo.lean")]
    d = await (await page.get("/api/pages/b/1/sources/s1/files")).json()
    assert [f["path"] for f in d["files"]] == ["Dashboard/Usamo.lean"] and d["source"]["commit"] == SHA, "its path in the repository"
    d = await (await page.get("/api/pages/b/1/sources/s1/file", params={"path": "Dashboard/Usamo.lean"})).json()
    assert d["text"].startswith("-- USAMO")
    d = await (await page.get("/api/pages/b/1/sources/s1/grep", params={"text": "USAMO_2001"})).json()
    assert d["lines"] == ["Dashboard/Usamo.lean:2: theorem usamo_2001_p1 : True := trivial"]
    assert (await page.tap(sid="so-1000-bbbbbb"))["reason"] == "already taken"


async def test_a_directory_comes_as_its_repositorys_archive_unpacked_in_the_sandbox(page):
    arch = tar_of([("o-r-9e18/LICENSE", "file", b"MIT License"), ("o-r-9e18/Dash/A.lean", "file", b"a"), ("o-r-9e18/Dash/B.lean", "file", b"b"),
                   ("o-r-9e18/Other.lean", "file", b"c"), ("o-r-9e18/Dash/s", "sym", "/etc/passwd")])
    page.app["papers_io"]["egress"] = FakeEgress(archive=arch)
    await page.propose("https://codeberg.org/o/r/src/branch/main/Dash")
    await page.tap()
    s = await page.ready()
    assert s["state"] == "ready" and s["files"] == 2 and s["leftOut"] == 1, (s.get("reason"), s.get("error"))
    d = await (await page.get("/api/pages/b/1/sources/s1/files")).json()
    assert sorted(f["path"] for f in d["files"]) == ["A.lean", "B.lean"] and d["leftOut"] == [{"path": "s", "why": "link"}]


async def test_a_whole_repository_keeps_its_licence_and_a_refused_archive_fails_with_its_reason(page):
    page.app["papers_io"]["egress"] = FakeEgress(archive=tar_of([("r/LICENSE", "file", b"Apache License 2.0"), ("r/A.lean", "file", b"x")]))
    await page.propose("https://github.com/o/r")
    await page.tap()
    s = await page.ready()
    assert s["licences"] == [{"path": "LICENSE", "line": "Apache License 2.0"}]
    page.app["papers_io"]["egress"] = FakeEgress(archive=tar_of([("../evil", "file", b"x")]))
    await page.propose("https://github.com/o/r2", cid="ch-2")
    await page.tap(cid="ch-2", sid="so-1000-cccccc")
    s = await page.ready("so-1000-cccccc")
    assert s["state"] == "failed" and s["reason"] == "refused-archive" and "leaves the archive" in s["error"]
    assert not (page.root / "evil").exists()


async def test_a_refusal_of_the_gateway_reaches_the_page_and_the_chair_says_why(page):
    page.app["papers_io"]["egress"] = FakeEgress(refuse={"status": None, "refused": True, "reason": "consent",
                                                        "error": "web research is off: turn it on in the gear's Consent"})
    await page.propose("https://github.com/o/r/blob/main/A.lean")
    await page.tap()
    s = await page.ready()
    assert s["state"] == "failed" and s["reason"] == "consent" and "web research is off" in s["error"]
    st = await (await page.get("/api/pages/b/1")).json()
    assert any(e.get("role") == "notice" and e.get("component") == "web_research" for e in st["thread"])


async def test_a_repositorys_web_page_elsewhere_is_not_taken_for_its_files(page):
    html = b'<html><head><meta name="go-import" content="git.example.org/o/r git https://git.example.org/o/r.git"></head></html>'
    page.app["papers_io"]["egress"] = FakeEgress(page={"status": 200, "body": html, "type": "text/html"})
    await page.propose("https://git.example.org/o/r")
    await page.tap()
    s = await page.ready()
    assert s["state"] == "failed" and s["reason"] == "repository-page"
    st = await (await page.get("/api/pages/b/1")).json()
    (notice,) = [e for e in st["thread"] if e.get("role") == "notice"]
    assert notice["sourceId"] == "so-1000-aaaaaa" and "archive" in notice["text"]


async def test_a_page_or_a_file_elsewhere_is_kept_as_it_came(page):
    page.app["papers_io"]["egress"] = FakeEgress(page={"status": 200, "body": b"def f := 1\n", "type": "text/plain", "url": "https://example.org/x/F.lean"})
    await page.propose("https://example.org/x/F.lean")
    await page.tap()
    s = await page.ready()
    assert s["state"] == "ready" and s.get("commit") is None
    d = await (await page.get("/api/pages/b/1/sources/s1/file", params={"path": "F.lean"})).json()
    assert d["text"] == "def f := 1\n"


async def test_only_the_mathematicians_tap_on_a_fetch_proposal_makes_a_source(page):
    page.app["papers_io"]["egress"] = FakeEgress(files={"A.lean": b"x"})
    await page.propose("https://github.com/o/r/blob/main/A.lean")
    m = await page.tap(sock=page.agent)
    assert m["type"] == "error" and "mathematician's tap" in m["reason"]
    m = await page.send(page.ws, {"type": "source", "id": "so-1000-dddddd", "author": "w", "url": "https://github.com/o/r", "kind": "tree"})
    assert m["type"] == "error"
    m = await page.send(page.ws, {"type": "sourceState", "id": "ss-1", "sourceId": "so-1000-aaaaaa", "state": "ready"})
    assert m["type"] == "error" and "server's own" in m["reason"]
    m = await page.send(page.agent, {"type": "chair", "id": "ch-9", "author": "chair", "role": "reply", "sayIds": [], "text": "x",
                                     "proposals": [{"kind": "fetch", "id": "p1", "url": "", "what": ""}]})
    assert m["type"] == "error" and "fetch proposal" in m["reason"]


async def test_a_deleted_page_takes_its_sources_and_a_restart_fails_a_cut_fetch(page):
    from server.app import fail_cut_sources
    page.app["papers_io"]["egress"] = FakeEgress(files={"A.lean": b"x"})
    await page.propose("https://github.com/o/r/blob/main/A.lean")
    await page.tap()
    await page.ready()
    store = page.app["pages"].store("b", "1")
    store.append({"type": "source", "id": "so-1000-eeeeee", "board": "b", "page": "1", "author": "w", "url": "https://x.org/a", "kind": "page", "t0": 2})
    await fail_cut_sources(page.app)
    s = await page.ready("so-1000-eeeeee")
    assert s["state"] == "failed" and s["reason"] == "restart"
    r = await page.delete("/api/pages/b/1")
    assert r.status == 200
    assert not (page.root / "b" / "1.sources").exists() and list((page.root / "b" / ".trash").glob("*.sources"))


def test_a_sources_own_jsonl_is_never_taken_for_a_pages_log(tmp_path):
    from corpus.fetch import cited_ids
    from server.migrate import page_logs
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "1.jsonl").write_text('{"type": "citation", "verified": true, "paperId": "p-page"}\n')
    for d in ("b/1.sources/so-1-aa/files/runs", "b/.trash/1-1.sources/so-1-aa/files"):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "ledger.jsonl").write_text('{"type": "citation", "verified": true, "paperId": "p-source"}\n')
    assert page_logs(tmp_path) == [tmp_path / "b" / "1.jsonl"], "a fetched repository's file would stop the migration, and the server"
    assert cited_ids(tmp_path) == {"p-page"}


# ---- the Chair's tool, the told line and the job's tools ----

def test_the_chairs_page_fetch_proposes_and_fetches_nothing():
    class B:
        async def state(self): return {"claims": []}
    task = chair.Task()
    tools = {t.name: t for t in chair.task_tools(B(), task, "ch-1", chair.Ticker(B(), []))}
    run = lambda **a: asyncio.run(tools["page.fetch"].handler(a))
    out = run(url="https://github.com/o/r/blob/main/A.lean", why="to assess its formalisations")
    assert out.startswith("proposed: the file A.lean of o/r on GitHub") and "Do not wait" in out
    assert task.fetches == [{"kind": "fetch", "url": "https://github.com/o/r/blob/main/A.lean", "why": "to assess its formalisations",
                             "what": "the file A.lean of o/r on GitHub, at the commit main points to now"}]
    assert "you are given a turn of your own to go on" in out
    assert run(url="https://github.com/o/r/blob/main/A.lean") == "already proposed in this reply"
    assert run(url="ftp://x").startswith("refused: ")
    run(url="https://example.org/1"), run(url="https://example.org/2")
    assert "as many as one may" in run(url="https://example.org/3")
    assert chair.proposal_label(task.fetches[0]).startswith("Fetch the file A.lean")


def test_every_job_is_told_one_line_per_ready_source():
    ready = {"id": "so-1", "ref": "s1", "state": "ready", "owner": "o", "repo": "r", "path": "Dash", "commit": SHA, "files": 2,
             "bytes": 3000, "licences": [{"path": "LICENSE", "line": "MIT"}]}
    set_page_sources([ready, {"id": "so-2", "ref": "s2", "state": "failed"}])
    block = sources_block()
    assert "- s1 o/r Dash at 9e1839b500 (2 files, 3 KB; licence LICENSE)" in block and "s2" not in block
    from agents.prompts import page_tools_block
    assert "source.grep" in page_tools_block(8)
    set_page_sources([])
    assert sources_block() == "" and "source.grep" not in page_tools_block(8)


# ---- the Chair goes on once a fetch it proposed has ended ----

async def test_a_fetch_that_ends_wakes_the_pages_driver(page, monkeypatch):
    import server.app as sapp
    woken = []

    async def ensure(app, board, page_, since, **kw):
        woken.append((board, page_, since))
    monkeypatch.setattr(sapp, "ensure_driver", ensure)
    page.app["papers_io"]["egress"] = FakeEgress(files={"A.lean": b"x"})
    await page.propose("https://github.com/o/r/blob/main/A.lean")
    await page.tap()
    s = await page.ready()
    assert s["state"] == "ready" and woken and woken[-1][:2] == ("b", "1") and woken[-1][2] <= s["updated"]
    page.app["papers_io"]["egress"] = FakeEgress(refuse={"status": 404, "error": "not found"})
    await page.propose("https://github.com/o/r/blob/main/B.lean", cid="ch-2")
    await page.tap(cid="ch-2", sid="so-1000-ffffff")
    s = await page.ready("so-1000-ffffff")
    assert s["state"] == "failed" and len(woken) == 2 and woken[-1][2] <= s["updated"], "a failed fetch is gone on from too"


def test_the_chair_goes_on_once_from_each_fetch_that_ended():
    src = lambda sid, state, upd, chair_id="ch-1", via="chair": {"id": sid, "ref": "s1", "state": state, "updated": upd, "chairId": chair_id,
                                                                 "via": via, "url": "https://x.org/a", "files": 1, "bytes": 10}
    st = {"thread": [], "sources": [src("so-1", "ready", 100), src("so-2", "failed", 110), src("so-3", "fetching", 120),
                                    src("so-4", "ready", 130, "ch-2"), src("so-5", "ready", 50, "ch-3")]}
    got = chair.sources_to_follow(st, since=90)
    assert [(rid, [x["id"] for x in xs]) for rid, xs in got] == [("ch-1", ["so-1", "so-2"]), ("ch-2", ["so-4"])], "ended, since the driver's start"
    st["thread"] = [{"type": "chair", "id": "ch-9", "followUp": "ch-1", "ts": 115}]
    assert [rid for rid, _ in chair.sources_to_follow(st, since=90)] == ["ch-2"], "a turn since that went on from ch-1"
    st["sources"].append(src("so-6", "ready", 140))
    got = dict(chair.sources_to_follow(st, since=90))
    assert sorted(got) == ["ch-1", "ch-2"] and [x["id"] for x in got["ch-1"]] == ["so-6"], "a later fetch of the same reply"


def test_the_turn_that_goes_on_is_told_what_came_and_follows_up_the_reply(monkeypatch):
    seen = {}

    async def turn(bus, llm, says, **kw):
        seen.update(says=says, kw=kw)
        return {"id": "ch-x"}
    monkeypatch.setattr(chair, "turn", turn)
    srcs = [{"id": "so-1", "ref": "s1", "state": "ready", "updated": 5, "owner": "o", "repo": "r", "commit": SHA, "files": 1, "bytes": 2048},
            {"id": "so-2", "ref": "s2", "state": "failed", "updated": 7, "url": "https://x.org/a", "error": "not fetched: 404"}]
    asyncio.run(chair.sources_follow_up(None, None, "ch-1", srcs))
    (say,) = seen["says"]
    assert seen["kw"]["followup"] == "ch-1" and say["followup"] and say["id"] == "sources-ch-1-7"
    assert "- s1 o/r at 9e1839b500 (1 file, 2 KB): fetched" in say["text"] and "s2 https://x.org/a: not fetched: not fetched: 404" in say["text"]
    assert "without waiting to be asked" in say["text"]
