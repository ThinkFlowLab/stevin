"""Reading a paper the mathematician attached to the page (doc/spec/5-agents/papers.md): a job of the
page's driver on the lane `papers`, one per paper, taken up as a new lasso is. The server owns the file; this job fetches
it over HTTP, parses it in the sandbox (corpus/parse), reads each page's image with the vision model (agents/reader) where
the format has pages, and hands the pages to the server, which writes the paper's index beside the page's log (the
driver is never told where the pages live). Every step is a `paperState` event; a fault anywhere ends the job on the
paper's warning sign with its reason, and a `told` record names every call and where it went (invariant 6).

The index keeps both texts of a page: the vision reading's paragraphs (`source: reading`), which keep the formulas, and
the document's own (`source: text`: pypdf's, or the LaTeX, HTML or DOCX source), so that a quote is checked against the
document's characters wherever it can be (server/marks.py says which a `known` rests on)."""

from __future__ import annotations

import asyncio
import json
import re
import time

from agents import faults
from agents.bus import new_id
from agents.prompts import OUTLINE
from agents.llm import sees_images
from agents.reader import NO_READER, TEXT_ONLY_READER, read_pages
from agents.schemas import extract_json
from agents.told import Counting, Told, Via
from corpus import identify as cid
from corpus import outline as coutline
from corpus import parse as cparse
from corpus.parsers.common import paragraphs
from corpus.sources import keywords
from server import consent
from server.papers import AUTHOR_MAX, AUTHORS_MAX, TITLE_MAX

PUT_EVERY_S = 3.0               # the index is handed over at most this often while pages come in, and at the end
PAGES_PER_RENDER = 16           # pages asked of one sandbox run; it returns as many as its output budget holds


def merged_pages(text_pages: list[dict], readings: dict[int, str], total: int) -> list[dict]:
    """Every page with its reading's paragraphs first (the agents read these) and the document's own after them, numbered
    on; a page the reading has not reached yet has its text alone."""
    by_page = {p["page"]: p for p in text_pages}
    out = []
    for n in range(1, max(total, max(by_page, default=0), max(readings, default=0)) + 1):
        own = by_page.get(n, {"page": n, "text": "", "paragraphs": []})
        read = readings.get(n)
        if read is None:
            out.append(own)
            continue
        paras = paragraphs(read, source="reading")
        offset = len(read) + 2
        for p in own["paragraphs"]:
            paras.append({**p, "i": len(paras), "start": p["start"] + offset, "end": p["end"] + offset, "source": p.get("source") or "text"})
        out.append({"page": n, "text": read + "\n\n" + own["text"], "paragraphs": paras})
    return out


