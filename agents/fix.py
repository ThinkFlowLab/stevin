"""Fix on a tutor page (R-265): what the driver does next for a running Fix, and the goal of each round. Pure but for
`end`, which writes the Fix's end.

A round is one Chair turn given the goal (agents/prompts.TUTOR_FIX) with the page's problems now (server/fix.problems).
The re-checks it starts, and the verify jobs of the rows it writes, run to their end before the next round starts. The
Fix ends when no problem is left, when the rounds are used up, when a round changed nothing, or when the mathematician
stopped the Chair."""

from __future__ import annotations

import time

from agents.prompts import TUTOR_FIX
from server import fix as page_fix


def _seq(e: dict) -> int:
    return int(e.get("seq") or 0)


def problems_text(p: dict) -> str:
    lines = [f"- {r['ref']}: {r['why']}" for r in p["rows"]]
    lines += [f"- `{n}` has two definitions on the page" for n in p["clashes"]]
    return "\n".join(lines) or "- none left"


def goal(fx: dict, round_: int) -> dict:
    """The message a round's turn answers: not the mathematician's (`followup`), the Fix's goal and the problems now."""
    text = TUTOR_FIX.format(round=round_, rounds=fx["maxRounds"], problems=problems_text(fx["problems"]))
    return {"type": "say", "id": f"{fx['active']['id']}-r{round_}", "text": text, "followup": True, "author": "server"}


def next_step(state: dict, events: list[dict]) -> tuple[str, str | None]:
    """What a running Fix needs now that the page is quiet: ("round", None), ("end", reason) or ("wait", None)."""
    fx = state.get("fix") or {}
    act = fx.get("active")
    if not act:
        return "wait", None
    if any(e.get("type") == "stop" and _seq(e) > _seq(act) for e in events):
        return "end", "stopped"
    if not page_fix.any_problem(fx["problems"]):
        return "end", "done"
    if fx["rounds"] >= fx["maxRounds"]:
        return "end", "rounds"
    mine = [e for e in events if e.get("type") == "chair" and e.get("fix") == act["id"] and not e.get("cancelled")]
    if mine and not mine[-1].get("started") and not any(p.get("kind") == "forget" for p in mine[-1].get("proposals") or []):
        return "end", "idle"            # the last round changed nothing: another would see the same page
    return "round", None


ENDED = {"done": "Fix is done.", "rounds": "Fix stopped after its last round.",
         "idle": "Fix stopped: the last round changed nothing.", "stopped": "Fix was stopped."}


async def end(bus, reason: str, *, new_id) -> None:
    """The Fix's end (by the driver) and its summary in the thread, written by code from the records."""
    state, events = await bus.state(), await bus.events()
    act = (state.get("fix") or {}).get("active")
    if not act:
        return
    start = next((e for e in events if e.get("id") == act["id"]), act)
    said = f"{ENDED[reason]} {page_fix.summary(events, start, state)}"
    await bus.append({"type": "fix", "id": new_id("fx"), "author": "driver", "action": "end", "fixId": act["id"],
                      "reason": reason, "summary": said, "t0": int(time.time() * 1000)})
    await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "reply", "sayIds": [], "text": said,
                      "fixEnded": act["id"]})
