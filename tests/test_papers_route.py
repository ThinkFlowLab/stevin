"""A page's papers through the server: upload, the 50 MB cap past the app's 8 MB, the same file twice, the
original served so that it cannot run in the page's origin, the pages only the driver may hand over, search and parts,
and a deleted page taking its papers along."""

import json
from pathlib import Path

import pytest

from server.app import make_app
from conftest import as_driver

FIX = Path(__file__).parent / "fixtures" / "papers"
PDF = (FIX / "paper.pdf").read_bytes()
AGENTS = {"Content-Type": "application/json"}


@pytest.fixture
async def client(aiohttp_client, tmp_path):
    app = make_app(pages_root=tmp_path, recogniser={})
    c = await aiohttp_client(app)
    c.root = tmp_path
    return c


async def upload(client, data, name="paper.pdf", page="1"):
    r = await client.post(f"/api/pages/b/{page}/papers?name={name}", data=data, headers={"Content-Type": "application/octet-stream"})
    return r.status, await r.json()


async def test_an_upload_is_stored_by_its_hash_and_logged(client):
    status, d = await upload(client, PDF)
    assert status == 201 and d["ref"] == "r1" and d["format"] == "pdf"
    stored = list((client.root / "b" / "1.papers").glob("*.pdf"))
    assert len(stored) == 1 and stored[0].read_bytes() == PDF
    (p,) = (await (await client.get("/api/pages/b/1/papers")).json())["papers"]
    assert p["state"] == "queued" and p["name"] == "paper.pdf" and p["source"] == {"kind": "upload", "value": "paper.pdf"}


async def test_the_same_file_twice_is_one_paper_and_a_forgotten_one_comes_back(client):
    _, a = await upload(client, PDF)
    status, b = await upload(client, PDF, name="again.pdf")
    assert status == 200 and b["duplicate"] and b["paperId"] == a["paperId"]
    async with client.ws_connect("/ws?board=b&page=1") as ws:
        await ws.receive_json()
        await ws.send_json({"type": "forget", "id": "f1", "paperId": a["paperId"]})
        while (m := await ws.receive_json())["type"] != "ack":
            pass
    (p,) = (await (await client.get("/api/pages/b/1/papers")).json())["papers"]
    assert p["forgotten"]
    await upload(client, PDF)
    (p,) = (await (await client.get("/api/pages/b/1/papers")).json())["papers"]
    assert not p["forgotten"]


async def test_past_the_apps_8_mb_and_not_past_50(client):
    big = b"%PDF-1.4\n" + b"0" * (9 * 2**20)
    status, d = await upload(client, big, name="big.pdf")
    assert status == 201
    status, d = await upload(client, b"%PDF-1.4\n" + b"0" * (51 * 2**20), name="huge.pdf")
    assert status == 413 and "50 MB" in d["error"]
    status, d = await upload(client, b"MZ\x90\x00 not a paper", name="a.exe")
    assert status == 415


async def test_the_original_cannot_run_in_the_pages_origin(client):
    _, d = await upload(client, b"<!doctype html><html><script>new WebSocket('/ws')</script></html>", name="evil.html")
    r = await client.get(f"/api/pages/b/1/papers/{d['ref']}/file")
    assert r.status == 200
    assert r.headers["Content-Disposition"].startswith("attachment") and r.headers["Content-Security-Policy"] == "sandbox"
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Content-Type"].startswith("text/html")


async def test_a_paper_and_its_state_are_never_the_browsers_to_write(client):
    async with client.ws_connect("/ws?board=b&page=1") as ws:
        await ws.receive_json()
        for ev in ({"type": "paper", "id": "pa-1000-aa", "sha256": "a" * 64, "source": {"kind": "upload", "value": ""}},
                   {"type": "paperState", "id": "ps1", "paperId": "pa-1000-aa", "state": "ready"}):
            await ws.send_json(ev)
            while (m := await ws.receive_json())["type"] not in ("ack", "error"):
                pass
            assert m["type"] == "error"


