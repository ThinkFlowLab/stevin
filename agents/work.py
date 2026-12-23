"""What the Formaliser is doing on a row, task by task: the overview the margin shows while the row's answer is not
decided (the formalisation, the attempts before the search, the computed proof, the proof search, the search on the
negation, the proof plan). Each change of a task's state is one `work` event; the fold keeps the newest per task.

A `work` event is not the agent's work but what it was doing, so a Stop does not take it back (`server/store.CANCELS`):
the overview says afterwards what had run, and the fold calls the tasks still running when the job was stopped
"stopped". A note never fails the job that writes it: an error is logged and the work goes on.

Which task a model call belongs to (`current`) also goes with the call's live count (`agents/driver.JobTicker`), so the
margin shows a call's tokens on its task's line: two calls of one row (the proof search's and the negation's) are told
apart.
"""
from __future__ import annotations

import contextlib
import contextvars

from agents.bus import new_id

TASKS = ("formalise", "closing", "deciding", "page", "computed", "proof", "negation", "plan")
# the Genius's answer job, stage by stage (R-294): a quick answer and its quick reading; or the draft, the remembered
# steps looked up, the Critic's refutation plan and the Experimenter's test, then each round's reading and revision
GENIUS_TASKS = ("quick", "quick-check", "draft", "lookup", "refute", "test", "reading", "revision")
AUTHORS = {"formaliser": TASKS, "genius": GENIUS_TASKS}
STATES = ("waiting", "running", "done", "failed", "stopped")
FIELDS = ("stage", "round", "rounds", "reply", "turn", "of", "context", "contexts", "outcome", "note", "seconds", "reason", "until",
          "asks", "holes", "open", "stubbed", "rungs", "steps", "closed")

_SINK: contextvars.ContextVar[tuple | None] = contextvars.ContextVar("work_sink", default=None)
_TASK: contextvars.ContextVar[dict | None] = contextvars.ContextVar("work_task", default=None)


def bind(bus, claim_id: str, statement_id: str | None = None, log=None, author: str = "formaliser"):
    """The job's row: from here on, in this task and the tasks it starts, a note goes to this row, as `author`'s (the
    Formaliser's tasks, or the Genius's stages). Returns the token."""
    return _SINK.set((bus, claim_id, statement_id, log, {}, author, {}))


def tag(**fields) -> None:
    """Fields every later note of the bound job carries (the Genius's: the id of the reply it is writing)."""
    sink = _SINK.get()
    if sink is not None:
        sink[6].update({k: v for k, v in fields.items() if v is not None})


def unbind(token) -> None:
    _SINK.reset(token)


def statement(statement_id: str | None) -> None:
    """The statement the notes from here on are about (set once it is signed or formalised)."""
    sink = _SINK.get()
    if sink is not None:
        _SINK.set((sink[0], sink[1], statement_id, sink[3], sink[4], sink[5], sink[6]))


def current() -> str | None:
    """The task the code running now is part of, or None."""
    t = _TASK.get()
    return t["task"] if t else None


def where() -> dict:
    """The current task's standing fields (a proof search's context): what a note from inside it carries."""
    t = _TASK.get()
    return {k: v for k, v in (t or {}).items() if k != "task"}


@contextlib.contextmanager
def doing(task: str, **fields):
    """The code inside, and the tasks it starts, are part of `task` (its calls counted on its line)."""
    token = _TASK.set({"task": task, **fields})
    try:
        yield
    finally:
        _TASK.reset(token)


async def note(task: str, state: str, **fields) -> dict | None:
    """One change of `task`'s state on the bound row: the event written, or None (no row bound, or it failed)."""
    sink = _SINK.get()
    if sink is None or sink[0] is None or task not in AUTHORS.get(sink[5], ()) or state not in STATES:
        return None
    bus, claim_id, statement_id, log, last, author, tags = sink
    last[task] = state
    if fields.get("outcome") is not None:      # kept beside the state (`won`); the loops over `last` read the states only
        last[f"{task}#outcome"] = str(fields["outcome"])
    ev = {"type": "work", "id": new_id("wk"), "claimId": claim_id, "author": author, "task": task, "state": state,
          **({"statementId": statement_id} if statement_id else {}), **tags,
          **{k: v for k, v in fields.items() if k in FIELDS and v is not None}}
    try:
        return await bus.append(ev)
    except Exception as e:  # noqa: BLE001  (what was being done is said; it never stops the doing)
        (log or print)(f"work: could not note {task} {state}: {type(e).__name__}: {e}"[:300])
        return None


async def never_started(reason: str = "never started: the job ended before it was needed") -> None:
    """At a job's end: each task of the bound row still waiting is said never to have started."""
    sink = _SINK.get()
    for task in [t for t, st in (sink[4] if sink else {}).items() if st == "waiting" and t in AUTHORS.get(sink[5], ())]:
        await note(task, "stopped", reason=reason)


async def failed(error: str) -> None:
    """A job that failed: each task of the bound row still running failed with it, each still waiting never started."""
    sink = _SINK.get()
    for task, st in [(t, st) for t, st in (sink[4] if sink else {}).items() if sink and t in AUTHORS.get(sink[5], ())]:
        if st == "running":
            await note(task, "failed", outcome=f"the job failed: {error}"[:300])
        elif st == "waiting":
            await note(task, "stopped", reason="never started: the job failed")


def live_task() -> str | None:
    """The task a model call made now belongs to, for its live count (R-291): the current one, else the formalisation
    while it runs (its stages are not a `doing` of their own)."""
    return current() or ("formalise" if state_of("formalise") == "running" else None)


def won(task: str) -> bool:
    """Whether `task`'s last note on the bound row said it proved the row ("proved …")."""
    sink = _SINK.get()
    return bool(sink) and str((sink[4].get(f"{task}#outcome") or "")).startswith("proved")


def state_of(task: str) -> str | None:
    """The last state noted for `task` on the bound row in this job, or None."""
    sink = _SINK.get()
    return (sink[4] if sink else {}).get(task)
