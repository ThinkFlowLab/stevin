"""A row's identifier, `ref`: a one-letter kind prefix and a number, one counter per kind per page (c3, d1, q2, n1),
computed here from the log and nowhere else, so that the browser, the archive, the agents and the mathematician's own
notes all name a row the same way. Every `claim` event ever logged takes a number, forgotten or with its
ink erased included, so a number is never reused and a re-fold gives the same refs. Another page's row is `p<page>/<ref>`.

Also the rule that attaches a note (a brief the mathematician wrote to the agents, kind `note`) to the rows it is about.
Pure Python, standard library only; imported by the store's fold and by the agents."""

from __future__ import annotations

import re

REF_PREFIX = {"claim": "c", "definition": "d", "assumption": "a", "question": "q", "example": "e", "note": "n", "computation": "x", "diagram": "f", "other": "o",
              "syllabus": "y", "exercise": "w",      # a tutor page's; "a", an assumption row
              "report": "m"}       # a research task's report: no `claim` event, numbered per Research tap (server/report_rows.py)
REF_RE = re.compile(r"^(?:p(?P<page>[A-Za-z0-9._-]+)/)?(?P<ref>[acdqenxfoywm][1-9][0-9]*)$")
_MATH = re.compile(r"\$[^$]*\$")                       # a formula: `$e^2$` holds no row identifier
_REF_WORD = re.compile(r"(?<![A-Za-z0-9_/])(?:p[A-Za-z0-9._-]+/)?([acdqenxfoywm][1-9][0-9]*)(?![A-Za-z0-9_])")


def prefix_of(kind: str | None) -> str:
    return REF_PREFIX.get(kind or "claim", REF_PREFIX["claim"])


def refs_of(events: list[dict]) -> dict[str, str]:
    """Claim id -> ref, over every `claim` event in log order, each id once (a re-appended id keeps its first number)."""
    counters: dict[str, int] = {}
    refs: dict[str, str] = {}
    for ev in events:
        if ev.get("type") != "claim" or not ev.get("id") or ev["id"] in refs:
            continue
        p = prefix_of(ev.get("kind"))
        counters[p] = counters.get(p, 0) + 1
        refs[ev["id"]] = f"{p}{counters[p]}"
    return refs


def research_taps(events: list[dict]) -> list[dict]:
    """The Research taps, in log order, each once: the requests a report row is made from (server/report_rows.py)."""
    seen: set[str] = set()
    out = []
    for e in events:
        if e.get("type") == "request" and e.get("verb") == "research" and not e.get("stop") and e.get("id") and e["id"] not in seen:
            seen.add(e["id"])
            out.append(e)
    return out


def report_refs_of(events: list[dict]) -> dict[str, str]:
    """Request id -> m1, m2, …: every Research tap takes a number, one whose task left no report included."""
    return {e["id"]: f"{REF_PREFIX['report']}{i}" for i, e in enumerate(research_taps(events), 1)}


PAPER_PREFIX = "r"          # a page's paper: r1, r2, its own counter; never a row, so REF_RE does not take it
PAPER_REF = re.compile(r"(?<![A-Za-z0-9_/])r([1-9][0-9]*)(?![0-9A-Za-z_])")


def paper_refs(events: list[dict]) -> dict[str, str]:
    """Paper id -> ref, over every `paper` event in log order, forgotten ones included, so a number is never reused."""
    out: dict[str, str] = {}
    for ev in events:
        if ev.get("type") == "paper" and ev.get("id") and ev["id"] not in out:
            out[ev["id"]] = f"{PAPER_PREFIX}{len(out) + 1}"
    return out


def paper_refs_in(prose: str) -> list[str]:
    """The paper identifiers (r1, r2) a text names outside its formulas, once each, in order."""
    out: list[str] = []
    for m in PAPER_REF.finditer(_MATH.sub(" ", prose or "")):
        r = PAPER_PREFIX + m.group(1)
        if r not in out:
            out.append(r)
    return out


def parse_ref(text: str) -> tuple[str | None, str] | None:
    """`c3` -> (None, "c3"); `p2/c3` -> ("2", "c3"); anything else -> None."""
    m = REF_RE.match((text or "").strip())
    return (m.group("page"), m.group("ref")) if m else None


def refs_in(prose: str) -> list[str]:
    """The row identifiers named in a text outside its formulas, this page's only (a `p2/c3` is another page's)."""
    out: list[str] = []
    for m in _REF_WORD.finditer(_MATH.sub(" ", prose or "")):
        if m.group(0).startswith("p") and "/" in m.group(0):
            continue
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


def applies_to(note: dict, claims: list[dict], refs: dict[str, str]) -> list[str] | str:
    """The refs a note is about, or "page". (a) the rows it names, in `about` or in its prose, that are live on this
    page and not the note itself; else (b) the other rows of the same lasso; else (c) the whole page."""
    live = {refs[c["id"]]: c for c in claims if c["id"] in refs}
    named = []
    for r in list(note.get("about") or []) + refs_in(note.get("prose") or ""):
        p = parse_ref(r)
        if p and p[0] is None and p[1] in live and live[p[1]]["id"] != note["id"] and p[1] not in named:
            named.append(p[1])
    if named:
        return named
    same = [refs[c["id"]] for c in claims if c["id"] in refs and c["id"] != note["id"] and c.get("kind") != "note"
            and note.get("recognitionId") and c.get("recognitionId") == note["recognitionId"]]
    return same or "page"
