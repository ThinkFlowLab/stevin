"""A page's history as the Chair reads it (doc/spec/5-agents/chair.md): one line per event that
says something, rows named by their identifier, forgotten rows kept and marked forgotten, every `told` reduced to its
agent, verb, status, seconds and cost. Ink, views, timings and progress notes are left out, except a progress note that
records a failure. Over a cap, the oldest part is folded into one line per row.

Pure, standard library only: a function of the log, so that it can be tested on recorded pages and re-run after a rule
changes. One page of 3 613 events over three days gave a timeline of about 238 lines, about 6 500 tokens."""

from __future__ import annotations

import time
from collections import Counter, OrderedDict

from server.refs import refs_of

SKIP = {"stroke", "view", "timing", "erase", "restore", "move", "lasso", "recolour", "lemmas", "search", "output"}
CAP_CHARS = 40_000                     # about 10 000 tokens; a busy page of 3 600 events is 34 500


def _clip(s, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _when(ev: dict) -> str:
    ts = ev.get("ts") or ev.get("t0")
    return time.strftime("%m-%d %H:%M", time.localtime(ts / 1000)) if isinstance(ts, (int, float)) else "?"


def _section_refs(events: list[dict]) -> dict[str, str]:
    """Each section event's identifier as the margin shows it (s1, s2 …, numbered by first writing, R-279)."""
    from server.sections import _chains
    _, first = _chains(events)
    numbers: dict[str, int] = {}
    for root in first.values():
        numbers.setdefault(root, len(numbers) + 1)
    return {eid: f"s{numbers[root]}" for eid, root in first.items()}


def lines_of(events: list[dict]) -> list[tuple[int, str | None, str]]:
    """(seq, the row the line is about or None, the line), in log order."""
    refs = refs_of(events)
    forgotten = {e["claimId"]: e.get("seq") for e in events if e.get("type") == "forget" and e.get("claimId")}
    questions = {e["id"]: e for e in events if e.get("type") == "question"}
    ref = lambda cid: refs.get(cid) or ("the page" if not cid else "a row")
    sec_ref = _section_refs(events)
    out: list[tuple[int, str | None, str]] = []
    searches: dict[str, dict] = {}         # a row's last search, said once when its outcome changes
    for e in events:
        t, seq, cid = e.get("type"), e.get("seq") or 0, e.get("claimId")
        about = refs.get(cid) if cid else None
        line = None
        if t == "search" and cid:
            prev = searches.get(cid)
            searches[cid] = e
            if not prev or prev.get("status") != e.get("status"):
                line = f"{about} proof search {e.get('status') or ''}".strip()
        elif t in SKIP:
            continue
        elif t in ("text", "typeset"):
            line = f"typed: {_clip(e.get('source'), 200)}"
        elif t == "mask":
            line = "erased part of typed text"
        elif t == "recognition":
            line = (f"lasso read ({'typed, exact' if e.get('model') == 'typed' else e.get('model') or '?'}): {_clip(e.get('text') or e.get('description'), 200)}"
                    if not e.get("error") else f"lasso not read: {_clip(e.get('error'), 120)}")
        elif t == "claim":
            about = refs.get(e["id"])
            by = e.get("proposedBy") or e.get("author")
            line = f"{about} written, {e.get('kind') or 'claim'}, by {by}" + (f" ({e.get('model')})" if e.get("model") else "") + f": {_clip(e.get('prose'), 220)}"
            if e.get("about"):
                line += f" [about {', '.join(e['about'])}]"
            if e.get("from"):                    # a figure's row, drawn for another
                line += f" [for {ref(e['from'])}]"
            if e["id"] in forgotten:
                line += f" [forgotten at s{forgotten[e['id']]}]"
        elif t == "section":
            rows = [refs.get(p["row"], "a row") for p in e.get("body") or [] if isinstance(p, dict) and "row" in p]
            line = (f"section {sec_ref.get(e.get('id'), '?')} {'written again' if e.get('replaces') else 'written'} by {e.get('author')}: "
                    f"{_clip(e.get('title'), 80)}; rows {', '.join(rows)}")
        elif t == "forget" and e.get("sectionId"):
            line = f"section {sec_ref.get(e['sectionId'], '?')} removed, its rows kept"
        elif t == "unforget" and e.get("sectionId"):
            line = f"section {sec_ref.get(e['sectionId'], '?')} brought back"
        elif t == "unforget":
            line = f"brought {ref(cid)} back" if cid else "brought a lassoed region back"
        elif t == "forget":
            line = f"forgot {ref(cid)}" if cid else "forgot a lassoed region"
        elif t == "order":
            line = "rows reordered: " + " ".join(refs.get(r, "?") for r in e.get("rows") or [])
        elif t == "request":
            line = f"tap: {e.get('verb')} on {about}" + (f" (by {e['by']})" if e.get("by") else "")
        elif t == "cancel":
            line = f"tap again: stopped the {e.get('lane')} work on {about}"
        elif t == "question":
            line = f"question to the mathematician on {about or 'a lasso'}: {_clip(e.get('text'), 160)} · options: " + " | ".join(_clip(o, 60) for o in e.get("options") or [])
        elif t == "answer":
            q = questions.get(e.get("questionId")) or {}
            opts = q.get("options") or []
            ch = e.get("choice")
            line = f"answered: {_clip(opts[ch], 80) if isinstance(ch, int) and 0 <= ch < len(opts) else ch}"
            about = refs.get(q.get("claimId")) if q.get("claimId") else None
        elif t == "reply":
            line = (f"{about} {e.get('mode')} by {e.get('author')}, {e.get('outcome')}: {_clip(e.get('short'), 260)}"
                    + (f" [{len(e.get('steps') or [])} steps]" if e.get("steps") else "")
                    + (f" [finds at fault: {', '.join(e['blames'])}]" if e.get("blames") else "")
                    + (f" [{sum(1 for o in e.get('objections') or [] if o.get('status') == 'open')} objections open]"
                       if any(o.get("status") == "open" for o in e.get("objections") or []) else ""))
        elif t == "draft":
            line = (f"{about} {e.get('mode')} drafted by the Genius, not yet checked (round {e.get('round')}), {e.get('outcome')}: "
                    f"{_clip(e.get('short'), 260)}")
        elif t == "adopt":
            line = f"adopted {e.get('item')} of {about}'s reply"
        elif t == "statement":
            line = f"{about} Lean statement {e.get('theorem') or e.get('name') or ''}: {_clip(e.get('readback'), 200)}"
        elif t == "signature":
            line = f"{about} signed"
        elif t == "certificate":
            line = f"{about} certificate {'accepted' if e.get('accepted') else 'rejected'}" + ("" if e.get("accepted") else f": {_clip(e.get('reason') or e.get('why'), 100)}")
        elif t == "negation":
            line = f"{about} negation frozen for refutation"
        elif t == "breakdown":
            line = f"{about} breakdown by the Critic" + (" (incomplete)" if e.get("complete") is False else "")
        elif t == "citation":
            line = f"{about} passage {'verified' if e.get('verified') else 'not verified'}: {_clip(e.get('label') or e.get('paperId'), 80)}"
        elif t == "evidence":
            line = f"{about} program: {e.get('status')}: {_clip(e.get('text'), 160)}"
        elif t == "lookup":
            line = f"{about} lookup at {e.get('service')}: {_clip(e.get('query'), 60)}, {len(e.get('hits') or [])} hits"
        elif t == "reference":
            from corpus import reference
            line = f"{about} reference, step {e.get('step')}: {_clip(reference.folded(e)['line'], 160)}"
        elif t == "literature" and e.get("kind") == "research":     # a research task's end (agents/research.py)
            n = e.get("counts") or {}
            line = (f"{about} research: {e.get('verdict') or 'no report'}, {n.get('queries', 0)} queries ({n.get('refused', 0)} refused), "
                    f"{len(e.get('found') or [])} passage{'s' if len(e.get('found') or []) != 1 else ''} found"
                    + (f"; {_clip(e['note'], 100)}" if e.get("note") else "") + (f"; report: {_clip(e.get('report'), 300)}" if e.get("report") else ""))
        elif t == "literature":
            line = f"{about} literature: {_clip(e.get('summary') or e.get('status'), 120)}"
        elif t == "gap":
            line = f"{about} gap: {_clip(e.get('text') or e.get('reason'), 120)}"
        elif t == "agreement":
            line = f"{about} agreement check: {e.get('agree')}"
        elif t == "figure":
            line = f"figure for {about}: {_clip(e.get('caption'), 100)}"
        elif t == "setting":
            line = f"setting: {e.get('key')} = {_clip(e.get('value'), 60)}"
        elif t == "told":
            line = (f"job: {e.get('agent')} {e.get('verb')} on {about}: {_clip(e.get('status'), 60)}, {e.get('seconds')} s, ${e.get('cost')}"
                    + (f", given notes {', '.join(e['told']['notes'])}" if isinstance(e.get("told"), dict) and e["told"].get("notes") else ""))
        elif t == "forecast":
            # where a Prove of a plan will most likely end (doc/spec/4-proof/forecast.md): the Chair is told every verdict
            sign = {"cross": " [red cross]", "warn": " [warning sign]"}.get(e.get("sign") or "", "")
            ended = e.get("ended") or {}
            line = (f"forecast ({e.get('stage')}) of {about}'s plan{sign}: {_clip(e.get('line'), 200)}"
                    + (f"; ended {ended.get('band')} at ${ended.get('cost')}" if ended else ""))
        elif t == "progress":
            if not e.get("error"):
                continue
            line = f"failed: {e.get('agent')} on {about or 'a lasso'}: {_clip(e.get('error'), 140)}"
        else:
            line = f"{t}"
        out.append((seq, about, f"s{seq} {_when(e)} {line}"))
    return out


def timeline(events: list[dict], *, cap_chars: int = CAP_CHARS) -> str:
    """The page's history as text. Over `cap_chars`, the oldest lines are folded into one line per row, as many as it
    takes for the newest lines to fit in full."""
    rows = lines_of(events)
    total = sum(len(l) + 1 for _, _, l in rows)
    if total <= cap_chars:
        return "\n".join(l for _, _, l in rows)
    keep, size = [], 0
    for r in reversed(rows):
        if size + len(r[2]) + 1 > cap_chars * 0.8:
            break
        keep.append(r)
        size += len(r[2]) + 1
    keep.reverse()
    old = rows[: len(rows) - len(keep)]
    by_row: OrderedDict[str, Counter] = OrderedDict()
    for _, about, line in old:
        word = line.split(" ", 3)[3].split(":")[0].split(" ")
        by_row.setdefault(about or "the page", Counter())[" ".join(w for w in word[:2] if w != about)] += 1
    head = [f"earlier, s{old[0][0]} to s{old[-1][0]}, folded per row:"]
    head += [f"  {about}: " + ", ".join(f"{k} ×{n}" if n > 1 else k for k, n in c.most_common(8)) for about, c in by_row.items()]
    return "\n".join(head + [l for _, _, l in keep])
