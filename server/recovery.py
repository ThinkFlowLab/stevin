"""How to recover from a failure that left work undone, or why it cannot be: a warning says one or
the other. Shared by the agents, which write it on the closing note and on a node, and the fold, which says it for
records written before."""

from __future__ import annotations


# The button that runs a lane's work again when the verb is not known: the row's buttons are its verbs (client/margin.js)
AGAIN = {"formal": "prove", "genius": "ideas", "critic": "attack", "librarian": "literature", "research": "research", "exercise": "check"}


def recovery(f: dict | None, *, lane: str = "formal", verb: str | None = None, again: bool = False) -> tuple[str | None, str | None]:
    """(how to recover, why it cannot be) for a fault that left work undone: a warning says one or the
    other. `again`: the same workspace fault came back on the same work after a retry, so a tap cannot help."""
    if not f:
        return None, None
    text = str(f.get("text") or "")
    tap = f"“{verb or AGAIN.get(lane) or 'the same button'}”"
    if "HTTP 402" in text or "daily limit" in text:
        return "the day's spending limit is reached: raise it in the gear, or wait for tomorrow, then tap " + tap + " again", None
    if "HTTP 403" in text or "consent" in text.lower():
        return "the component is not consented: turn it on in the gear, then tap " + tap + " again", None
    if f.get("cls") == "planner":             # the planner's lemmas did not compile: its attempt, not the step, failed
        return f"tap {tap} again: the planner tries a new split of the step", None
    if f.get("cls") == "restatement":         # the step's new statement did not compile, twice
        return f"tap {tap} again: the step is stated again", None
    if f.get("cls") == "service":
        return (f"tap {tap} again: it runs again what did not finish, and keeps what compiled" if lane == "formal"
                else f"tap {tap} again to run it again"), None
    if again:
        return None, ("the workspace failed here the same way twice, so a tap would fail again: this is a bug in the "
                      "workspace and needs a fix; the log has the traceback")
    return f"tap {tap} again: it tries once more (a second failure the same way is a bug in the workspace)", None
