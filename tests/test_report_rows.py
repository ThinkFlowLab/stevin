"""A research task's report as a row of its own (R-288): the fold makes it from the Research tap and the task's
`literature` event, names it m<n>, titles it by the report's bottom line, points both ways between it and the row it was
asked on, and gives it no mark."""

from server import sections as page_sections
from server.refs import refs_in
from server.store import fold, validate
from test_chair_actions import PAGE, claim, logged, stroke

T0 = 1_800_000_000_000
REPORT = """Verdict: stated

## Bottom line

Alpöge and Furman (2026) prove it for every $n \\ge 3$ [1].

## What the works say

The paper states it as Theorem 2.

## Sources

[1] A paper, Alpöge and Furman, 2026: https://example.org
"""


def tap(i, claim="c-c", **kw):
    return {"type": "request", "id": f"rq-r{i}", "claimId": claim, "verb": "research", "author": "author1", "t0": T0 + i, **kw}


def literature(i, report=REPORT, claim="c-c", **kw):
    return {"type": "literature", "id": f"lt-r{i}", "claimId": claim, "author": "librarian", "requestId": f"rq-r{i}", "kind": "research",
            "searched": [{"where": "theorems", "query": "q", "hits": 1}], "found": [], "verdict": "stated", "question": "Is it known?",
            "plan": "Search TheoremSearch.", "report": report, "queries": [],
            "counts": {"queries": 7, "refused": 1, "fetches": 2, "calls": 9}, "budget": {"usd": 0.5, "minutes": 5}, "seconds": 61.0,
            "t0": T0 + 100 + i, **kw}


def progress(i, claim="c-c", done=False):
    return {"type": "progress", "id": f"pg-{i}", "claimId": claim, "author": "librarian", "agent": "Librarian", "lane": "research",
            "text": "researching: the plan", "done": done, "t0": T0 + 10 + i}


def test_a_finished_research_task_is_a_row_m1_titled_by_its_bottom_line_with_no_mark():
    evs = logged(PAGE + [tap(1), literature(1)])
    assert all(validate(e) is None for e in evs), [validate(e) for e in evs]
    claims = fold(evs)["claims"]
    m = next(c for c in claims if c.get("kind") == "report")
    assert (m["id"], m["ref"], m["reportOf"], m["askedRef"]) == ("rq-r1", "m1", "c-c", "c1")
    assert m["prose"] == "Alpöge and Furman (2026) prove it for every $n \\ge 3$ [1]."
    assert m["marks"] == [] and m["smallPrint"] == "stated in a work · a research task on c1 · 7 queries"
    rep = m["record"]["report"]
    assert (rep["id"], rep["verdict"], rep["counts"]["queries"], rep["question"]) == ("lt-r1", "stated", 7, "Is it known?")
    assert "report" not in rep and "plan" not in rep, "the text itself is fetched from the record when the row unfolds"
    on = next(c for c in claims if c["id"] == "c-c")
    assert on["marks"] == ["open"], "the report sets no mark on the row it was asked on"
    assert on["record"]["literature"][-1]["reportRow"] == {"claimId": "rq-r1", "ref": "m1"}


def test_while_the_task_runs_the_row_is_at_work_under_its_question_and_a_stopped_one_leaves_no_row():
    at_work = fold(logged(PAGE + [tap(1, question="Is it in Hardy and Wright?"), progress(1)]))["claims"]
    m = next(c for c in at_work if c.get("kind") == "report")
    assert (m["ref"], m["prose"], m["record"]["report"]) == ("m1", "Is it in Hardy and Wright?", None)
    assert [n["lane"] for n in m["record"]["notes"]] == ["research"] and m["smallPrint"].startswith("at work")
    stopped = fold(logged(PAGE + [tap(1), progress(1), progress(2, done=True)]))["claims"]
    assert not any(c.get("kind") == "report" for c in stopped)


def test_a_number_is_never_reused_a_tap_that_left_no_report_keeps_its_own():
    claims = fold(logged(PAGE + [tap(1), tap(2), literature(2)]))["claims"]
    assert [(c["ref"], c["id"]) for c in claims if c.get("kind") == "report"] == [("m2", "rq-r2")]


def test_a_report_without_a_bottom_line_is_titled_by_its_first_section_and_one_with_none_by_its_note():
    claims = fold(logged(PAGE + [tap(1), literature(1, report="Verdict: related\n\n## Related works\n\nTwo papers come near it."),
                                 tap(2, claim="c-q"), literature(2, claim="c-q", report="", verdict=None, note="the loop stopped: no money")]))["claims"]
    one, two = [c for c in claims if c.get("kind") == "report"]
    assert one["prose"] == "Two papers come near it." and two["prose"] == "the loop stopped: no money"
    assert two["smallPrint"] == "no report · a research task on q1 · 7 queries"


def test_a_note_may_name_a_report_row_and_a_section_may_hold_it():
    assert refs_in("see m1 and c2") == ["m1", "c2"]
    note = [stroke(5, 210), claim("c-n2", "s-5", "note", "m1 needs the 2026 paper")]
    st = fold(logged(PAGE + [tap(1), literature(1), *note]))
    n = next(c for c in st["claims"] if c["id"] == "c-n2")
    assert n["appliesTo"] == ["m1"]
    m = next(c for c in st["claims"] if c.get("ref") == "m1")
    assert [b["ref"] for b in m["record"].get("brief") or []] == [n["ref"]], "its notes stand after it"
    sec = {"type": "section", "id": "sc-1", "author": "chair", "title": "What is known", "body": [{"row": "rq-r1"}], "t0": T0 + 600}
    secs = page_sections.fold(logged(PAGE + [tap(1), literature(1), sec]), st["claims"], {c["id"]: c["ref"] for c in st["claims"]})
    assert secs and [b.get("row") for b in secs[0]["body"]] == ["rq-r1"], secs


def test_the_agents_read_a_report_row_with_no_mark():
    from agents.chair import rows_block
    from agents.context import row_text
    st = fold(logged(PAGE + [tap(1), literature(1)]))
    m = next(c for c in st["claims"] if c.get("kind") == "report")
    assert row_text(m).startswith("m1 (report) [no mark, stated in a work]: Alpöge and Furman")
    assert "m1 [no mark, stated in a work] report: " in rows_block(st) and "m1 [open]" not in rows_block(st)
