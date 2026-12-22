"""An exercise's two verbs (R-147, R-148; doc/spec/5-agents/tutor.md).

Check answer, a job on the lane `exercise`:
  1. the exercise's statement: the last one the Critic agreed with, else a new one by the statement stage of the page's
     choice (Sage or the Formaliser), frozen as a kernel challenge as every statement is; the answer is kept out of it,
     so that the answer cannot shape what it is checked against;
  2. the Critic's reading of that Lean against the exercise's words, on the verifier's model: nobody signs an exercise
     (a written case amending invariant 3), and this reading takes the signature's place. A statement it
     refuses ends the job there;
  3. the proof, by the prover, briefed with the mathematician's answer (the notes on the exercise), through the
     certificate check like any proof;
  4. the Critic's comparison of the answer with the proof the kernel accepted: each step of the answer, quoted, holds,
     a nitpick or a gap, then each missing step a gap; a gap's missing step is written apart and held back from every
     reader until the mathematician reveals it (server/tutor.redacted). When the prover wrote no proof, the comparison
     still runs, against the exercise and its statement alone, and is recorded `unproved`: the feedback follows the
     answer, not how easy the exercise is to write in Lean, and such a comparison never makes `answered`.
Every stage is a record (`statement`, `check`, `certificate`); server/marks.exercise_mark computes `answered` from them.

Hints, on the Genius's lane: one nudge per tap, from the exercise, the answer so far and the hints already given; never the
solution.

verify (R-153), on the same lane: a result the tutor stated and proved itself, labelled derived. Stages 1 and 2
as above, the reading by TUTOR_RESULT_STATEMENT; then the path of any Prove (agents/driver.work_claim) with that reading in
place of the signature and what the tutor's reply says under the result's heading as the row's notes. Started by code
after the reply is shown, never by a model; the mark is `proved` or `refuted`."""

from __future__ import annotations

import asyncio

from agents import critic, faults, formaliser, search
from agents.bus import new_id
from agents.context import notes_for, page_context
from agents.prompts import (EXERCISE_COMPARE, EXERCISE_COMPARE_OBJECT, EXERCISE_COMPARE_PROVED, EXERCISE_COMPARE_UNPROVED, EXERCISE_STATEMENT, GENIUS_HINT,
                           TUTOR_DEFINITION, TUTOR_RESULT_STATEMENT)
from agents.schemas import extract_json
from server import pipeline, tutor
from server.marks import tutor_result

LANE = "exercise"


def answer_notes(cur: dict, claims: list[dict]) -> list[tuple[str, str]]:
    """The mathematician's answer as (the note's name, its words): the notes attached to the exercise, oldest first."""
    notes = sorted(notes_for(cur, claims), key=lambda n: int(n.get("t0") or 0))
    return [(str(n.get("ref") or "note"), (n.get("prose") or "").strip()) for n in notes if (n.get("prose") or "").strip()]


def answer_text(cur: dict, claims: list[dict]) -> str:
    """The mathematician's answer: the notes attached to the exercise, oldest first, each headed by its name."""
    return notes_text(answer_notes(cur, claims))


def notes_text(notes: list[tuple[str, str]]) -> str:
    return "\n\n".join(f"({ref}) {words}" for ref, words in notes)


def _plain(text: str) -> str:
    """Prose made comparable: the dollars of inline mathematics dropped, white space collapsed, case ignored."""
    return " ".join(text.replace("$", "").split()).casefold()


def locate(where: str, notes: list[tuple[str, str]]) -> str | None:
    """The note whose words hold the Critic's quote, or None: a model asked for a place may name words the answer does
    not contain, so the place is kept only when code finds it. The notes are the learner's prose, not Lean:
    a substring test is not a reading of Lean text."""
    q = _plain(where)
    if not q:
        return None
    return next((ref for ref, words in notes if q in _plain(words)), None)