class PaperJob:
    """One paper's reading: its state events, its index handed over, its told record."""

    def __init__(self, ctx: dict, paper: dict, limits: dict):
        self.ctx, self.paper, self.limits = ctx, paper, limits
        self.bus, self.log = ctx["bus"], ctx["log"]
        self.told = Told()
        self.told.consent = consent.stamp()
        self.last_put = 0.0
        self.text_pages: list[dict] = []
        self.readings: dict[int, str] = {}
        self.meta: dict = {}
        self.total = 0

    @property
    def url(self) -> str:
        return f"{self.bus.http}/api/pages/{self.bus.board}/{self.bus.page}/papers/{self.paper['id']}"

    async def state(self, **fields) -> None:
        await self.bus.append({"type": "paperState", "id": new_id("ps"), "paperId": self.paper["id"], "author": "librarian", **fields})

    async def note(self, text: str, *, done: bool = False, error: str | None = None) -> None:
        ev = {"type": "progress", "id": new_id("pg"), "claimId": "", "paperId": self.paper["id"], "author": "librarian",
              "agent": "Librarian", "lane": "papers", "text": text[:160], "done": done}
        if error:
            ev["error"] = error[:600]
        await self.bus.append(ev)

    async def fetch(self) -> bytes:
        async with self.bus.session.get(self.url + "/file") as r:
            if r.status != 200:
                raise RuntimeError(f"the paper's file could not be read from the server: {r.status} {(await r.text())[:200]}")
            return await r.read()

    async def put(self, *, force: bool = False) -> None:
        if not force and time.monotonic() - self.last_put < PUT_EVERY_S:
            return
        self.last_put = time.monotonic()
        body = {"pages": merged_pages(self.text_pages, self.readings, self.total), "title": self.meta.get("title"),
                "authors": self.meta.get("authors") or [], "meta": {k: v for k, v in self.meta.items() if k not in ("title", "authors")}}
        async with self.bus.session.put(self.url + "/pages", data=json.dumps(body, ensure_ascii=False).encode(),
                                        headers={"Content-Type": "application/json"}) as r:
            if r.status != 200:
                raise RuntimeError(f"the server did not keep the paper's pages: {r.status} {(await r.text())[:200]}")

    def reader(self):
        """(the vision reader consent allows, None) or (None, why): no models consent and no local reader, or a model that
        reads text only."""
        try:
            llm = self.ctx["llm_for"]("reader")
        except consent.NotAllowed:
            return None, NO_READER
        if not sees_images(llm):
            return None, TEXT_ONLY_READER
        return Counting(llm, self.told, "reader"), None

    def first_text(self) -> str:
        """What the paper's first pages say of themselves: its reading where there is one, else its own text."""
        out = []
        for p in merged_pages(self.text_pages, self.readings, self.total)[:2]:
            out.append(p["text"])
        return "\n".join(out)[:20000]

    def guessed_title(self) -> str:
        if self.meta.get("title"):
            return self.meta["title"]
        for line in self.first_text().splitlines():          # the first line that reads like a title
            line = line.strip().strip("#*").strip()
            if 12 <= len(line) <= 200 and not line.startswith(("arXiv", "http")) and not re.match(r"^\d", line):
                return line
        return ""

    async def identify(self) -> dict:
        """Published, preprint or unidentified (corpus/identify.py), from arXiv's and Crossref's records through the gateway
        under the literature consent; asked by the paper's own arXiv id or DOI where it names one, else by its title."""
        online = self.ctx.get("online")
        if online is None:
            return {"status": "unidentified", "why": "not looked up: literature search is off for the agents"}
        eg = online.egress
        dest = (self.ctx.get("dest") or {}).get("literature")
        if dest:
            eg = Via(eg, self.told, "literature", *dest)
        src = self.paper.get("source") or {}
        ids = cid.found_ids(" ".join([src.get("value") or "", self.paper.get("name") or "", self.first_text()]))
        arxiv_id = src["value"] if src.get("kind") == "arxiv" else ids.get("arxiv")
        title, authors = self.guessed_title(), list(self.meta.get("authors") or [])
        q = keywords(title) if title else ""
        ax = cr = work = None
        if arxiv_id:
            r = await asyncio.to_thread(eg.paper, "arxiv", arxiv_id, "abstract")
            ax = r.get("body") if r.get("status") == 200 else None
        elif q:
            r = await asyncio.to_thread(eg.search, "arxiv", q, 3)
            ax = r.get("body") if r.get("status") == 200 else None
        doi = ids.get("doi") or next((h.get("doi") for h in (cid.parse_arxiv(ax) if ax else []) if h.get("doi")), None)
        if doi:
            r = await asyncio.to_thread(eg.paper, "crossref", doi, "work")
            work = r.get("body") if r.get("status") == 200 else None
        if not work and q:
            r = await asyncio.to_thread(eg.search, "crossref", q, 3)
            cr = r.get("body") if r.get("status") == 200 else None
        return cid.identify(title, authors, arxiv_id=arxiv_id, arxiv=ax, crossref=cr, crossref_work=work)

    async def outline(self) -> dict:
        """The paper's numbered results: what the text says itself (a LaTeX environment's number, a paragraph that starts
        with one), then a model's list for what else the first pages hold, every label of it checked by code against the
        page it names (corpus/outline.py); its title, authors and notation besides."""
        pages = merged_pages(self.text_pages, self.readings, self.total)
        by_code = coutline.from_text(pages)
        found, notation = [], []
        if self.paper.get("format") != "latex":         # LaTeX's numbers are the parse's, its macros expanded (latex.py)
            try:
                llm = Counting(self.ctx["llm_for"]("librarian"), self.told, "librarian")
            except consent.NotAllowed:
                llm = None
            if llm is not None:
                head = "\n\n".join(f"[page {p['page']}]\n{p['text']}" for p in pages)[:16000]
                known = ", ".join(f"{r['label']} (p. {r['page']})" for r in by_code) or "(none)"
                r = await llm.chat([{"role": "system", "content": OUTLINE},
                                    {"role": "user", "content": f"Results already found: {known}\n\nThe paper, as read:\n{head}"}],
                                   reasoning={"enabled": False}, temperature=0.0, tag="outline", cache=False)
                got = extract_json(r.get("content") or "") if r.get("content") else None
                if isinstance(got, dict):
                    found = [x for x in got.get("results") or [] if isinstance(x, dict)]
                    notation = [str(x) for x in got.get("notation") or []]             # whole (R-111)
                    # a title and authors are names: one too long is left out, never cut (R-111)
                    if not self.meta.get("title") and isinstance(got.get("title"), str):
                        if len(got["title"]) <= TITLE_MAX:
                            self.meta["title"] = got["title"]
                        else:
                            self.log(f"paper {self.paper.get('ref')}: the outline's title is {len(got['title'])} characters, over {TITLE_MAX}: left out")
                    if not self.meta.get("authors") and isinstance(got.get("authors"), list):
                        names = [str(a) for a in got["authors"]]
                        if len(names) <= AUTHORS_MAX and all(len(a) <= AUTHOR_MAX for a in names):
                            self.meta["authors"] = names
                        else:
                            self.log(f"paper {self.paper.get('ref')}: the outline's authors are over {AUTHORS_MAX} names of {AUTHOR_MAX} characters: left out")
        out = coutline.merge(by_code, found, pages)
        if notation:
            out["notation"] = notation
        return out

    async def run(self) -> str:
        status = await self.read()
        try:
            outline = await self.outline()
            await self.state(outline=outline, **{k: v for k, v in (("title", self.meta.get("title")), ("authors", self.meta.get("authors"))) if v})
            if self.meta.get("title"):
                await self.put(force=True)
        except Exception as e:  # noqa: BLE001  (the outline is a help to the agents: without it the paper is still read)
            self.log(f"paper {self.paper.get('ref')}: no outline: {type(e).__name__}: {e}")
        try:
            ident = await self.identify()
        except Exception as e:  # noqa: BLE001  (a lookup that failed leaves the paper read and unidentified)
            ident = {"status": "unidentified", "why": f"the lookup failed: {type(e).__name__}: {e}"[:300]}
        extra = {}
        if ident.get("title") and not self.meta.get("title"):
            extra["title"] = ident["title"][:500]
        await self.state(identified={k: v for k, v in ident.items() if v is not None}, **extra)
        return status + f" · {ident['status']}"

    async def read(self) -> str:
        fmt = self.paper.get("format")
        sandbox = self.ctx["sandbox"]
        dest = (self.ctx.get("dest") or {}).get("experiments")
        if dest:
            sandbox = Via(sandbox, self.told, "experiments", *dest)
        await self.state(state="reading")
        await self.note(f"reading {self.paper.get('name') or 'the paper'}")
        data = await self.fetch()
        pages, meta, why = await cparse.parse(sandbox, fmt, data)
        if pages is None:
            raise RuntimeError(why or "the parser gave nothing")
        self.text_pages, self.meta = pages, meta or {}
        if isinstance(self.meta.get("authors"), list):    # what server/papers.py keeps: a parser's odd \author never fails the reading
            self.meta["authors"] = [str(a)[:200] for a in self.meta["authors"] if str(a).strip()][:60]
        self.total = int(self.meta.get("pagesTotal") or len(pages) or (1 if fmt in cparse.IMAGES else 0))
        await self.put(force=True)
        await self.state(pagesTotal=self.total, pagesRead=0, **{k: v for k, v in (("title", self.meta.get("title")),
                                                                                   ("authors", self.meta.get("authors"))) if v})
        if fmt not in ("pdf", "ps", *cparse.IMAGES):
            await self.state(reader="text", pagesRead=self.total)
            return "read from its source"
        llm, why = self.reader()
        if llm is None:
            await self.state(reader="none", pagesRead=0)
            await self.note(why)
            return "text layer only: " + why
        at_once = int(self.limits.get("pages_at_once", 4))
        last = min(self.total, int(self.limits.get("max_pages", 400)))
        first, failed_pages = 1, []
        while first <= last:
            images, total, why = await cparse.render(sandbox, fmt, data, first, min(last, first + PAGES_PER_RENDER - 1),
                                                     dpi=int(self.limits.get("render_dpi", 150)), quality=int(self.limits.get("jpeg_quality", 80)))
            if why or not images:
                raise RuntimeError(why or f"no page image from page {first} on")
            self.total = max(self.total, total)
            await self.note(f"reading pages {min(images)}–{max(images)} of {self.total}")
            async for n, text, err in read_pages(llm, images, at_once=at_once, title=self.meta.get("title") or "", total=self.total):
                if err:
                    failed_pages.append(n)
                    faults.fault(f"Reader (page {n} of {self.paper.get('ref')})", err, cls="service")
                    continue
                self.readings[n] = text
                await self.put()
                await self.state(pagesRead=len(self.readings))
            first = max(images) + 1
        await self.put(force=True)
        await self.state(reader="vision", pagesRead=len(self.readings))
        if failed_pages:
            raise RuntimeError(f"{len(failed_pages)} page(s) not read: {', '.join(map(str, failed_pages[:10]))}")
        return f"{len(self.readings)} pages read"


