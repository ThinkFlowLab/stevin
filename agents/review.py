"""The work of a reviewed change (R-161): what runs while the
mathematician has the review screen open, on the lane `review`. Nothing here sets a mark: the kernel and the certificate
check decide, and Accept (server/review.accept_events) carries a signature only on the kernel's word.

1. **Each changed definition against the signed one**, once per (old, new) pair, recorded as an `equivalence`:
   - equal by `rfl`: the old definitions compiled in a namespace of their own (`Old`) beside the new, and
     `example : @Old.r = @r := by rfl` closed by the kernel; a `structure`, `inductive` or `class` is never `rfl`-equal and
     goes straight on; a check that runs out of time is "unknown", never "equal";
   - else the Critic, on the verifier's family, says whether they are equivalent, and proposes the proposition
     (`CRITIC_EQUIVALENCE`); "not equivalent" skips the search;
   - else a proof search on that proposition, under `[review] equivalence_turns`, its proof through the certificate check
     like any: "proved" on an accepted certificate, else "failed".
2. **Every row the change reaches, stated again against the new definitions**: its theorem as it stands, put
   together again by code, compiled by the kernel; only when that does not compile is the statement stage asked, told
   why. A definition row built on a changed one has its Lean compiled again the same way.
3. **Old proofs against the new statements**: each reached row's accepted proof, its definitions replaced by the new ones,
   certified against the new challenge. The certificate stands on the new statement; it marks the row once that
   statement is signed (in the review) or carried (at Accept). When a definition was proved equal, the proof is also tried
   through that equation, by code: `rw` with it, then the old theorem (attempted, not promised).

No proof search on a row's own statement runs here."""

from __future__ import annotations

import asyncio
import hashlib
import re

from agents import definitions, formaliser, lean_read, page_lean, search, well_formed
from agents.bus import new_id
from agents.schemas import extract_json

LANE = "review"
RFL_TIMEOUT_S = 60
STRUCTURAL = ("structure", "inductive", "class")


changed_table = definitions.changed_table


def build_errors(built) -> str:
    """The compiler's errors of a challenge that did not build, not Lake's trace before them (a cut of the whole log
    shows the build command and no error)."""
    text = (built or {}).get("log") if isinstance(built, dict) else None
    if not isinstance(text, str):
        return str(built)[:400]
    errs = [l.strip() for l in text.splitlines() if "error" in l.lower() and not l.lstrip().startswith("trace")]
    return " · ".join(errs[:3])[:600] or text.strip()[-400:]


def old_file(old_rows: list[dict], new_rows: list[dict], shared: list[dict], body: str) -> str:
    """The old definitions in `namespace Old`, beside the new ones and the definitions both use, then `body`: the file in
    which the kernel compares old and new."""
    lines = [page_lean.HEAD, "", "namespace Page", ""]
    for r in shared:
        lines += [page_lean.section(r["names"], r["decl"]), ""]
    lines += ["namespace Old", ""]
    for r in old_rows:
        lines += [page_lean.section(r["names"], r["decl"]), ""]
    lines += ["end Old", ""]
    for r in new_rows:
        lines += [page_lean.section(r["names"], r["decl"]), ""]
    lines += [page_lean.STATEMENT, body.strip(), "", "end Page", ""]
    return "\n".join(lines)