def comparison_item(i: dict, notes: list[tuple[str, str]], asks_object: bool = False) -> dict | None:
    """One of the Critic's items as the record keeps it, or None when it is not one: a label, its text, its place only
    when a note holds it, and the parts held back until a reveal (`step`, `improve`; server/tutor.redacted). A `remark`
    (what a fuller answer would add, R-286) is offered to the Critic only on an exercise that asks for an object; on any
    other it is recorded as the gap it would be there."""
    if not isinstance(i, dict) or i.get("label") not in tutor.CHECK_LABELS:
        return None
    if i["label"] == "remark" and not asks_object:
        i = {**i, "label": "gap"}
    text = str(i.get("text") or "").strip()
    where = str(i.get("where") or "").strip()
    note = locate(where, notes) if where else None
    if not text and not (i["label"] == "holds" and note):
        return None
    out = {"label": i["label"], "text": text, "where": where if note else ""}
    if note:
        out["note"] = note
    elif where:
        out["unplaced"] = True          # the Critic named words the answer does not hold: the row's detail says no place was found
    for k in ("counterexample", "step", "improve"):
        v = str(i.get(k) or "").strip()
        if v and not (k == "step" and i["label"] != "gap"):
            out[k] = v
    if i["label"] == "gap":
        out.setdefault("step", "")      # the new shape: its solution is held back, even an empty one
    return out


def answer_block(answer: str) -> str:
    return ("The learner's answer to this exercise, in their own words (their notes on it, in order): follow its argument, "
            "and fill in only what a reader would supply at once. It is their proof to be checked, not a hint to be "
            f"improved on.\n{answer}")


def without_answer(cur: dict) -> dict:
    """The exercise as the statement stage sees it: a claim of its own words, its notes (the answer) left out."""
    return {**cur, "kind": "claim", "record": {**(cur.get("record") or {}), "brief": []}}


async def read_statement(llm, exercise: str, statement: dict, *, prompt: str = EXERCISE_STATEMENT, tag: str = "critic.exercise-statement") -> dict:
    """The Critic's reading of the row's Lean against its words: {agree, why, model}. No verdict is no agreement."""
    r = await llm.chat([{"role": "user", "content": prompt.format(exercise=exercise, lean=statement.get("lean") or "",
                                                                  readback=statement.get("readback") or "")}],
                       tag=tag, temperature=0.1, cache=False)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict) or not isinstance(d.get("agree"), bool):
        return {"agree": False, "why": f"the Critic gave no verdict ({r.get('error') or 'none in its reply'})", "model": r.get("model")}
    return {"agree": d["agree"], "why": str(d.get("why") or ""), "model": r.get("model")}


async def read_definition(llm, definition: str, statement: dict) -> dict:
    """The Critic's reading of a definition row's Lean against its words, on a tutor page: {agree, why,
    model}, in place of a signature."""
    r = await llm.chat([{"role": "user", "content": TUTOR_DEFINITION.format(definition=definition, lean=statement.get("decl") or "",
                                                                           readback=statement.get("readback") or "")}],
                       tag="critic.tutor-definition", temperature=0.1, cache=False)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict) or not isinstance(d.get("agree"), bool):
        return {"agree": False, "why": f"the Critic gave no verdict ({r.get('error') or 'none in its reply'})", "model": r.get("model")}
    return {"agree": d["agree"], "why": str(d.get("why") or ""), "model": r.get("model")}


async def read_definitions(ctx: dict, statement: dict, *, request_id: str | None = None, progress=None) -> str | None:
    """Every definition row a tutor page's statement uses that no signature and no agreeing reading stands behind is read
    by the Critic (gate 3 on a tutor page, §4): None when all stand, else why the first one does not."""
    bus, llm_for = ctx["bus"], ctx["llm_for"]
    events = await bus.events()
    state = await bus.state()
    rows = {c["id"]: c for c in state.get("claims") or []}
    by_id = {e["id"]: e for e in events if e.get("type") == "statement"}
    for want in statement.get("defs") or []:
        row, st = rows.get(want.get("claimId")), by_id.get(want.get("statementId"))
        if row is None or st is None:
            return f"a definition it uses is not on the page ({want.get('ref') or want.get('claimId')})"
        signed = any(e.get("type") == "signature" and e.get("statementId") == st["id"] for e in events)
        read = [e for e in events if e.get("type") == "check" and e.get("stage") == "definition" and e.get("statementId") == st["id"]]
        if signed or (read and read[-1].get("agree") is True):
            continue
        if progress:
            await progress("Critic", f"reading {row.get('ref')}'s Lean against its words")
        got = await read_definition(llm_for("verifier"), row.get("prose") or "", st)
        await bus.append({"type": "check", "id": new_id("ck"), "claimId": row["id"], "author": "critic", "stage": "definition",
                          "statementId": st["id"], "agree": got["agree"], "why": got["why"], "model": got.get("model"),
                          **({"requestId": request_id} if request_id else {})})
        if not got["agree"]:
            return f"the Critic refused {row.get('ref')}'s Lean: {got['why']}"
    return None


