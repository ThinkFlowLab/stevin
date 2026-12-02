"""A paper's reading by the page's driver (agents/papers.py), against a real server, a fake sandbox that
answers the parsers' programs and a scripted vision reader: an upload ends `ready` with its pages read and a `told` on
the lane `papers`; a failed parse ends on the warning sign and Retry reads it; forgetting a paper stops its reading; a
driver that falls mid-read leaves the paper failed, not reading for good."""

import argparse
import asyncio
import base64
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import driver as drv
from agents.bus import PageBus
from agents.llm import FakeLLM
from server import app as server_app
from server.app import make_app

pytestmark = pytest.mark.slow
JPEG = b"\xff\xd8\xff\xe0fake page image"


def fake_sandbox() -> web.Application:
    """Answers corpus/parse's programs: a parse gives two pages of text, a render two page images. A paper whose bytes
    hold FAIL fails its first parse; SLOW renders slowly."""
    seen = {"fails": 0}

    async def run(request):
        body = await request.json()
        code, files = body["code"], {k: base64.b64decode(v) for k, v in (body.get("files") or {}).items()}
        paper = next((v for k, v in files.items() if k.startswith("paper.")), b"")
        b64 = lambda o: base64.b64encode(json.dumps(o).encode()).decode()
        if "0info.json" in code:                         # render.py
            if b"SLOW" in paper:
                await asyncio.sleep(30)
            return web.json_response({"exit": 0, "files": {"0info.json": b64({"pages": [1, 2], "pagesTotal": 2}),
                                                           "p0001.jpg": base64.b64encode(JPEG).decode(),
                                                           "p0002.jpg": base64.b64encode(JPEG).decode()}})
        if b"FAIL" in paper and seen["fails"] == 0:
            seen["fails"] += 1
            return web.json_response({"exit": 1, "stderr": "Traceback …\npypdf.errors.PdfReadError: EOF marker not found", "files": {}})
        pages = [{"page": n, "text": f"Lemrna {n}.1 garbled glyphs", "paragraphs": [
            {"i": 0, "start": 0, "end": 26, "text": f"Lemrna {n}.1 garbled glyphs", "source": "text"}]} for n in (1, 2)]
        return web.json_response({"exit": 0, "files": {"0pages.json": b64(pages), "0meta.json": b64({"title": "On sums", "authors": ["B. Bedert"], "pagesTotal": 2})}})
    app = web.Application(client_max_size=200 * 2**20)
    app.router.add_post("/run", run)
    app.router.add_get("/info", lambda r: web.json_response({"selfTest": {"ok": True}}))
    return app


READER = [{"tag": "reader", "match": "page 1 ", "reply": "Lemma 1.1. For every $n$, $\\sum_{k=1}^n k = \\frac{n(n+1)}{2}$."},
          {"tag": "reader", "match": "page 2 ", "reply": "Theorem 2.1. Every set of $n$ integers has a sum-free subset of size $n/3$."}]


async def start(tmp_path, monkeypatch):
    sb = TestServer(fake_sandbox())
    await sb.start_server()
    app = make_app(pages_root=tmp_path, recogniser={})
    srv = TestServer(app)
    await srv.start_server()
    holder = []

    class _LLM:
        def __new__(cls, cfg, proxy, ledger, name="", log=None):
            return FakeLLM([dict(r) for r in READER], ledger)
    monkeypatch.setattr(drv, "LLM", _LLM)
    args = argparse.Namespace(board="t", page="1", answers=None, recognitions=None, oracle=None, fake=None, dry=False,
                              server=f"http://127.0.0.1:{srv.port}", kernel="http://127.0.0.1:9", idle=4,
                              out=str(tmp_path / "out.json"), offline=True, sandbox=f"http://127.0.0.1:{sb.port}")
    return app, srv, sb, args, holder


async def upload(srv, data: bytes, name: str) -> dict:
    import aiohttp
    async with aiohttp.ClientSession() as s, s.post(f"http://127.0.0.1:{srv.port}/api/pages/t/1/papers?name={name}", data=data) as r:
        return await r.json()


