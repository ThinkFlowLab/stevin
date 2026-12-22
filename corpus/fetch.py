"""Fetch papers into the local corpus and index them (R-6 needs a local copy to quote from).

  uv run python corpus/fetch.py remove <id> …   take papers off the Librarian's shelf (./stevinctl corpus remove)
  uv run python corpus/fetch.py prune           drop what the Librarian fetched that no page cited (./stevinctl corpus prune)

The Librarian's shelf only: a paper the mathematician wants read is attached to a page (the Papers
panel, server/papers.py), and the terminal-filled shelf, papers.toml and `./stevinctl corpus add` are retired. Everything from
outside comes through the egress gateway (proxy/egress.py), and a PDF is parsed in the sandbox (corpus/parse.py).
Bibliographic fields come from the arXiv API.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from corpus import index as _index  # noqa: E402
from corpus.egress import Egress  # noqa: E402
from corpus.parse import parse_pdf  # noqa: E402
from corpus.sources import parse_arxiv  # noqa: E402
from server.paths import inside  # noqa: E402

PAPERS = HERE / "papers"
INDEX = HERE / "index"


def write_index(path: Path, idx: dict) -> None:
    """A paper's index whole or not at all: another account's Librarian or a job reads these files while they are written."""
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False))
    tmp.replace(path)


def sandbox_url() -> str:
    from server.config import load_config        # with endpoints.local.toml and the offset: a worktree slot's own
    return load_config(HERE.parent)["sandbox"]["url"]


def add_review(hit: dict, *, added: dict | None = None, licence: str | None = None) -> str | None:
    """A zbMATH record's review or summary as a local document (`zbl-<number>`, kind "review"), so that a passage from it is
    verified verbatim like a passage from a paper (a written case: a review stored on this machine is a local
    copy; the full text may be behind a publisher's wall, the review is zbMATH's, CC BY-SA). Returns the id, or None when the
    record has no review text. On the Librarian's shelf: nobody chose it, and it is pruned like a fetched paper."""
    text = " ".join(str((hit.get("review") or {}).get("text") or "").split())
    zbl = str(hit.get("zbl") or "").strip()
    if len(text) < 40 or not re.fullmatch(r"[\w.]+", zbl):
        return None
    pid = f"zbl-{zbl}"
    out = inside(INDEX, f"{pid}.json")
    if not out.exists():
        INDEX.mkdir(exist_ok=True)
        surnames = [a.split(",")[0] for a in hit.get("authors") or []]
        rv = hit.get("review") or {}
        idx = {"id": pid, "kind": "review", "title": hit.get("title"), "authors": ", ".join(surnames[:4]) + (" et al." if len(surnames) > 4 else ""),
               "year": hit.get("year"), "venue": hit.get("source"), "zbl": zbl, "doi": hit.get("doi"), "arxiv": hit.get("arxiv"),
               "url": hit.get("url") or f"https://zbmath.org/?q=an:{zbl}", "reviewer": rv.get("reviewer"), "aspect": rv.get("aspect"),
               "licence": licence or "zbMATH Open, CC BY-SA 4.0",
               "added": {"by": "librarian", **(added or {}), "at": time.strftime("%Y-%m-%d %H:%M")},
               "pages": [{"page": 1, "text": text, "paragraphs": [{"i": 0, "start": 0, "end": len(text), "text": text, "label": rv.get("aspect") or "review"}]}]}
        write_index(out, idx)
    return pid