def compare_prompt(exercise: str, answer: str, statement: dict, cert: dict | None, plan: str | None = None,
                   asks_object: bool = False) -> str:
    """The comparison's prompt: against the proof the kernel accepted, or, with no certificate, the statement alone;
    `plan` the learner's plan and what was taught (server/tutor.plan_context), the defaults when not given; on an
    exercise that asks for an object or a value, what the exercise asks and the label `remark` (R-286)."""
    plan = plan or tutor.plan_lines(None)
    asks, labels = (EXERCISE_COMPARE_OBJECT, '"holds" | "nitpick" | "gap" | "remark"') if asks_object else ("", '"holds" | "nitpick" | "gap"')
    if cert is not None:
        proof = (f"The Lean statement and the proof the kernel accepted:\n{statement.get('lean') or ''}\n\n"
                 f"-- the proof the kernel accepted:\n{cert.get('solution') or ''}")
        return EXERCISE_COMPARE.format(basis=EXERCISE_COMPARE_PROVED, exercise=exercise, answer=answer, proof=proof, plan=plan,
                                       asks=asks, labels=labels)
    proof = f"The Lean statement (no Lean proof of it was written):\n{statement.get('lean') or ''}"
    return EXERCISE_COMPARE.format(basis=EXERCISE_COMPARE_UNPROVED, exercise=exercise, answer=answer, proof=proof, plan=plan,
                                   asks=asks, labels=labels)


async def compare(llm, exercise: str, notes: list[tuple[str, str]], statement: dict, cert: dict | None, plan: str | None = None,
                  asks_object: bool = False) -> dict:
    """The Critic's comparison of the answer with the accepted proof, or with the statement alone when there is none:
    {items, model}, each step of the answer judged and quoted, then the missing ones. No reading is no comparison
    (items None)."""
    r = await llm.chat([{"role": "user", "content": compare_prompt(exercise, notes_text(notes), statement, cert, plan, asks_object)}],
                       tag="critic.exercise-compare", temperature=0.1, cache=False)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict) or not isinstance(d.get("items"), list):
        return {"items": None, "model": r.get("model"), "error": r.get("error") or "no items in its reply"}
    items = [x for x in (comparison_item(i, notes, asks_object) for i in d["items"]) if x is not None][:tutor.ITEMS_MAX]
    return {"items": items, "model": r.get("model")}


