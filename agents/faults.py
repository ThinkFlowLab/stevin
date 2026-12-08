"""What went wrong in a job's chain: a call to a model, the kernel, the sandbox, a search service or the egress
gateway that failed, a reply that could not be read, an exception. A fault that cost the job its outcome is shown on the
row (one that is only "degraded", or in a job that still delivered, is logged and counted), so that no agent turns a
failed call into its own quiet outcome ("no claim written", "I could not answer this") with the reason in the
driver's log only.

A job collects its faults (`collect()` at its start; the list is shared by every task the job starts, since a task copies
its context), and the driver closes the job's lane with a progress note that carries `error`: the fold shows the row's
warning sign from it, and the central log (server/stevinlog.py) has the line the sign opens at. A fault outside any job (the
list not set) is still logged."""

from __future__ import annotations

import re
import time
import traceback
from contextvars import ContextVar

from server import stevinlog

_FAULTS: ContextVar[list | None] = ContextVar("stevin_faults", default=None)
# A job's outcome, when it ended without what it was asked for: the reason
# in words and the outputs that show it, put on the row by the job's closing note. Kept in the job's fault list as its first
# element's sibling: one mutable dict per job, shared by every task the job starts, as the list is.
_OUTCOME: ContextVar[dict | None] = ContextVar("stevin_outcome", default=None)
KINDS = ("error", "degraded")


def collect() -> list[dict]:
    """A fresh list for the job running in this task, and every task it starts."""
    out: list[dict] = []
    _FAULTS.set(out)
    _OUTCOME.set({})
    return out


CLASSES = ("service", "workspace")


def fault(where: str, text: str, kind: str = "error", cls: str = "workspace") -> None:
    """One fault: into this job's list, the process's own log (a driver's is its stdout) and the central log. The caller
    writes no line of its own for it, so the view shows it once.

    `kind` "degraded": a service the job worked around, as the Lemma retriever works from the workspace's own index when
    LeanSearch is down. It is logged as a warning and is not the row's warning sign, which would otherwise hide the real
    reason a job ended (compile errors, say) behind the outage. The status strip names a paused service instead
    (client/status.js).

    `cls`: "service" when a model, a search service, the kernel or the sandbox did not answer as asked,
    "workspace" when our own code raised; a workspace fault's traceback goes into the central log beside its line."""
    text = " ".join(str(text).split())
    degraded = kind == "degraded"
    print(time.strftime("%H:%M:%S"), f"{'DEGRADED' if degraded else 'FAULT'} {where}: {text}", flush=True)
    tb = traceback.format_exc() if cls == "workspace" else ""
    tb = "" if tb.startswith("NoneType: None") else tb
    stevinlog.write(f"{where}: {text}", level="warning" if degraded else "error", trace=tb.rstrip() or None)
    got = _FAULTS.get()
    if got is not None:
        got.append({"where": where, "text": text[:400], "ts": int(time.time() * 1000), "cls": cls, **({"kind": kind} if degraded else {})})


def outcome(reason: str, outputs: list[str] = ()) -> None:
    """Why this job ends without what it was asked for, in words for the row ("no statement that compiles: attempt 3,
    line 12: unknown identifier …"), and the ids of the outputs that show it (each attempt's Lean and errors)."""
    got = _OUTCOME.get()
    if got is not None:
        got.update(reason=" ".join(str(reason).split())[:300], outputs=list(outputs)[:8])


def ended() -> dict:
    """This job's outcome, or {}."""
    return dict(_OUTCOME.get() or {})


def degraded(faults: list[dict]) -> list[dict]:
    return [f for f in faults if f.get("kind") == "degraded"]


def first(faults: list[dict]) -> dict | None:
    """The fault that is usually the cause: the first that is not a degraded service."""
    return next((f for f in faults if f.get("kind") != "degraded"), None)


from server.recovery import AGAIN, recovery  # noqa: E402,F401  (how a fault is recovered: the fold says it too)


# A job's status that says it did what it was asked (the `told` statuses on record): a fault in its chain was then
# worked around, and is counted, not the row's warning sign (a warning only when a failure leaves a job without what
# it was asked for). A Stop (cancelled) is the mathematician's own decision.
DELIVERED = re.compile(r"^(proved|refuted|conditional|signed|awaiting signature|already|planned|answered|agrees|stands|"
                       r"counterexample|hole|ill-posed|redrawn|hint written|breakdown written|\d+ found|\d+ pages read|read|"
                       r"reviewed|done|cancelled|\d+ of \d+ statements|every row|residue|waiting|waits|gone)\b")


def delivered(status: str) -> bool:
    return bool(DELIVERED.match(str(status or "")))


def summary(faults: list[dict]) -> str:
    """The note's `error`: the first fault, which is usually the cause, and how many followed. A degraded service is not
    a fault of the job's."""
    faults = [f for f in faults if f.get("kind") != "degraded"]
    if not faults:
        return ""
    f = faults[0]
    more = len(faults) - 1
    return (f"{f['where']}: {f['text']}"[:240] + (f" (and {more} more)" if more else "")).strip()
