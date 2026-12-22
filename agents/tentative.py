"""Tentative proofs (R-272): the certificate check of a compiled file, off the proof's critical path.

A search (or the computed proof) whose file the kernel compiled clean against the signed statement, with the permitted
axioms only, ends at once with a `search` event of status `compiled`. The mark rules show the row `proved`, dashed,
"certificate pending" (server/marks.pending_proofs), and what builds on a proved row (a parent's assembly, Check answer,
the report) reads that file. This module runs the certificate check on it in the background and appends its verdict,
naming the compiled file (`compiledId`): accepted, the mark is final; refused, the fold takes the mark back, the row's
search is said to have stopped on it, and the Chair tells the mathematician, since a file that compiled against the
signed statement and is then refused means something went wrong (invariant 1: only the check makes a proof final).

A driver started again certifies the compiled files no certificate answered (`unanswered`).
"""
from __future__ import annotations

import hashlib

from agents.bus import new_id

# what a compiled event carries that its certificate keeps: the Part Lean read the file as, the computed proof's values
CARRIED = ("part", "computed", "fromTree")


async def certify(bus, kernel, claim: dict, statement: dict, compiled: dict, *, log=print) -> dict:
    """The certificate check of one compiled file: the `certificate` event, naming it (`compiledId`). A refusal is said on
    the row (a stopped search) and by the Chair."""
    sol = compiled["solution"]
    # nobody waits for it: on a small machine it waits for the page to be idle, and holds no job back meanwhile
    res = await kernel.certify(statement["name"], sol, [statement["theorem"]], challenge=statement.get("lean"), background=True)
    ev = await bus.append({"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement["id"],
                           "author": "kernel", "accepted": bool(res.get("accepted")), "steps": res.get("steps", []),
                           "seconds": res.get("seconds", {}), "axioms": list(compiled.get("axioms") or []),
                           "sandbox": res.get("sandbox"), "solution": sol,
                           "solutionSha": compiled.get("solutionSha") or hashlib.sha256(sol.encode()).hexdigest()[:16],
                           "turns": compiled.get("turn", 0), "compiledId": compiled["id"], "machine": res.get("machine"),
                           "env": res.get("env"), "failure": res.get("failure"), "log": (res.get("log") or "")[-3000:],
                           **{k: compiled[k] for k in CARRIED if compiled.get(k)}})
    who = claim.get("ref") or claim.get("short") or claim["id"]
    if ev["accepted"]:
        log(f"{who}: the certificate check accepted the compiled proof; the mark is final")
        return ev
    await refused(bus, claim, statement, compiled, ev, log=log)
    return ev


def failing_step(cert: dict) -> str:
    """Where the check refused a file, in words: the failure's message, or the first step that failed and its detail."""
    if (cert.get("failure") or {}).get("message"):
        return str(cert["failure"]["message"])
    step = next((s for s in cert.get("steps") or [] if s.get("ok") is False), None)
    if step is None:
        return "no step passed"
    return f"{step.get('name')}" + (f": {str(step.get('detail'))[:200]}" if step.get("detail") else "")


async def refused(bus, claim: dict, statement: dict, compiled: dict, cert: dict, *, log=print) -> None:
    """A tentative proof refused: the row's search stopped on it, and the Chair says so in the thread."""
    why = failing_step(cert)
    exercise = claim.get("kind") == "exercise"
    again = "Check answer again" if exercise else "Prove searches again"
    await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                      "author": "formaliser", "status": "stopped", "turn": compiled.get("turn", 0),
                      "maxTurns": compiled.get("maxTurns", 0), "lastMessage": f"certificate refused: {why}",
                      "note": f"the certificate check refused the compiled proof ({why[:160]}) · {again}"})
    who = claim.get("ref") or claim.get("short") or "a row"
    text = (f"Something went wrong with {who}. The kernel had compiled its proof against the signed statement, so it was "
            f"shown as {'answered' if exercise else 'proved'}, dashed, while the certificate check ran; the check has now "
            f"refused it ({why[:200]}), and the mark is taken back"
            + (", with what your answer was checked against" if exercise else "") + ". "
            "A file that compiles with the permitted axioms is normally accepted, so this is worth a bug report: the page's "
            f"record holds the file and the check's log. {again} when you want another proof.")
    await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "reply", "sayIds": [], "text": text,
                      "certificateId": cert["id"]})
    log(f"{who}: the certificate check refused the compiled proof ({why[:120]}); the mark is taken back")


def unanswered(searches: list[dict], certificates: list[dict]) -> list[dict]:
    """The compiled files no certificate names (`compiledId`), oldest first: what a driver started again certifies."""
    answered = {c.get("compiledId") for c in certificates if c.get("compiledId")}
    return [e for e in searches if e.get("status") == "compiled" and e.get("solution") and e.get("id") not in answered]