async def stated(ctx: dict, cur: dict, *, what: str, request_id: str | None, progress) -> dict | str:
    """What Check answer and verify share: the row's statement (the last one the Critic agreed with, else a new one by the
    page's statement stage, the notes kept out of it) and the Critic's reading of it in place of a signature. The
    statement, or a status word when there is none the Critic agreed with."""
    bus, llm_for, kernel, log = ctx["bus"], ctx["llm_for"], ctx["kernel"], ctx["log"]
    claims = (await bus.state())["claims"]
    events = await bus.events()
    statements = [e for e in events if e.get("type") == "statement" and e.get("claimId") == cur["id"]]
    readings: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "check" and e.get("claimId") == cur["id"] and e.get("stage") == "statement":
            readings[e["statementId"]] = e
    # a statement the Critic agreed with is reused only while it passes today's gate (one inside `namespace Chair`,
    # agreed with, could never be accepted): one that fails is refused, with the gate's reason
    from agents import lean_read
    await lean_read.outlines(kernel, [s.get("lean") or "" for s in statements])
    failing = {s["id"]: why for s in statements if (why := formaliser.scopes(s.get("lean") or "", s.get("theorem") or "")
                                                     or formaliser.empty_hypothesis(s.get("lean") or "", s.get("theorem") or ""))}
    # a re-check asked with `fresh` (Fix, R-265) states the row again: what the Critic agreed with before it is not reused,
    # since the models or the page's definitions it was stated on may be the problem
    tap = next((e for e in events if e.get("type") == "request" and e.get("id") == request_id), None) if request_id else None
    since = int(tap.get("seq") or 0) if tap and tap.get("fresh") else 0
    statement = next((s for s in reversed(statements) if (readings.get(s["id"]) or {}).get("agree") is True and s["id"] not in failing
                      and int(s.get("seq") or 0) > since), None)
    plain = without_answer(cur)
    result = what != "exercise"
    if statement is None:
        refused = [s for s in statements if (readings.get(s["id"]) or {}).get("agree") is False or s["id"] in failing]
        statement = await formaliser.formalise(
            bus, llm_for("formaliser"), kernel, plain, claims, log=log, version=len(statements) + 1, verifier=llm_for("verifier"),
            temperature=formaliser.temperature_for(len(statements)), page_calls=int(ctx["budgets"].get("tools", {}).get("page_calls", 8)),
            progress=lambda t: progress("Formaliser", f"stating the {what}: {t}"),
            rejected=[s["lean"] for s in refused],
            reason="\n".join(f"An earlier statement of this {what} cannot be used: {failing[s['id']]}" if s["id"] in failing else
                             f"The Critic refused an earlier statement of this {what}: {readings[s['id']].get('why')}" for s in refused),
            lookup=int(ctx["budgets"].get("session", {}).get("briefing_calls", 6)),
            sage_llm=llm_for("sage") if pipeline.load() == "sage" else None)
        if statement and statement.get("gap") and statement.get("type") != "statement":
            await bus.append({"type": "gap", "id": new_id("gp"), "claimId": cur["id"], "author": "formaliser", "text": statement["gap"],
                              "version": len(statements) + 1, "model": statement.get("model")})
            faults.outcome(f"the {what} could not be stated in Lean: Mathlib lacks {statement['gap'][:200]}")
            return "gap"
        if not statement:
            faults.outcome(f"no Lean statement of the {what} compiled" + ("" if result else "; Check answer tries again"))
            return "no statement"
        refused_def = await read_definitions(ctx, statement, request_id=request_id, progress=progress)
        if refused_def:
            faults.outcome(refused_def)
            log(f"{what} {cur.get('ref')}: {refused_def[:160]}")
            return "definition refused"
        await progress("Critic", f"reading the {what}'s Lean against its words")
        got = await read_statement(llm_for("verifier"), cur.get("prose") or "", statement,
                                   **({"prompt": TUTOR_RESULT_STATEMENT, "tag": "critic.result-statement"} if result else {}))
        await bus.append({"type": "check", "id": new_id("ck"), "claimId": cur["id"], "author": "critic", "stage": "statement",
                          "statementId": statement["id"], "agree": got["agree"], "why": got["why"], "model": got.get("model"),
                          **({"requestId": request_id} if request_id else {})})
        if not got["agree"]:
            log(f"{what} {cur.get('ref')}: the Critic refused the statement: {got['why'][:120]}")
            return "statement refused"
    return statement


