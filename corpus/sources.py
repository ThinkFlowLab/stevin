"""What the scholarly services answer, as hits of one shape (pure parsers over bytes):
  {"source", "id", "title", "authors": [str], "year": int|None, "venue": str|None, "arxiv": str|None, "doi": str|None,
   "abstract": str|None}
and the keywords a query may carry out (proxy/egress.check_query is the gate; `keywords` makes text pass it)."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

ATOM = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
_LATEX_CMD = re.compile(r"\\[A-Za-z]+")
_KEEP = re.compile(r"[^\w .,:;'()\-+/=<>*|]", re.UNICODE)
_STOP = set("a an the of for and or to in on is are be with that this there every any all some such we it its as by at from "
            "can has have does do not no if then so let given show prove proof claim question whether which what how when most least "
            "source remembered give gives get gets also one two".split())


def keywords(text: str, max_chars: int = 160, max_words: int = 8) -> str:
    """A few keywords from a claim or a remembered step: formulas and LaTeX dropped, punctuation and stop words dropped,
    names and rare-looking words first, clipped. What leaves this machine is this string, and the page shows it."""
    text = re.sub(r"\$[^$]*\$", " ", text)                  # formulas do not travel
    text = _LATEX_CMD.sub(" ", text)
    text = re.sub(r"[’']s\b", " ", text)                     # Gál's -> Gál
    words = [w for w in re.findall(r"[^\W\d_][\w\-]*|(?:1[6-9]|20)\d\d", text, re.UNICODE) if len(w) > 1 and w.lower() not in _STOP]
    seen, ordered = set(), []
    for w in sorted(words, key=lambda w: (not w[0].isupper(), words.index(w))):      # names and capitalised terms first
        if w.lower() not in seen:
            seen.add(w.lower())
            ordered.append(w)
    out = ""
    for w in ordered[:max_words]:
        if len(out) + len(w) + 1 > max_chars:
            break
        out = f"{out} {w}".strip()
    return out


def plain_words(query: str) -> str:
    """A query as the keyword services take it (R-64): its words, without LaTeX commands and the characters of a formula."""
    return " ".join(_KEEP.sub(" ", _LATEX_CMD.sub(" ", query)).split())


def _year(s: object) -> int | None:
    m = re.search(r"(1[6-9]|20)\d\d", str(s or ""))
    return int(m.group(0)) if m else None


def parse_arxiv(body: bytes) -> list[dict]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    hits = []
    for e in root.findall("a:entry", ATOM):
        ident = (e.findtext("a:id", "", ATOM) or "").rsplit("/abs/", 1)[-1]
        version = (re.search(r"(v\d+)$", ident) or [None, None])[1]
        ident = re.sub(r"v\d+$", "", ident)
        if not ident:
            continue
        hits.append({"source": "arxiv", "id": ident, "arxiv": ident, "version": version, "journalRef": e.findtext("x:journal_ref", None, ATOM),
                     "doi": e.findtext("x:doi", None, ATOM),
                     "title": " ".join((e.findtext("a:title", "", ATOM) or "").split()),
                     "authors": [a.findtext("a:name", "", ATOM) for a in e.findall("a:author", ATOM)][:8],
                     "year": _year(e.findtext("a:published", "", ATOM)), "venue": e.findtext("x:journal_ref", None, ATOM) or "arXiv preprint",
                     "abstract": " ".join((e.findtext("a:summary", "", ATOM) or "").split()) or None})
    return hits


def parse_zbmath(body: bytes) -> list[dict]:
    try:
        results = json.loads(body).get("result") or []
    except (ValueError, AttributeError):
        return []
    hits = []
    for r in results if isinstance(results, list) else []:
        links = {l.get("type"): l.get("identifier") for l in r.get("links") or [] if isinstance(l, dict)}
        title = r.get("title") or {}
        series = ((r.get("source") or {}).get("series") or [{}])[0]
        hits.append({"source": "zbmath", "id": f"Zbl {r.get('identifier')}", "arxiv": links.get("arxiv"), "doi": links.get("doi"),
                     "title": title.get("title") if isinstance(title, dict) else str(title),
                     "authors": [a.get("name") for a in (r.get("contributors") or {}).get("authors") or []][:8],
                     "year": _year(r.get("year")), "venue": series.get("short_title") or series.get("title"), "abstract": None})
    return hits


def parse_s2(body: bytes) -> list[dict]:
    try:
        data = json.loads(body).get("data") or []
    except (ValueError, AttributeError):
        return []
    return [{"source": "s2", "id": p.get("paperId"), "arxiv": (p.get("externalIds") or {}).get("ArXiv"), "doi": (p.get("externalIds") or {}).get("DOI"),
             "title": p.get("title"), "authors": [a.get("name") for a in p.get("authors") or []][:8], "year": p.get("year"),
             "venue": p.get("venue") or None, "abstract": None} for p in data if isinstance(p, dict)]


def parse_s2_links(body: bytes) -> list[dict] | None:
    """The works of `/references` or `/citations`; None when Semantic Scholar does not give the list (a publisher may withhold
    it, and it then answers 200 with no data), which is not the same as an empty one."""
    try:
        data = json.loads(body).get("data")
    except (ValueError, AttributeError):
        return None
    if not isinstance(data, list):
        return None
    works = [d.get("citedPaper") or d.get("citingPaper") for d in data if isinstance(d, dict)]
    return parse_s2(json.dumps({"data": [w for w in works if w and w.get("title")]}).encode())


def parse_zbmath_links(body: bytes) -> dict | None:
    """One document of zbMATH Open: {"id": its own number, which `rf:` finds the citing works by, "references": hits}."""
    try:
        r = (json.loads(body).get("result") or [None])[0]
    except (ValueError, AttributeError, TypeError, KeyError):
        return None
    if not isinstance(r, dict) or not r.get("id"):
        return None
    refs = [{"source": "zbmath", "id": None, "arxiv": None, "doi": x.get("doi"), "title": x.get("text"), "authors": [],
             "year": _year((x.get("zbmath") or {}).get("year")), "venue": None, "abstract": None}
            for x in r.get("references") or [] if isinstance(x, dict) and x.get("text")]
    return {"id": r["id"], "references": refs}


def parse_theorems(body: bytes) -> list[dict]:
    """TheoremSearch: a theorem per hit, with its paper. The statement is the paper's own LaTeX."""
    try:
        found = json.loads(body).get("theorems") or []
    except (ValueError, AttributeError):
        return []
    hits = []
    for t in found if isinstance(found, list) else []:
        p = t.get("paper") if isinstance(t, dict) else None
        if not isinstance(p, dict) or not t.get("body"):
            continue
        arxiv = re.sub(r"v\d+$", "", str(p.get("paper_id") or "")) if p.get("source") == "arXiv" else None
        hits.append({"source": "theoremsearch", "id": p.get("paper_id"), "arxiv": arxiv or None, "doi": None, "title": p.get("title"),
                     "authors": list(p.get("authors") or [])[:8], "year": p.get("year"), "venue": p.get("journal_ref"), "abstract": None,
                     "url": p.get("link"), "theorem": t.get("name"), "statement": t["body"], "similarity": t.get("similarity")})
    return hits


