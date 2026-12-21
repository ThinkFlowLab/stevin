"""A page's sections (R-279 to R-281, `doc/spec/2-page/rows-and-margin.md`): a title, the rows it holds in their order and
the connecting prose between them, written by the Chair when the mathematician asks for it, never on its own.

A `section` event carries `title` and `body`, a list of parts in order, each `{"text": str}` (the Chair's prose) or
`{"row": claimId}` (a row of the page, set in by code with its own statement and mark, so that no model's words stand
in its place); `replaces` names the section event it writes again, `chairId` the Chair's reply that wrote it. A section
is removed by a `forget` that names it (`sectionId`), and an `unforget` brings it back, as for a row.

The page starts flat: a row no section holds is unplaced. A row stands in one section at most, and that is decided at
the write (invariant 9): a section that would take a row another section holds is refused with the reason, unless it is
written again in that section's place. A row forgotten later is taken out of its section by code, and the section says
so; no model writes the section again for it. The section's text is told to no other agent (`5-agents/context.md`).
"""

from __future__ import annotations

# Rows a section may not hold: a note stands after the row it is about (R-78), and a tutor page's syllabus and
# exercises are its lesson's.
NOT_PLACED = ("note", "syllabus", "exercise")
TITLE_MAX = 200
TEXT_MAX = 4000


def validate(ev: dict) -> str | None:
    """Why a `section` event is not of its shape, or None."""
    if not isinstance(ev.get("title"), str) or not ev["title"].strip() or len(ev["title"]) > TITLE_MAX:
        return f"a section needs a title of at most {TITLE_MAX} characters"
    body = ev.get("body")
    if not isinstance(body, list) or not body:
        return "a section needs a body: a list of parts, each {text} or {row}"
    rows = []
    for part in body:
        if not isinstance(part, dict) or len(part) != 1:
            return "each part of a section's body is {text: str} or {row: claimId}"
        if "text" in part:
            if not isinstance(part["text"], str) or not part["text"].strip() or len(part["text"]) > TEXT_MAX:
                return f"a section's text part is a non-empty string of at most {TEXT_MAX} characters"
        elif "row" in part:
            if not isinstance(part["row"], str):
                return "a section's row part names a row by its id"
            rows.append(part["row"])
        else:
            return "each part of a section's body is {text: str} or {row: claimId}"
    if not rows:
        return "a section holds at least one row"
    if len(set(rows)) != len(rows):
        return "a section holds each row once"
    if ev.get("replaces") is not None and not isinstance(ev["replaces"], str):
        return "replaces names the section event written again"
    return None


def _removed(events: list[dict]) -> set[str]:
    """The sections whose last forget or unforget is a forget."""
    out: set[str] = set()
    for e in events:
        if e.get("type") == "forget" and e.get("sectionId"):
            out.add(e["sectionId"])
        elif e.get("type") == "unforget" and e.get("sectionId"):
            out.discard(e["sectionId"])
    return out


def _chains(events: list[dict]) -> tuple[dict[str, dict], dict[str, str]]:
    """Every section event by id, and for each the id of the first event of its chain of rewrites (its identity)."""
    by_id: dict[str, dict] = {}
    first: dict[str, str] = {}
    for e in events:
        if e.get("type") != "section" or not isinstance(e.get("id"), str):
            continue
        by_id[e["id"]] = e
        first[e["id"]] = first.get(e.get("replaces") or "", e["id"]) if e.get("replaces") in by_id else e["id"]
    return by_id, first


def fold(events: list[dict], claims: list[dict], refs: dict[str, str] | None = None) -> list[dict]:
    """The standing sections, in the order they were first written: {id, ref, title, body, rows, takenOut, chairId, ts}.
    `id` is the section event in force (a forget names it), `ref` s1, s2 … numbered by first writing, `body` the parts
    whose rows are still on the page, `takenOut` the refs of rows of the section forgotten since it was written."""
    refs = refs or {}
    by_id, first = _chains(events)
    replaced = {e["replaces"] for e in by_id.values() if e.get("replaces") in by_id}
    removed = _removed(events)
    numbers: dict[str, int] = {}
    for eid, root in first.items():
        numbers.setdefault(root, len(numbers) + 1)
    live = {c["id"]: c for c in claims}
    out = []
    for eid, e in by_id.items():
        if eid in replaced or eid in removed:
            continue
        body, rows, gone = [], [], []
        for part in e.get("body") or []:
            if "row" in part:
                if part["row"] in live:
                    body.append({"row": part["row"]})
                    rows.append(part["row"])
                else:
                    gone.append(refs.get(part["row"], "a row"))
            else:
                body.append({"text": part.get("text") or ""})
        if not rows:                    # every row of it forgotten: nothing left to hold
            continue
        out.append({"id": eid, "ref": f"s{numbers[first[eid]]}", "title": e.get("title") or "", "body": body, "rows": rows,
                    "takenOut": gone, **({"chairId": e["chairId"]} if e.get("chairId") else {}),
                    "ts": e.get("ts") or e.get("t0")})
    return out


def holder(sections: list[dict], claim_id: str) -> dict | None:
    """The standing section that holds a row, or None."""
    return next((s for s in sections if claim_id in s["rows"]), None)


def write_refusal(state: dict, events: list[dict], ev: dict) -> str | None:
    """Why a section, its removal or its return may not be written against the page as it stands now, or None.
    Decided at the write (invariant 9): a row another section took meanwhile refuses it."""
    sections = state.get("sections") or []
    claims = {c["id"]: c for c in state.get("claims") or []}
    ref_of = {c["id"]: c.get("ref") or c["id"] for c in claims.values()}
    if (state.get("page") or {}).get("kind") == "tutor":
        return "a tutor page's sections are its syllabus's"
    if ev["type"] == "section":
        replaces = ev.get("replaces")
        if replaces and not any(s["id"] == replaces for s in sections):
            return "the section it writes again no longer stands; write a new one"
        for part in ev["body"]:
            cid = part.get("row")
            if cid is None:
                continue
            c = claims.get(cid)
            if c is None:
                return f"{cid} is not a row on this page"
            if (c.get("kind") or "claim") in NOT_PLACED:
                return f"{ref_of[cid]} is a {c.get('kind')}: a note stands after the row it is about, and a section holds no {c.get('kind')}"
            held = holder(sections, cid)
            if held and held["id"] != replaces:
                return (f"{ref_of[cid]} is in {held['ref']} ({held['title']}) already; a row stands in one section: "
                        f"write {held['ref']} again with it, or leave it out")
        return None
    sid = ev.get("sectionId")
    if ev["type"] == "forget":
        return None if any(s["id"] == sid for s in sections) else "no such section stands on this page"
    # unforget: the section comes back only if none of its rows has been placed in another section since
    e = next((x for x in events if x.get("type") == "section" and x.get("id") == sid), None)
    if e is None or sid not in _removed(events):
        return "no such removed section on this page"
    for part in e.get("body") or []:
        held = holder(sections, part.get("row") or "")
        if held:
            return f"{ref_of.get(part['row'], 'a row')} of it is in {held['ref']} ({held['title']}) now; remove that section first"
    return None