async def work(ctx: dict, claim: dict, *, request_id: str | None = None) -> str:
    """The review's job: equivalences, the reached rows stated again, the old proofs tried against them."""
    bus, kernel, llm_for, log = ctx["bus"], ctx["kernel"], ctx["llm_for"], ctx["log"]
    state = await bus.state()
    p = state.get("pending")
    if not p or not p.get("review"):
        return "no review open"
    events = await bus.events()
    sts = {e["id"]: e for e in events if e.get("type") == "statement"}
    table = list(state.get("definitions") or [])
    after = changed_table(table, p["clashes"])
    rows_after = definitions.available(after)
    rows_before = definitions.available(table)

    async def note(cid: str, text: str, done: bool = False) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": cid, "author": "review", "agent": "Formaliser",
                          "lane": LANE, "text": text, "done": done})

    # 1. each changed definition against the signed one
    pairs = {(c["signedStatementId"], c["statementId"]): c for c in p["clashes"]}
    done_pairs = {(e["old"], e["new"]) for e in p.get("equivalences") or []}
    for (old_sid, new_sid), c in pairs.items():
        if (old_sid, new_sid) in done_pairs:
            continue                                    # once per pair: a review opened again does not repeat it
        await note(c["claimId"], f"comparing the new `{c['name']}` with {c['signedRef']}'s")
        got = await equivalence(ctx, c, sts, rows_before, rows_after, note=note)
        await bus.append({"type": "equivalence", "id": new_id("eq"), "claimId": c["claimId"], "old": old_sid, "new": new_sid,
                          "author": "review", **got})
        log(f"review: {c['name']}: {got['tier']} ({got.get('how', '')[:120]})")
    # 2 and 3. every reached row stated again, and its old proof tried against the new statement
    since = next((int(k["upTo"]) for k in reversed([e for e in events if e.get("type") == "commit" and e.get("auto") and e.get("clash")])), 0)
    token = definitions.PAGE_DEFS.set({"table": after, "prose": []})
    try:
        for rid in p["reach"]:
            # the page as it stands now, not as this long job began: a formal job may have stated this row meanwhile
            state, events = await bus.state(), await bus.events()
            sts = {e["id"]: e for e in events if e.get("type") == "statement"}
            row = next((c for c in state["claims"] if c["id"] == rid), None)
            if row is None:
                continue
            mine = [s for s in sts.values() if s.get("claimId") == rid and not s.get("equivalence")]
            if not mine:
                continue
            latest = mine[-1]
            if int(latest.get("seq") or 0) > since and _uses_new(latest, p):
                new_st = latest                         # stated again in this change already
            else:
                await note(rid, "stating it again against the new definitions")
                new_st = await restate(ctx, row, latest, rows_after, after, p, version=len(mine) + 1, request_id=request_id)
            if new_st is None:
                await note(rid, "not stated again: the statement stage gave none that compiles", done=True)
                continue
            if new_st.get("definition"):
                await note(rid, "its Lean compiled again against the new definitions", done=True)
                continue
            await carry_proof(ctx, row, latest, new_st, sts, events, p, note=note)
    finally:
        definitions.PAGE_DEFS.reset(token)
    return "reviewed"


def _uses_new(st: dict, p: dict) -> bool:
    news = {c["claimId"] for c in p["clashes"]}
    return any(d.get("claimId") in news for d in st.get("defs") or []) or bool(st.get("definition"))


async def rfl_certified(kernel, c: dict, names: list[str], old_row: dict, new_row: dict, shared: list[dict], log) -> bool:
    """Whether the certificate check accepts `@Old.n = @n` by `rfl` for each name. The compile before it only screens:
    what it reports of a file whose definitions a model wrote may guide or refuse, never accept, and a file that stops
    Lean before its last line compiles without an error (R-219). Carrying a row's signature over rests on this, so it
    is the certificate check's: a challenge of the equations frozen by code, and `rfl` certified against it."""
    tag = hashlib.sha256((c["signedStatementId"] + c["statementId"]).encode()).hexdigest()[:10].upper()
    thms = [f"review_rfl_{i}_{tag.lower()}" for i in range(len(names))]
    body = "\n\n".join(f"theorem {t} : @Old.{n} = @{n} := by\n  sorry" for t, n in zip(thms, names))
    challenge = old_file([old_row], [new_row], shared, body)
    status, built = await kernel.add_challenge("R" + tag, challenge)
    if status not in (200, 409) or (status == 200 and not built.get("built")):
        log(f"review: the rfl challenge of {', '.join(names)} did not build: {build_errors(built)}")
        return False
    cert = await kernel.certify("R" + tag, challenge.replace(":= by\n  sorry", ":= by\n  rfl"), thms, challenge=challenge)
    if not cert.get("accepted"):
        log(f"review: rfl on {', '.join(names)} compiled but was not certified: {str((cert.get('failure') or {}).get('message'))[:200]}")
    return bool(cert.get("accepted"))


