"""Tentative proofs (R-272): the certificate check of a compiled file, off the proof's critical path.

A search (or the computed proof) whose file the kernel compiled clean against the signed statement, with the permitted
axioms only, ends at once with a `search` event of status `compiled`. The mark rules show the row `proved`, dashed,
"certificate pending" (server/marks.pending_proofs), and what builds on a proved row (a parent's assembly, Check answer,
the report) reads that file. This module runs the certificate check on it in the background and appends its verdict,
naming the compiled file (`compiledId`): accepted, the mark is final; refused, the fold takes the mark back, the row's
search is said to have stopped on it, and the Chair tells the mathematician, since a file that compiled against the
signed statement and is then refused means something went wrong (invariant 1: only the check makes a proof final).

A check that ended without a verdict (`noVerdict`: it ran out of time or memory twice, or the kernel service did not
answer) is neither: the row stays dashed with a warning sign, and Prove runs the check again (`gave_up`).

A driver started again certifies the compiled files no certificate answered (`unanswered`).
"""
from __future__ import annotations

import hashlib

from agents.bus import new_id
from agents.kernel_client import watched
from kernel.certificate import PERMITTED_AXIOM_SET
from server.marks import _order

# what a compiled event carries that its certificate keeps: the Part Lean read the file as, the computed proof's values,
# and where the proof came from: an assembly (its conditional proof, the steps it assumes, its parts), the planner, the
# Lemma retriever's closing (the Mathlib declaration) or its deciding attempt (the tactic), a row of the page
CARRIED = ("part", "trivial", "computed", "fromTree", "assembled", "conditionalId", "assumes", "parts", "namespaced", "planner",
           "retriever", "decl", "fromPage", "decided")


def certificate_event(claim: dict, statement: dict, res: dict, *, solution: str, axioms, turns: int = 0,
                      sha: str | None = None, extra: dict | None = None) -> dict:
    """The `certificate` event of one check's answer `res` on `solution`, as every route writes it; `extra`: the route's
    own fields (`CARRIED`)."""
    return {"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement["id"],
            "author": "kernel", "accepted": bool(res.get("accepted")), "steps": res.get("steps", []),
            "seconds": res.get("seconds", {}), "axioms": sorted(axioms), "sandbox": res.get("sandbox"), "solution": solution,
            "solutionSha": sha or hashlib.sha256(solution.encode()).hexdigest()[:16], "turns": turns,
            "machine": res.get("machine"), "env": res.get("env"), "failure": res.get("failure"),
            "log": (res.get("log") or "")[-3000:], **({"precheck": True} if res.get("precheck") else {}),
            # no verdict on the proof: the tries, and the memory of the machine that gave up
            **({"noVerdict": True} if res.get("noVerdict") else {}), **({"tries": res["tries"]} if res.get("tries") else {}),
            **({"memoryGib": res["memory_gib"]} if res.get("noVerdict") and res.get("memory_gib") else {}),
            # what was graded when it was certified as modules
            **({"modules": res["modules"], "solutionModule": res.get("solutionModule"), "structure": res.get("structure")}
               if res.get("modules") else {}),
            **(extra or {})}


async def certified(later, bus, claim: dict, statement: dict, *, solution: str, axioms, inline, check, precheck=None,
                    extra: dict | None = None, note: str, log=print) -> dict:
    """A proof found other than by the row's own search (an assembly, the planner, the Lemma retriever's closing, a row
    of the page), as the search's is (R-272). `later` (the driver's `certify_later`) None: the check runs now
    (`inline()`) and this is its certificate event. Otherwise the file, once `precheck()` (an assembly's
    well-formedness: a refusal it returns is the certificate, final as before) passes and with the permitted axioms
    only, is recorded `compiled` (the row proved, dashed) and returned; `check(background)` certifies it in the
    background. Axioms beyond the permitted ones are never tentative: checked now."""
    extra = {k: v for k, v in (extra or {}).items() if v not in (None, [], {}, False)}
    if later is None or not set(axioms) <= PERMITTED_AXIOM_SET:
        return await bus.append(certificate_event(claim, statement, await inline(), solution=solution, axioms=axioms, extra=extra))
    if precheck is not None and (bad := await precheck()) is not None:
        return await bus.append(certificate_event(claim, statement, bad, solution=solution, axioms=axioms, extra=extra))
    sha = hashlib.sha256(solution.encode()).hexdigest()[:16]
    compiled = await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                                 "author": "formaliser", "status": "compiled", "turn": 0, "maxTurns": 0,
                                 "note": f"{note} · certificate pending", "solution": solution, "axioms": sorted(axioms),
                                 "solutionSha": sha, **extra})
    log(f"{claim.get('ref') or claim.get('short') or claim['id']}: {note}; certificate pending")
    later(compiled, check)
    return compiled


