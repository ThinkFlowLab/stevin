"""The parsers of a page's papers through the real sandbox: every format, page images, the Librarian's
synchronous parse_pdf with this installation's token, and Ghostscript asked to escape."""

import asyncio
import base64
import io
import tarfile
from pathlib import Path

import pytest

from corpus import parse as cparse
from sandbox.service import load_config, make_app
from server import bearer

pytestmark = pytest.mark.slow
FIX = Path(__file__).parent / "fixtures" / "papers"


class Client:
    """The agents' SandboxClient's one method, over the test server."""

    def __init__(self, http):
        self.http = http

    async def run(self, code, *, language="python", wall_s=None, files=None):
        r = await self.http.post("/run", json={"code": code, "language": language, "wall_s": wall_s,
                                               "files": {k: base64.b64encode(v).decode() for k, v in (files or {}).items()}})
        assert r.status == 200, await r.text()
        return await r.json()


@pytest.fixture
async def sandbox(aiohttp_client, tmp_path):
    cfg, budget = load_config()
    http = await aiohttp_client(make_app({**cfg, "scratch": str(tmp_path / "scratch")}, budget), headers=bearer.headers(cfg))
    return http


def labels_and_text(pages):
    return " ".join(p["text"] for pg in pages for p in pg["paragraphs"])


async def test_pdf_and_postscript_give_their_text(sandbox):
    c = Client(sandbox)
    pages, meta, why = await cparse.parse(c, "pdf", (FIX / "paper.pdf").read_bytes())
    assert why is None and len(pages) == 2 and meta["pagesTotal"] == 2
    assert "Lemma 2.1" in pages[0]["text"] and "Theorem 3.4" in pages[1]["text"]
    assert all(p["source"] == "text" for pg in pages for p in pg["paragraphs"])
    pages, meta, why = await cparse.parse(c, "ps", (FIX / "paper.ps").read_bytes())
    assert why is None and "Lemma 2.1" in pages[0]["text"]


async def test_html_docx_and_latex_through_the_sandbox(sandbox):
    c = Client(sandbox)
    pages, meta, why = await cparse.parse(c, "html", (FIX / "page.html").read_bytes())
    assert why is None and "$n/3$" in labels_and_text(pages) and meta["title"].startswith("Sum-free sets")
    pages, meta, why = await cparse.parse(c, "docx", (FIX / "notes.docx").read_bytes())
    assert why is None and "\\frac{n(n+1)}{2}" in labels_and_text(pages)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for p in (FIX / "sumfree-src").rglob("*.tex"):
            t.add(p, arcname=str(p.relative_to(FIX / "sumfree-src")))
    pages, meta, why = await cparse.parse(c, "latex", buf.getvalue())
    assert why is None and "Lemma 2.1" in [p.get("label") for pg in pages for p in pg["paragraphs"]]
    bad = io.BytesIO()
    with tarfile.open(fileobj=bad, mode="w") as t:
        info = tarfile.TarInfo("../escape.tex")
        info.size = 3
        t.addfile(info, io.BytesIO(b"bad"))
    pages, meta, why = await cparse.parse(c, "latex", bad.getvalue())
    assert pages is None and "leaves the archive" in why


async def test_an_old_works_ocr_file_through_the_sandbox_and_an_xml_bomb_refused(sandbox):
    """The Internet Archive's `_djvu.xml`, leaf by leaf (corpus/parsers/djvu.py); and the PDF parser's page limit
    raised for a scanned book (limits.json)."""
    from tests.test_old_works import DJVU
    c = Client(sandbox)
    pages, meta, why = await cparse.parse(c, "djvu", DJVU.encode())
    assert why is None and len(pages) == 2 and pages[1]["paragraphs"][0]["text"] == "la surface de la\nlame est un minimum"
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><x>&b;</x>'
    pages, meta, why = await cparse.parse(c, "djvu", bomb.encode())
    assert pages is None and "entities" in why
    data = (FIX / "paper.pdf").read_bytes()
    rep = await c.run(cparse.program("pdf"), files={"paper.pdf": data, "limits.json": b'{"max_pages": 1}'})
    assert rep.get("exit") == 0, rep


async def test_page_images_come_in_batches_within_the_budget(sandbox):
    c = Client(sandbox)
    images, total, why = await cparse.render(c, "pdf", (FIX / "paper.pdf").read_bytes(), 1, 2)
    assert why is None and total == 2 and sorted(images) == [1, 2] and all(b[:2] == b"\xff\xd8" for b in images.values())
    images, total, why = await cparse.render(c, "pdf", (FIX / "paper.pdf").read_bytes(), 1, 2, budget_bytes=1)
    assert why is None and sorted(images) == [1], "one page at least, then the budget"
    images, total, why = await cparse.render(c, "ps", (FIX / "paper.ps").read_bytes(), 1, 5)
    assert why is None and sorted(images) == [1]
    images, total, why = await cparse.render(c, "jpg", (FIX / "photo.jpg").read_bytes(), 1, 1)
    assert why is None and sorted(images) == [1] and total == 1


async def test_the_librarians_parse_pdf_sends_the_token(sandbox):
    url = str(sandbox.make_url("/")).rstrip("/")
    pages, why = await asyncio.to_thread(cparse.parse_pdf, (FIX / "paper.pdf").read_bytes(), url)
    assert why is None and "Lemma 2.1" in pages[0]["text"]


ESCAPE = b"""%!PS
/out (%pipe%id > /tmp/stevin-gs-escaped) (w) file def
out (x) writestring
(/etc/passwd) (r) file 100 string readstring pop ==
showpage
"""


async def test_ghostscript_cannot_open_a_pipe_or_read_a_file(sandbox):
    """-dSAFER refuses %pipe% and reading outside its files; the walls stand behind it (sandbox/README.md)."""
    Path("/tmp/stevin-gs-escaped").unlink(missing_ok=True)
    pages, meta, why = await cparse.parse(Client(sandbox), "ps", ESCAPE)
    assert pages is None and "Ghostscript could not read" in why
    assert "Unrecoverable error" in why or "invalidfileaccess" in why
    assert not Path("/tmp/stevin-gs-escaped").exists()
