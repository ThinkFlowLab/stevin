"""Read the passage index and verify citations (R-6: a `known` mark shows a verbatim passage with a
locator; a paraphrase never produces one). Pure over the JSON files in corpus/index/, the Librarian's shelf, or, with
`root`, in another directory of the same shape: a page's papers at `<page>.papers/index/`.
Each root has its own caches, so searching a page's papers never evicts the shelf's."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path

from corpus import names
from server.paths import inside, one_entry

INDEX = Path(__file__).resolve().parent / "index"
_WS = re.compile(r"\s+")
_TOKEN = re.compile(r"[^\W\d_][^\W\d_\-]+|\d+/\d+|[nεθδλ]|\d{2,}", re.UNICODE)     # words in any script, fractions, a few letters, numbers


_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def normalise(s: str) -> str:
    """Whitespace runs to one space and control characters (PDF font artefacts) removed; nothing else."""
    return _WS.sub(" ", _CTRL.sub("", s)).strip()


_LOADED: dict[tuple[str, str], tuple[float, dict]] = {}


def _root(root: Path | None) -> Path:
    return Path(root) if root is not None else INDEX


def forget(paper_id: str, root: Path | None = None) -> None:
    """Drop a paper from the cache after its file was rewritten (the cache goes by the file's time and length)."""
    _LOADED.pop((str(_root(root)), paper_id), None)


def load(paper_id: str, root: Path | None = None) -> dict | None:
    """A paper's index, cached until its file changes. A miss is never cached: the Librarian fetches papers while the
    server runs, and the server verifies the passage a moment later. An id of the named-theorem index ("pw:1270") is
    answered by corpus/names.py in a paper's shape, so a passage from a reference entry is verified like any other."""
    if paper_id.startswith(names.PREFIXES):
        return names.load_entry(paper_id)
    base = _root(root)
    try:
        p = inside(base, f"{paper_id.replace('/', '_')}.json")
        st = p.stat()
        mtime = (st.st_mtime_ns, st.st_size)       # a rewrite within one clock tick still shows, unless it has the same length too
    except (OSError, ValueError):       # no such paper, or an id that names no file of the index
        return None
    key = (str(base), paper_id)
    hit = _LOADED.get(key)
    if hit is None or hit[0] != mtime:
        hit = _LOADED[key] = (mtime, json.loads(p.read_text()))
    return hit[1]


def shelf(paper_id: str, root: Path | None = None) -> dict:
    """Who put the paper in the library: {"by": "user"} or {"by": "librarian", "at", "query", …}. A paper from before the two
    shelves existed counts as the mathematician's."""
    idx = load(paper_id, root) or {}
    a = idx.get("added") or {"by": "user"}
    return {k: a.get(k) for k in ("by", "at", "version", "journalRef", "query", "keptAt") if a.get(k) is not None}


def available(root: Path | None = None) -> list[str]:
    base = _root(root)
    return sorted(p.stem for p in base.glob("*.json")) if base.exists() else []


def paragraph(paper_id: str, page: int, i: int, root: Path | None = None) -> dict | None:
    idx = load(paper_id, root)
    if not idx:
        return None
    for pg in idx["pages"]:
        if pg["page"] == page:
            for para in pg["paragraphs"]:
                if para["i"] == i:
                    return para
    return None


def verify_passage(paper_id: str, locator: dict, passage: str, root: Path | None = None) -> dict | None:
    """The passage must be a verbatim substring (whitespace runs aside) of the located paragraph.
    Returns a locator with char offsets and the paragraph's `source` (`text`, the document's own characters, or
    `reading`, a vision model's transcription of the page), or None."""
    if not isinstance(locator, dict) or not isinstance(passage, str) or not passage.strip():
        return None
    try:
        para = paragraph(paper_id, int(locator.get("page", 0)), int(locator.get("paragraph", -1)), root)
    except (TypeError, ValueError):
        return None
    if not para:
        return None
    hay, needle = normalise(para["text"]), normalise(passage)
    pos = hay.find(needle)
    if pos < 0 or len(needle) < 20:
        return None
    return {"page": para and int(locator["page"]), "paragraph": para["i"], "charStart": para["start"] + pos,
            "charEnd": para["start"] + pos + len(needle), "source": para.get("source") or "text"}


_ACCENT = re.compile(r"[´`¨ˆ˜¸˝ˇ]\s?")           # pypdf writes "Gál" as "G´ al": the accent alone, then a space
_STOP = frozenset("a an the of for and or to in on is are be with that this there every any all some such we it its as by at from "
                  "can has have does do not no if then so let given most least".split())


def _tokens(s: str) -> list[str]:
    """Lower-case terms with accents folded (Gál, G´ al and Gal are one term) and the commonest words left out."""
    s = unicodedata.normalize("NFKD", _ACCENT.sub("", s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return [t for t in (x.lower() for x in _TOKEN.findall(s)) if t not in _STOP]


_CORPUS: dict[str, dict] = {}          # one per root


def _corpus(ids: list[str], root: Path | None = None) -> dict:
    """Every paragraph of the corpus with its term counts, rebuilt only when a paper was added or changed."""
    base = _root(root)
    files = [(pid, inside(base, f"{pid.replace('/', '_')}.json")) for pid in ids if one_entry(f"{pid.replace('/', '_')}.json")]
    sig = tuple((pid, str(f), f.stat().st_mtime_ns, f.stat().st_size) for pid, f in files if f.exists())
    cache = _CORPUS.setdefault(str(base), {"sig": None, "docs": [], "df": {}, "avg": 1.0})
    if cache["sig"] != sig:
        docs, df = [], {}
        for pid, *_ in sig:
            idx = load(pid, root)
            for pg in (idx or {}).get("pages", []):
                for para in pg["paragraphs"]:
                    toks = _tokens(para["text"])
                    tf: dict[str, int] = {}
                    for tok in toks:
                        tf[tok] = tf.get(tok, 0) + 1
                    for tok in tf:
                        df[tok] = df.get(tok, 0) + 1
                    docs.append((pid, pg["page"], para, tf, len(toks)))
        cache.update(sig=sig, docs=docs, df=df, avg=(sum(d[4] for d in docs) / len(docs)) if docs else 1.0)
    return cache


def search(query: str, k: int = 8, papers: list[str] | None = None, root: Path | None = None) -> list[dict]:
    """Rank paragraphs across the corpus by BM25 against the query; `papers` restricts the answer to those papers."""
    c = _corpus(available(root), root)
    docs, df, avg, n = c["docs"], c["df"], c["avg"], len(c["docs"])
    if not n:
        return []
    q = set(_tokens(query))
    # A remembered result is known by its names: "Gál", "GCD", "Bourgain". Capitalised words of the query count more.
    named = set(_tokens(" ".join(w for w in re.findall(r"\b[^\W\d_][\w\-]*", query, re.UNICODE) if w[0].isupper() and len(w) > 2)))
    only = set(papers) if papers else None
    scored = []
    for pid, page, para, tf, length in docs:
        if only is not None and pid not in only:
            continue
        score = 0.0
        for term in q:
            f = tf.get(term)
            if f:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += (2.5 if term in named else 1.0) * idf * f * 2.2 / (f + 1.2 * (0.7 + 0.3 * length / avg))     # b = 0.3: pypdf leaves long paragraphs, and a long one is not a worse one
        if score > 0:
            scored.append((score, {"paperId": pid, "page": page, "paragraph": para["i"], "text": para["text"], "score": round(score, 2),
                                   "source": para.get("source") or "text", **({"label": para["label"]} if para.get("label") else {})}))
    scored.sort(key=lambda x: -x[0])
    return [d for _, d in scored[:k]]


def search_lines(query: str, root: Path | None = None) -> list[str]:
    """`./stevinctl corpus search <words>`: the six best paragraphs, each with its paper."""
    out = []
    for h in search(query, k=6, root=root):
        m = load(h["paperId"], root) or {}
        out.append(f"{h['score']:6.2f}  {h['paperId']} p.{h['page']} ¶{h['paragraph']}  {m.get('authors')} {m.get('year')}\n"
                   f"        {' '.join(h['text'].split())[:200]}")
    return out


def status_lines(root: Path | None = None) -> list[str]:
    """`./stevinctl corpus status`: the papers on the shelf, the user's own first, then the Librarian's."""
    ids = available(root)
    mine = [i for i in ids if shelf(i, root).get("by") != "librarian"]
    out = [f"{len(ids)} papers in corpus/index: {len(ids) - len(mine)} fetched by the Librarian, {len(mine)} from the "
           "retired shelf of yours (./stevinctl corpus remove <id> | prune)"]
    for i in sorted(ids, key=lambda i: (shelf(i, root).get("by") == "librarian", i)):
        s = shelf(i, root)
        tag = f"  [Librarian {str(s.get('at'))[:10]}, query: {s.get('query')}]" if s.get("by") == "librarian" else ""
        m = load(i, root) or {}
        paragraphs = sum(len(p["paragraphs"]) for p in m.get("pages") or [])
        out.append(f"  {i:12} {m.get('year')}  {str(m.get('authors'))[:40]:40}  {str(m.get('title'))[:70]}  "
                   f"({paragraphs} paragraphs){tag}")
    return out


def main(argv: list[str]) -> int:
    """python3 -m corpus.index search <words> | status"""
    import sys
    if argv[:1] == ["search"] and len(argv) > 1:
        lines = search_lines(" ".join(argv[1:]))
    elif argv == ["status"]:
        lines = status_lines()
    else:
        print(main.__doc__, file=sys.stderr)
        return 2
    if lines:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
