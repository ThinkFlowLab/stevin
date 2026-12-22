"""The page's history in git's words (R-156 to R-159). Pure.

Nothing is copied: every event is in the page's append-only log already, and the history is events on top of it.
- **commit** `{branch, upTo, by, auto?, reason?}`: a state of the page, fixed for good. Its state is the branch's events
  folded up to `upTo`, the seq it fixes; the server sets `upTo` (the log's last seq when it is written), so a commit is
  there for nothing. A tap on Commit writes one at any time; the server writes one, `auto`, at the first clash of a
  change of meaning, fixing the seq before the clashing row's Formalise request.
- **tag** `{commitId, phrase, text?, removed?}`: an optional name for a commit, a short phrase and a paragraph. A tag may be
  changed or removed later: each is a new event, the newest stands, the log keeps every one.
- **branch** `{name, fromCommit}`: a line of commits with a working copy of its own; every event after it that belongs to
  it carries `branch` (an event without one is `main`'s). A branch's events are its parent's up to the fork, then its own.
- **reset** `{branch, toCommit}`: the branch's working copy back to an earlier commit; every event of the branch after
  that commit is discarded, kept in the log and marked so, as git's reflog keeps what a reset dropped.

Page-level events (papers, settings, the page's kind, reports) are on every branch."""

from __future__ import annotations

MAIN = "main"
PHRASE_MAX = 80
TEXT_MAX = 600
NAME_MAX = 60
# what belongs to the page, not to a branch: a paper attached on one branch is on all (finding 24)
PAGE_LEVEL = ("paper", "paperState", "source", "sourceState", "sourceReview", "reviewState", "setting", "page", "report", "tag", "branch", "commit", "reset")


def branch_of(ev: dict, resolved: dict[str, str] | None = None) -> str:
    """An event's branch: the one it carries, else (with `resolved`, from `resolve`) the branch of what it refers to: the
    row of its `claimId`, its lasso or recognition, its first stroke. The server's own events (a `search ready`, a
    recognition, a row it writes on ink) so belong where their cause does, without each naming it."""
    if ev.get("branch"):
        return ev["branch"]
    if resolved:
        for k in ("claimId", "lassoId", "recognitionId", "figureId", "questionId"):
            v = ev.get(k)
            if isinstance(v, str) and v in resolved:
                return resolved[v]
        ids = ev.get("strokeIds")
        if isinstance(ids, list) and ids and ids[0] in resolved:
            return resolved[ids[0]]
    return MAIN


def resolve(events: list[dict]) -> dict[str, str]:
    """{event id: its branch} for every event, in log order: what refers to an earlier event takes its branch. A typed
    text's strokes (`<text id>.<i>`) and a figure's take the text's or figure's."""
    out: dict[str, str] = {}
    for e in events:
        if not e.get("id") or e.get("type") in PAGE_LEVEL:
            continue
        b = branch_of(e, out)
        out[e["id"]] = b
        if e.get("type") in ("text", "figure"):
            for i in range(len(e.get("strokes") or [])):
                out[f"{e['id']}.{i}"] = b
    return out


def validate(ev: dict) -> str | None:
    t = ev.get("type")
    if t == "commit":
        if ev.get("branch") is not None and not _name(ev["branch"]):
            return f"a commit's branch is a name of at most {NAME_MAX} characters"
        if not isinstance(ev.get("upTo"), int) or ev["upTo"] < 0:
            return "a commit fixes the log up to a seq (upTo), which the server sets"
        if ev.get("auto") is not None and ev["auto"] is not True:
            return "auto is true or absent"
        if ev.get("reason") is not None and not (isinstance(ev["reason"], str) and len(ev["reason"]) <= 300):
            return "a commit's reason is a short sentence"
    elif t == "tag":
        if not isinstance(ev.get("commitId"), str):
            return "a tag names its commit (commitId)"
        if ev.get("removed") is True:
            return None
        if not (isinstance(ev.get("phrase"), str) and ev["phrase"].strip() and len(ev["phrase"]) <= PHRASE_MAX):
            return f"a tag is a short phrase of at most {PHRASE_MAX} characters"
        if ev.get("text") is not None and not (isinstance(ev["text"], str) and len(ev["text"]) <= TEXT_MAX):
            return f"a tag's paragraph is at most {TEXT_MAX} characters"
    elif t == "branch":
        if not _name(ev.get("name")):
            return f"a branch needs a name of at most {NAME_MAX} characters"
        if not isinstance(ev.get("fromCommit"), str):
            return "a branch starts from a commit (fromCommit)"
    elif t == "reset":
        if not isinstance(ev.get("toCommit"), str):
            return "a reset goes back to a commit (toCommit)"
        if ev.get("branch") is not None and not _name(ev["branch"]):
            return "a reset names its branch"
    return None