def add(pid: str, *, meta: dict | None = None, egress: Egress | None = None, sandbox: str | None = None, log=print,
        added: dict | None = None) -> tuple[dict | None, str | None]:
    """(index, None) or (None, why). Present papers are not fetched again. `added` says who put the paper on which shelf:
    {"by": "user"} for a paper the mathematician chose, {"by": "librarian", "board", "page", "claimId", "query"} for one the
    Librarian fetched after a keyword search; nobody chose that one, and a citation from it says so."""
    egress = egress or Egress()
    try:
        out = inside(INDEX, f"{pid.replace('/', '_')}.json")
    except ValueError:
        return None, f"{pid!r} is not a paper's id"
    if out.exists():
        return json.loads(out.read_text()), None
    PAPERS.mkdir(exist_ok=True)
    INDEX.mkdir(exist_ok=True)
    ab = egress.paper("arxiv", pid, "abstract")
    hit = (parse_arxiv(ab["body"]) or [None])[0] if ab.get("status") == 200 else None
    if meta is None:
        if hit is None:
            return None, f"arXiv does not know {pid}: {ab.get('error') or ab.get('status')}"
        meta = {"id": pid, "title": hit["title"], "authors": ", ".join(a.rsplit(" ", 1)[-1] for a in hit["authors"][:4]) + (" et al." if len(hit["authors"]) > 4 else ""),
                "year": hit["year"], "venue": hit["venue"]}
    pdf_path = inside(PAPERS, f"{pid.replace('/', '_')}.pdf")
    if not (pdf_path.exists() and pdf_path.stat().st_size > 10_000):
        r = egress.paper("arxiv", pid, "pdf")
        if r.get("status") != 200 or not r["body"].startswith(b"%PDF"):
            return None, f"no PDF for {pid}: {r.get('error') or r.get('status')}"
        pdf_path.write_bytes(r["body"])
        log(f"  {pid}: {len(r['body']) // 1024} kB")
    pages, why = parse_pdf(pdf_path.read_bytes(), sandbox or sandbox_url())
    if pages is None:
        return None, why
    if hit and hit.get("abstract"):           # the API's abstract: the paper's own words without the PDF's font artefacts
        t = hit["abstract"]
        pages.insert(0, {"page": 0, "text": t, "paragraphs": [{"i": 0, "start": 0, "end": len(t), "text": t, "label": "abstract"}]})
    shelf = {"by": "user", **(added or {}), "at": time.strftime("%Y-%m-%d %H:%M"), "version": (hit or {}).get("version"),
             "journalRef": (hit or {}).get("journalRef")}
    idx = {**meta, "added": shelf, "pages": pages}
    write_index(out, idx)
    log(f"  {pid}: {len(pages)} pages, {sum(len(p['paragraphs']) for p in pages)} paragraphs -> index/{out.name}")
    return idx, None


def add_public_domain(source: str, ident: str, *, record: dict, licence: str, egress: Egress | None = None, sandbox: str | None = None,
                      language: str | None = None, files: list[str] | None = None, log=print, added: dict | None = None,
                      max_pages: int = 1200) -> tuple[dict | None, str | None]:
    """A work out of copyright downloaded whole and indexed as a local copy: `source` "archive" (an
    Internet Archive identifier; the Archive's OCR'd PDF, `_text.pdf`, when it has one, since a scan's own PDF often has
    no text layer: Plateau 1873's had 7 347 characters in 400 pages) or "web" (a URL a web search found: a PDF, or an HTML
    page such as Wikisource's). Code decided beforehand that it is out of copyright (corpus/public_domain.py); `licence`
    says why, and goes on every citation from it. Parsed in the sandbox like any document from the network. The pages are
    the PDF's; an Archive item's printed page numbers are kept beside them where its leaves match. On the Librarian's
    shelf, pruned like any paper it fetched."""
    import hashlib
    egress = egress or Egress()
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", ident)[:80] if source == "archive" else hashlib.sha1(ident.encode()).hexdigest()[:16]
    pid = f"pd-{source}-{stem}"
    out = inside(INDEX, f"{pid}.json")
    if out.exists():
        return json.loads(out.read_text()), None
    INDEX.mkdir(exist_ok=True)
    fmt = "pdf"
    if source == "archive":
        # the OCR'd PDF where the item has one; else the OCR leaf by leaf (_djvu.xml: Plateau 1873's volume 1 has no OCR'd
        # PDF, and its own PDF is images); else the scan's PDF, which may have a text layer of its own
        what = "source" if f"{ident}_text.pdf" in (files or []) else "text" if f"{ident}_djvu.xml" in (files or []) else "pdf"
        r = egress.paper("archive", ident, what)
        url = f"https://archive.org/details/{ident}"
        if what == "text":
            fmt = "djvu"
    else:
        r = egress.fetch_web(ident)
        url = ident
    if r.get("status") != 200 or not r.get("body"):
        return None, f"not downloaded: {r.get('error') or r.get('status')}"
    body = r["body"]
    if fmt == "djvu":
        if not body.lstrip()[:100].startswith(b"<?xml"):
            return None, "not downloaded: the OCR file is not XML"
    elif not body.startswith(b"%PDF"):
        if source == "web" and body.lstrip()[:200].lower().startswith((b"<!doctype html", b"<html")):
            fmt = "html"
        else:
            return None, "not downloaded: neither a PDF nor an HTML page"
    log(f"  {pid}: {len(body) // 1024} kB")
    pages, why = parse_pdf(body, sandbox or sandbox_url(), wall_s=600, max_pages=max_pages, fmt=fmt)
    if pages is None:
        return None, why
    if sum(len(p.get("text") or "") for p in pages) < 50 * max(1, len(pages)):      # a scan without OCR: Plateau's own PDF had 18 a page
        return None, f"no text layer to quote from ({sum(len(p.get('text') or '') for p in pages)} characters in {len(pages)} pages)"
    if source == "archive" and f"{ident}_page_numbers.json" in (files or []):
        pn = egress.paper("archive", ident, "file")
        try:
            leaves = json.loads(pn["body"]).get("pages") or [] if pn.get("status") == 200 else []
        except (ValueError, AttributeError):
            leaves = []
        if len(leaves) >= len(pages):
            for p, leaf in zip(pages, leaves):
                if isinstance(leaf, dict) and str(leaf.get("pageNumber") or "").strip():
                    p["printed"] = str(leaf["pageNumber"]).strip()[:12]
    surnames = [a.split(",")[0].strip() for a in record.get("authors") or []]
    idx = {"id": pid, "kind": "public-domain", "source": source, "title": record.get("title"),
           "authors": ", ".join(surnames[:4]) + (" et al." if len(surnames) > 4 else ""), "year": record.get("year"),
           "language": language, "url": url, "licence": licence,
           "added": {"by": "librarian", **(added or {}), "at": time.strftime("%Y-%m-%d %H:%M")}, "pages": pages}
    write_index(out, idx)
    log(f"  {pid}: {len(pages)} pages, {sum(len(p['paragraphs']) for p in pages)} paragraphs -> index/{out.name}")
    return idx, None


