"""The page's reports (artifact mode, doc/spec/5-agents/report.md): the `report` events, their
schema and their fold, and where a finished report's files are kept. Pure, standard library only.

A report is a job of the page's driver on the lane `report`: the Chair writes the prose around the facts code builds
(server/report_tex.py), the Critic reads the draft, the server compiles it and keeps the bundle beside the page's log,
`<board>/<page>.reports/<id>/bundle.zip` and `report.pdf`. Every event of one report names it by `reportId`, the id of
the event that asked for it:

    requested   the mathematician's tap on Report (or the Chair's, `page.do report`): the server writes it
    stop        a second tap while it runs (R-76): the driver stops the job, which ends `stopped`
    go          a tap while the Chair is asking: write with what there is, the questions unanswered
    running     the driver: the job at a stage ("outline", "section 3 of 7: results", "the Critic reads the draft", …)
    asking      the driver: the Chair asked the mathematician about the narrative (its questions, the chair message)
                and the job has ended; the mathematician's next messages to the Chair are the answers, and the job
                starts again from them (`answers`, the say ids, on the next `running`)
    done        the driver: the bundle is kept; pages, the PDF or why not, the Critic's open objections, cost
    failed      the driver: why
    stopped     the driver: stopped by the second tap, or cancelled at a hold
"""

from __future__ import annotations

from pathlib import Path

from server.paths import inside

ASKED = ("requested", "stop", "go")                   # the mathematician's (or, for requested, the Chair's tap)
DRIVER = ("running", "asking", "done", "failed", "stopped")
STATUSES = ASKED + DRIVER
OPEN = ("requested", "running")                       # a report the driver has to work on
MAX_QUESTIONS = 4                 # R-140: the Chair asks at most four questions
FIELDS = ("stage", "questions", "answers", "pages", "pdf", "bytes", "seconds", "cost", "objections", "error", "fallback",
          "chairId", "why", "by")


def validate(ev: dict) -> str | None:
    if not isinstance(ev.get("reportId"), str) or not ev["reportId"]:
        return "report needs a reportId"
    st = ev.get("status")
    if st not in STATUSES:
        return f"report status is one of {STATUSES}"
    if st == "requested" and ev["reportId"] != ev.get("id"):
        return "a requested report is its own reportId"
    for k in ("stage", "error", "fallback", "why"):
        if ev.get(k) is not None and not (isinstance(ev[k], str) and len(ev[k]) <= 600):
            return f"report {k} is text of at most 600 characters"
    qs = ev.get("questions")
    if qs is not None and not (isinstance(qs, list) and 0 < len(qs) <= MAX_QUESTIONS and all(isinstance(q, str) and q.strip() for q in qs)):
        return f"report questions: 1 to {MAX_QUESTIONS} texts"
    if ev.get("answers") is not None and not (isinstance(ev["answers"], list) and all(isinstance(a, str) for a in ev["answers"])):
        return "report answers are say ids"
    obj = ev.get("objections")
    if obj is not None and not (isinstance(obj, list) and all(isinstance(o, dict) and isinstance(o.get("text"), str) for o in obj)):
        return "report objections: each with a text"
    for k in ("pages", "bytes"):
        if ev.get(k) is not None and not (isinstance(ev[k], int) and ev[k] >= 0):
            return f"report {k} is a count"
    for k in ("seconds", "cost"):
        if ev.get(k) is not None and not (isinstance(ev[k], (int, float)) and ev[k] >= 0):
            return f"report {k} is a number"
    if ev.get("pdf") is not None and not isinstance(ev["pdf"], bool):
        return "report pdf is true or false"
    return None


def fold(events: list[dict]) -> list[dict]:
    """Every report of the page, oldest first: its status as the driver last gave it, and what the mathematician asked
    since (`stopAsked`, `go`)."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("type") != "report":
            continue
        rid, st = e["reportId"], e["status"]
        if st == "requested":
            out[rid] = {"id": rid, "status": "requested", "by": e.get("author"), "t0": e.get("t0"), "ts": e.get("ts"), "seq": e.get("seq")}
            continue
        r = out.get(rid)
        if r is None:
            continue
        if st == "stop":
            r["stopAsked"] = True
        elif st == "go":
            r["go"] = True
        else:
            if st == "running" and r.get("status") == "asking":
                r.pop("go", None)                      # the answers came, or the tap: the next asking is a new question
            r["status"] = st
            r["updated"] = e.get("ts")
            for k in FIELDS:
                if k in e and k != "by":
                    r[k] = e[k]
            if st in ("done", "failed", "stopped"):
                r.pop("stage", None)
    return list(out.values())


def latest_open(reports: list[dict]) -> dict | None:
    """The report the driver works on now: the newest that is requested, running or asking."""
    return next((r for r in reversed(reports) if r["status"] in (*OPEN, "asking")), None)


def report_dir(root: Path, board: str, page: str, rid: str) -> Path:
    return inside(root, board, f"{page}.reports", rid)