def _name(v) -> bool:
    return isinstance(v, str) and 0 < len(v.strip()) <= NAME_MAX and "\n" not in v


def commits(events: list[dict]) -> list[dict]:
    return [e for e in events if e.get("type") == "commit"]


def tags(events: list[dict]) -> dict[str, dict | None]:
    """The tag that stands on each commit: the newest tag event, None when the newest removed it."""
    out: dict[str, dict | None] = {}
    for e in events:
        if e.get("type") == "tag":
            out[e["commitId"]] = None if e.get("removed") else {"phrase": e["phrase"], "text": e.get("text") or "", "ts": e.get("ts"),
                                                                "id": e["id"]}
    return out


def branches(events: list[dict]) -> dict[str, dict]:
    """{name: {name, fromCommit, forkAt, parent, id, ts}}, `main` first (its fork at the start)."""
    by_id = {c["id"]: c for c in commits(events)}
    out = {MAIN: {"name": MAIN, "fromCommit": None, "forkAt": None, "parent": None, "id": None, "ts": None}}
    for e in events:
        if e.get("type") == "branch" and e["name"] not in out:
            c = by_id.get(e["fromCommit"])
            if c is None:
                continue
            out[e["name"]] = {"name": e["name"], "fromCommit": e["fromCommit"], "forkAt": int(c["upTo"]),
                              "parent": branch_of(c), "id": e["id"], "ts": e.get("ts"), "seq": e.get("seq")}
    return out


def discarded(events: list[dict], upto: int | None = None) -> set[str]:
    """Ids of the events a reset discarded: on its branch, after the commit it went back to, before the reset itself.
    With `upto`, only the resets logged by then: a commit's state never changes, whatever a later reset drops."""
    by_id = {c["id"]: c for c in commits(events)}
    out: set[str] = set()
    res: dict[str, str] | None = None
    for r in (e for e in events if e.get("type") == "reset" and (upto is None or int(e.get("seq") or 0) <= upto)):
        c = by_id.get(r.get("toCommit"))
        if c is None:
            continue
        b = r.get("branch") or MAIN
        lo, hi = int(c["upTo"]), int(r.get("seq") or 0)
        res = resolve(events) if res is None else res
        for e in events:
            s = int(e.get("seq") or 0)
            if lo < s < hi and branch_of(e, res) == b and e.get("type") not in PAGE_LEVEL and e.get("id"):
                out.add(e["id"])
    return out


def visible(events: list[dict], branch: str = MAIN, upto: int | None = None) -> list[dict]:
    """The events a branch's state folds: its parent's up to the fork (recursively), then its own, without what a reset
    discarded and, with `upto`, only up to that seq. Page-level events count on every branch."""
    bs = branches(events)
    gone = discarded(events, upto)
    chain: list[tuple[str, int | None]] = []          # (branch, the seq its events go up to)
    b, limit = branch, upto
    seen = set()
    while b is not None and b in bs and b not in seen:
        seen.add(b)
        chain.append((b, limit))
        fork = bs[b]["forkAt"]
        limit = fork if limit is None else (min(limit, fork) if fork is not None else limit)
        b = bs[b]["parent"]
    allowed = dict(chain)
    res = resolve(events) if len(bs) > 1 else None
    # what a branch inherited is its own from the fork on: a later reset of the parent takes nothing from it
    at_fork = {lim: discarded(events, lim) for b_, lim in chain if b_ != branch and lim is not None}

    def keep(e: dict) -> bool:
        s = int(e.get("seq") or 0)
        if upto is not None and s > upto:
            return False
        if e.get("type") in PAGE_LEVEL:
            return e.get("id") not in gone
        mine = branch_of(e, res)
        if mine not in allowed:
            return False
        lim = allowed[mine]
        if e.get("id") in (at_fork[lim] if mine != branch and lim in at_fork else gone):
            return False
        return lim is None or s <= lim
    return [e for e in events if keep(e)]


