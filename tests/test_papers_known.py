"""`known` from a page's paper: the server checks the passage in the page's
index and writes the paper's standing itself; a published paper gives `known`, a preprint a dashed `known`, an
unidentified one nothing; what an agent says of a paper's standing or of a shelf is never taken; a passage that matches
only a model's reading says so; and an arXiv paper on the Librarian's shelf without a journal is a preprint too."""

import json
from pathlib import Path

import pytest

from server.app import make_app
from server.marks import source_print, standing
from server.store import fold
from conftest import as_driver

PDF = (Path(__file__).parent / "fixtures" / "papers" / "paper.pdf").read_bytes()
AGENTS = {"Content-Type": "application/json"}
LEMMA = "Lemma 2.1. For every integer n at least one, the sum of the first n integers is n(n+1)/2."
INDEX = {"pages": [{"page": 1, "text": LEMMA + "\n\nLemrna 2.1 For every integer garbled", "paragraphs": [
    {"i": 0, "start": 0, "end": len(LEMMA), "text": LEMMA, "label": "Lemma 2.1", "source": "reading"},
    {"i": 1, "start": len(LEMMA) + 2, "end": len(LEMMA) + 39, "text": "Lemrna 2.1 For every integer garbled", "source": "text"}]}]}


@pytest.fixture
async def client(aiohttp_client, tmp_path):
    c = await aiohttp_client(make_app(pages_root=tmp_path, recogniser={}))
    return c


async def attach(client, identified: dict | None) -> str:
    r = await client.post("/api/pages/b/1/papers?name=sums.pdf", data=PDF)
    pid = (await r.json())["paperId"]
    await client.put(f"/api/pages/b/1/papers/{pid}/pages", data=json.dumps(INDEX), headers={**AGENTS, **as_driver(client)})
    async with client.ws_connect("/ws?board=b&page=1&author=agents", headers=as_driver(client)) as ws:
        await ws.receive_json()
        await send(ws, {"type": "paperState", "id": "ps-1", "paperId": pid, "state": "ready",
                        **({"identified": identified} if identified else {})})
    return pid


async def send(ws, ev):
    await ws.send_json(ev)
    while (m := await ws.receive_json())["type"] not in ("ack", "error"):
        pass
    return m