async def stated_and_proved(ctx: dict, cur: dict, *, notes: str, what: str, request_id: str | None, briefing: dict | None,
                            progress) -> tuple[dict, dict | None] | str:
    """Check answer's statement and proof: the row's statement (`stated`) and the proof by the prover briefed with
    `notes`, in one search of `[tutor] check_turns`. (statement, certificate or the compiled file whose certificate is
    pending, R-272), (statement, None) when the statement
    stands and the prover wrote no proof, or a status word when it ended before a proof was tried."""
    bus, llm_for, kernel, log = ctx["bus"], ctx["llm_for"], ctx["kernel"], ctx["log"]
    statement = await stated(ctx, cur, what=what, request_id=request_id, progress=progress)
    if isinstance(statement, str):
        return statement
    plain = without_answer(cur)
    result = what != "exercise"
    ledger = ctx["ledger"]
    slots = ctx.setdefault("formal_slots", asyncio.Semaphore(int(ctx["budgets"].get("formal", {}).get("max_concurrent", 8))))
    if slots.locked():
        await progress("Formaliser", "waiting for a proof slot")
    async with slots:
        await progress("Formaliser", "proving the exercise from your answer" if not result else "proving the result from the tutor's proof")
        # the answer is compared with a compiled proof at once; its certificate follows in the background (R-272)
        from agents.driver import certify_later
        cert = await search.search(bus, llm_for("prover"), kernel, ledger, plain, statement,
                                   max_turns=int(ctx["budgets"].get("tutor", {}).get("check_turns", ledger.max_turns_per_claim)), log=log,
                                   notes=notes, briefing=briefing, certify_later=certify_later(ctx, cur, statement))
    return statement, (cert if search.proved_by(cert) else None)


async def check(ctx: dict, claim: dict, *, request_id: str | None = None, briefing: dict | None = None) -> str:
    """Check answer: the job of the `exercise` lane. Returns a status word for the told record."""
    bus, llm_for = ctx["bus"], ctx["llm_for"]

    async def progress(agent: str, text: str) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": agent.lower(), "agent": agent,
                          "lane": LANE, "text": text, "done": False})
    state = await bus.state()
    claims = state["claims"]
    cur = next((c for c in claims if c["id"] == claim["id"]), None)
    if cur is None:
        return "gone"
    if cur.get("kind") != "exercise":
        return "not an exercise"
    notes = answer_notes(cur, claims)
    answer = notes_text(notes)
    if not answer:
        faults.outcome("no answer yet: write it in a note on this exercise, then Check answer")
        return "no answer"
    got = await stated_and_proved(ctx, cur, notes=answer_block(answer), what="exercise", request_id=request_id, briefing=briefing,
                                  progress=progress)
    if isinstance(got, str):
        return got
    statement, cert = got
    # a proof the prover could not write says nothing against the answer: the Critic compares all the same, and the
    # record says the comparison is not backed by Lean
    await progress("Critic", "comparing your answer with the proof" if cert else
                   "comparing your answer with the exercise (the prover could not write the proof in Lean)")
    got = await compare(llm_for("verifier"), cur.get("prose") or "", notes, statement, cert, tutor.plan_context(claims),
                        tutor.asks_object(cur))
    if got["items"] is None:
        faults.outcome(("proved from your answer, but" if cert else "the prover could not write the proof in Lean, and")
                       + f" the Critic's comparison did not come ({got.get('error')}); Check answer again")
        return "no comparison"
    basis = {"certificateId": cert["id"]} if cert else {"statementId": statement["id"], "unproved": True}
    await bus.append({"type": "check", "id": new_id("ck"), "claimId": cur["id"], "author": "critic", "stage": "comparison",
                      **basis, "items": got["items"], "model": got.get("model"),
                      **({"requestId": request_id} if request_id else {})})
    gaps = sum(1 for i in got["items"] if tutor.withholds(i, cur))
    if not cert:
        return f"a gap in the answer ({gaps}), unproved" if gaps else "no gap found, not proved"
    return f"a gap in the answer ({gaps})" if gaps else "answered"


def tutor_proof(state: dict, cur: dict) -> str:
    """What the tutor's reply that wrote this row says under the heading naming it: its proof as the mathematician read it."""
    from agents.chair import result_section
    reply = next((e for e in reversed(state.get("thread") or []) if e.get("type") == "chair" and e.get("id") == cur.get("chairId")), None)
    return result_section((reply or {}).get("text") or "", cur.get("ref") or "")


def proof_block(proof: str) -> str:
    return ("The tutor's proof of this result, as the mathematician read it under the result's heading: follow its argument, "
            f"and fill in only what a reader would supply at once.\n{proof}")