def remove(pid: str) -> bool:
    found = False
    try:
        files = (inside(INDEX, f"{pid.replace('/', '_')}.json"), inside(PAPERS, f"{pid.replace('/', '_')}.pdf"))
    except ValueError:              # names no file of the corpus
        return False
    for p in files:
        if p.exists():
            p.unlink()
            found = True
    _index.forget(pid)
    return found


def cited_ids(pages_root: Path | None = None) -> set[str]:
    """Every paper some page's record cites. A cited paper is never pruned: its passage stands in a record."""
    root = pages_root or HERE.parent / "server" / "pages"
    ids: set[str] = set()
    for log in root.rglob("*.jsonl"):
        if any(x.endswith(".sources") for x in log.relative_to(root).parts[:-1]):
            continue                        # a fetched repository's own files, never a page's record (R-289)
        for line in log.read_text(encoding="utf8", errors="replace").splitlines():
            if '"citation"' in line:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("type") == "citation" and ev.get("verified") and ev.get("paperId"):
                    ids.add(ev["paperId"])
    return ids


def prune(days: int = 30, cap: int = 200, log=print) -> list[str]:
    """The Librarian's shelf does not grow for ever: papers it fetched that nobody kept and no page cites go after `days`,
    and the oldest of them beyond `cap`."""
    cited, mine = cited_ids(), []
    for p in INDEX.glob("*.json"):
        a = (json.loads(p.read_text()).get("added") or {})
        if a.get("by") == "librarian" and p.stem not in cited:
            mine.append((p.stat().st_mtime, p.stem))
    mine.sort()
    old = [pid for m, pid in mine if time.time() - m > days * 86400]
    over = [pid for _, pid in mine if pid not in old][:max(0, len(mine) - len(old) - cap)]
    for pid in old + over:
        remove(pid)
        log(f"  pruned {pid}")
    return old + over


def main(argv: list[str] | None = None) -> int:
    ids = list(argv if argv is not None else sys.argv[1:])
    if ids[:1] == ["remove"]:
        return 0 if all(remove(i) or print(f"  {i}: not in the index") for i in ids[1:]) else 1
    if ids[:1] == ["prune"]:
        prune()
        return 0
    print("usage: corpus/fetch.py remove <id>… | prune   (the mathematician's shelf is retired, 2026-10-13: a paper to be read "
          "is attached to a page, in its Papers panel)")
    return 2


if __name__ == "__main__":
    sys.exit(main())