async def cite(client, pid, *, extra=None, passage="For every integer n at least one, the sum of the first n integers is n(n+1)/2"):
    async with client.ws_connect("/ws?board=b&page=1&author=agents", headers=as_driver(client)) as ws:
        await ws.receive_json()
        async with client.ws_connect("/ws?board=b&page=1") as pen:
            await pen.receive_json()
            await send(pen, {"type": "stroke", "id": "s1", "pointerId": 1, "pointerType": "pen", "tool": "pen",
                             "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
        await send(ws, {"type": "claim", "id": "c-1", "strokeIds": ["s1"], "short": "sum", "prose": "1+…+n = n(n+1)/2", "kind": "claim"})
        m = await send(ws, {"type": "citation", "id": "ci-1", "claimId": "c-1", "author": "librarian", "paperId": f"page:{pid}",
                            "locator": {"page": 1, "paragraph": 0}, "passage": passage, "polarity": "states", "verified": True,
                            "sense": {"first": "states", "second": "states", "agreed": True}, **(extra or {})})
        assert m["type"] == "ack", m
    st = await (await client.get("/api/pages/b/1")).json()
    return next(c for c in st["claims"] if c["id"] == "c-1")


async def test_a_published_page_paper_gives_known(client):
    pid = await attach(client, {"status": "published", "by": "crossref", "doi": "10.1/x", "journalRef": "Annals, 2026"})
    c = await cite(client, pid)
    assert c["marks"] == ["known"] and "knownPreprint" not in c
    assert "published in Annals, 2026" in c["smallPrint"] and "your copy, r1" in c["smallPrint"]
    assert "(as read" in c["smallPrint"], "the passage matched the model's reading, not the PDF's text"


async def test_a_preprint_gives_a_dashed_known(client):
    pid = await attach(client, {"status": "preprint", "by": "arxiv", "arxiv": "2502.08624", "version": "v1"})
    c = await cite(client, pid)
    assert c["marks"] == ["known"] and c["knownPreprint"] is True and "(preprint) arXiv:2502.08624v1" in c["smallPrint"]


async def test_an_unidentified_paper_is_context_only_whatever_the_agent_says(client):
    pid = await attach(client, {"status": "unidentified", "why": "a colleague's draft"})
    c = await cite(client, pid, extra={"identified": {"status": "published", "journalRef": "Forged"}, "shelf": {"by": "user", "journalRef": "Forged"}})
    assert c["marks"] == ["open"]
    ci = next(e for e in client.app["pages"].store("b", "1").events if e["type"] == "citation")       # as logged
    assert ci["verified"] is False and ci["identified"]["status"] == "unidentified"
    assert ci["shelf"] == {"by": "mathematician", "paper": "r1"}, "the agent's shelf is replaced by the server's"


async def test_a_passage_not_in_the_paper_is_not_verified(client):
    pid = await attach(client, {"status": "published", "by": "crossref"})
    c = await cite(client, pid, passage="Every prime is odd, which is a statement this paper never makes at all.")
    assert c["marks"] == ["open"]


def test_the_shelfs_arxiv_papers_are_preprints_unless_arxiv_names_a_journal():
    base = {"paperId": "2502.08624", "shelf": {"by": "librarian", "version": "v1"}}
    assert standing(base) == "preprint" and "(preprint) arXiv:2502.08624v1" in source_print(base)
    assert standing({**base, "shelf": {"by": "librarian", "journalRef": "Ann. of Math."}}) == "published"
    assert standing({"paperId": "pw:1270", "sourceKind": "reference"}) is None
    assert standing({"paperId": "zbl-1234.56789", "sourceKind": "review"}) is None


def test_old_known_rows_on_preprints_turn_dashed_on_refold():
    events = [{"type": "stroke", "id": "s1", "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]], "seq": 0},
              {"type": "claim", "id": "c1", "strokeIds": ["s1"], "short": "x", "prose": "x", "kind": "claim", "seq": 1},
              {"type": "citation", "id": "ci1", "claimId": "c1", "paperId": "1301.4579", "passage": "p" * 30, "polarity": "states",
               "verified": True, "locator": {"page": 1, "paragraph": 0}, "shelf": {"by": "user"}, "seq": 2}]
    (c,) = fold(events)["claims"]
    assert c["marks"] == ["known"] and c["knownPreprint"] is True


class Resp:
    def __init__(self, status, body):
        self.status, self.body = status, body

    async def json(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class PageBus:
    """The Librarian's bus with the server's papers routes answered from a script."""
    http, board, page = "http://srv", "b", "1"

    def __init__(self, cites=()):
        self.events, self.asked = [], []
        outer = self

        class Session:
            def get(self, url, params=None):
                outer.asked.append((url.rsplit("/papers", 1)[-1], dict(params or {})))
                if url.endswith("/search"):
                    return Resp(200, {"hits": [{"paperId": "pa-1000-aa", "page": 1, "paragraph": 0, "text": LEMMA, "score": 3.0, "source": "reading"}]})
                return Resp(200, {"arxiv": list(cites)})
        self.session = Session()

    async def state(self):
        return {"claims": [], "lookupCount": 0}

    async def append(self, ev):
        self.events.append(ev)
        return ev


def test_the_librarian_reads_the_pages_identified_papers_first():
    import asyncio
    from agents import librarian
    from agents.context import set_page_papers
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    pick = json.dumps({"paragraph": 0, "quote": "For every integer n at least one, the sum of the first n integers is n(n+1)/2", "polarity": "states"})
    llm = FakeLLM([{"tag": "librarian", "match": "", "reply": pick}], Ledger())
    bus = PageBus()
    set_page_papers([{"id": "pa-1000-aa", "ref": "r1", "title": "Sums", "state": "ready", "identified": {"status": "preprint", "arxiv": "1"}},
                     {"id": "pa-1000-bb", "ref": "r2", "title": "Draft", "state": "ready", "identified": {"status": "unidentified"}}])
    try:
        searched = []
        ev = asyncio.run(librarian.cite(bus, llm, {"id": "c1", "short": "sum", "prose": "1+…+n = n(n+1)/2"}, request_id="rq1", searched=searched))
    finally:
        set_page_papers([])
    assert ev["paperId"] == "page:pa-1000-aa" and ev["verified"] is True and ev["requestId"] == "rq1"
    assert [p for _, p in bus.asked] == [{"q": "1+…+n = n(n+1)/2 ", "paper": "r1", "k": "8"}], "only the identified paper, before the shelf"
    assert searched[0]["where"] == "page" and len(searched) == 1


def test_references_are_followed_within_the_fetch_cap(monkeypatch):
    import asyncio
    from agents import librarian
    fetched = []
    monkeypatch.setattr(librarian.fetch, "add", lambda pid, **kw: (fetched.append((pid, kw["added"]["query"])) or {"pages": []}, None))
    monkeypatch.setattr(librarian, "may_look_outside", lambda *a: asyncio.sleep(0, (True, "tap")))
    online = librarian.Online(egress=None, sandbox_url="", max_fetch=2)
    bus = PageBus(cites=["1301.4579", "2001.00001", "2002.00002"])
    searched = []
    got = asyncio.run(librarian.follow_references(bus, "c1", [{"id": "pa-1000-aa", "ref": "r1"}], online, request_id="rq1", searched=searched))
    assert got == ["1301.4579", "2001.00001"] and fetched == [("1301.4579", "cited by r1"), ("2001.00001", "cited by r1")]
    assert searched == [{"where": "references", "query": "the works r1 cite", "hits": 2}]
