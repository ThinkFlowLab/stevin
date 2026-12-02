"""Whether a reference the Genius remembers names a work that exists, element by element (R-150):
the authors, the title, the venue, the volume, the first page and the year it gives, each compared with a record of
zbMATH Open, Crossref or arXiv. Pure, and shared: the Librarian uses it to pick the record, and the fold computes the
elements again from the record on the page, so no model decides whether a reference agrees.

A record found is no passage read: a step whose reference exists and whose words nobody has seen is shown as such,
and never gives `known` (server/marks.py counts only verbatim citations)."""

from __future__ import annotations

import re

from corpus.identify import family_names, fold, same_title

ELEMENTS = ("authors", "title", "venue", "volume", "pages", "year")
# words a journal's name drops when abbreviated, and the series a database appends to it
_VENUE_STOP = set("of the and on in for de des der die und la le les di du et a series second third new nouvelle serie".split())
_TITLE_STOP = set("a an the of on in for and to with by from at its some".split())


def clean(ref: object) -> dict | None:
    """The `ref` of a remembered step as the Genius wrote it, kept to the known fields with sane types; None when it names
    neither a title nor an identifier (nothing to look for)."""
    if not isinstance(ref, dict):
        return None
    out: dict = {}
    authors = ref.get("authors")
    if isinstance(authors, str):
        authors = re.split(r"\s+and\s+|\s*&\s*|;\s*", authors)
    if isinstance(authors, list):
        out["authors"] = [" ".join(str(a).split())[:80] for a in authors if isinstance(a, str) and a.strip()][:12]
    for k, n in (("title", 300), ("venue", 160), ("volume", 20), ("pages", 40), ("arxiv", 40), ("doi", 200), ("zbl", 40)):
        v = ref.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(int(v))
        if isinstance(v, str) and v.strip():
            out[k] = " ".join(v.split())[:n]
    y = ref.get("year")
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(y)) if y is not None else None
    if m:
        out["year"] = int(m.group(1))
    if not out.get("authors"):
        out.pop("authors", None)
    if not (out.get("title") or out.get("doi") or out.get("arxiv") or out.get("zbl")):
        return None
    return out


def title_words(title: str, k: int | None = 6) -> list[str]:
    """The words of a title a word search can use: formulas, numbers and short words dropped."""
    t = re.sub(r"\$[^$]*\$|\\\(.*?\\\)|\\\[.*?\\\]", " ", title or "")
    words = [w for w in fold(t).split() if len(w) > 2 and w not in _TITLE_STOP and not w.isdigit()]
    return words[:k] if k else words


def _title_agrees(given: str, record: str) -> bool:
    """The same title, or the record's title beginning as the remembered one does and holding every telling word of it:
    a remembered title is often the record's without its subtitle ("Some problems of Partitio numerorum III" against
    "Some problems of 'Partitio numerorum'. III: On the expression of a number as a sum of primes"), or without its
    formulas ("La série 1/5 + 1/7 + …" against "La série \\( \\frac 15 + … \\)"). The first word must be the same: Schinzel's
    "Remarks on the paper 'Sur certaines hypothèses …'" holds every word of the paper it remarks on."""
    if same_title(given, record):
        return True
    g, r = title_words(given, None), title_words(record, None)
    return len(g) >= 2 and bool(r) and g[0] == r[0] and set(g) <= set(r)


def _venue_tokens(v: str) -> list[str]:
    return [w for w in fold(v).split() if w not in _VENUE_STOP]


def venue_agrees(given: str, record: str) -> bool:
    """`_venue_agrees`, and again with the letters outside ASCII deleted from the remembered name: the zbMATH mirror's
    journal names lost them ("Bulletin des Sciences Mathmatiques", "Gttingen")."""
    return _venue_agrees(given, record) or _venue_agrees("".join(c for c in given if ord(c) < 128), record)


def _venue_agrees(given: str, record: str) -> bool:
    """"Ann. of Math." against "Annals of Mathematics Second Series": every word of the shorter is, in order, the start of
    a word of the longer (an abbreviation keeps a word's beginning and drops "of", "the" and the series)."""
    a, b = _venue_tokens(given), _venue_tokens(record)
    if not a or not b:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    i = 0
    for w in long_:
        if i < len(short) and w.startswith(short[i]):
            i += 1
    if i == len(short):
        return True
    # a database may put the publisher after the series ("Colloquium Publications American Mathematical Society"):
    # in any order, then, but every word of the shorter its own word of the longer, and at least three of them
    free = list(long_)
    for w in short:
        hit = next((x for x in free if x.startswith(w)), None)
        if hit is None:
            return False
        free.remove(hit)
    return len(short) >= 3


def first_page(pages: object) -> str | None:
    m = re.search(r"\d+", str(pages or ""))
    return m.group(0).lstrip("0") or "0" if m else None


def _number(v: object) -> str | None:
    m = re.search(r"\d+", str(v or ""))
    return m.group(0).lstrip("0") or "0" if m else None


