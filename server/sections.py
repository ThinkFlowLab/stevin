"""A page's sections (R-279 to R-282, `doc/spec/2-page/rows-and-margin.md`): a title, the rows it holds in their order and
the connecting prose between them, written by the Chair when the mathematician asks for it, never on its own: in its
conversation, or in an editing note, a note of the mathematician's that says how the rows are to be arranged.

A `section` event carries `title` and `body`, a list of parts in order, each `{"text": str}` (the Chair's prose) or
`{"row": claimId}` (a row of the page, set in by code with its own statement and mark, so that no model's words stand
in its place); `replaces` names the section event it writes again, `chairId` the Chair's reply that wrote it, `notes`
the editing notes it was written from. A section asked for in the conversation is removed by a `forget` that names it
(`sectionId`), and an `unforget` brings it back, as for a row. A section written from editing notes stands on them: it
stands while they do, and goes when one of them is forgotten or its ink changed (R-282). An editing note that would
take a row a standing section holds is not applied: a `section` event with `refused`, the reason, and no body, which
flags the note once, when it is read.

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
    notes = ev.get("notes")
    if notes is not None and not (isinstance(notes, list) and notes and all(isinstance(n, str) for n in notes)):
        return "notes lists the editing notes a section was written from"
    if ev.get("refused") is not None:
        if not isinstance(ev["refused"], str) or not ev["refused"].strip() or not notes or ev.get("body") is not None:
            return "a refused section names its editing notes and the reason, and holds no body"
        return None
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
    """The standing sections, in the order they were first written: {id, ref, title, body, rows, takenOut, notes?,
    chairId?, ts}. `id` is the section event in force (a forget names it), `ref` s1, s2 … numbered by first writing,
    `body` the parts whose rows are still on the page, `takenOut` the refs of rows of the section forgotten since it was
    written, `notes` the editing notes it stands on."""
    return fold_all(events, claims, refs)[0]


def _numbers(by_id: dict[str, dict], first: dict[str, str]) -> dict[str, int]:
    """Each section's number by first writing (s1, s2 …); a refused one is no section and takes none."""
    numbers: dict[str, int] = {}
    for eid, root in first.items():
        if not by_id[eid].get("refused"):
            numbers.setdefault(root, len(numbers) + 1)
    return numbers


def identifiers(events: list[dict]) -> dict[str, str]:
    """Each section event's identifier as the margin shows it, by the event's id."""
    by_id, first = _chains(events)
    numbers = _numbers(by_id, first)
    return {eid: f"s{numbers[root]}" for eid, root in first.items() if root in numbers}


def fold_all(events: list[dict], claims: list[dict], refs: dict[str, str] | None = None) -> tuple[list[dict], dict[str, dict]]:
    """The standing sections, and what became of each editing note a section event names: {"section": ref} when it
    stands on it, {"refused": reason} when it was not applied, {"shadowed": ref} when a section written later holds a
    row of its section (an undo brought the note back after its rows were placed again)."""
    refs = refs or {}
    by_id, first = _chains(events)
    removed = _removed(events)
    numbers = _numbers(by_id, first)
    live = {c["id"]: c for c in claims}
    # a section written again hides the one it replaces while it stands on its notes: an undo that brings the older
    # notes back and takes the newer away brings the older section back with them
    replaced = {e["replaces"] for e in by_id.values() if e.get("replaces") in by_id
                and all(n in live for n in e.get("notes") or [])}
    notes: dict[str, dict] = {}
    out = []
    for eid, e in by_id.items():
        if e.get("refused"):
            for n in e.get("notes") or []:
                notes[n] = {"refused": e["refused"]}
            continue
        if eid in replaced or eid in removed or not all(n in live for n in e.get("notes") or []):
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
                    **({"notes": list(e["notes"])} if e.get("notes") else {}), "ts": e.get("ts") or e.get("t0")})
    # one section per row: where two stand on a row, the later written keeps it (the write that decided it)
    held: set[str] = set()
    kept = []
    for s in reversed(out):
        if held & set(s["rows"]):
            later = next(k for k in kept if set(k["rows"]) & set(s["rows"]))
            for n in s.get("notes") or []:
                notes[n] = {"shadowed": later["ref"]}
            continue
        held |= set(s["rows"])
        kept.append(s)
        for n in s.get("notes") or []:
            notes[n] = {"section": s["ref"]}
    return kept[::-1], notes


