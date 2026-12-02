"""The archive and both reports on a page with a signed assumption row: its statement carries `theorem: ""`, and the
archive must not make it a challenge, ask the comparator's config for `Page.` and fail with `ValueError: bad theorem
name 'Page.'` as a bare 500. The page here is the arc page of tests/test_archive.py with an assumption row and a
definition row, signed, appended through the store, so the events have the shapes the server accepts."""

import io
import json
import zipfile

import pytest

from server import report_build
from server.archive import build_archive
from server.app import make_app
from server.store import PageStore
from test_archive import INFO, members, page_events
from conftest import as_driver

ASSUME_LEAN = ("import Mathlib\n\nnamespace Page\n\n-- the statement\nset_option autoImplicit false in\n"
               "theorem jm_assumption_probe (G : Type*) (hG : Group G) (hGfin : Finite G) : True := trivial\n\nend Page\n")
DEF_LEAN = "import Mathlib\n\nnamespace Page\n\ndef twice (n : ℕ) : ℕ := 2 * n\n\nend Page\n"


def assumed_page(tmp_path):
    page_events(tmp_path)
    st = PageStore(tmp_path, "t", "1")
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    st.append({"type": "claim", "id": "c-g", "strokeIds": ["s-g"], "prose": "Let G be a finite group.", "short": "g-finite",
               "kind": "assumption", **base})
    st.append({"type": "statement", "id": "st-g", "claimId": "c-g", "version": 1, "name": "GFinite", "theorem": "", "assumption": True,
               "binders": "(G : Type*) (hG : Group G) (hGfin : Finite G)", "vars": [{"name": "G", "type": "Type*"}, {"name": "hG", "type": "Group G"}],
               "hyps": [{"name": "hGfin", "type": "Finite G"}], "uses": [], "usesRows": [], "defs": [], "lean": ASSUME_LEAN,
               "readback": "Let $G$ be a finite group.", **base})
    st.append({"type": "signature", "id": "sg-g", "claimId": "c-g", "statementId": "st-g", "signer": "author1", **base})
    st.append({"type": "claim", "id": "c-d", "strokeIds": ["s-d"], "prose": "twice n is 2n", "short": "twice", "kind": "definition", **base})
    st.append({"type": "statement", "id": "st-d", "claimId": "c-d", "name": "Twice", "theorem": "", "definition": True, "lean": DEF_LEAN,
               "decl": "def twice (n : ℕ) : ℕ := 2 * n", "decls": ["twice"], "hashes": {"twice": "0"}, "uses": {"twice": []},
               "readback": "twice n = 2n", **base})
    st.append({"type": "signature", "id": "sg-d", "claimId": "c-d", "statementId": "st-d", "signer": "author1", **base})
    kinds = {e["id"]: e for e in st.events if e["type"] == "statement"}
    assert kinds["st-g"].get("assumption") is True and kinds["st-d"].get("definition") is True, "the store took both rows"
    return st.events


def test_an_assumption_row_is_archived_as_its_lean_not_as_a_challenge(tmp_path):
    m = members(build_archive("t", "1", assumed_page(tmp_path), INFO, {}))
    assert m["lean/Assumptions/GFinite.lean"].decode() == ASSUME_LEAN                  # byte-exact, as the event carries it
    assert m["lean/Definitions/Twice.lean"].decode() == DEF_LEAN
    assert not any("GFinite" in p for p in m if p.startswith(("lean/Challenges/", "lean/certify/", "lean/Solutions/")))
    assert "lean/Challenges/Arc.lean" in m and "lean/certify/Arc.json" in m and "lean/Solutions/Arc.lean" in m   # the claim still is one
    manifest = json.loads(m["manifest.json"])
    assert manifest["files"]["lean/Assumptions/GFinite.lean"]["bytes"] == len(ASSUME_LEAN.encode())
    assert "Assumptions/" in m["README.md"].decode()


def test_the_report_builds_on_a_page_with_an_assumption_row(tmp_path):
    built = report_build.build_files("t", "1", assumed_page(tmp_path), info=INFO, fallback={})
    assert "lean/Assumptions/GFinite.lean" in built["files"]
    assert "Assumption" in built["files"]["report/report.tex"].decode()       # the row is said as what it is (report_tex)


