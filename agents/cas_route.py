"""The computed proof (R-271): a proof's structure from a model once, its values from a computer algebra system, its
routine steps closed by code's search in Lean, before any proof search.

1. A model reads the signed statement and writes the proof as a skeleton: the structure it knows (cases, the witness,
   the key lemma), `sorry` for every routine step, and `⟪name⟫` for every value a computer algebra system should find,
   with a SymPy fragment for each; or says there is no such route.
2. The fragments run in the sandbox, inside a fixed harness (sandbox/cas_harness.py) that writes each result as Lean.
3. Code closes the `sorry`s by search (agents/close_search.py), in the job's warm Lean.
4. Every step closed: the file goes through the certificate check like any proof (invariant 1), in the background when
   the caller gives `certify_later`: until it answers, the proof is tentative (R-272). Otherwise what was
   closed and what was not, with the values, is the proof search's starting file and note.

Once per statement, beside the proof search (the driver's `beside_route`): the first proof either finds ends the other,
so a statement the route cannot close waits for it not at all, its files in the job's own REPL beside the search's. The attempt is recorded on a
`computed` event, as the Lemma retriever's closing is on `lemmas`.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from pathlib import Path

from agents import work
from agents import close_search as cs, lean_read
from agents.bus import PageBus, new_id
from agents.schemas import extract_json, forbidden_tokens
from agents.search import PERMITTED, theorem_parts

ROUNDS = 3                        # compiles of a skeleton: one, and another for each time a failed ladder hid its other errors
REPAIRS = 2                       # times code makes a skeleton's refused steps `sorry` before the model is asked again
ASKS = 3                          # skeletons asked of the model: the first, and again with Lean's errors or the open goals
COMPILE_S = 240                   # one round: every hole's ladder, the costly rungs under their own heartbeat limits
# the structure of a proof is written as the prover writes a turn: without reasoning. At low effort the skeleton took
# 30 to 65 s of reasoning and closed no more steps (doc: R-271's measurement)
REASONING = {"enabled": False}
HARNESS = Path(__file__).resolve().parent.parent / "sandbox" / "cas_harness.py"
PLACE = re.compile(r"⟪([A-Za-z_][A-Za-z0-9_]*)⟫")

RULES = """You write the skeleton of a Lean 4 proof over Mathlib; code finishes it.

Code closes every `sorry` you leave by trying tactics in Lean: rfl, norm_num, simp, ring, field_simp, positivity,
fun_prop, linarith, nlinarith, grind, aesop, exact?, and a derivative tactic that builds `HasDerivAt` goals from
HasDerivAt.mul/.exp/.const_mul/.add/... and the hypotheses in context. So write only the structure: `constructor`,
`intro`/`rintro`, `refine ⟨witness, ?_⟩`, `obtain`, a `have` for each intermediate fact with `sorry` as its proof,
`calc` chains whose steps are `sorry`, the one or two Mathlib lemmas the argument turns on (by their exact names; when
unsure of a name, state the fact as a `have … := by sorry` instead). Leave every computation, derivative, algebraic
rearrangement, inequality and side condition as `sorry`. Each `sorry` should be a small goal one tactic can close.

What code cannot do: unfold a `let` (write functions out in full, never `let`); find which hypothesis to rewrite with
(write the step as `rw [h1]` or `calc` with the rewrite, and leave only the algebra after it as `sorry`); apply a
lemma with arguments it cannot guess (write `exact lemma_name arg …` or `refine lemma_name ?_ ?_` yourself and leave
its side goals as `sorry`).

Where the proof needs a value a computer algebra system finds (an antiderivative, a solution of an equation or an ODE,
a limit, coefficients, a witness), write `⟪name⟫` in its place and give a SymPy fragment that computes it: plain
Python with SymPy's names imported, which must set `result` to the value and may set `check` to an expression that
simplifies to 0 when the value is right. Use the statement's own variable names as SymPy symbols.

