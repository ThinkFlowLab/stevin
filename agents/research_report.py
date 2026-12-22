"""A research task's report as text (agents/research.py writes it, the row's record reads it): its sections, the
bottom line moved first, what the Chair reads of it on the row, and the bound a stored report keeps.

Nothing here cuts what the Chair reads: the bottom line and the sources are taken whole from the stored report each
time the row is read, and a report longer than the store keeps says where it was cut."""

from __future__ import annotations

import re

REPORT_CHARS = 16 * 2**20      # the store's bound on a report (server/store.research_problem): the ceiling of the largest event a
                               # page holds, a kept output (server/store.OUTPUT_CHARS). The loop's money bounds a report long before.
_HEAD = re.compile(r"^(#{2,3})[ \t]+(.*)$", re.M)


def _sections(report: str) -> tuple[str, list[tuple[str, str]]]:
    """The report's text before its first heading, and its sections as (heading line, whole section) in order."""
    heads = list(_HEAD.finditer(report))
    if not heads:
        return report, []
    return report[:heads[0].start()], [(m.group(0), report[m.start():(heads[i + 1].start() if i + 1 < len(heads) else len(report))])
                                      for i, m in enumerate(heads)]


def bottom_line_first(report: str) -> str:
    """The report with its bottom-line section right after the verdict line: the loop is asked for that order, and
    this keeps it where the loop put the answer last (a long report read from the top hides it)."""
    lead, secs = _sections(report)
    i = next((k for k, (h, _) in enumerate(secs) if "bottom line" in h.lower()), None)
    if not i:                               # none, or already first
        return report
    sec = secs.pop(i)[1]
    return lead + (sec if sec.endswith("\n") else sec + "\n\n") + "".join(x for _, x in secs)


def cut_report(report: str, limit: int = REPORT_CHARS) -> tuple[str, int]:
    """(the report as stored, its length when it had to be cut, else 0). A cut report ends saying so, within `limit`,
    and the small print says so too (server/marks.research_print): a reader never takes a cut report for a whole one."""
    if len(report) <= limit:
        return report, 0
    mark = f"\n\n… (the report stops here: it was {len(report):,} characters, and {limit:,} are kept)"
    return report[:limit - len(mark)] + mark, len(report)


def _listing(head: str) -> bool:
    return head.lstrip("#").strip().lower().rstrip(":") in ("sources", "references")     # not "primary-source quotations"


def split(report: str) -> tuple[str, list[tuple[int, str, str, bool]]]:
    """The report's text before its first heading, and its sections as (level, heading, body, whether it is the list
    of sources): what the page's technical report sets out (server/report_tex.research_tex)."""
    lead, secs = _sections(report or "")
    out = []
    for h, x in secs:
        level = len(h) - len(h.lstrip("#"))
        out.append((level, h.lstrip("#").strip(), x[len(h):].strip("\n"), _listing(h)))
    return lead, out


def without_verdict(text: str) -> str:
    """Text without its verdict line, which the row says in words of its own."""
    return _VERDICT_LINE.sub("", text or "").strip()


def summary_of(report: str) -> str:
    """What the row says of a research report where the whole is not read (the Chair's view of the row): the
    bottom-line section, or the first section where there is none, and the list of sources, both whole."""
    _, secs = _sections(report or "")
    body = [x for h, x in secs if not _listing(h)]
    bottom = next((x for h, x in secs if "bottom line" in h.lower()), body[0] if body else "")
    sources = next((x for h, x in secs if _listing(h)), "")
    return "\n\n".join(x.strip() for x in (bottom, sources) if x.strip())


_VERDICT_LINE = re.compile(r"^\W*verdict:.*$", re.I | re.M)


def bottom_line(report: str) -> str:
    """The report's answer in its own words, for the title of its row (server/reports.py): the body of its bottom-line
    section, or of its first section that is not the list of sources, or else its text before any heading; the verdict
    line, which the row says in words of its own, left out."""
    lead, secs = _sections(report or "")
    body = [(h, x) for h, x in secs if not _listing(h)]
    sec = next(((h, x) for h, x in body if "bottom line" in h.lower()), body[0] if body else None)
    text = sec[1][len(sec[0]):] if sec else lead
    return _VERDICT_LINE.sub("", text).strip()