async def equivalence(ctx: dict, c: dict, sts: dict, before: list[dict], after: list[dict], *, note) -> dict:
    """{tier, how, proposition?, certificateId?} of one changed definition against the signed one.
    The word check is a rule on text (R-237) that only refuses; the equivalence is the certificate check's."""
    kernel, log = ctx["kernel"], ctx["log"]
    old_st, new_st = sts.get(c["signedStatementId"]) or {}, sts.get(c["statementId"]) or {}
    name = c["name"]
    old_row = next((r for r in before if name in r["names"]), None)
    new_row = next((r for r in after if name in r["names"]), None)
    if old_row is None or new_row is None:
        return {"tier": "unknown", "how": "the old or the new definition is not on the page"}
    kinds = set((old_st.get("kinds") or {}).values()) | set((new_st.get("kinds") or {}).values())
    shared = [r for r in definitions.needed([r for r in before if r["claimId"] != old_row["claimId"] and r in after],
                                             [old_row["decl"], new_row["decl"]])]
    if not kinds & set(STRUCTURAL):
        body = "\n".join(f"example : @Old.{n} = @{n} := by rfl" for n in new_row["names"] if n in old_row["names"])
        cmp = await kernel.compile(old_file([old_row], [new_row], shared, body), [], timeout_s=RFL_TIMEOUT_S)
        errs = [m for m in cmp.get("messages") or [] if m.get("severity") == "error"]
        if not errs and await rfl_certified(kernel, c, [n for n in new_row["names"] if n in old_row["names"]],
                                            old_row, new_row, shared, log):
            return {"tier": "rfl", "how": f"`@Old.{name} = @{name}` by rfl, certified"}
        if any("timeout" in str(m.get("text")) or "heartbeats" in str(m.get("text")) for m in errs):
            log(f"review: rfl on {name} ran out of time: unknown, treated as changed")
    # the Critic: equivalent, and the proposition to prove; "not equivalent" skips the search
    from agents.prompts import CRITIC_EQUIVALENCE
    r = await ctx["llm_for"]("verifier").chat([{"role": "user", "content": CRITIC_EQUIVALENCE.format(
        name=name, old=old_row["decl"].strip(), new=new_row["decl"].strip())}], tag="critic.equivalence", temperature=0.1, cache=False)
    d = extract_json(r.get("content") or "") if r.get("content") else None
    if not isinstance(d, dict) or not d.get("equivalent"):
        why = str((d or {}).get("why") or r.get("error") or "no verdict")            # whole (R-111)
        return {"tier": "not equivalent", "how": f"the Critic: {why}"}
    prop = str(d.get("proposition") or "").strip() or f"@Old.{name} = @{name}"
    if re.search(r"\b(sorry|admit|axiom|native_decide)\b", prop):
        return {"tier": "failed", "how": "the proposition the Critic proposed holds a forbidden word"}
    turns = int(ctx["budgets"].get("review", {}).get("equivalence_turns", 12))
    await note(c["claimId"], f"proving the old and the new `{name}` equivalent · at most {turns} turns")
    theorem = f"review_eq_{re.sub(r'[^A-Za-z0-9_]', '_', name)}_{hashlib.sha256(c['statementId'].encode()).hexdigest()[:6]}"
    lean = old_file([old_row], [new_row], shared, f"theorem {theorem} : {prop} := by\n  sorry")
    module = "E" + hashlib.sha256((c["signedStatementId"] + c["statementId"]).encode()).hexdigest()[:10].upper()
    status, built = await kernel.add_challenge(module, lean)
    if status not in (200, 409) or (status == 200 and not built.get("built")):
        return {"tier": "failed", "how": f"the proposition does not compile: {build_errors(built)}", "proposition": prop}
    stmt = {"type": "statement", "id": new_id("st"), "claimId": c["claimId"], "author": "review", "version": 0, "name": module,
            "theorem": theorem, "lean": lean, "readback": f"The old and the new {name} are equivalent: {prop}", "equivalence": True}
    stmt = await ctx["bus"].append(stmt)
    cert = await search.search(ctx["bus"], ctx["llm_for"]("prover"), kernel, ctx["ledger"], {"id": c["claimId"], "short": name,
                                                                                                    "prose": f"the old and the new {name}"},
                               stmt, max_turns=turns, log=log)
    if cert and cert.get("type") == "certificate" and cert.get("accepted"):
        return {"tier": "proved", "how": f"{prop}, proved and certified", "proposition": prop, "certificateId": cert["id"]}
    return {"tier": "failed", "how": f"no proof of {prop} in {turns} turns", "proposition": prop}


