"""A page's paper's outline: its numbered results with where they stand,
found by code where the text says them, a model's list checked by code. A label is kept only when it stands at the start
of a paragraph of the page it is said to be on: a label a model made up, or put on the wrong page, is dropped and listed
as not found, so a note that names "Lemma 4.1 of r1" is never handed the wrong passage. Pure."""

from __future__ import annotations

import json
import re

KINDS = ("Theorem", "Lemma", "Proposition", "Corollary", "Definition", "Remark", "Example", "Conjecture", "Claim", "Problem",
         "Question", "Notation", "Hypothesis", "Assumption", "Observation", "Fact", "Exercise")
AT_START = re.compile(r"^\W{0,4}(" + "|".join(KINDS) + r")\s+([0-9A-Z](?:[0-9.]*[0-9A-Za-z])?)\b", re.I)
_SPACE = re.compile(r"\s+")
_MATH_OPEN = re.compile(r"(?<!\\)(\$\$|\$|\\\[|\\\()|\\begin\s*\{([^}]+)\}")
_MATH_CLOSE = {"$$": re.compile(r"(?<!\\)\$\$"), "$": re.compile(r"(?<!\\)\$"), "\\[": re.compile(r"\\\]"), "\\(": re.compile(r"\\\)")}
STATEMENT_CHARS, STATEMENT_MOST = 300, 1200
MAX_CHARS = 58_000                               # under server/papers.py MAX_OUTLINE_CHARS


def clip_tex(text: str, n: int = STATEMENT_CHARS, most: int = STATEMENT_MOST) -> str:
    """The text cut near n characters at a space outside every formula and environment, so that what is kept still
    typesets (a cut inside an align* does not); a formula that runs past n is
    finished when it ends by `most`, else the cut falls before it. "…" says something was cut."""
    if len(text) <= n:
        return text
    safe, i = [], 0
    while i < len(text):
        m = _MATH_OPEN.search(text, i)
        stop = m.start() if m else len(text)
        safe += [k for k in range(i, stop) if text[k].isspace()]
        if not m:
            safe.append(len(text))
            break
        close = (re.compile(r"\\end\s*\{" + re.escape(m.group(2)) + r"\}") if m.group(2) else _MATH_CLOSE[m.group(1)]).search(text, m.end())
        if not close:
            break
        i = close.end()
        if i < len(text) and text[i].isspace():
            safe.append(i)
    if i >= len(text) and (not safe or safe[-1] != len(text)):
        safe.append(len(text))
    before = [k for k in safe if k <= n]
    after = [k for k in safe if n < k <= most]
    cut = before[-1] if before and before[-1] >= n // 2 else after[0] if after else before[-1] if before else 0
    return text if cut >= len(text) else (text[:cut].rstrip() + " …").lstrip()


def norm(label: str) -> str:
    return _SPACE.sub(" ", (label or "").strip().rstrip(".:")).lower()


def label_at_start(text: str) -> str | None:
    m = AT_START.match(text or "")
    return f"{m.group(1).capitalize()} {m.group(2)}" if m else None


def from_text(pages: list[dict]) -> list[dict]:
    """The results the parsed pages say themselves: a LaTeX environment's label, else a paragraph that starts with one;
    once each, the vision reading's paragraph preferred (it keeps the formulas)."""
    out: dict[str, dict] = {}
    for pg in pages:
        for para in sorted(pg.get("paragraphs") or [], key=lambda p: 0 if p.get("source") == "reading" else 1):
            if para.get("kind") == "heading":
                continue
            lab = para.get("label") or label_at_start(para.get("text", ""))
            if not lab or lab.startswith("Section") or norm(lab) in out:
                continue
            out[norm(lab)] = {"label": lab, "page": pg["page"], "statement": clip_tex(" ".join(para["text"].split()))}
    return list(out.values())


def check(results: list[dict], pages: list[dict]) -> tuple[list[dict], list[str]]:
    """(kept, not found): a result is kept when a paragraph of its page carries its label or starts with it."""
    by_page = {pg["page"]: pg for pg in pages}
    kept, missing, seen = [], [], set()
    for r in results:
        lab, page = r.get("label") or "", r.get("page")
        key = norm(lab)
        if not key or key in seen:
            continue
        pg = by_page.get(page) if isinstance(page, int) else None
        ok = pg is not None and any(norm(p.get("label") or "") == key or norm(label_at_start(p.get("text", "")) or "") == key
                                    for p in pg.get("paragraphs") or [])
        if ok:
            seen.add(key)
            kept.append({"label": lab.strip().rstrip("."), "page": page, "statement": clip_tex(" ".join(str(r.get("statement") or "").split()))})
        else:
            missing.append(lab.strip()[:60])
    return kept, missing


def label_order(label: str) -> tuple:
    """A label's place in the paper: its number as numbers, so Lemma F.2 comes before Lemma F.10 and Corollary F.11 after it."""
    kind, _, num = (label or "").rpartition(" ")
    return tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|[A-Za-z]+", num)), kind


def merge(by_code: list[dict], by_model: list[dict], pages: list[dict]) -> dict:
    """The outline: the code's results, then the model's that check out and the code did not have, in page order."""
    known = {norm(r["label"]) for r in by_code}
    kept, missing = check([r for r in by_model if norm(r.get("label") or "") not in known], pages)
    results = sorted(by_code + kept, key=lambda r: (r["page"], label_order(r["label"])))[:300]
    out = {"results": results, "notFound": missing[:60]}
    if len(json.dumps(out)) > MAX_CHARS:         # a long paper: its formulas cut before, not finished, then its last results dropped
        out["results"] = results = [{**r, "statement": clip_tex(r["statement"], STATEMENT_CHARS, STATEMENT_CHARS)} for r in results]
        while results and len(json.dumps(out)) > MAX_CHARS:
            results.pop()
    return out
