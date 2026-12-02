"""What changed since an old text was written, in the rows it names (R-221).

A plan says "marked as an assumed step while `c4` is still open", and the Critic's objections on it "c4 is still open";
once c4 is proved, a prover told those texts as they were written declines to use c4, and a new Ideas is told the
objections as standing. An old text told to a model carries, for each row it names whose mark or signed statement
changed since, then and now.

Nothing is kept for it: the time of a text is its reply event's place in the page's log, the row's mark then is the
page folded up to there (`server.store.fold`, pure, the only source of a mark), its mark now the page as it stands.
"""

from __future__ import annotations

from server.refs import refs_in

_THEN: dict[tuple, dict[str, dict]] = {}      # (page, seq) -> {ref: row} of the page folded up to seq
_THEN_MAX = 64


def _by_ref(rows: list[dict]) -> dict[str, dict]:
    return {r["ref"]: r for r in rows if r.get("ref")}


def _mark(r: dict) -> str:
    return ", ".join(f"`{m}`" for m in r.get("marks") or ["open"])


def since_line(then: list[dict], now: list[dict], texts: list[str]) -> str:
    """For each row `texts` name (outside formulas) whose marks or signed statement differ between `then` and `now`, or
    that is gone: what it was and is. "" when none changed."""
    was, is_ = _by_ref(then), _by_ref(now)
    named: list[str] = []
    for t in texts:
        for r in refs_in(t or ""):
            if r not in named:
                named.append(r)
    out: list[str] = []
    stated: list[str] = []
    for ref in named:
        a, b = was.get(ref), is_.get(ref)
        if a is None:
            continue                                # not a row yet when this was written: nothing it said of it
        if b is None:
            out.append(f"{ref} was {_mark(a)} and has been removed from the page")
            continue
        if (a.get("marks") or ["open"]) == (b.get("marks") or ["open"]) and a.get("signedStatementId") == b.get("signedStatementId"):
            continue
        same_mark = (a.get("marks") or ["open"]) == (b.get("marks") or ["open"])
        line = (f"{ref} has a newly signed statement (still {_mark(b)})" if same_mark
                else f"{ref} was {_mark(a)} and is now {_mark(b)}"
                + (", on a newly signed statement" if a.get("signedStatementId") and b.get("signedStatementId")
                   and a.get("signedStatementId") != b.get("signedStatementId") else ""))
        theorem = (((b.get("record") or {}).get("statement") or {}).get("theorem"))
        if set(b.get("marks") or []) & {"proved", "refuted"} and theorem:
            line += f" (theorem `{theorem}`: a closed fact of the page you may use by name)"
            # its statement too: a prover's compile turns have no tools, and told only the name it wrote "I have no
            # verified signature for it"
            body = _statement(b)
            if body:
                stated.append(f"`{theorem}` ({ref}), as signed:\n```lean\n{body}\n```")
        out.append(line)
    if not out:
        return ""
    return "Since this was written: " + "; ".join(out) + "." + ("\n" + "\n".join(stated) if stated else "")


def _statement(row: dict) -> str:
    """A row's signed statement as Lean declares it, without the page's definitions above it (`page_lean.parse`)."""
    from agents import page_lean
    lean = (((row.get("record") or {}).get("statement") or {}).get("lean")) or ""
    try:
        return page_lean.parse(lean)["body"].strip() if lean else ""
    except Exception:  # noqa: BLE001  (an old statement Lean's reader cannot split: the name alone)
        return ""


def texts_of(view: dict) -> list[str]:
    """The words of an answer view a model is told: its short, its steps, the Critic's objections and suggestions."""
    out = [view.get("short") or ""]
    out += [s.get("text") or "" for s in view.get("steps") or [] if isinstance(s, dict)]
    out += [o.get("text") or "" for o in view.get("objections") or [] if isinstance(o, dict)]
    out += [x.get("text") or "" for x in view.get("suggestions") or [] if isinstance(x, dict)]
    return out


async def enrich(bus, rows: list[dict], *, now: list[dict] | None = None) -> int:
    """Set `since` on every answer view of `rows` (removed where nothing it names changed), against the page as it
    stands (`now`, by default the rows' own page state). How many views carry one."""
    from agents.context import answer_views
    from server.store import fold
    views = [v for r in rows if r for v in answer_views(r) if v.get("id") and v.get("steps")]
    if not views:
        return 0
    events = await bus.events()
    seq_of = {e.get("id"): int(e.get("seq") or 0) for e in events if e.get("type") == "reply"}
    if now is None:
        now = (await bus.state())["claims"]
    page = (getattr(bus, "board", None), getattr(bus, "page", None), getattr(bus, "branch", None))
    n = 0
    for v in views:
        seq = seq_of.get(v["id"])
        if not seq:
            v.pop("since", None)
            continue
        key = (page, seq)
        if key not in _THEN:
            if len(_THEN) >= _THEN_MAX:
                _THEN.pop(next(iter(_THEN)))
            _THEN[key] = _by_ref(fold([e for e in events if int(e.get("seq") or 0) <= seq], branch=page[2] or "main")["claims"])
        line = since_line(list(_THEN[key].values()), now, texts_of(v))
        if line:
            v["since"] = line
            n += 1
        else:
            v.pop("since", None)
    return n
