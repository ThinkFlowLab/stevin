"""A page's papers (doc/spec/5-agents/papers.md): what a paper is on a page, pure. The mathematician attaches
a paper to a page; the server stores the original beside the page's log (`<page>.papers/<sha256>.<ext>`) and appends a
`paper` event; the page's driver reads it (corpus/parse in the sandbox, agents/reader for the pages' images) and writes
`paperState` events as it goes; the server writes the parsed pages into `<page>.papers/index/<paper id>.json` when the
driver hands them over, so the same `corpus/index.py` searches and verifies them. A paper is context for the agents; it
carries no mark, and a passage from one makes a row `known` only when the paper is identified (server/marks.py).

Events:
- `paper` (the server only): {id, sha256, ext, format, name, bytes, source: {kind: upload | arxiv | url, value}}; a paper
  fetched by arXiv id or URL is appended when the fetch starts, with `sha256` null, and its file arrives in a `paperState`.
- `paperState` (the driver, or the server for a fetch and a failure): {paperId, and any of state, pagesRead, pagesTotal,
  error, reader, identified, outline, title, authors, sha256, ext, format, bytes, of}; the fold merges them in order.
- `forget` / `unforget` with `paperId`: the paper off the page and back; its file stays (nothing is deleted to make room).
- `progress` and `told` of the reading job: `claimId` "" and `paperId`, on the lane `papers`."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from server.paths import inside

STATES = ("fetching", "queued", "reading", "ready", "failed", "duplicate")
SOURCES = ("upload", "arxiv", "url")
FORMATS = {"pdf": "pdf", "ps": "ps", "html": "html", "htm": "html", "docx": "docx", "tex": "latex", "gz": "latex", "tar": "latex",
           "tgz": "latex", "jpg": "jpg", "jpeg": "jpg", "png": "png"}
EXT_OF = {"pdf": "pdf", "ps": "ps", "html": "html", "docx": "docx", "latex": "tar", "jpg": "jpg", "png": "png"}
IDENTIFIED = ("published", "preprint", "unidentified")
READERS = ("text", "vision", "none")
ID = re.compile(r"^pa-[0-9a-z-]{4,40}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
ARXIV_ID = re.compile(r"^(?:arXiv:)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)$", re.I)
MAX_OUTLINE_CHARS = 16 * 2**20      # an outline whole, its notation as the model read it (R-111), bounded as an output is
TITLE_MAX, AUTHORS_MAX, AUTHOR_MAX = 500, 60, 200   # names: one longer is refused, never cut


def sniff(data: bytes, name: str = "") -> str | None:
    """The format of a file by its first bytes, the name's extension where the bytes do not say (LaTeX, HTML): one of
    pdf, ps, html, docx, latex, jpg, png, or None."""
    head = data[:1024]
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"%!PS"):
        return "ps"
    if head[:2] == b"\xff\xd8":
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"PK\x03\x04"):
        return "docx" if ext in ("docx", "") or b"word/" in data[:65536] else None
    if head[:2] == b"\x1f\x8b" or (len(data) > 262 and data[257:262] == b"ustar"):
        return "latex"                   # arXiv's e-print: a gzipped tar, or one gzipped .tex
    text = head.decode("utf-8", "ignore").lower()
    if ext in ("html", "htm") or "<html" in text or "<!doctype html" in text:
        return "html"
    if ext == "tex" or "\\documentclass" in text or "\\begin{" in text:
        return "latex"
    return None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def papers_dir(pages_root: Path, board: str, page: str) -> Path:
    return inside(pages_root, board, f"{page}.papers")


def index_dir(pages_root: Path, board: str, page: str) -> Path:
    return papers_dir(pages_root, board, page) / "index"


def file_of(pages_root: Path, board: str, page: str, paper: dict) -> Path | None:
    if not paper.get("sha256") or not paper.get("ext"):
        return None
    return inside(papers_dir(pages_root, board, page), f"{paper['sha256']}.{paper['ext']}")


def _str(v, n: int) -> bool:
    return isinstance(v, str) and len(v) <= n


def validate_paper(ev: dict) -> str | None:
    if not (isinstance(ev.get("id"), str) and ID.match(ev["id"])):
        return "a paper's id is pa- and a few lowercase letters, digits or hyphens"
    src = ev.get("source")
    if not (isinstance(src, dict) and src.get("kind") in SOURCES and _str(src.get("value", ""), 500)):
        return f"a paper's source is {{kind in {SOURCES}, value}}"
    if ev.get("sha256") is not None and not (isinstance(ev["sha256"], str) and SHA.match(ev["sha256"])):
        return "a paper's sha256 is 64 hex digits"
    if ev.get("format") is not None and ev["format"] not in EXT_OF:
        return f"a paper's format is one of {tuple(EXT_OF)}"
    if ev.get("ext") is not None and ev["ext"] not in EXT_OF.values():
        return f"a paper's ext is one of {tuple(set(EXT_OF.values()))}"
    if not _str(ev.get("name", ""), 300) or (ev.get("bytes") is not None and not (isinstance(ev["bytes"], int) and ev["bytes"] >= 0)):
        return "a paper's name is at most 300 characters and its bytes a count"
    return None


def validate_state(ev: dict) -> str | None:
    if not (isinstance(ev.get("paperId"), str) and ID.match(ev["paperId"])):
        return "paperState needs the paperId of a paper"
    if ev.get("state") is not None and ev["state"] not in STATES:
        return f"a paper's state is one of {STATES}"
    for k in ("pagesRead", "pagesTotal", "bytes"):
        if ev.get(k) is not None and not (isinstance(ev[k], int) and not isinstance(ev[k], bool) and ev[k] >= 0):
            return f"paperState {k} is a count"
    if ev.get("error") is not None and not (_str(ev["error"], 600) and ev["error"].strip()):
        return "paperState error is a sentence of at most 600 characters"
    if ev.get("reader") is not None and ev["reader"] not in READERS:
        return f"paperState reader is one of {READERS}"
    ident = ev.get("identified")
    if ident is not None and not (isinstance(ident, dict) and ident.get("status") in IDENTIFIED and len(json.dumps(ident)) <= 2000):
        return f"paperState identified is {{status in {IDENTIFIED}, …}} of at most 2000 characters"
    out = ev.get("outline")
    if out is not None and not (isinstance(out, dict) and isinstance(out.get("results", []), list) and len(json.dumps(out)) <= MAX_OUTLINE_CHARS):
        return f"paperState outline is {{results: […], …}} of at most {MAX_OUTLINE_CHARS} characters"
    if ev.get("title") is not None and not _str(ev["title"], TITLE_MAX):
        return "paperState title is at most 500 characters"
    if ev.get("authors") is not None and not (isinstance(ev["authors"], list) and len(ev["authors"]) <= AUTHORS_MAX and all(_str(a, AUTHOR_MAX) for a in ev["authors"])):
        return "paperState authors are at most 60 names of at most 200 characters each"
    if ev.get("sha256") is not None and not (isinstance(ev["sha256"], str) and SHA.match(ev["sha256"])):
        return "paperState sha256 is 64 hex digits"
    if ev.get("format") is not None and ev["format"] not in EXT_OF:
        return f"paperState format is one of {tuple(EXT_OF)}"
    if ev.get("ext") is not None and ev["ext"] not in EXT_OF.values():
        return "paperState ext is one of the papers' extensions"
    if ev.get("of") is not None and not (isinstance(ev["of"], str) and ID.match(ev["of"])):
        return "paperState of names the paper this one duplicates"
    return None


MERGED = ("state", "pagesRead", "pagesTotal", "error", "reader", "identified", "outline", "title", "authors", "sha256", "ext",
          "format", "bytes", "of")


def fold(events: list[dict], refs: dict[str, str]) -> list[dict]:
    """The page's papers in the order they were attached, each the `paper` event with its `paperState`s merged in order,
    its ref, whether it is forgotten, the reading job's last note (`note`, `error` when it failed) and its `told` ids. A
    `duplicate` (the same file fetched twice) is left out."""
    papers: dict[str, dict] = {}
    forgotten: set[str] = set()
    for e in events:
        t = e.get("type")
        if t == "paper" and e.get("id"):
            papers[e["id"]] = {k: e[k] for k in ("id", "sha256", "ext", "format", "name", "bytes", "source", "ts", "seq") if k in e}
            papers[e["id"]].update(state="queued" if e.get("sha256") else "fetching", told=[])
        elif t == "paperState" and e.get("paperId") in papers:
            p = papers[e["paperId"]]
            for k in MERGED:
                if k in e:
                    p[k] = e[k]
            if e.get("state") in ("fetching", "queued", "reading", "ready") and "error" not in e:
                p.pop("error", None)             # a retry, or a reading that went on: the earlier failure no longer stands
        elif t == "forget" and e.get("paperId"):
            forgotten.add(e["paperId"])
        elif t == "unforget" and e.get("paperId"):
            forgotten.discard(e["paperId"])
        elif t in ("progress", "told") and e.get("paperId") in papers:
            p = papers[e["paperId"]]
            if t == "told":
                p["told"].append(e["id"])
            else:
                p["note"] = None if e.get("done") and not e.get("error") else e.get("text")
                if e.get("error"):
                    p["error"], p["state"] = e["error"], "failed"
    out = []
    for pid, p in papers.items():
        if p.get("state") == "duplicate":
            continue
        out.append({**p, "ref": refs.get(pid), "forgotten": pid in forgotten})
    return out


def live(papers: list[dict]) -> list[dict]:
    """The papers the agents are told about: on the page and readable (a failed one has no text to read)."""
    return [p for p in papers if not p.get("forgotten") and p.get("state") in ("reading", "ready")]


def by_ref(papers: list[dict], ref: str) -> dict | None:
    ref = (ref or "").strip()
    return next((p for p in papers if p.get("ref") == ref or p.get("id") == ref), None)


_SPACE = re.compile(r"\s+")
_PAGE_AT = re.compile(r"^(?:p\.?|page)\s*(\d+)$", re.I)
_SECTION_AT = re.compile(r"^(?:§|section|sec\.?)\s*([0-9A-Z][0-9.]*)$", re.I)


def norm_label(s: str) -> str:
    return _SPACE.sub(" ", (s or "").strip().rstrip(".")).lower()


def _paras(idx: dict, page: int | None = None, source: str | None = None) -> list[tuple[int, dict]]:
    out = []
    for pg in idx.get("pages") or []:
        if page is not None and pg["page"] != page:
            continue
        for para in pg["paragraphs"]:
            if source is None or (para.get("source") or "text") == source:
                out.append((pg["page"], para))
    return out


def _sources(idx: dict) -> list[str]:
    have = {(p.get("source") or "text") for _, p in _paras(idx)}
    return [s for s in ("reading", "text") if s in have]


def part_of(idx: dict, at: str, *, outline: dict | None = None, statement_only: bool = False) -> dict | None:
    """A paper's part in full: a result by its label with the proof after it (`statement_only`: without it), a section,
    or a page. {at, page, text, source}, or None. The vision reading is preferred where a page has one: it is what keeps the formulas.
    It reads a paper's section numbers, not Lean."""
    at = (at or "").strip()
    if not at:
        return None
    m = _PAGE_AT.match(at)
    if m:
        n = int(m.group(1))
        for src in _sources(idx):
            ps = _paras(idx, n, src)
            if ps:
                return {"at": f"p. {n}", "page": n, "text": "\n\n".join(p["text"] for _, p in ps), "source": src}
        return None
    m = _SECTION_AT.match(at)
    want = norm_label(at)
    for src in _sources(idx):
        ps = _paras(idx, source=src)
        start = None
        if m:
            key = f"section {m.group(1)}".lower()
            start = next((k for k, (_, p) in enumerate(ps) if norm_label(p.get("label", "")) == key), None)
        if start is None and not m:
            start = next((k for k, (_, p) in enumerate(ps) if norm_label(p.get("label", "")) == want), None)
        if start is None and not m:             # a label the outline located (a reading or a PDF: no labels in the parse)
            loc = next((r for r in (outline or {}).get("results", []) if norm_label(r.get("label", "")) == want and r.get("page")), None)
            if loc:
                start = next((k for k, (pg, p) in enumerate(ps) if pg == loc["page"] and norm_label(p["text"][:len(want) + 2]).startswith(want)), None)
        if start is None:
            continue
        page, first = ps[start]
        parts = [first["text"]]
        for _, p in ps[start + 1:]:
            if statement_only and not m and (first.get("kind") == "result" or p.get("kind") == "proof"
                                             or re.match(r"^\W{0,4}Proof\b", p["text"])):
                break
            if m:                                 # a section runs to the next section's heading
                if (p.get("kind") == "heading" and str(p.get("label", "")).startswith("Section")):
                    break
            elif first.get("kind") == "result":   # LaTeX says where a result ends: its proof follows, nothing else
                if p.get("kind") != "proof":
                    break
            else:                                 # a result runs with its proof, to the next labelled result or heading
                if p.get("label") or p.get("kind") == "heading" or re.match(r"^(Theorem|Lemma|Proposition|Corollary|Definition|"
                                                                            r"Remark|Example|Conjecture|Claim)\s+[\dA-Z][\d.]*", p["text"]):
                    break
            parts.append(p["text"])
            if len(parts) > 60:
                break
        return {"at": at, "page": page, "text": "\n\n".join(parts), "source": src}
    return None