async def restate(ctx: dict, row: dict, latest: dict, rows: list[dict], table: list[dict], p: dict, *, version: int,
                  request_id: str | None) -> dict | None:
    """The row's statement against the new definitions: its own theorem put together again by code, compiled; else the
    statement stage, told why. A definition row: its declarations compiled again; else Formalise with the reason."""
    bus, kernel, llm_for, log = ctx["bus"], ctx["kernel"], ctx["llm_for"], ctx["log"]
    names = ", ".join(f"`{n}`" for n in p["names"])
    if latest.get("definition"):
        got, problem, _ = await definitions.compile_definition(kernel, latest.get("decl") or "", rows, own=row["id"])
        if got is not None:
            rb = latest.get("readback") or await formaliser.definition_readback(llm_for("formaliser"), latest["decl"], got.get("uses"),
                                                                                     own=got.get("decls") or (),
                                                                                     notation={**formaliser.page_notation(got.get("decls") or ()), **(row.get("notations") or {})})
            ev = formaliser.definition_event(row["id"], row.get("short") or "def", {**got, "decl": latest["decl"]}, rb, version=version,
                                             model=None, review=True)
            return await bus.append(ev)
        return await formaliser.formalise_definition(bus, llm_for("formaliser"), kernel, row, {"definitions": table, "claims": []},
                                                     version=version, log=log, reason=f"The page's definitions {names} changed; {problem}")
    body = page_lean.parse(latest.get("lean") or "")["body"] or (latest.get("lean") or "")
    theorem = latest.get("theorem") or formaliser.theorem_name_for(row["short"])
    got, problem = await formaliser.check_statement(kernel, "import Mathlib\n\n" + body, {}, theorem, row.get("kind") or "claim")
    if got is not None and not got.get("proposed"):
        rb, (name, v) = await asyncio.gather(formaliser.readback(llm_for("formaliser"), formaliser.statement_part(got["lean"], got), formaliser._reach(got)),
                                             formaliser._build_challenge(kernel, row["short"], got["lean"], version, log))
        if not name:
            return None
        defs = [{k: d[k] for k in ("claimId", "statementId")} for d in got["defs"] if "claimId" in d]
        ev = {"type": "statement", "id": new_id("st"), "claimId": row["id"], "author": "formaliser", "version": v, "name": name,
              "theorem": theorem, "lean": got["lean"], "readback": formaliser.under_prefix(got) + rb + formaliser.page_names_line(got), "audit": latest.get("audit") or [],
              "gaps": latest.get("gaps") or [], "preambleDecls": 0, "preambleList": [], "preambleLean": [],
              "compileSeconds": got.get("compileSeconds"), "attempts": 1, "model": None, "review": True, "restated": latest["id"],
              **formaliser.page_fields(got, defs), "pipeline": "standard"}
        return await bus.append(ev)
    log(f"review: {row.get('ref')}: its theorem does not compile against the new definitions ({str(problem)[:120]}); the statement stage is asked")
    return await formaliser.formalise(bus, llm_for("formaliser"), kernel, row, (await bus.state())["claims"], version=version, log=log,
                                      reason=f"The page's definitions {names} changed: state this claim against them as they are now. "
                                             f"Its earlier theorem no longer compiles: {problem}",
                                      verifier=llm_for("verifier"))


def with_definitions(solution: str, statement_lean: str) -> str:
    """An accepted proof with its definitions replaced by those of another statement's file: the same proof, the new
    definitions above it."""
    sol = page_lean.parse(solution)
    new = page_lean.parse(statement_lean)
    if not sol["namespaced"] or not new["namespaced"]:
        return solution
    return page_lean.page_file(new["sections"], sol["body"])