async def read_paper(ctx: dict, paper: dict, limits: dict) -> str:
    """The job: its status, whichever way it ended; a fault ends on the paper's warning sign."""
    failed = faults.collect()
    job = PaperJob(ctx, paper, limits)
    t0, status = time.monotonic(), "failed"
    try:
        status = await job.run()
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    except Exception as e:  # noqa: BLE001
        faults.fault(f"Librarian (reading {paper.get('ref') or paper['id']})", f"{type(e).__name__}: {e}")
    finally:
        why = faults.summary(failed) if status != "cancelled" else "stopped before it was read (cancelled); Retry reads it again"
        try:
            if why:
                await job.state(state="failed", error=why[:600])
                await job.note("not read: " + why[:120], done=True, error=why)
            else:
                await job.state(state="ready")
                await job.note(status, done=True)
            await job.bus.append({"type": "told", "id": new_id("td"), "claimId": "", "paperId": paper["id"], "author": "driver",
                                  "lane": "papers", "verb": "read paper", "agent": "Librarian", "status": str(status)[:160],
                                  "seconds": round(time.monotonic() - t0, 1), **job.told.event()})
        except Exception as e:  # noqa: BLE001
            ctx["log"](f"paper {paper.get('ref')}: closing its reading failed: {type(e).__name__}: {e}")
    ctx["log"](f"paper {paper.get('ref')} ({paper.get('format')}): {status}" + (f" · {why}" if why else "") + f" · {time.monotonic() - t0:.1f} s")
    return status