def _crossref_item(i: dict) -> dict:
    return {"source": "crossref", "id": i.get("DOI"), "arxiv": None, "doi": i.get("DOI"), "title": (i.get("title") or [None])[0],
            "authors": [" ".join(x for x in (a.get("given"), a.get("family")) if x) for a in i.get("author") or []][:8],
            "year": _year(((i.get("issued") or {}).get("date-parts") or [[None]])[0][0]),
            "venue": (i.get("container-title") or [None])[0], "abstract": None, "type": i.get("type"),
            # what a remembered reference is compared with (corpus/reference.py)
            "venues": [v for v in (i.get("container-title") or []) + (i.get("short-container-title") or []) if isinstance(v, str)],
            "volume": i.get("volume"), "pages": i.get("page")}


def parse_crossref(body: bytes) -> list[dict]:
    try:
        items = (json.loads(body).get("message") or {}).get("items") or []
    except (ValueError, AttributeError):
        return []
    return [_crossref_item(i) for i in items if isinstance(i, dict)]


def parse_crossref_work(body: bytes) -> list[dict]:
    """One record by its DOI (`/works/{doi}`): the same shape, as a list of one."""
    try:
        item = json.loads(body).get("message")
    except (ValueError, AttributeError):
        return []
    return [_crossref_item(item)] if isinstance(item, dict) else []


def _creators(c: object) -> list[str]:
    return [str(x) for x in (c if isinstance(c, list) else [c]) if isinstance(x, str) and x.strip()][:8]


def parse_archive(body: bytes) -> list[dict]:
    """The Internet Archive's advanced search: an item's identifier, title, creators, year and language.
    Whether the item is out of copyright is in its metadata, asked for separately (parse_archive_item)."""
    try:
        docs = (json.loads(body).get("response") or {}).get("docs") or []
    except (ValueError, AttributeError):
        return []
    return [{"source": "archive", "id": d.get("identifier"), "arxiv": None, "doi": None, "title": " ".join(str(d.get("title") or "").split()) or None,
             "authors": _creators(d.get("creator")), "year": _year(d.get("year")), "venue": None, "abstract": None,
             "language": (d.get("language") if isinstance(d.get("language"), str) else (d.get("language") or [None])[0])}
            for d in docs if isinstance(d, dict) and isinstance(d.get("identifier"), str)]


def parse_archive_item(body: bytes) -> dict | None:
    """An item's metadata (`/metadata/{id}`): what code needs to decide whether to download it, and which files it has."""
    try:
        d = json.loads(body)
    except ValueError:
        return None
    m = d.get("metadata") if isinstance(d, dict) else None
    if not isinstance(m, dict) or not isinstance(m.get("identifier"), str):
        return None
    lang = m.get("language")
    return {"id": m["identifier"], "title": " ".join(str(m.get("title") or "").split()) or None, "authors": _creators(m.get("creator")),
            "year": _year(m.get("date") or m.get("year")), "language": lang if isinstance(lang, str) else (lang or [None])[0],
            "copyright": m.get("possible-copyright-status"), "rights": m.get("rights") or m.get("licenseurl"), "volume": m.get("volume"),
            "files": [f.get("name") for f in d.get("files") or [] if isinstance(f, dict) and isinstance(f.get("name"), str)]}


PARSERS = {"arxiv": parse_arxiv, "zbmath": parse_zbmath, "s2": parse_s2, "crossref": parse_crossref, "archive": parse_archive,
           "theoremsearch": parse_theorems}