async def certify(bus, kernel, claim: dict, statement: dict, compiled: dict, *, check=None, log=print) -> dict:
    """The certificate check of one compiled file: the `certificate` event, naming it (`compiledId`). A refusal is said on
    the row (a stopped search) and by the Chair. `check(background)`: the route's own check of the file (an assembly's
    timeout); by default the kernel's."""
    sol = compiled["solution"]

    async def stands(now: dict) -> None:
        """Where the check stands, on the row (R-292): what it waits for, and when it runs."""
        await bus.append({"type": "work", "id": new_id("wk"), "claimId": claim["id"], "statementId": statement["id"], "author": "formaliser",
                          "task": "certificate", "compiledId": compiled["id"], **now})
    # nobody waits for it: on a small machine it waits for the page to be idle, and holds no job back meanwhile
    with watched(stands):
        res = await (check(True) if check is not None else
                     kernel.certify(statement["name"], sol, [statement["theorem"]], challenge=statement.get("lean"), background=True))
    ev = await bus.append({**certificate_event(claim, statement, res, solution=sol, axioms=compiled.get("axioms") or [],
                                               turns=compiled.get("turn", 0), sha=compiled.get("solutionSha"),
                                               extra={k: compiled[k] for k in CARRIED if compiled.get(k)}),
                           "compiledId": compiled["id"]})
    who = claim.get("ref") or claim.get("short") or claim["id"]
    if ev["accepted"]:
        log(f"{who}: the certificate check accepted the compiled proof; the mark is final")
        return ev
    if ev.get("noVerdict"):         # the fold keeps the mark dashed and says why beside it (server/marks.pending_proofs)
        log(f"{who}: the certificate check ended without a verdict ({failing_step(ev)[:160]}); the proof stays dashed")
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
            f"record holds the file and the check's log, and the row lists the compiled proof with the reason. {again} when "
            "you want another proof.")
    await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "reply", "sayIds": [], "text": text,
                      "certificateId": cert["id"]})
    log(f"{who}: the certificate check refused the compiled proof ({why[:120]}); the mark is taken back")


def answered(certificates: list[dict]) -> set[str]:
    """The compiled files a certificate gave a verdict on, accepted or refused."""
    return {c["compiledId"] for c in certificates if c.get("compiledId") and not c.get("noVerdict")}


def unanswered(searches: list[dict], certificates: list[dict], memory_gib: float | None = None,
               requests: list[dict] = ()) -> list[dict]:
    """The compiled files without a verdict that a driver started again certifies, oldest first. One whose check ran out
    of time or memory is among them only on a kernel with more memory (`memory_gib`) than the one that gave up, since on the
    same machine it would end the same way at every start, or when a Prove asked for it since (`requests`)."""
    done = answered(certificates)
    last = {c["compiledId"]: c for c in certificates if c.get("compiledId") and c.get("noVerdict")}

    def worth(e: dict) -> bool:
        c = last.get(e.get("id"))
        if c is None or (c.get("failure") or {}).get("kind") != "runtime":
            return True
        if any(r.get("claimId") == e.get("claimId") and r.get("verb") == "prove" and not r.get("stop") and _order(r) > _order(c) for r in requests):
            return True
        return memory_gib is not None and c.get("memoryGib") is not None and memory_gib > float(c["memoryGib"]) + 1
    return [e for e in searches if e.get("status") == "compiled" and e.get("solution") and e.get("id") not in done and worth(e)]


def gave_up(searches: list[dict], certificates: list[dict], claim_id: str, statement_id: str | None) -> dict | None:
    """The row's newest compiled file whose check ended without a verdict: what a Prove on the row checks again."""
    done, without = answered(certificates), {c.get("compiledId") for c in certificates if c.get("noVerdict")}
    return next((e for e in reversed(searches) if e.get("claimId") == claim_id and e.get("statementId") == statement_id
                 and e.get("status") == "compiled" and e.get("solution") and e.get("id") in without - done), None)
