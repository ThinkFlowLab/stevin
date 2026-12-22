"""An editing note's section (R-282, `doc/spec/2-page/rows-and-margin.md`): a note of the mathematician's that says how
the margin's rows are to be arranged is acted on at once, as a question is answered at once. The Chair writes the
section in one call (`prompts.SECTION_FROM_NOTE`): a title, the rows by identifier and its sentences between them; the
server decides at the write whether a row is held by another section (`server/sections.write_refusal`), and a note it
cannot apply is flagged with the reason, once. The section stands on the note until the note is changed or forgotten.
"""

from __future__ import annotations

import re

from agents.bus import new_id
from agents.prompts import SECTION_FROM_NOTE
from agents.schemas import extract_json
from server.refs import refs_in


def page_lines(state: dict, note: dict) -> str:
    """What the call is given: the note, the rows in the margin's order with their kinds and first words, and the
    sections that stand, with the rows each holds. Nothing else of the page."""
    claims = [c for c in state.get("claims") or [] if c.get("ref") and c["id"] != note["id"] and (c.get("kind") or "claim") != "note"]
    by_id = {c["id"]: c.get("ref") for c in state.get("claims") or []}
    rows = "\n".join(f"- {c['ref']} ({c.get('kind') or 'claim'}): {' '.join((c.get('prose') or '').split())[:160]}" for c in claims)
    secs = "\n".join(f"- {s['ref']} \"{s['title']}\": {', '.join(by_id.get(r, '?') for r in s['rows'])}" for s in state.get("sections") or [])
    return (f"The editing note {note.get('ref')}: {note.get('prose')}\n\nThe rows of the page, in the margin's order:\n{rows or '(none)'}"
            f"\n\nThe sections that stand:\n{secs or '(none)'}\n\nReply with the JSON.")


def parts_of(d: dict, by_ref: dict[str, dict]) -> tuple[list[dict], str | None]:
    """The section's body from the model's parts, rows by id; or the reason it cannot be written. A part with a
    sentence and a row is the sentence, then the row; a row of another page or none is the reason."""
    body = []
    for part in d.get("parts") or []:
        if isinstance(part, str):
            part = {"row": part} if part.strip().lower() in by_ref else {"text": part}
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("text"), str) and part["text"].strip():
            body.append({"text": part["text"].strip()})
        if isinstance(part.get("row"), str) and part["row"].strip():
            c = by_ref.get(part["row"].strip().lower())
            if c is None:
                return [], f"it names {part['row']}, which is not a row of this page"
            body.append({"row": c["id"]})
    if not any("row" in p for p in body):
        return [], "it names no row of this page"
    return body, None


def missing_rows(state: dict, note: dict) -> str | None:
    """Why a note that names a row of this page no longer on it cannot be applied as written, or None."""
    on_page = {c.get("ref") for c in state.get("claims") or []}
    named = [*refs_in(note.get("prose") or ""), *(x for x in note.get("about") or [] if isinstance(x, str) and "/" not in x)]
    gone = [x for x in dict.fromkeys(named) if x not in on_page]
    if not gone:
        return None
    return (f"it names {', '.join(gone)}, which {'is not a row' if len(gone) == 1 else 'are not rows'} of this page; "
            f"write the note again without {'it' if len(gone) == 1 else 'them'}, or lasso the ink of {'that row' if len(gone) == 1 else 'those rows'} first")


def for_the_note(why: str, note: dict | None = None) -> str:
    """The server's refusal said to the mathematician, who reads it on the note: what to do is theirs, not the Chair's.
    A note that names the very section holding the row (by its identifier or its title) is told how that section
    changes, not to remove it."""
    m = re.match(r"(\S+) is in (s\d+) \((.*)\) already;", why)
    if m:
        row, sec, title = m.groups()
        prose = (note or {}).get("prose") or ""
        if re.search(rf"(?<![A-Za-z0-9]){sec}(?![0-9])", prose) or (title and title.lower() in prose.lower()):
            return (f"this note names {sec} ({title}), which holds {row} already: a second note does not change a section; "
                    f"edit the note {sec} was written from, or ask the Chair to write {sec} again")
        return f"{row} is in {sec} ({title}) already, and a row stands in one section: remove {sec} first, or leave {row} out of this note"
    return why


async def write_section(ctx: dict, note: dict) -> str:
    """One editing note's section, written and stored, or the note flagged with why it was not applied. Ends in a
    `section` event either way, so that the note is judged once."""
    bus, log = ctx["bus"], ctx.get("log", print)
    await bus.append({"type": "progress", "id": new_id("pg"), "claimId": note["id"], "author": "chair", "agent": "Chair",
                      "lane": "section", "text": "writing the section this note asks for", "done": False})
    state = await bus.state()
    base = {"type": "section", "author": "chair", "notes": [note["id"]]}
    if (why := missing_rows(state, note)):       # said, never dropped in silence, and no call spent on it
        return await flag(bus, base, note, why, log)
    r = await ctx["llm_for"]("chair").chat([{"role": "system", "content": SECTION_FROM_NOTE},
                                            {"role": "user", "content": page_lines(state, note)}], tag="chair.section", temperature=0.2)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict):
        why = f"the Chair wrote no section ({r.get('error') or 'no reply of the required shape'}); forget the note and write it again"
    elif d.get("cannot"):
        why = str(d["cannot"]).strip()
    else:
        by_ref = {c["ref"]: c for c in state.get("claims") or [] if c.get("ref")}
        body, why = parts_of(d, by_ref)
        title = str(d.get("title") or "").strip()
        if why is None and not title:
            why = "the Chair wrote no title"
        if why is None:
            try:
                ev = await bus.append({**base, "id": new_id("sec"), "title": title, "body": body})
            except RuntimeError as e:            # decided at the write: a row another section holds (invariant 9)
                why = for_the_note(str(e).split(": ", 1)[-1], note)
            else:
                made = next((s for s in (await bus.state()).get("sections") or [] if s["id"] == ev.get("id")), None)
                log(f"{note.get('ref')}: section {made['ref'] if made else '?'} written, {sum('row' in p for p in body)} rows")
                return f"section {made['ref'] if made else 'written'}"
    return await flag(bus, base, note, why, log)


async def flag(bus, base: dict, note: dict, why: str, log) -> str:
    """The note flagged with why it was not applied: a `section` event with `refused`, once."""
    try:
        await bus.append({**base, "id": new_id("sec"), "refused": why})
    except RuntimeError as e:                    # the note forgotten while the Chair wrote: nothing to flag; brought back,
        log(f"{note.get('ref')}: {e}")           # it waits again and the next scan takes it up
        return f"not written: {str(e).split(': ', 1)[-1]}"
    log(f"{note.get('ref')}: not applied: {why}")
    return f"not applied: {why}"