def compare(given: dict, record: dict) -> dict:
    """{element: {"given", "record", "status"}} for each element the reference gives; status `agrees`, `differs`, or
    `not in the record` when the record does not say."""
    out = {}
    for k in ELEMENTS:
        g = given.get(k)
        if g in (None, "", []):
            continue
        r = record.get(k)
        if k == "venue":
            venues = [v for v in [record.get("venue"), *(record.get("venues") or [])] if v]
            r = record.get("venue") or (venues[0] if venues else None)
            ok = any(venue_agrees(g, v) for v in venues) if venues else None
        elif r in (None, "", []):
            ok = None
        elif k == "authors":
            mine, theirs = family_names(g), family_names(r)
            ok = bool(mine) and mine <= theirs
        elif k == "title":
            ok = _title_agrees(g, r)
        elif k == "year":
            ok = int(g) == int(r)
        elif k == "pages":
            ok = first_page(g) is not None and first_page(g) == first_page(r)
        else:
            ok = _number(g) is not None and _number(g) == _number(r)
        out[k] = {"given": g, "record": r, "status": "not in the record" if ok is None else "agrees" if ok else "differs"}
    return out


def same_work(given: dict, record: dict) -> bool:
    """Does the record name the work the reference means? By its title and an author in common; without a title, by the
    authors, the year and the venue together (an author and a year alone name many works: Landau wrote three in 1912)."""
    if not record:
        return False
    if given.get("title"):
        if not record.get("title") or not _title_agrees(given["title"], record["title"]):
            return False
        mine, theirs = family_names(given.get("authors") or []), family_names(record.get("authors") or [])
        return not mine or not theirs or bool(mine & theirs)
    el = compare(given, record)
    return all(el.get(k, {}).get("status") == "agrees" for k in ("authors", "year", "venue"))


def same_author_year(given: dict, record: dict) -> bool:
    """The authors and the year agree, by code: what a work found under another title must have before two readers may
    take it as the one remembered (Plateau's *Statique expérimentale* of 1873 is in zbMATH only as "On the
    experimental and theoretic static of liquids …")."""
    el = compare(given, record or {})
    return all(el.get(k, {}).get("status") == "agrees" for k in ("authors", "year"))


def translated(ev: dict, given: dict, record: dict | None) -> bool:
    """A record under another title taken as the work: both readers named this record, and code finds its authors and
    year the remembered ones. Recomputed by the fold, so a model's word alone never makes a reference exist."""
    t = ev.get("translation") if isinstance(ev.get("translation"), dict) else {}
    return bool(t.get("agreed")) and t.get("first") == t.get("second") and record is not None and same_author_year(given, record)


def closeness(given: dict, record: dict) -> int:
    """How many parts of the reference a record agrees with: of several records of one work (an original and its
    translation, a paper and its reprint) the closest is the one meant."""
    return sum(1 for e in compare(given, record).values() if e["status"] == "agrees")


def differs(elements: dict) -> list[str]:
    return [k for k in ELEMENTS if (elements.get(k) or {}).get("status") == "differs"]


def record_label(record: dict) -> str:
    """Where the record is, as the page names it: "zbMATH Zbl 1290.11128", "Crossref doi:10.4007/…", "arXiv:1311.4600"."""
    s, i = record.get("service"), record.get("id") or ""
    return (f"zbMATH {i}" if s == "zbmath" else f"Crossref doi:{i}" if s == "crossref" else f"arXiv:{i}" if s == "arxiv" else f"{s} {i}").strip()


def describe(given: dict, record: dict | None, elements: dict) -> str:
    """One line for the Critic, the archive and the report: what was found and which elements differ."""
    if not record:
        return "no record of this reference was found"
    bad = [f"{k}: remembered {_show(elements[k]['given'])}, the record {_show(elements[k]['record'])}" for k in differs(elements)]
    ok = [k for k in ELEMENTS if (elements.get(k) or {}).get("status") == "agrees"]
    return (f"the reference exists ({record_label(record)})" + (f"; agrees in {', '.join(ok)}" if ok else "")
            + (f"; differs in {'; '.join(bad)}" if bad else ""))


def _show(v: object) -> str:
    return "; ".join(v) if isinstance(v, list) else str(v)


def folded(ev: dict) -> dict:
    """A `reference` event as the fold reads it: whether the record names the work and how each part compares, computed
    again here from the reference and the record it carries, whatever the event says of itself."""
    given = clean(ev.get("given")) or {}
    record = ev.get("record") if isinstance(ev.get("record"), dict) else None
    other = bool(given) and record is not None and not same_work(given, record) and translated(ev, given, record)
    exists = bool(given) and record is not None and (same_work(given, record) or other)
    elements = compare(given, record) if exists else {}
    if other and "title" in elements:
        elements["title"]["status"] = "another title"        # a translation's or the database's own title, not a wrong one
    line = describe(given, record if exists else None, elements)
    if other:
        line += f"; under the record's title “{record.get('title')}”, read by two models as the same work"
    return {"exists": exists, "elements": elements, "differs": differs(elements), "record": record if exists else None,
            "label": record_label(record) if exists else None, "line": line,
            "otherTitle": record.get("title") if other else None}
