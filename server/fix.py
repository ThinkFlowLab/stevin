"""Fix on a tutor page (R-265, doc/spec/5-agents/tutor.md). Pure.

- **The problems.** A tutor page's teaching material is suspect when a row of the tutor's carries the warning sign
  (`suspect`: the Critic refused its statement, or its proof did not close, server/marks.py), when a derived result
  rests on a definition that is gone or read anew since (`outdated`), or when two definitions give one name two
  meanings (a clash, server/review.py). An answered exercise outdated is no problem of the material: the learner
  answers it again.
- **The banner.** While there are problems and no Fix runs, the page shows one banner with Fix; on a tutor page it
  takes the place of the Revise banner.
- **Fix** is a `fix` event of the mathematician's (`action: "start"`): it gives the Chair the goal of making the
  material consistent, in rounds (agents/fix.py), and accepts what the Chair changes in advance: a `forget` the Chair
  proposes in a round's reply is written by the server at once. It ends with a `fix` event of the driver's
  (`action: "end"`), when no problem is left, when the rounds are used up, or when the Chair started nothing.
- **The models.** `modelsChanged`: a `setting` written since the newest problem's evidence. Fix on the same models
  is allowed; the banner asks once."""

from __future__ import annotations

ROUNDS = 3              # Chair turns of one Fix; each round's re-checks end before the next round starts
ACTIONS = ("start", "end")
ENDS = ("done", "rounds", "idle", "stopped")
MODEL_KEYS = ("model", "critic_model", "prover_model")      # the page's models (server/store.SETTINGS)


def validate(ev: dict) -> str | None:
    if ev.get("type") != "fix":
        return None
    if ev.get("action") not in ACTIONS:
        return f"a fix's action is one of {ACTIONS}"
    if ev["action"] == "end" and ev.get("reason") not in ENDS:
        return f"a fix's end says why: one of {ENDS}"
    return None


def problems(claims: list[dict], pending: dict | None, events: list[dict] = ()) -> dict:
    """{rows: [{ref, claimId, why}], clashes: [names]} of the page now; `why` the row's small print, and the Critic's
    reason when its newest reading of the row refused it."""
    refusals: dict[str, str] = {}
    for e in events:
        if e.get("type") == "check" and e.get("stage") in ("statement", "definition") and e.get("claimId"):
            refusals[e["claimId"]] = str(e.get("why") or "") if e.get("agree") is False else ""
    rows = []
    for c in claims:
        if c.get("suspect"):
            why = c.get("smallPrint") or ""
            rows.append({"ref": c.get("ref"), "claimId": c["id"], "why": f"{why} The Critic: {refusals[c['id']]}" if refusals.get(c["id"]) else why})
        elif c.get("outdated") and c.get("readStatementId"):     # an answered exercise outdated is the learner's to answer again
            rows.append({"ref": c.get("ref"), "claimId": c["id"], "why": c.get("smallPrint") or ""})
    return {"rows": rows, "clashes": list((pending or {}).get("names") or [])}


def any_problem(p: dict) -> bool:
    return bool(p["rows"] or p["clashes"])


def _seq(e: dict) -> int:
    return int(e.get("seq") or 0)


def fold(events: list[dict], claims: list[dict], pending: dict | None, tutoring: bool) -> dict | None:
    """The page's Fix: {problems, active, rounds, last, modelsChanged}, or None on a page that is not a tutor's.
    `active` the running Fix's start event, `rounds` the Chair's replies in it, `last` the newest ended one's end."""
    if not tutoring:
        return None
    fixes = [e for e in events if e.get("type") == "fix"]
    starts = [e for e in fixes if e.get("action") == "start"]
    active = None
    if starts and not any(e.get("action") == "end" and e.get("fixId") == starts[-1]["id"] for e in fixes):
        active = starts[-1]
    rounds = sum(1 for e in events if e.get("type") == "chair" and active and e.get("fix") == active["id"] and not e.get("cancelled"))
    ends = [e for e in fixes if e.get("action") == "end"]
    p = problems(claims, pending, events)
    # the newest event that made a problem: a row's evidence, or the definition that clashes; a setting after it
    # means the models changed since
    ids = {v for c in claims if c["id"] in {r["claimId"] for r in p["rows"]} for v in (c.get("evidence") or {}).values() if isinstance(v, str)}
    born = max([_seq(e) for e in events if e.get("id") in ids] + [int((pending or {}).get("born") or 0)], default=0)
    changed = any(e.get("type") == "setting" and e.get("key") in MODEL_KEYS and _seq(e) > born for e in events) if born else True
    return {"problems": p, "active": {k: active.get(k) for k in ("id", "seq", "ts")} if active else None, "rounds": rounds,
            "maxRounds": ROUNDS, "last": {k: ends[-1].get(k) for k in ("id", "fixId", "reason", "summary", "seq")} if ends else None,
            "modelsChanged": changed}


