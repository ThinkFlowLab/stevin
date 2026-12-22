"""A research task's report as a row of its own (R-288 in doc/spec/2-page/rows-and-margin.md): the fold makes one row
per Research tap, from the tap's `request` and the task's `literature` event of kind `research` (agents/research.py),
with no event of its own. Its identifier is `m` and a number, one per Research tap in log order, so that a number is
never reused; its title is the report's bottom line. While the task runs the row is at work under the question asked;
a task stopped before it wrote its report leaves no row. A report whose task has ended is forgotten like any row, by
a `forget` that names its tap (`claimId`), and an `unforget` brings it back; while the task runs a forget does not
hide it, since work that runs stays visible. A report row has no mark (invariant 1): it says what was
found, and only a row the Librarian made from a passage it read carries `known` (R-66).

Pure; the fold calls it once the rows it was asked on have their records."""

from __future__ import annotations

from agents.research_report import bottom_line
from server.refs import report_refs_of as refs_of, research_taps as taps

VERDICT_WORDS = {"stated": "stated in a work", "related": "related works", "not found": "nothing found"}
SHORT_CHARS = 80


def _short(text: str) -> str:
    line = " ".join((text or "").split())
    return line if len(line) <= SHORT_CHARS else line[:SHORT_CHARS - 1].rstrip() + "…"


def forgotten_reports(by_type: dict[str, list[dict]], forgotten: set[str]) -> set[str]:
    """The Research taps whose report is forgotten: named by a forget in force, and their task has ended."""
    return {e["requestId"] for e in by_type.get("literature", [])
            if e.get("kind") == "research" and e.get("requestId") in forgotten}


def rows(events: list[dict], by_type: dict[str, list[dict]], claims: list[dict], refs: dict[str, str], spent_of,
         forgotten: frozenset[str] | set[str] = frozenset()) -> list[dict]:
    """The report rows, one per Research tap whose task wrote its `literature` event or is at work, less the reports
    forgotten (`forgotten`, of `forgotten_reports`). `claims` are the fold's rows with their records; `spent_of` sums a
    row's jobs (server/store.spent_of)."""
    by_id = {c["id"]: c for c in claims}
    lits = {e["requestId"]: e for e in by_type.get("literature", []) if e.get("kind") == "research" and e.get("requestId")}
    tolds: dict[str, list[dict]] = {}
    for t in by_type.get("told", []):
        if t.get("requestId"):
            tolds.setdefault(t["requestId"], []).append(t)
    out = []
    asked = taps(events)
    for rq in asked:
        on = by_id.get(rq.get("claimId") or "")
        lit = lits.get(rq["id"])
        if rq["id"] in forgotten:
            continue
        rec = (on or {}).get("record") or {}
        notes = [n for n in rec.get("notes") or [] if n.get("lane") == "research"]
        if lit is None:
            # at work: the row's research lane is busy and this is its newest Research tap without a report
            waiting = [q for q in asked if q.get("claimId") == rq.get("claimId") and q["id"] not in lits]
            if not notes or waiting[-1] is not rq:
                continue
        report = (lit or {}).get("report") or ""
        verdict = (lit or {}).get("verdict")
        question = str(rq.get("question") or (lit or {}).get("question") or (on or {}).get("prose") or "")
        title = (bottom_line(report) if report else (lit.get("note") or "the task wrote no report")) if lit else question
        counts = (lit or {}).get("counts") or {}
        on_ref = (on or {}).get("ref")
        words = ([VERDICT_WORDS.get(verdict or "", "no verdict") if report else "no report"] if lit else ["at work"]) \
            + [f"a research task on {on_ref}" if on_ref else "a research task"] \
            + ([f"{counts.get('queries', 0)} quer{'y' if counts.get('queries') == 1 else 'ies'}"] if lit else [])
        progress = rec.get("progress") if not lit and (rec.get("progress") or {}).get("agent") == "Librarian" else None
        out.append({
            "id": rq["id"], "kind": "report", "ref": refs[rq["id"]], "author": "librarian",
            "short": _short(title), "prose": title, "buttons": [],
            "reportOf": rq.get("claimId"), **({"askedRef": on_ref} if on_ref else {}),
            "t0": rq.get("t0"), "ts": rq.get("ts"), "seq": rq.get("seq"),
            "marks": [], "smallPrint": " · ".join(words), "complete": True, "evidence": None,
            "statementId": None, "signedStatementId": None, "openQuestion": None, "citations": [],
            **({"verdict": verdict} if verdict else {}),
            "record": {
                "requests": [{**{k: rq.get(k) for k in ("id", "verb", "author", "t0", "claimId")},
                              **({"question": rq["question"]} if rq.get("question") else {}), **({"ended": True} if lit else {})}],
                "notes": [] if lit else notes,
                "progress": progress,
                "spent": spent_of(tolds.get(rq["id"], [])),
                "report": None if lit is None else {
                    "id": lit.get("id"), "question": (lit.get("question") or question)[:2000], "verdict": verdict, "counts": counts,
                    "seconds": lit.get("seconds"), "budget": lit.get("budget"), "note": lit.get("note"), "t0": lit.get("t0"),
                    "ts": lit.get("ts"), "searched": lit.get("searched") or [], "chars": len(report),
                    **({"cut": lit["cut"]} if lit.get("cut") else {})},
            },
        })
    return out