async def carry_proof(ctx: dict, row: dict, old: dict, new: dict, sts: dict, events: list[dict], p: dict, *, note) -> None:
    """The row's accepted proof of its old statement, tried against the new one: as it stands under the new definitions,
    then through each proved equation (`rw` with it, then the old theorem). An accepted certificate stands on the new
    statement, a fresh one; nothing is borrowed."""
    bus, kernel = ctx["bus"], ctx["kernel"]
    certs = [e for e in events if e.get("type") == "certificate" and e.get("claimId") == row["id"] and e.get("accepted")
             and e.get("statementId") == old["id"] and e.get("solution")]
    if not certs:
        return
    theorem = new.get("theorem")
    await lean_read.outlines(kernel, [new["lean"]])
    tries = [("the old proof, under the new definitions", with_definitions(certs[-1]["solution"], new["lean"]))]
    for e in p.get("equivalences") or []:
        if e.get("tier") == "proved" and e.get("certificateId"):
            eq_cert = next((x for x in events if x.get("id") == e["certificateId"]), None)
            if eq_cert and (transported := transport(certs[-1]["solution"], new["lean"], eq_cert.get("solution") or "", theorem)):
                tries.append(("the old proof through the proved equation", transported))
    for what, solution in tries:
        await note(row["id"], f"certifying {what} against the new statement")
        res = await well_formed.certify_put_together(kernel, new, solution, parts=[(what, solution)])
        cert = await bus.append({"type": "certificate", "id": new_id("ce"), "claimId": row["id"], "statementId": new["id"], "author": "kernel",
                                 "accepted": bool(res.get("accepted")), "steps": res.get("steps", []), "seconds": res.get("seconds", {}),
                                 "axioms": ["propext", "Classical.choice", "Quot.sound"], "solution": solution,
                                 "solutionSha": hashlib.sha256(solution.encode()).hexdigest()[:16], "turns": 0, "recertified": certs[-1]["id"],
                                 "machine": res.get("machine"), "env": res.get("env"), "log": (res.get("log") or "")[-3000:]})
        if cert["accepted"]:
            # the breakdown of the same proof goes with it, said to be carried (invariant 7: a readable proof)
            old_b = next((b for b in reversed(events) if b.get("type") == "breakdown" and b.get("certificateId") == certs[-1]["id"]), None)
            if old_b:
                await bus.append({"type": "breakdown", "id": new_id("bd"), "claimId": row["id"], "certificateId": cert["id"], "author": "critic",
                                  "text": old_b.get("text") or "", "helpers": old_b.get("helpers") or [], "carried": old_b["id"]})
            await note(row["id"], f"{what} goes through: certified", done=True)
            return
    await note(row["id"], "the old proof does not go through: a proof search after Accept", done=True)


def transport(old_solution: str, new_lean: str, eq_solution: str, theorem: str) -> str | None:
    """The old proof carried through a proved equation `@Old.r = @r`: the old definitions and the old theorem with
    its proof in `namespace Old`, the equation with its proof, then the new theorem by `rw [← eq]; exact Old.<theorem>`.
    None when the pieces are not there. The files it takes apart are code's (a certified proof, a signed statement:
    `page_lean.parse` reads code's own format, R-235), and what it writes is graded by the certificate check before any
    mark. Tests: tests/test_review.py."""
    old = page_lean.parse(old_solution)
    new = page_lean.parse(new_lean)
    eq = page_lean.parse(eq_solution)
    m = re.search(r"theorem\s+(review_eq_\S+)\s*:", eq["body"] or "")
    if not (old["namespaced"] and new["namespaced"] and m):
        return None
    eq_name = m.group(1)
    eq_old = re.search(r"namespace Old\n(.*?)\nend Old", eq_solution, re.S)
    if not eq_old:
        return None
    from agents.search import frozen_header
    try:
        header = frozen_header(new_lean, theorem)          # read by Lean (the caller asked it first)
    except ValueError:
        return None
    old_body = (old["body"] or "")
    lines = [page_lean.HEAD, "", "namespace Page", ""]
    for s in new["sections"]:
        lines += [page_lean.section(s["names"], s["decl"]), ""]
    lines += ["namespace Old", eq_old.group(1).strip(), "", old_body.strip(), "end Old", "", eq["body"].strip(), "",
              header + f"\n  rw [← {eq_name}]\n  exact Old.{theorem}", "", "end Page", ""]
    return "\n".join(lines)