def fold(events: list[dict], branch: str = MAIN) -> dict:
    """The history as the page shows it: the branches, and on each its commits with tag, date and time, newest first;
    which branch this state is of."""
    tg = tags(events)
    bs = branches(events)
    by_id = {c["id"]: c for c in commits(events)}
    resets = [(r, by_id.get(r.get("toCommit"))) for r in events if r.get("type") == "reset"]
    # a commit a later reset of its branch went back past: in the history still, as git's reflog keeps it, and said so
    gone = {c["id"] for c in by_id.values() for r, to in resets
            if to is not None and (r.get("branch") or MAIN) == branch_of(c) and int(r.get("seq") or 0) > int(c.get("seq") or 0)
            and int(to["upTo"]) < int(c["upTo"])}
    out = []
    for name, b in bs.items():
        cs = [c for c in commits(events) if branch_of(c) == name]
        out.append({"name": name, "fromCommit": b["fromCommit"], "parent": b["parent"], "ts": b["ts"],
                    "commits": [{"id": c["id"], "upTo": c["upTo"], "ts": c.get("ts"), "by": c.get("by") or c.get("author"),
                                 **({"auto": True, "reason": c.get("reason")} if c.get("auto") else {}),
                                 **({"discarded": True} if c["id"] in gone else {}),
                                 "tag": tg.get(c["id"])} for c in reversed(cs)]})
    resets = [{"id": r["id"], "toCommit": r.get("toCommit"), "branch": r.get("branch") or MAIN, "seq": r.get("seq"), "ts": r.get("ts")}
              for r in events if r.get("type") == "reset"]
    return {"branch": branch, "branches": out, **({"resets": resets} if resets else {})}


def commit_of(events: list[dict], commit_id: str) -> dict | None:
    return next((c for c in commits(events) if c["id"] == commit_id), None)


def dropped_by_reset(events: list[dict], branch: str, to_commit: str) -> dict:
    """What a reset to `to_commit` would drop on `branch`, said before it goes ahead: rows, strokes and marks."""
    c = commit_of(events, to_commit)
    if c is None:
        return {"rows": 0, "strokes": 0, "results": {}}
    res = resolve(events)
    after = [e for e in visible(events, branch) if int(e.get("seq") or 0) > int(c["upTo"]) and e.get("type") not in PAGE_LEVEL
             and branch_of(e, res) == branch]
    rows = [e for e in after if e.get("type") == "claim"]
    strokes = [e for e in after if e.get("type") in ("stroke", "text")]
    results: dict[str, int] = {}          # not "marks": no event may carry a mark's key (store.MARK_KEYS)
    for e in after:
        if e.get("type") == "certificate" and e.get("accepted"):
            results["proved or refuted"] = results.get("proved or refuted", 0) + 1
        if e.get("type") == "citation" and e.get("verified"):
            results["known"] = results.get("known", 0) + 1
    return {"rows": len(rows), "strokes": len(strokes), "results": results, "events": len(after)}


def drops_line(d: dict) -> str:
    """"drops 2 rows, 140 strokes and 1 proved or refuted mark"."""
    parts = [f"{d['rows']} row{'s' * (d['rows'] != 1)}", f"{d['strokes']} stroke{'s' * (d['strokes'] != 1)}"]
    parts += [f"{n} {k} mark{'s' * (n != 1)}" for k, n in d.get("results", {}).items()]
    return "drops " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0])