def start_refusal(state: dict, ev: dict) -> str | None:
    """Why the mathematician's Fix is refused: not a tutor page, nothing to fix, or a Fix already running."""
    if ev.get("type") != "fix":
        return None
    if ev.get("action") != "start":
        return "only the agents end a Fix"
    f = state.get("fix")
    if f is None:
        return "Fix is for a tutor page"
    if f["active"]:
        return "a Fix is already running"
    if not any_problem(f["problems"]):
        return "nothing to fix: no row carries a warning and no definitions diverge"
    return None


def applied_forgets(state: dict, reply: dict) -> list[dict]:
    """The `forget` events a Fix round's reply makes, accepted in advance by the Fix tap: one per forget proposal on a
    live row, in the reply's order. The server writes them with its own id, time and seq."""
    f = state.get("fix") or {}
    if reply.get("type") != "chair" or not f.get("active") or reply.get("fix") != f["active"]["id"]:
        return []
    by_ref = {c.get("ref"): c for c in state.get("claims") or []}
    out = []
    for p in reply.get("proposals") or []:
        if p.get("kind") != "forget":
            continue
        row = by_ref.get(p.get("row"))
        if row is None:
            continue
        out.append({"type": "forget", "author": "server", "claimId": row["id"], "via": "chair", "chairId": reply.get("id"),
                    "proposal": p.get("id"), "fix": f["active"]["id"]})
    return out


def summary(events: list[dict], start: dict, state: dict) -> str:
    """What a Fix changed and what is still wrong, in plain words, from the records since its start."""
    after = [e for e in events if _seq(e) > _seq(start)]
    refs = {}
    for c in state.get("claims") or []:
        refs[c["id"]] = c.get("ref")
    gone_refs = {e.get("claimId"): e for e in after if e.get("type") == "forget"}
    # a forgotten row keeps its ref in the forget's proposal ("row") or in an earlier fold; written rows by their claim
    forgotten = [str(next((p.get("row") for ch in after if ch.get("type") == "chair" and ch.get("id") == e.get("chairId")
                           for p in ch.get("proposals") or [] if p.get("id") == e.get("proposal")), None) or e.get("claimId"))
                 for e in gone_refs.values()]
    written = [refs[e["id"]] for e in after if e.get("type") == "claim" and e.get("id") in refs and refs[e["id"]]]
    proved = [c.get("ref") for c in state.get("claims") or [] if "proved" in (c.get("marks") or [])
              and any(e.get("type") == "certificate" and e.get("claimId") == c["id"] for e in after)]
    p = (state.get("fix") or {}).get("problems") or problems(state.get("claims") or [], state.get("pending"), events)
    parts = []
    if forgotten:
        parts.append(f"Forgotten: {', '.join(forgotten)}.")
    if written:
        parts.append(f"Written: {', '.join(written)}.")
    if proved:
        parts.append(f"Proved: {', '.join(proved)}.")
    left = [r["ref"] for r in p["rows"]]
    if left or p["clashes"]:
        what = []
        if left:
            what.append(f"{', '.join(left)} still carr{'ies' if len(left) == 1 else 'y'} a warning")
        if p["clashes"]:
            what.append(f"{', '.join(f'`{n}`' for n in p['clashes'])} still {'has' if len(p['clashes']) == 1 else 'have'} two definitions")
        parts.append("Still wrong: " + "; ".join(what) + ".")
    else:
        parts.append("No problem is left.")
    return " ".join(parts) if parts else "Nothing was changed."
