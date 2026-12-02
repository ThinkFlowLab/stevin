"""Whether a page's paper is published, a preprint, or neither: decided
by code from arXiv's and Crossref's records, never by a model. A paper is **published** when a Crossref record of a
journal article, a proceedings paper or a book chapter has its title and an author in common with it, or arXiv's record
of it names a journal (`journal_ref`, which the authors write themselves: `selfReported`); a **preprint** when it
matches an arXiv record that names no publication; **unidentified** otherwise (a colleague's draft, lecture notes, a
photograph of handwriting). An identified paper may back a `known` row, a preprint's drawn dashed (server/marks.py).

What identifies the paper is gathered by the driver (agents/papers.identify): the arXiv id or the DOI the paper names
on its first pages, in its URL or in what the mathematician typed, else its title. Pure: the records come in as bytes."""

from __future__ import annotations

import difflib
import re
import unicodedata

from corpus.sources import parse_arxiv, parse_crossref, parse_crossref_work

PUBLISHED_TYPES = ("journal-article", "proceedings-article", "book-chapter", "book", "monograph", "edited-book", "reference-entry")
ARXIV_IN_TEXT = re.compile(r"(?:arXiv:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})(v\d+)?", re.I)
DOI_IN_TEXT = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]{2,200})")


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def family_names(authors: list[str]) -> set[str]:
    out = set()
    for a in authors or []:
        a = a.split(",")[0] if "," in a else a          # "Bedert, Benjamin" or "Benjamin Bedert"
        words = fold(a).split()
        if words:
            out.add(words[0] if "," in a else words[-1])
    return out


def same_title(a: str, b: str) -> bool:
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return False
    return fa == fb or difflib.SequenceMatcher(None, fa, fb).ratio() >= 0.92


def same_paper(title: str, authors: list[str], rec: dict) -> bool:
    """Its title, and an author in common where both name authors."""
    if not same_title(title, rec.get("title") or ""):
        return False
    mine, theirs = family_names(authors), family_names(rec.get("authors") or [])
    return not mine or not theirs or bool(mine & theirs)


def found_ids(text: str) -> dict:
    """The arXiv id and the DOI a paper's first pages (or its URL) name, the first of each."""
    out = {}
    m = ARXIV_IN_TEXT.search(text or "")
    if m:
        out["arxiv"] = m.group(1)
    m = DOI_IN_TEXT.search(text or "")
    if m:
        out["doi"] = m.group(1).rstrip(".,;)")
    return out


def identify(title: str, authors: list[str], *, arxiv_id: str | None = None, arxiv: bytes | None = None,
             crossref: bytes | None = None, crossref_work: bytes | None = None) -> dict:
    """{status, by, …} from the records asked: `arxiv` (an Atom answer, by id or by search), `crossref` (a search) and
    `crossref_work` (one record by DOI). A record asked by the paper's own arXiv id counts whatever the title we read."""
    ax = parse_arxiv(arxiv) if arxiv else []
    rec_ax = None
    if arxiv_id:
        rec_ax = next((h for h in ax if h["arxiv"] == re.sub(r"v\d+$", "", arxiv_id)), None)
    if rec_ax is None:
        rec_ax = next((h for h in ax if same_paper(title, authors, h)), None)
    title = title or (rec_ax or {}).get("title") or ""
    authors = authors or (rec_ax or {}).get("authors") or []
    works = (parse_crossref_work(crossref_work) if crossref_work else []) + (parse_crossref(crossref) if crossref else [])
    rec_cr = next((w for w in works if w.get("type") in PUBLISHED_TYPES and (same_paper(title, authors, w) or (
        rec_ax and rec_ax.get("doi") and w.get("doi") and w["doi"].lower() == rec_ax["doi"].lower()))), None)
    if rec_cr:
        return {"status": "published", "by": "crossref", "doi": rec_cr["doi"], "type": rec_cr["type"],
                "journalRef": ", ".join(str(x) for x in (rec_cr.get("venue"), rec_cr.get("year")) if x) or None,
                "title": rec_cr.get("title"), **({"arxiv": rec_ax["arxiv"], "version": rec_ax.get("version")} if rec_ax else {})}
    if rec_ax and rec_ax.get("journalRef"):
        return {"status": "published", "by": "arxiv", "selfReported": True, "journalRef": rec_ax["journalRef"],
                "arxiv": rec_ax["arxiv"], "version": rec_ax.get("version"), "title": rec_ax.get("title"),
                **({"doi": rec_ax["doi"]} if rec_ax.get("doi") else {})}
    if rec_ax:
        return {"status": "preprint", "by": "arxiv", "arxiv": rec_ax["arxiv"], "version": rec_ax.get("version"), "title": rec_ax.get("title")}
    return {"status": "unidentified", "why": "no arXiv or Crossref record matches its title and authors" if title
            else "no title, arXiv id or DOI was found in it"}