Reply with one JSON object and nothing else:
{"route": "skeleton", "proof": "<the tactic block after `:= by`, one tactic a line>", "compute": {"name": "<fragment>"}}
or {"route": "none", "why": "<one line>"} when the proof is not a matter of structure, computation and routine steps."""

OPEN = """Code could not close the steps below; Lean's goal at each is shown. Write the skeleton again so that each of
them is either split into smaller steps, or done by the lemma it needs (`exact name args`, `rw [h]`, `refine name ?_ ?_`)
with only routine goals left as `sorry`. Same JSON form."""

FIX = """Lean refused the skeleton at the lines below (counted in the proof you wrote, its first line 1); a `sorry` is
fine, the errors are not. Reply with the corrected JSON object, same form."""


def body(proof: str) -> str:
    """The skeleton's tactic block, indented under the theorem's `:= by`."""
    lines = [ln.rstrip() for ln in proof.strip("\n").splitlines()]
    lines = [ln for ln in lines if ln.strip() not in ("by", ":= by")] or ["sorry"]
    pad = min((len(ln) - len(ln.lstrip()) for ln in lines if ln.strip()), default=0)
    return "\n".join(("  " + ln[pad:]) if ln.strip() else "" for ln in lines) + "\n"


def assemble(statement: dict, proof_body: str) -> tuple[str, int]:
    """(the whole file: the signed statement with this body as its proof, the line the body starts on, 1-based)."""
    before, header, after = theorem_parts(statement["lean"], statement["theorem"])
    head = f"{before}{header}\n"
    return head + proof_body + after, head.count("\n") + 1


def harness_program(fragments: dict[str, str]) -> str:
    return HARNESS.read_text() + f"\nmain(json.loads({json.dumps(json.dumps(fragments))}))\n"


async def compute(sandbox, fragments: dict[str, str], log=print) -> dict[str, dict]:
    if not fragments:
        return {}
    if sandbox is None:
        return {k: {"error": "no sandbox"} for k in fragments}
    r = await sandbox.run(harness_program(fragments), wall_s=60)
    try:
        return json.loads((r.get("stdout") or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        log(f"computed proof: the harness answered no JSON: {(r.get('stderr') or r.get('error') or '')[-300:]}")
        return {k: {"error": "the computer algebra system gave no answer"} for k in fragments}


def errors_of(c: dict) -> list[dict]:
    return [m for m in c.get("messages") or [] if m.get("severity") == "error"]


async def attempt(bus: PageBus, llm, kernel, sandbox, claim: dict, statement: dict, *, progress=None, log=print,
                  certify_later=None) -> dict:
    """{"cert": the accepted certificate or None, "lead": {"file", "note"} or None}; recorded once per statement.
    `certify_later(event)`: every step closed, the file is a tentative proof (R-272), its `search` event of status
    "compiled" is "cert", and the caller certifies it in the background."""
    async def say(text):
        if progress:
            await progress("Formaliser", text)
        # the row's overview: the computed proof's stage, with what it has so far (R-291)
        await work.note("computed", "running", stage=text, asks=record.get("asks"), holes=record.get("holes"),
                        stubbed=len(record.get("stubbed") or []) or None, rungs=record.get("aimed"))
    t0 = time.monotonic()
    theorem = statement["theorem"]
    record: dict = {"closed": False}
    stopped = False
    out: dict = {"cert": None, "lead": None}
    try:
        await lean_read.outlines(kernel, [statement["lean"]], log=log)
        await say("a computed proof: its structure, then code closes the steps")
        msgs = [{"role": "system", "content": RULES},
                {"role": "user", "content": f"The statement, signed and frozen:\n```lean\n{statement['lean']}\n```\n"
                                            f"Write the skeleton of the proof of `{theorem}`."}]
        best = None
        for ask in range(ASKS):
            r = await llm.chat(msgs, reasoning=REASONING, tag="computed")
            plan = extract_json(r.get("content") or "") if r.get("content") else None
            if not isinstance(plan, dict) or plan.get("route") != "skeleton" or not isinstance(plan.get("proof"), str):
                record["note"] = (plan or {}).get("why") or "no skeleton"
                break
            got = await one_skeleton(plan, statement, kernel, sandbox, record, say, log)
            record["asks"] = ask + 1
            if got.get("stop"):
                break
            if not got.get("errors") and (best is None or len(got["which"]) - got["n"] > len(best["which"]) - best["n"]):
                best = got
            if best and len(best["which"]) == best["n"]:
                break
            if ask == ASKS - 1:
                break
            if got.get("errors"):
                where = "\n".join(f"line {int(e.get('line') or 0) - got['first'] + 1}: {e.get('text', '')[:400]}"
                                  for e in got["errors"][:6])
                ask_again = FIX + "\n\n" + where
            else:
                ask_again = OPEN + "\n\n" + "\n\n".join(
                    f"step {k + 1} (line {got['lines'][i] - got['first'] + 1}):\n{got['goals'].get(i, '(no goal shown)')}"
                    for k, i in enumerate(sorted(set(range(got['n'])) - got['which'])))
            msgs = msgs + [{"role": "assistant", "content": r.get("content") or ""}, {"role": "user", "content": ask_again}]
        if best is None:
            if "note" not in record:
                record["note"] = "the skeleton did not compile"
            return out
        text, n, which, c, extra = best["text"], best["n"], best["which"], best["c"], best["extra"]
        record.update({"values": best.get("values") or record.get("values")} if best.get("values") else {})
        left = sorted(set(range(n)) - which)
        record.update({"holes": n, "closed": not left, "open": len(left)})
        picked = {i: t for i, t in best["picked"].items() if i in which}
        laddered, _ = assemble(statement, cs.fill(text, which, extra))
        final, _ = assemble(statement, cs.fill(text, which, extra, chosen=picked)) if len(picked) == len(which) else (laddered, 0)
        record["rungs"] = [picked.get(i, "") for i in range(n)]
        if left:
            record["note"] = f"{len(which)} of {n} steps closed by code"
            out["lead"] = {"file": final, "note": (
                "A computed proof was tried before this search: code closed "
                f"{len(which)} of the {n} routine steps of this skeleton in Lean; the `sorry`s left are the steps it "
                "could not close" + (f"; the computer algebra system's values: {json.dumps(record.get('values'))}" if record.get("values") else "")
                + ". Your first file is that skeleton.")}
            return out
        again = await kernel.compile(final, [theorem], timeout_s=COMPILE_S)
        if final != laddered and not again.get("ok"):
            final = laddered                  # one rung alone did not do what it did in the ladder: the ladder stays
            again = await kernel.compile(final, [theorem], timeout_s=COMPILE_S)
        axioms = set((again.get("axioms") or {}).get(theorem, []))
        if not again.get("ok") or not axioms <= PERMITTED or forbidden_tokens(final):
            record.update({"closed": False, "note": "the closed file did not compile again by itself"})
            return out
        sha = hashlib.sha256(final.encode()).hexdigest()[:16]
        if certify_later is not None:
            # a tentative proof (R-272): proved, dashed, now; the certificate check in the background makes it final
            await say(f"every step closed in Lean ({n}) · certificate pending")
            ev = await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                                   "author": "formaliser", "status": "compiled", "turn": 0, "maxTurns": 0,
                                   "note": f"a computed proof: every step closed by code ({n}) · certificate pending",
                                   "solution": final, "axioms": sorted(axioms), "solutionSha": sha,
                                   "computed": {"holes": n, "values": record.get("values") or {}}})
            record.update({"note": "closed by code; certificate pending", "closed": True})
            certify_later(ev)
            out["cert"] = ev
            return out
        await say(f"every step closed in Lean ({n}) · certificate check")
        res = await kernel.certify(statement["name"], final, [theorem], challenge=statement.get("lean"))
        cert = await bus.append({"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement["id"],
                                 "author": "kernel", "accepted": bool(res.get("accepted")), "steps": res.get("steps", []),
                                 "seconds": res.get("seconds", {}), "axioms": sorted(axioms), "sandbox": res.get("sandbox"),
                                 "solution": final, "solutionSha": sha, "turns": 0,
                                 "computed": {"holes": n, "values": record.get("values") or {}}, "machine": res.get("machine"),
                                 "env": res.get("env"), "log": (res.get("log") or "")[-3000:]})
        record["note"] = "closed by code" if cert["accepted"] else "the certificate check refused the computed proof"
        record["closed"] = bool(cert["accepted"])
        out["cert"] = cert if cert["accepted"] else None
        return out
    except asyncio.CancelledError:
        record["note"] = "stopped: the proof search beside it ended first"
        stopped = True
        raise
    finally:
        record["seconds"] = round(time.monotonic() - t0, 1)
        await bus.append({"type": "computed", "id": new_id("cp"), "claimId": claim["id"], "author": "formaliser",
                          "statementId": statement["id"], **record})
        await work.note("computed", "stopped" if stopped else "done", seconds=record["seconds"], closed=bool(record.get("closed")),
                        outcome=("proved, dashed: every step closed by code" if record.get("closed") and out.get("cert")
                                 else record.get("note") or "not closed"),
                        asks=record.get("asks"), holes=record.get("holes"), open=record.get("open"),
                        stubbed=len(record.get("stubbed") or []) or None, rungs=record.get("aimed"))
        log(f"computed proof: {claim.get('short') or claim['id']}: {record.get('note') or ('closed' if record.get('closed') else 'not closed')} "
            f"({record['seconds']:.0f} s)")


async def one_skeleton(plan: dict, statement: dict, kernel, sandbox, record: dict, say, log) -> dict:
    """One skeleton tried: its values computed, its holes closed by the ladder. {"stop": True} when nothing more can come
    of asking again; else the text, its holes, those closed (`which`), the last compile, and Lean's errors outside the
    holes (`errors`) or the goals of the holes left open (`goals`)."""
    theorem = statement["theorem"]
    frags = {k: v for k, v in (plan.get("compute") or {}).items() if isinstance(k, str) and isinstance(v, str) and v.strip()}
    values = {}
    if frags:
        await say("solving with SymPy")
        values = await compute(sandbox, frags, log=log)
        record["values"] = {k: v.get("sympy") or v.get("error") for k, v in values.items()}
    proof = plan["proof"]
    missing = [n for n in PLACE.findall(proof) if not (values.get(n) or {}).get("lean")]
    if missing:
        record["note"] = f"the computer algebra system gave no value for {', '.join(sorted(set(missing)))}"
        return {"stop": True}
    text = body(PLACE.sub(lambda m: f"({values[m.group(1)]['lean']})", proof))
    if forbidden_tokens(cs.SORRY.sub("", text)):
        record["note"] = f"the skeleton uses {forbidden_tokens(cs.SORRY.sub('', text))}"
        return {"stop": True}
    extra = cs.hints(theorem_parts(statement["lean"], theorem)[1])
    for repair in range(REPAIRS + 1):
        n = len(cs.holes(text))
        _, first = assemble(statement, text)
        lines = cs.hole_lines(text, first - 1)
        which = set(range(n))
        await say(f"closing the proof's {n} step(s) in Lean")
        errors, c, opened = None, {}, set()
        for rnd in range(ROUNDS):
            filled, _ = assemble(statement, cs.fill(text, which, extra))
            c = await kernel.compile(filled, [theorem], timeout_s=COMPILE_S)
            record["rounds"] = record.get("rounds", 0) + 1
            if c.get("infra"):
                record["note"] = f"the kernel did not answer: {c.get('infra')}"
                return {"stop": True}
            errs = errors_of(c)
            bad = cs.failed(errs, lines, which)
            # an error on a line of a hole being tried is that hole's ladder; any other is the skeleton's own, or one a
            # failed ladder caused, which the next round, with those holes `sorry` again, tells apart
            other = [e for e in errs if int(e.get("line") or 0) not in {lines[i] for i in which}]
            if rnd == 0:
                shown = cs.goals(c.get("messages") or [], lines, bad)
            opened |= bad
            which -= bad
            if not other:
                break
            if not bad:
                errors = other
                break
        else:
            errors = other
        if not errors or repair == REPAIRS:
            break
        # the skeleton's own steps Lean refused: code makes each a `sorry` for the ladder and tries again, before any
        # model is asked (on c1 the refused skeletons were right but for one `rw` the model sent back three times)
        stub = cs.stub_failing(text, errors, first)
        if stub is None or stub[0] == text:
            break
        text = stub[0]
        record.setdefault("stubbed", []).extend(stub[1])
        log(f"computed proof: code made the refused step(s) at line(s) {stub[1]} of the skeleton `sorry`")
    picked = {i: t for i, t in cs.chosen(c.get("messages") or [], extra).items() if i in which}
    left = set(range(n)) - which
    aimed = tuple(dict.fromkeys(r for i in left for r in cs.targeted(shown.get(i, "")))) if not errors else ()
    if aimed and len(picked) == len(which):
        # the steps the ladder left: rungs written for each from the hypotheses its goal shows, by name; the closed
        # steps each with its one rung
        filled, _ = assemble(statement, cs.fill(text, left, chosen=picked, ladder=aimed))
        c2 = await kernel.compile(filled, [theorem], timeout_s=COMPILE_S)
        record["rounds"] = record.get("rounds", 0) + 1
        got = {i: t for i, t in cs.chosen(c2.get("messages") or [], ladder=aimed).items() if i in left}
        stray = [e for e in errors_of(c2) if int(e.get("line") or 0) not in {lines[i] for i in left}]
        if got and not stray:
            picked.update(got)
            which |= set(got)
            extra = (*extra, *aimed)
            c = c2
            record["aimed"] = record.get("aimed", 0) + len(got)
            log(f"computed proof: {len(got)} step(s) closed by rungs written from their hypotheses")
            shown = {i: g for i, g in shown.items() if i not in got}
    return {"text": text, "n": n, "which": which, "c": c, "extra": extra, "first": first, "lines": lines,
            "errors": errors, "goals": shown, "values": record.get("values"), "picked": picked}


def tried(computed_events: list[dict], statement_id: str) -> bool:
    return any(e.get("statementId") == statement_id for e in computed_events)