PAGES = {"pages": [{"page": 1, "text": "Lemma 2.1. For every integer n at least one, the sum is n(n+1)/2.", "paragraphs": [
    {"i": 0, "start": 0, "end": 66, "text": "Lemma 2.1. For every integer n at least one, the sum is n(n+1)/2.", "label": "Lemma 2.1", "source": "reading"}]}],
    "title": "Sums", "authors": ["A. B."]}


async def test_only_the_driver_hands_over_pages_and_then_they_are_searched(client):
    _, d = await upload(client, PDF)
    url = f"/api/pages/b/1/papers/{d['paperId']}/pages"
    r = await client.put(url, data=json.dumps(PAGES), headers={"Content-Type": "application/json"})
    assert r.status == 403
    r = await client.put(url, data=json.dumps(PAGES), headers={**AGENTS, **as_driver(client)})
    assert r.status == 200
    idx = json.loads((client.root / "b" / "1.papers" / "index" / f"{d['paperId']}.json").read_text())
    assert idx["title"] == "Sums" and idx["pages"][0]["paragraphs"][0]["source"] == "reading"
    hits = (await (await client.get("/api/pages/b/1/papers/search?q=integer sum")).json())["hits"]
    assert hits == [], "a paper still queued is not read from yet"
    async with client.ws_connect("/ws?board=b&page=1&author=agents", headers=as_driver(client)) as ws:
        await ws.receive_json()
        await ws.send_json({"type": "paperState", "id": "ps-1", "paperId": d["paperId"], "state": "ready"})
        while (m := await ws.receive_json())["type"] not in ("ack", "error"):
            pass
        assert m["type"] == "ack"
    hits = (await (await client.get("/api/pages/b/1/papers/search?q=integer sum")).json())["hits"]
    assert hits and hits[0]["ref"] == "r1" and hits[0]["source"] == "reading"
    part = await (await client.get("/api/pages/b/1/papers/r1/at?at=Lemma 2.1")).json()
    assert part["text"].startswith("Lemma 2.1.") and part["ref"] == "r1"
    assert (await client.get("/api/pages/b/1/papers/r1/at?at=Lemma 9.9")).status == 404
    async with client.ws_connect("/ws?board=b&page=1&author=agents", headers=as_driver(client)) as ws:      # the results tab: statements in full
        await ws.receive_json()
        await ws.send_json({"type": "paperState", "id": "ps-2", "paperId": d["paperId"], "outline": {
            "results": [{"label": "Lemma 2.1", "page": 1, "statement": "Lemma 2.1. For every …"}]}})
        while (m := await ws.receive_json())["type"] not in ("ack", "error"):
            pass
        assert m["type"] == "ack", m
    got = await (await client.get("/api/pages/b/1/papers/r1/results")).json()
    assert got["results"] == [{"label": "Lemma 2.1", "page": 1, "statement": PAGES["pages"][0]["paragraphs"][0]["text"], "source": "reading"}]
    assert got["title"] == "Sums"


async def test_retry_queues_it_again(client):
    _, d = await upload(client, PDF)
    r = await client.post(f"/api/pages/b/1/papers/{d['ref']}/retry")
    assert r.status == 200 and (await r.json())["state"] == "queued"


async def test_a_deleted_page_takes_its_papers(client):
    await upload(client, PDF)
    r = await client.delete("/api/pages/b/1")
    assert r.status == 200
    assert not (client.root / "b" / "1.papers").exists()
    assert list((client.root / "b" / ".trash").glob("1-*.papers"))


class FakeEgress:
    """The gateway as the server's fetch sees it: arXiv's source and PDF, and URLs."""

    def __init__(self, source=None, pdf=PDF, url=PDF, redirect=None):
        self.asked = []
        self.source, self.pdf, self.url, self.redirect = source, pdf, url, redirect

    def paper(self, service, ident, what="pdf"):
        self.asked.append((service, ident, what))
        body = self.source if what == "source" else self.pdf
        return {"status": 200, "body": body} if body else {"status": 404, "error": "no source"}

    def fetch_url(self, url):
        self.asked.append(("url", url))
        if self.redirect:
            return {"status": 502, "error": f"redirect to a host outside the service: {self.redirect}"}
        return {"status": 200, "body": self.url}