def results_of(idx: dict, outline: dict | None) -> list[dict]:
    """Every result of a paper's outline with its statement in full, as the paper says it (the outline's own is cut near
    300 characters): [{label, page, statement, source}]; the outline's where the index has no paragraph for it."""
    out = []
    for r in (outline or {}).get("results") or []:
        part = part_of(idx, r.get("label") or "", outline=outline, statement_only=True) if idx else None
        out.append({"label": r.get("label"), "page": (part or r).get("page"), "statement": part["text"] if part else r.get("statement"),
                    "source": part["source"] if part else "outline"})
    return out


_NAMED = re.compile(r"(?:\b(Theorem|Lemma|Proposition|Corollary|Definition|Remark|Example|Conjecture|Claim|Problem|Question|"
                    r"Notation|Hypothesis|Assumption|Observation|Fact|Exercise|Section)|(§))\s*([0-9A-Z](?:[0-9.]*[0-9A-Za-z])?)", re.I)


def named_results(prose: str, papers: list[dict]) -> list[dict]:
    """The results a note names in a page's papers, in any words ("use Lemma 4.1 of r1", "r1 Lemma 4.1", "r1:Lemma 4.1",
    "see §2 in r2"): each label goes with the nearest paper ref in the note; a label that is not in that paper's checked
    outline (a section is always looked up) comes back with `why`. [{ref, paperId, label, at, why?}]"""
    from server.refs import PAPER_REF
    text = re.sub(r"\$[^$]*\$", lambda m: " " * len(m.group(0)), prose or "")
    refs = [(m.start(), "r" + m.group(1)) for m in PAPER_REF.finditer(text)]
    if not refs:
        return []
    out, seen = [], set()
    for m in _NAMED.finditer(text):
        kind, num = m.group(1) or "§", m.group(3)
        label = f"§{num}" if kind == "§" else f"{kind.capitalize()} {num}"
        pos = m.start()
        r = min(refs, key=lambda x: abs(x[0] - pos))[1]
        if (r, norm_label(label)) in seen:
            continue
        seen.add((r, norm_label(label)))
        p = by_ref(papers, r)
        if p is None:
            out.append({"ref": r, "label": label, "why": f"{r} is not a paper on this page"})
            continue
        item = {"ref": r, "paperId": p["id"], "label": label, "at": label}
        if not label.startswith(("§", "Section")):
            results = (p.get("outline") or {}).get("results") or []
            if not any(norm_label(x.get("label", "")) == norm_label(label) for x in results):
                item["why"] = f"not in {r}'s outline" + (" (the outline is not made yet)" if not p.get("outline") else "")
        out.append(item)
    return out