async def verify(ctx: dict, claim: dict, *, request_id: str | None = None, briefing: dict | None = None) -> str:
    """A tutor's derived result proved (R-153): the job of the `exercise` lane on a chair claim labelled derived,
    started by code after the reply is shown. Its statement and the Critic's reading of it in place of a signature (the
    written case amending invariants 2 and 3); then the path of any Prove (agents/driver.work_claim): the Lemma
    retriever, the search with the refutation beside it, the plan when it stops, and the Critic's breakdown behind a
    proof (invariant 7). The tutor's proof under the result's heading goes with the prover and the planner as the row's
    notes. server/marks computes `proved` or `refuted` from these records as for any claim. Returns work_claim's status
    word, or why no proof was tried."""
    from agents.driver import work_claim
    bus = ctx["bus"]

    async def progress(agent: str, text: str) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": agent.lower(), "agent": agent,
                          "lane": LANE, "text": text, "done": False})
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if cur is None:
        return "gone"
    if tutor_result(cur) != "derived":
        return "not a derived result"
    statement = await stated(ctx, cur, what="result", request_id=request_id, progress=progress)
    if isinstance(statement, str):
        return statement
    proof = tutor_proof(state, cur)
    job = {**ctx, "tutor_proof": {**(ctx.get("tutor_proof") or {}), cur["id"]: proof_block(proof)} if proof else ctx.get("tutor_proof") or {}}
    status = await work_claim(job, cur, verb="prove", accepted=statement["id"])
    if status not in ("proved", "refuted", "conditional"):
        faults.outcome(f"the result was not proved from the tutor's proof ({status})")
    return status


def gap_lines(cur: dict) -> str:
    """The gaps of the newest comparison as the row's record holds them, redacted (server/tutor.redacted): the place and
    the kind of fault, the step only when the mathematician revealed it."""
    comps = [k for k in ((cur.get("record") or {}).get("checks") or []) if k.get("stage") == "comparison"]
    out = []
    for i in (comps[-1].get("items") or []) if comps else []:
        if i.get("label") != "gap":
            continue
        at = f'at "{i["where"]}" ({i.get("note") or "a note"})' if i.get("where") else "(no place in the answer)"
        out.append(f"- {at}: {i.get('text') or ''}" + (f" [revealed to them: {i['step']}]" if i.get("revealed") and i.get("step") else ""))
    return "\n".join(out)


async def hint(ctx: dict, claim: dict, *, request_id: str | None = None) -> str:
    """Hints: the Genius's next nudge on an exercise, one `hint` event. Returns a status word."""
    bus, llm_for = ctx["bus"], ctx["llm_for"]
    await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "genius", "agent": "Genius",
                      "lane": "genius", "text": "writing a hint", "done": False})
    state = await bus.state()
    claims = state["claims"]
    cur = next((c for c in claims if c["id"] == claim["id"]), None)
    if cur is None or cur.get("kind") != "exercise":
        return "not an exercise"
    hints = ((cur.get("record") or {}).get("hints")) or []
    context = page_context(without_answer(cur), claims)          # whole: the hint call has no tools
    prompt = GENIUS_HINT.format(plan=tutor.plan_context(claims), exercise=cur.get("prose") or "", answer=answer_text(cur, claims) or "(none yet)",
                                hints="\n".join(f"{h.get('n')}. {h.get('text')}" for h in hints) or "(none yet)",
                                gaps=gap_lines(cur) or "(no Check answer has found a gap yet)")
    llm = llm_for("genius")
    r = await llm.chat([{"role": "system", "content": prompt}, {"role": "user", "content": f"What the page holds besides:\n{context}"}],
                       tag="genius.hint", reasoning={"enabled": False}, temperature=0.3, cache=False)
    text = (r.get("content") or "").strip()
    if not text:
        faults.outcome(f"no hint came ({r.get('error') or 'an empty reply'}); tap Hints again")
        return "no hint"
    await bus.append({"type": "hint", "id": new_id("hn"), "claimId": cur["id"], "author": "genius", "text": text, "n": len(hints) + 1,
                      "model": r.get("model"), **({"requestId": request_id} if request_id else {})})
    return "hint written"