async def wait_state(client, pid, want, page="1"):
    import asyncio
    for _ in range(100):
        p = next(p for p in (await (await client.get(f"/api/pages/b/{page}/papers")).json())["papers"] if p["id"] == pid)
        if p["state"] in want:
            return p
        await asyncio.sleep(0.02)
    return p


async def test_a_paper_by_arxiv_id_comes_as_its_source_else_its_pdf(client):
    import gzip
    eg = FakeEgress(source=gzip.compress(b"\\documentclass{article}\\begin{document}x\\end{document}"))
    client.app["papers_io"]["egress"] = eg
    r = await client.post("/api/pages/b/1/papers", json={"arxiv": "arXiv:2502.08624"})
    d = await r.json()
    assert r.status == 202 and d["state"] == "fetching" and d["ref"] == "r1"
    p = await wait_state(client, d["paperId"], ("queued", "failed"))
    assert p["state"] == "queued" and p["format"] == "latex" and p["source"] == {"kind": "arxiv", "value": "2502.08624"}
    assert eg.asked == [("arxiv", "2502.08624", "source")]
    client.app["papers_io"]["egress"] = FakeEgress(source=None)
    r = await client.post("/api/pages/b/1/papers", json={"arxiv": "1301.4579"})
    p = await wait_state(client, (await r.json())["paperId"], ("queued", "failed"))
    assert p["format"] == "pdf"
    assert (await client.post("/api/pages/b/1/papers", json={"arxiv": "not an id"})).status == 400


async def test_a_url_asks_for_its_host_once_and_a_redirect_says_where(client):
    from server import consent
    client.app["papers_io"]["egress"] = FakeEgress()
    r = await client.post("/api/pages/b/1/papers", json={"url": "https://www.math.example.org/notes.pdf"})
    assert r.status == 409 and (await r.json())["ask"] == "www.math.example.org"
    r = await client.put("/api/consent/domains", json={"add": "www.math.example.org"})
    assert r.status == 200 and "www.math.example.org" in (await r.json())["paperDomains"]
    assert consent.load()["literature"], "the check-marks are kept"
    r = await client.post("/api/pages/b/1/papers", json={"url": "https://www.math.example.org/notes.pdf"})
    p = await wait_state(client, (await r.json())["paperId"], ("queued", "failed"))
    assert p["state"] == "queued" and p["format"] == "pdf"
    client.app["papers_io"]["egress"] = FakeEgress(redirect="cdn.example.net")
    r = await client.post("/api/pages/b/2/papers", json={"url": "https://www.math.example.org/other.pdf"})
    p = await wait_state(client, (await r.json())["paperId"], ("queued", "failed"), page="2")
    assert p["state"] == "failed" and "cdn.example.net" in p["error"] and "Retry" in p["error"]


async def test_the_same_file_fetched_again_is_the_paper_already_there(client):
    client.app["papers_io"]["egress"] = FakeEgress(source=None)
    _, up = await upload(client, PDF)
    r = await client.post("/api/pages/b/1/papers", json={"arxiv": "2502.08624"})
    pid = (await r.json())["paperId"]
    import asyncio
    await asyncio.sleep(0.3)
    papers = (await (await client.get("/api/pages/b/1/papers")).json())["papers"]
    assert [p["id"] for p in papers] == [up["paperId"]], "the duplicate is left out of the page's papers"
    assert pid != up["paperId"]


async def test_without_literature_consent_nothing_is_fetched(client):
    from server import consent
    consent.save({"literature": False})
    r = await client.post("/api/pages/b/1/papers", json={"arxiv": "2502.08624"})
    assert r.status == 403 and (await r.json())["off"] == "literature"