def test_prose_refused_is_a_value_error_and_only_the_gates_raise_it(tmp_path):
    """The report routes answer a gate refusal as `gates` and anything else as the workspace's failure (else the
    archive's `Page.` comes back to the Chair's writer as a gate on its prose)."""
    assert issubclass(report_build.ProseRefused, ValueError)
    with pytest.raises(report_build.ProseRefused):
        report_build.build_files("t", "1", page_events(tmp_path), info=INFO, fallback={}, prose={"introduction": r"\result{c1} \cite{nobody}"})


@pytest.fixture
def app(tmp_path, monkeypatch):
    import server.app as sa

    async def info(url):
        return INFO
    monkeypatch.setattr(sa, "kernel_info", info)
    return make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")


async def test_the_archive_and_the_quick_report_routes_on_a_page_with_an_assumption_row(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    assumed_page(tmp_path)
    r = await client.get("/api/pages/t/1/archive")
    assert r.status == 200 and r.content_type == "application/zip", await r.text()
    assert "lean/Assumptions/GFinite.lean" in members(await r.read())
    r = await client.get("/api/pages/t/1/report.zip")
    assert r.status == 200, await r.text()
    with zipfile.ZipFile(io.BytesIO(await r.read())) as z:
        assert "t-1-report/lean/Assumptions/GFinite.lean" in z.namelist()


async def test_a_failed_build_is_said_and_logged_not_a_bare_500(aiohttp_client, app, tmp_path, monkeypatch, caplog):
    import server.app as sa

    def broken(*a, **k):
        raise ValueError("bad theorem name 'Page.'")
    monkeypatch.setattr(sa, "build_archive", broken)
    monkeypatch.setattr(report_build, "build_files", broken)
    client = await aiohttp_client(app)
    page_events(tmp_path)
    for path, what in (("archive", "archive"), ("report.zip", "report")):
        r = await client.get(f"/api/pages/t/1/{path}")
        assert r.status == 500
        assert (await r.json())["error"] == f"{what} failed: ValueError: bad theorem name 'Page.'"     # what the strip says
    assert any("t/1 archive failed" in rec.getMessage() and rec.exc_info for rec in caplog.records)


async def test_the_writers_draft_is_refused_by_a_gate_but_fails_on_a_fault(aiohttp_client, app, tmp_path, monkeypatch):
    client = await aiohttp_client(app)
    page_events(tmp_path)
    r = await client.post("/api/pages/t/1/reports", json={"action": "write"})
    rid = (await r.json())["id"]
    drv = as_driver(client)
    r = await client.post(f"/api/pages/t/1/reports/{rid}/try", json={"prose": {"introduction": r"\cite{nobody}"}}, headers=drv)
    assert r.status == 200 and (await r.json())["gates"], "a gate refusal stays the writer's to revise"

    def broken(*a, **k):
        raise ValueError("bad theorem name 'Page.'")
    monkeypatch.setattr(report_build, "build_files", broken)
    r = await client.post(f"/api/pages/t/1/reports/{rid}/try", json={"prose": {"introduction": "Fine."}}, headers=drv)
    assert r.status == 500 and "report draft failed" in (await r.json())["error"]
    r = await client.put(f"/api/pages/t/1/reports/{rid}", json={"prose": {"introduction": "Fine."}}, headers=drv)
    assert r.status == 500 and "report failed" in (await r.json())["error"]


async def test_the_writer_fails_on_a_draft_the_server_could_not_build(aiohttp_client, app, tmp_path, monkeypatch):
    """A 500 from `/try` was read as a draft with nothing to fix (`refusal` saw no gates and no errors); now the job
    fails saying why, as the final build already did."""
    import aiohttp

    from agents.report_writer import Server

    def broken(*a, **k):
        raise ValueError("bad theorem name 'Page.'")
    monkeypatch.setattr(report_build, "build_files", broken)
    client = await aiohttp_client(app)
    page_events(tmp_path)
    rid = (await (await client.post("/api/pages/t/1/reports", json={"action": "write"})).json())["id"]

    class Bus:
        http, board, page = str(client.make_url("")).rstrip("/"), "t", "1"
    async with aiohttp.ClientSession(headers=as_driver(client)) as Bus.session:      # the bus's session carries the token
        with pytest.raises(RuntimeError, match="did not build the draft: 500 .*Page"):
            await Server(Bus, rid).draft({"introduction": "Fine."}, None)