async def until(browser, pred, seconds=20):
    for _ in range(int(seconds * 10)):
        st = await browser.state()
        got = pred(st)
        if got:
            return got
        await asyncio.sleep(0.1)
    return None


async def test_an_upload_is_read_page_by_page_and_its_failure_retried(tmp_path, monkeypatch):
    app, srv, sb, args, _ = await start(tmp_path, monkeypatch)
    try:
        a = await upload(srv, b"%PDF-1.4 two pages", "sums.pdf")
        b = await upload(srv, b"%PDF-1.4 FAIL", "broken.pdf")
        driver = asyncio.create_task(drv.run(args))
        async with PageBus(f"http://127.0.0.1:{srv.port}", "t", "1", author="author1") as browser:
            ready = await until(browser, lambda st: next((p for p in st["papers"] if p["id"] == a["paperId"] and p["state"] == "ready"), None))
            assert ready and ready["reader"] == "vision" and ready["pagesRead"] == 2 and ready["title"] == "On sums"
            assert ready["identified"] == {"status": "unidentified", "why": "not looked up: literature search is off for the agents"}
            assert ready["told"], "a told record on the lane papers"
            idx = json.loads((tmp_path / "t" / "1.papers" / "index" / f"{a['paperId']}.json").read_text())
            p1 = idx["pages"][0]["paragraphs"]
            assert [p["source"] for p in p1] == ["reading", "text"] and p1[0]["text"].startswith("Lemma 1.1.")
            assert idx["pages"][0]["text"][p1[1]["start"]:p1[1]["end"]] == p1[1]["text"], "offsets index the page's text"
            failed = await until(browser, lambda st: next((p for p in st["papers"] if p["id"] == b["paperId"] and p["state"] == "failed"), None))
            assert failed and "EOF marker not found" in failed["error"]
            async with __import__("aiohttp").ClientSession() as s:
                await s.post(f"http://127.0.0.1:{srv.port}/api/pages/t/1/papers/{b['paperId']}/retry")
            again = await until(browser, lambda st: next((p for p in st["papers"] if p["id"] == b["paperId"] and p["state"] == "ready"), None))
            assert again and "error" not in again
            told = [e for e in app["pages"].store("t", "1").events if e["type"] == "told" and e.get("lane") == "papers"]
            assert len(told) == 3 and all(t["agent"] == "Librarian" and t["claimId"] == "" for t in told)
            assert any(t["calls"] == 3 for t in told), "two pages read, and the outline"
        await asyncio.wait_for(driver, 60)
    finally:
        await srv.close()
        await sb.close()


async def test_forgetting_a_paper_stops_its_reading_and_a_fallen_driver_leaves_it_failed(tmp_path, monkeypatch):
    app, srv, sb, args, _ = await start(tmp_path, monkeypatch)
    try:
        a = await upload(srv, b"%PDF-1.4 SLOW one", "slow.pdf")
        driver = asyncio.create_task(drv.run(args))
        async with PageBus(f"http://127.0.0.1:{srv.port}", "t", "1", author="author1") as browser:
            assert await until(browser, lambda st: any(p["state"] == "reading" for p in st["papers"]))
            await browser.append({"type": "forget", "id": "f-1", "paperId": a["paperId"]})
            gone = await until(browser, lambda st: next((p for p in st["papers"] if p["state"] == "failed"), None))
            assert gone and gone["forgotten"] and "cancelled" in gone["error"]
            b = await upload(srv, b"%PDF-1.4 SLOW two", "slow2.pdf")
            assert await until(browser, lambda st: any(p["id"] == b["paperId"] and p["state"] == "reading" for p in st["papers"]))
            driver.cancel()                      # the driver falls; the server closes what it left open
            await asyncio.gather(driver, return_exceptions=True)
            written = await server_app.driver_fell(app, "t", "1", "the page's driver stopped (exit -9)")
            assert written >= 1
            p = next(p for p in (await browser.state())["papers"] if p["id"] == b["paperId"])
            assert p["state"] == "failed" and "driver stopped" in p["error"]
    finally:
        await srv.close()
        await sb.close()
