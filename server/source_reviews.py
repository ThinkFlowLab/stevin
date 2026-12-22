"""A review of a Lean source (R-290): asked by the mathematician's tap on the Chair's proposal, done by the page's driver
(agents/source_review.py). Here only its events, their checks and the page's view of them; pure, no I/O.

`sourceReview` (the tap): {id sr-…, sourceId, path, theorem, against?}, copied by the server from the proposal.
`reviewState` (the driver): {reviewId, state, …}: `running`, then `checked` (a single file the prover assembled compiled
on the kernel), `handoff` (off the simple path, with its reason and the brief for the mathematician's coding agent) or
`failed` (the workspace's own failure: a restart, the kernel or the model service)."""

from __future__ import annotations

import re

from server import page_sources

ID = re.compile(r"^sr-[a-z0-9-]{1,60}$")
STATES = ("running", "checked", "handoff", "failed")
REASONS = ("package", "lean3", "import", "lines", "file", "ceiling", "restart", "kernel", "model", "stopped")
PATH_MAX = 1000
THEOREM_MAX = 300
AGAINST_MAX = 4000
MERGED = ("state", "reason", "error", "files", "lines", "turns", "cost", "compiled", "sorry", "axioms", "sameStatement",
          "verdict", "toolchain", "ours")


def _str(v, most: int) -> bool:
    return isinstance(v, str) and len(v) <= most


def validate_review(ev: dict) -> str | None:
    if not (isinstance(ev.get("id"), str) and ID.match(ev["id"])):
        return "a review's id is sr- and a few lowercase letters, digits or hyphens"
    if not (isinstance(ev.get("sourceId"), str) and page_sources.ID.match(ev["sourceId"])):
        return "a review names the source it reads, sourceId"
    if not (_str(ev.get("path"), PATH_MAX) and ev["path"].strip()):
        return f"a review names the file of the source the theorem is in, at most {PATH_MAX} characters"
    if not (_str(ev.get("theorem"), THEOREM_MAX) and ev["theorem"].strip() and not any(c.isspace() for c in ev["theorem"])):
        return f"a review names the theorem, a Lean name of at most {THEOREM_MAX} characters"
    if ev.get("against") is not None and not _str(ev["against"], AGAINST_MAX):
        return f"a review's against is the statement as a paper of the page gives it, at most {AGAINST_MAX} characters"
    return None


def validate_state(ev: dict) -> str | None:
    if not (isinstance(ev.get("reviewId"), str) and ID.match(ev["reviewId"])):
        return "reviewState needs the reviewId of a review"
    if ev.get("state") not in STATES:
        return f"a review's state is one of {STATES}"
    if ev.get("reason") is not None and ev["reason"] not in REASONS:
        return f"a review's reason is one of {REASONS}"
    if ev.get("error") is not None and not (_str(ev["error"], 1200) and ev["error"].strip()):
        return "reviewState error is a sentence of at most 1200 characters"
    for k in ("files", "lines", "turns"):
        if ev.get(k) is not None and not (isinstance(ev[k], int) and not isinstance(ev[k], bool) and ev[k] >= 0):
            return f"reviewState {k} is a count"
    if ev.get("cost") is not None and not (isinstance(ev["cost"], (int, float)) and not isinstance(ev["cost"], bool) and ev["cost"] >= 0):
        return "reviewState cost is dollars"
    for k in ("compiled", "sorry", "sameStatement"):
        if ev.get(k) is not None and not isinstance(ev[k], bool):
            return f"reviewState {k} is true or false"
    if ev.get("axioms") is not None and not (isinstance(ev["axioms"], list) and len(ev["axioms"]) <= 50
                                             and all(_str(a, 300) for a in ev["axioms"])):
        return "reviewState axioms are the names of at most 50 axioms"
    for k in ("verdict", "toolchain", "ours"):
        if ev.get(k) is not None and not _str(ev[k], 200):
            return f"reviewState {k} is at most 200 characters"
    return None


def fold(events: list[dict]) -> list[dict]:
    """The page's reviews in the order asked, each with the source it reads and how it went."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "sourceReview" and e.get("id") not in out:
            out[e["id"]] = {"id": e["id"], "ref": f"rv{len(out) + 1}", "sourceId": e.get("sourceId"), "path": e.get("path"),
                            "theorem": e.get("theorem"), **({"against": e["against"]} if e.get("against") else {}),
                            "askedBy": e.get("author"), "via": e.get("via"), "chairId": e.get("chairId"), "t0": e.get("t0"),
                            "state": "queued"}
        elif e.get("type") == "reviewState" and e.get("reviewId") in out:
            out[e["reviewId"]].update({k: e[k] for k in MERGED if k in e})
            out[e["reviewId"]]["updated"] = e.get("t0")
    return list(out.values())


def proposal_ok(p: dict) -> bool:
    """A review proposal on a Chair reply: the source, the file and the theorem the tap reviews."""
    return (isinstance(p.get("sourceId"), str) and bool(page_sources.ID.match(p["sourceId"]))
            and _str(p.get("path"), PATH_MAX) and bool(p["path"].strip())
            and _str(p.get("theorem"), THEOREM_MAX) and bool(p["theorem"].strip())
            and (p.get("against") is None or _str(p["against"], AGAINST_MAX)))