def editing(events: list[dict], claims: list[dict], refs: dict[str, str] | None = None) -> dict[str, dict]:
    """What became of each editing note a section event names (`fold_all`)."""
    return fold_all(events, claims, refs)[1]


def _ink(events: list[dict], stroke_ids: list[str]) -> set[str]:
    """The ink a row stands on, and every typed text it was retyped from: a typed stroke `t-X.n` counts as its text
    `t-X` and each text that text replaced; handwriting counts as its strokes."""
    retyped = {e["id"]: e["replaces"] for e in events if e.get("type") == "text" and isinstance(e.get("replaces"), str)}
    out: set[str] = set()
    for sid in stroke_ids:
        tid = sid.rsplit(".", 1)[0] if sid.startswith("t-") and "." in sid else None
        if tid is None:
            out.add(sid)
            continue
        seen = 0
        while tid and tid not in out and seen < 1000:          # a chain of edits, each replacing the one before
            out.add(tid)
            tid, seen = retyped.get(tid), seen + 1
    return out


def predecessor(state: dict, events: list[dict], ev: dict) -> str | None:
    """The section a section written from editing notes continues, so that it keeps its identifier (R-282): the latest
    section written from notes that no longer stands, because its notes are gone, whose notes stood on the ink the new
    notes stand on or on a typed text that ink was retyped from. None for a new section."""
    claims = {e["id"]: e for e in events if e.get("type") == "claim"}
    live = {c["id"] for c in state.get("claims") or []}
    standing = {s["id"] for s in state.get("sections") or []}
    mine = _ink(events, [sid for n in ev.get("notes") or [] for sid in (claims.get(n) or {}).get("strokeIds") or []])
    for e in reversed(events):
        if e.get("type") != "section" or e.get("refused") or not e.get("notes") or e["id"] in standing or e["id"] == ev.get("id"):
            continue
        if any(n in live for n in e["notes"]):
            continue
        theirs = _ink(events, [sid for n in e["notes"] for sid in (claims.get(n) or {}).get("strokeIds") or []])
        if mine & theirs:
            return e["id"]
    return None


def settle(state: dict, events: list[dict], ev: dict) -> dict:
    """A section event as it is written: one written from editing notes continues the section it takes the place of."""
    if ev.get("type") == "section" and ev.get("notes") and not ev.get("refused") and not ev.get("replaces"):
        if (p := predecessor(state, events, ev)) is not None:
            return {**ev, "replaces": p}
    return ev


def retyped_note(events: list[dict], ev: dict) -> bool:
    """Whether a typed text (a typeset object, or a `text` event of the older glyph strokes) retypes the ink of an
    editing note that was not forgotten: the new text is then read at once (R-282). Read from the events, since the
    client erases the old ink before it sends the new text. A typeset object is one stroke, its id the event's."""
    old = ev.get("replaces") if ev.get("type") in ("text", "typeset") else None
    if not old:
        return False
    forgotten: set[str] = set()
    for e in events:
        if e.get("type") == "forget" and e.get("claimId"):
            forgotten.add(e["claimId"])
        elif e.get("type") == "unforget" and e.get("claimId"):
            forgotten.discard(e["claimId"])
    return any(e.get("type") == "claim" and e.get("kind") == "note" and e.get("editing") and e["id"] not in forgotten
               and any(sid.rsplit(".", 1)[0] == old for sid in e.get("strokeIds") or []) for e in events)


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
        for n in ev.get("notes") or []:
            c = claims.get(n)
            if c is None or c.get("kind") != "note" or not c.get("editing"):
                return f"{ref_of.get(n, n)} is not an editing note on this page"
        if ev.get("refused"):
            return None
        replaces = ev.get("replaces")
        if replaces and not any(s["id"] == replaces for s in sections) and replaces != predecessor(state, events, ev):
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
