"""Experimenter: tests a statement by computation in the sandbox (RFC §5.7). It may set no mark; what it finds is an
`evidence` event, and the claim stays open (R-7).

Short turns, as in the proof search: the model writes a program under a contract, the sandbox runs it,
and a failure goes back to the model as the last lines of output, at most `turns` times. The text the page shows is
composed in code from the program's last line (agents/schemas.evidence_text), never by the model. The mathematician's
own worked examples are re-run first, because a disagreement there usually means the ink was misread.
"""

from __future__ import annotations

import os
import re
import time

from agents.bus import PageBus, new_id
from agents.context import page_context
from agents.prompts import (EXPERIMENTER, EXPERIMENTER_CONFIRM, EXPERIMENTER_FIX, EXPERIMENTER_RECOMPUTE, EXPERIMENTER_SAME,
                            EXPERIMENTER_WITHDRAWN, page_tools_block)
from agents.views import handle_of, limit, marked, output_event, view
from agents.tools import page_tools, run_with_tools
from agents import edits
from agents.schemas import (evidence_text, extract_program, failing_checks, parse_confirm_line, parse_result_line, parse_same_line,
                            result_flaw, settle_example)

# the languages besides Python the Experimenter's prompt offers, where they run, and what it says each is for
OTHERS = {"sage": "SageMath: elliptic curves, number fields, modular forms, combinatorics, graphs",
          "gap": "GAP: groups, their libraries, representations and characters",
          "gp": "PARI/GP: number theory, class groups, L-functions",
          "maxima": "Maxima: symbolic integrals, sums, limits, differential equations; print the JSON line with print(sconcat(...))$",
          "singular": "Singular: ideals, Gröbner bases, dimensions, singularities; it has if and else, no ?: operator"}


async def grant(sandbox) -> dict:
    """What the sandbox grants a program, from its `/info`, asked once per client: `cores`, the CPU threads of the
    slice every run shares (`cpuQuotaPercent` // 100), this machine's threads when `/info` does not say; `languages`,
    what it runs (`None` when `/info` does not say)."""
    got = getattr(sandbox, "_grant", None)
    if got is not None:
        return got
    try:
        info = await sandbox.info() if hasattr(sandbox, "info") else {}
    except Exception:  # noqa: BLE001  (a sandbox that does not answer: what this machine has)
        info = {}
    info = info if isinstance(info, dict) else {}
    quota = (info.get("limits") or {}).get("cpuQuotaPercent") if isinstance(info.get("limits"), dict) else None
    langs = info.get("languages")
    got = {"cores": max(1, int(quota) // 100) if isinstance(quota, (int, float)) and quota > 0 else (os.cpu_count() or 1),
           "languages": [str(x) for x in langs] if isinstance(langs, list) else None}
    if info and "error" not in info:
        try:
            sandbox._grant = got
        except AttributeError:
            pass
    return got


def languages_told(languages: list[str] | None) -> str:
    """The prompt's sentences on the languages besides Python: those of `OTHERS` the sandbox runs (its `/info`), each
    with what it is for; without any, that only Python runs (a run in another language is refused, and its search ends
    with no turn to fix it). That they are installed is said outright: told only to use them when needed, a model takes
    them for missing and writes their algorithms by hand, wrongly."""
    have = [x for x in OTHERS if x in (languages or [])]
    if not have:
        return "Only ```python runs on this installation."
    return ("Installed here as well, each run by a fence of its own and started in a few seconds, not to be imported or called from Python: "
            + "; ".join(f"```{x} ({OTHERS[x]})" for x in have)
            + ". Write the program in one of them when the task names it, or when it has built in what Python would need you "
              "to write out by hand: its own function is the surer one. Otherwise Python.")


# the sandbox keeps the first 64 kB of each stream (`sandbox.chain.Limits.output_kb`): past that, the last line is lost
TRUNCATED = ("It printed more than 64 kB; only the first 64 kB is kept, so its last line, the JSON object, was lost. "
             "Print less.")

IMPORT_HERE = "import sys; sys.path.insert(0, '.')  # the modules sent beside this program (stevindraw)\n"
# a Python fence that imports Sage is a Sage program: the tool venv has no `sage` module, the container runs it as it stands
IMPORTS_SAGE = re.compile(r"^[ \t]*(?:from|import)[ \t]+sage\b", re.M)
# in a Sage program every number written out is Sage's own, which json refuses: without this the line the rules ask for
# ("checked": 2) cannot be printed. One line, so that a traceback's line is off by one; kept with the program on the record
SAGE_JSON = ("import json as _j; _d = _j.JSONEncoder.default; _j.JSONEncoder.default = lambda s, o: int(o) if isinstance(o, Integer) "
             "else float(o) if isinstance(o, sage.rings.real_mpfr.RealNumber) else _d(s, o)  # Sage's numbers in json\n")
PURPOSE_OF_VERB = {"test examples": "examples", "more examples": "examples", "check my example": "own-example"}


async def _nop(_text: str) -> None:
    return None


async def _program(llm, sandbox, messages: list[dict], *, parse, tags: tuple[str, str], turns: int, wall_s: float,
                   spent: dict, what: str, log, progress, tools=None, page_calls: int = 8, files: dict[str, bytes] | None = None,
                   fix: str = EXPERIMENTER_FIX, parse_rep: bool = False, languages: tuple[str, ...] | None = None,
                   reasoning: dict | None = None, image_png: bytes | None = None) -> dict:
    """The short-turn loop: the model writes a program, the sandbox runs it, a failure goes back as the last lines of
    output. `messages` grows, so the caller can go on with the same conversation. Returns `result` (what `parse` made of
    the last line, or None), `problem` when there is none, and the program, its output and the sandbox's numbers. With
    `tools` (the page tools) the first turn may pull rows from the page before the program is written.

    For a figure (agents/figure.py): `files` go with every run (the stevindraw modules), the files the program left come
    back under `files`, and with `parse_rep` the parser reads the whole report and returns (result, why not). A Redraw
    sends the ink as it is now as `image_png`, with the first turn only: a fix turn is about the program.

    A Python program that imports Sage runs as a Sage program where the container is; `IMPORTS_SAGE` reads Python, not Lean."""
    run = {"result": None, "problem": f"no {what} was written", "turns": 0, "code": None, "language": None, "stdout": "", "sandbox": None,
           "files": {}}
    holder: dict = {"text": ""}              # the model's last program, as it wrote it (file.edit)
    last_lang = None
    for turn in range(1, turns + 1):
        run["turns"] = turn
        before = holder["text"]
        await progress(f"writing {what} · turn {turn} of {turns}" if turn == 1 else f"fixing {what} · turn {turn} of {turns}")
        if turn == 1 and tools:
            r, why = await run_with_tools(llm, messages, tools, tag=tags[0], page_calls=page_calls, log=log, temperature=0.2,
                                          **({"reasoning": reasoning} if reasoning else {}))
            if r is None:
                run["problem"] = why
                break
        elif turn > 1 and holder["text"]:
            # a fix: the model may change its last program with file.edit, sending only what changes
            r, why = await run_with_tools(llm, messages, [edits.text_tool(holder, what="program")], tag=tags[1], lean_calls=8, page_calls=0,
                                          log=log, temperature=0.2, **({"reasoning": reasoning} if reasoning else {}))
            r = r if r is not None else {"content": None, "error": why}
        else:
            r = await llm.chat(messages, temperature=0.2, tag=tags[0] if turn == 1 else tags[1], **({"reasoning": reasoning} if reasoning else {}),
                               **({"image_png": image_png} if image_png is not None and turn == 1 else {}))
        spent["usd"] += r.get("cost") or 0.0
        spent["model"] = r.get("model") or spent.get("model")
        if r.get("content") is None:
            run["problem"] = f"the model did not answer: {r.get('error')}"
            break
        prog = extract_program(r["content"])
        if prog is not None and prog[0] == "python" and not languages and IMPORTS_SAGE.search(prog[1]) \
                and "sage" in ((await grant(sandbox))["languages"] or []):
            prog = ("sage", prog[1])
        if prog is None and last_lang and holder["text"] and holder["text"] != before:
            prog = (last_lang, holder["text"])           # edited with file.edit, not sent again whole
        if prog is not None and languages and prog[0] not in languages:
            prog, why = None, f"the program must be {' or '.join(languages)}"
        else:
            why = "the reply held no fenced program"
        if prog is None:
            run["problem"] = why
            messages += [{"role": "assistant", "content": r["content"]},      # its own reply, whole
                         {"role": "user", "content": fix.format(problem=run["problem"], output="(none)")}]
            continue
        lang, code = prog
        holder["text"], last_lang = code, lang
        if lang == "sage" and "json" in code:
            code = SAGE_JSON + code
        run.update(language=lang, code=code)
        await progress(f"running it in the sandbox · {lang} · up to {int(wall_s)} s")
        # Python runs isolated (-I) in the sandbox, so the files sent beside a program are importable only from here
        run_code = (IMPORT_HERE + code) if files and lang == "python" else code
        rep = await sandbox.run(run_code, language=lang, wall_s=wall_s, **({"files": files} if files else {}))
        # the whole output is kept in the page's log by append_evidence, and the record and the model read its view: the start
        # and the end: a test's start matters as much as its end
        whole = (rep.get("stdout") or "") + (f"\n--- stderr ---\n{rep['stderr']}" if (rep.get("stderr") or "").strip() else "")
        run["stdoutWhole"] = whole
        run["stdout"] = view(whole, "program", handle_of(whole) if len(whole) > limit("program") else None)
        run["files"] = rep.get("files") or {}
        run["sandbox"] = {"backend": rep.get("backend"), "wallS": rep.get("wallS"), "cpuS": rep.get("cpuS"), "memPeakMb": rep.get("memPeakMb"),
                          "exit": rep.get("exit"), "killed": rep.get("killed")}
        messages.append({"role": "assistant", "content": f"```{lang}\n{holder['text']}```"})      # whole: file.edit quotes it exactly
        not_read = None
        if rep.get("exit") != 0:
            run["result"] = None
        elif parse_rep:
            run["result"], not_read = parse(rep)
        else:
            run["result"] = parse(rep.get("stdout") or "")
        if run["result"] is not None:
            run["problem"] = None
            break
        if rep.get("exit") is None:                     # the sandbox itself refused or is down: no turn will fix that
            run["problem"] = rep.get("error") or "the sandbox did not run the program"
            break
        run["problem"] = ({"timeout": f"It was killed at the wall clock ({int(wall_s)} s).", "oom": "It was killed at the memory cap (1 GiB).",
                           "disk": "It wrote too much to its directory."}.get(rep.get("killed"))
                          or (f"It exited with code {rep.get('exit')}." if rep.get("exit") else not_read
                              or (TRUNCATED if rep.get("stdoutTruncated") else "Its last line was not the JSON object the rules ask for.")))
        tail = ((rep.get("stderr") or "") + "\n" + (rep.get("stdout") or "")).strip()     # whole: the fix turn has no more
        # every failed program is kept, so that each can be read afterwards: each turn's code overwrites the last
        run.setdefault("failed", []).append({"turn": turn, "language": lang, "code": code, "problem": run["problem"],
                                             "output": ((rep.get("stderr") or "") + "\n" + (rep.get("stdout") or "")).strip()})
        messages.append({"role": "user", "content": fix.format(problem=run["problem"], output=tail or "(nothing)") + "\n\n"
                         + edits.hint(llm, what="program", after="with a line saying it is changed")})
        last = next((ln.strip() for ln in reversed((rep.get("stderr") or "").splitlines()) if ln.strip()), "")
        log(f"experimenter: {what}, turn {turn} failed: {run['problem']}" + (f" ({last[:160]})" if last else ""))
    return run


async def recheck(llm, sandbox, task: str, witness: str, *, wall_s: float, spent: dict, log=print, progress=_nop) -> dict:
    """A reported counterexample, before the page may call it one: a second program, written in a fresh context that
    holds the statement and the witness and nothing of the first program, evaluates the statement at the witness: a test
    can report a counterexample to a true statement by a parameter of its own, not the statement's. Returns {verdict:
    confirmed | not confirmed | not an instance | not re-checked, why, code, stdout, turns}."""
    messages = [{"role": "system", "content": EXPERIMENTER_CONFIRM.format(wall_s=int(wall_s))},
                {"role": "user", "content": f"{task}\n\nReported counterexample: {witness}"}]
    run = await _program(llm, sandbox, messages, parse=parse_confirm_line, tags=("experimenter.confirm", "experimenter.confirm"), turns=2,
                         wall_s=wall_s, spent=spent, what="a second program for the counterexample", log=log, progress=progress)
    res = run["result"] or {}
    # whole: the why goes back to the Critic and the Experimenter; the output is kept nowhere else
    return {"verdict": res.get("verdict") or "not re-checked", "why": " ".join(str(res.get("why") or run["problem"] or "").split()),
            "code": run["code"], "stdout": run.get("stdoutWhole") or run["stdout"], "turns": run["turns"]}


async def recompute(llm, sandbox, task: str, failing: str, *, wall_s: float, spent: dict, log=print, progress=_nop) -> dict:
    """A reported disagreement, before the page may say an example does not check out: a second program, in a fresh
    context with the task and the values said not to match and nothing of the first program, recomputes those values.
    Returns {verdict: confirmed | not confirmed | not re-checked, why, code, stdout, turns}, as `recheck` does."""
    messages = [{"role": "system", "content": EXPERIMENTER_RECOMPUTE.format(wall_s=int(wall_s))},
                {"role": "user", "content": f"{task}\n\nThe values said not to match: {failing}"}]
    run = await _program(llm, sandbox, messages, parse=parse_confirm_line, tags=("experimenter.confirm", "experimenter.confirm"), turns=2,
                         wall_s=wall_s, spent=spent, what="a second program for the disagreement", log=log, progress=progress)
    res = run["result"] or {}
    return {"verdict": res.get("verdict") or "not re-checked", "why": " ".join(str(res.get("why") or run["problem"] or "").split()),
            "code": run["code"], "stdout": run.get("stdoutWhole") or run["stdout"], "turns": run["turns"]}


async def same_result(llm, sandbox, quoted: str, step: str, *, wall_s: float = 60,
                      log=print, progress=_nop) -> dict:
    """Is a step that quotes a named theorem that theorem written differently? A short program puts both forms in the
    same variables, substitutes what the step fixes, expands and subtracts. Schur's
    inequality quoted as p³ + 9r ≥ 4pq and stated elsewhere for a general exponent t are the same inequality at
    t = 1, and a plain second reading calls them different results.

    This settles algebra, not mathematics, and it grants nothing: the verdict goes to the Critic, which reads the
    passage once more with it in hand and decides alone (invariant 1). Returns {verdict, why, code, stdout, turns}."""
    messages = [{"role": "system", "content": EXPERIMENTER_SAME.format(wall_s=int(wall_s))},
                {"role": "user", "content": f"The named theorem, verbatim from the source:\n“{' '.join(quoted.split())}”\n\n"
                                            f"The step that quotes it:\n{' '.join(step.split())}"}]
    run = await _program(llm, sandbox, messages, parse=parse_same_line, tags=("experimenter.same", "experimenter.same"), turns=2,
                         wall_s=wall_s, spent={"usd": 0.0, "model": None},
                         what="a program comparing the two forms", log=log, progress=progress)
    res = run["result"] or {}
    out = {"verdict": res.get("verdict") or "undecided", "why": " ".join(str(res.get("why") or run["problem"] or "").split()),
           "code": run["code"], "stdout": run.get("stdoutWhole") or run["stdout"], "turns": run["turns"]}
    log(f"experimenter: the step against the theorem it names: {out['verdict']}" + (f" ({out['why'][:120]})" if out["why"] else ""))
    return out


async def experiment(llm, sandbox, task: str, *, purpose: str, turns: int = 4, wall_s: float = 60,
                     log=print, progress=_nop, tools=None, page_calls: int = 8) -> dict:
    """Run one experiment to a result. Always returns a dict with `status` and `text`; a run that could not be made
    to work ends `failed`, with the reason, so the page never waits on it (R-49). A counterexample is only reported
    as one after `recheck` confirmed it, and an example as not checking out only after its checks say so (code sets the
    status from them, `schemas.settle_example`) and `recompute` confirmed it; one that fails goes back to the first
    program's author once, with the reason, and what is still unconfirmed after that ends `inconclusive` with the witness
    or the values under `withdrawn`."""
    from agents.figure import from_files, stevindraw_files     # here: agents.figure builds on this module
    given = await grant(sandbox)
    system = EXPERIMENTER.format(cores=given["cores"], wall_s=int(wall_s), languages=languages_told(given["languages"]),
                                 page_tools=page_tools_block(page_calls if tools else None))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    out = {"purpose": purpose, "status": "failed", "turns": 0, "cost": 0.0, "seconds": 0.0, "model": None, "code": None,
           "language": None, "stdout": "", "sandbox": None}
    spent = {"usd": 0.0, "model": None}
    t0 = time.monotonic()
    problem, rechecks, final = "no program was written", [], None
    while out["turns"] < turns:
        run = await _program(llm, sandbox, messages, parse=parse_result_line, tags=("experimenter" if not out["turns"] else "experimenter.fix", "experimenter.fix"),
                             turns=turns - out["turns"], tools=tools if not out["turns"] else None, page_calls=page_calls,
                             wall_s=wall_s, spent=spent, what="a program", log=log, progress=progress,
                             files=stevindraw_files())
        out["turns"] += run["turns"]
        out.setdefault("failed", []).extend(run.get("failed") or [])
        if run["result"] is not None:                   # a plot the program drew beside its result goes on the page with it
            out["figure"] = from_files(run["files"], run["code"])
        out.update({k: run[k] for k in ("code", "language", "stdout", "stdoutWhole", "sandbox") if run.get(k) is not None})
        result, problem = run["result"], run["problem"]
        if result is None:                              # a correction that did not run leaves the withdrawn result standing
            break
        result = settle_example(result)                 # an example's status is its checks', not the program's word
        final = result
        flaw = result_flaw(result)
        if flaw is None and result["status"] == "disagrees":
            failing = failing_checks(result)
            await progress("an example was reported not to check out · a second program recomputes it")
            check = await recompute(llm, sandbox, task, failing, wall_s=wall_s, spent=spent, log=log, progress=progress)
            rechecks.append({"disagreement": failing, **check})
            log(f"experimenter: disagreement {failing[:80]!r}: {check['verdict']}" + (f" ({check['why'][:120]})" if check["why"] else ""))
            if check["verdict"] == "confirmed":
                break
            flaw = ("a second program recomputed the values from the example's own data, and they matched what was stated"
                    if check["verdict"] == "not confirmed" else "a second program could not recompute the values")
            flaw += f": {check['why']}" if check["why"] else ""
        elif flaw is None and result["status"] != "counterexample":
            break
        elif flaw is None:
            await progress("a counterexample was reported · a second program checks it")
            check = await recheck(llm, sandbox, task, str(result["counterexample"]), wall_s=wall_s, spent=spent,
                                  log=log, progress=progress)
            rechecks.append({"counterexample": str(result["counterexample"]), **check})
            log(f"experimenter: counterexample {str(result['counterexample'])[:80]!r}: {check['verdict']}" + (f" ({check['why'][:120]})" if check["why"] else ""))
            if check["verdict"] == "confirmed":
                break
            flaw = {"not confirmed": "a second program evaluated the statement at it, and the statement held there",
                    "not an instance": "it is not an object the statement speaks about, so it cannot contradict it"}.get(
                        check["verdict"], "a second program could not evaluate the statement at it") + (f": {check['why']}" if check["why"] else "")
        disagreed = result["status"] == "disagrees" and bool(rechecks)
        withdrawn = result.get("counterexample") if not disagreed else failing_checks(result)
        final = {"status": "inconclusive", "bound": result.get("bound"), "checked": result.get("checked"), "counterexample": None,
                  "value": result.get("value"), "withdrawn": None if withdrawn is None else str(withdrawn),
                  "notes": ("a reported disagreement did not survive a second program" if disagreed
                            else "a reported counterexample did not survive a second program" if rechecks
                            else "the test program's result disagreed with itself")}
        if len(rechecks) >= 2 or out["turns"] >= turns or (rechecks and rechecks[-1]["verdict"] == "not re-checked"):
            break
        what = (f"that the example does not check out ({withdrawn})" if disagreed
                else f"the counterexample {withdrawn}" if withdrawn is not None else f"the status \"{result['status']}\"")
        messages.append({"role": "user", "content": EXPERIMENTER_WITHDRAWN.format(what=what, flaw=flaw)})
        log(f"experimenter: the result goes back to its author: {flaw[:160]}")
    if final is not None:
        out.update(status=final["status"], bound=final.get("bound"), checked=final.get("checked"), counterexample=final.get("counterexample"),
                   value=final.get("value"), notes=final.get("notes"), withdrawn=final.get("withdrawn"))
        out["text"] = evidence_text(final, confirmed=bool(rechecks) and rechecks[-1]["verdict"] == "confirmed")
    else:
        out["text"] = ("no result: " + problem)[:160]
    if rechecks:
        out["rechecks"] = rechecks
    out["model"] = spent["model"]
    out["seconds"] = round(time.monotonic() - t0, 2)
    out["cost"] = round(spent["usd"], 6)
    return out


async def append_evidence(bus, claim_id: str, result: dict, **ids) -> dict:
    """The `evidence` event, after the program's whole output is kept as an `output` event when the record
    holds only its view; the evidence names it as `outputId`."""
    for f in result.get("failed") or []:            # each failed program on the row, as a run's output is
        try:
            await bus.append(output_event(f"Turn {f['turn']}, did not produce a result: {f['problem']}\n\n```{f['language']}\n{f['code']}\n```\n\n"
                                          f"Output:\n{f['output'] or '(nothing)'}\n", "program", claim_id, tool=f"failed program, turn {f['turn']}"))
        except Exception:  # noqa: BLE001  (the evidence stands without them)
            pass
    whole = result.get("stdoutWhole") or ""
    if len(whole) > limit("program"):
        try:
            await bus.append(output_event(whole, "program", claim_id, tool="sandbox"))
            result = {**result, "outputId": handle_of(whole)}
        except Exception:  # noqa: BLE001  (the evidence stands without it; its view says the rest was not kept)
            pass
    return await bus.append(evidence_event(claim_id, result, **ids))


def evidence_event(claim_id: str, result: dict, *, reply_id: str | None = None, example_id: str | None = None,
                   request_id: str | None = None) -> dict:
    ev = {"type": "evidence", "id": new_id("ev"), "claimId": claim_id, "author": "experimenter",
          **{k: result.get(k) for k in ("purpose", "status", "text", "bound", "checked", "counterexample", "value", "notes", "code",
                                        "stdout", "sandbox", "turns", "language", "model", "seconds", "cost")},
          **{k: result[k] for k in ("withdrawn", "rechecks", "outputId") if result.get(k)}}
    if reply_id:
        ev["replyId"] = reply_id
    if example_id:
        ev["exampleId"] = example_id
    if request_id:
        ev["requestId"] = request_id
    return ev


def task_for(claim: dict, page_claims: list[dict], *, purpose: str, example: dict | None = None) -> str:
    symbols = "; ".join(f"{k}: {v}" for k, v in (claim.get("symbols") or {}).items()) or "(none)"
    head = f"{page_context(claim, page_claims)}\n\nSymbols as used on the page: {symbols}\n\n"
    if purpose == "own-example":
        ex = example or claim
        about = "" if ex is claim else f"\n\nIt is meant as an example of this claim: {claim['prose']}"
        return (head + f"The mathematician worked this example by hand:\n{ex['prose']}{about}\n\nRecompute it exactly and report "
                       f"\"agrees\" or \"disagrees\", with the recomputed numbers in `value`.")
    return head + (f"Statement to test ({claim.get('kind') or 'claim'}): {claim['prose']}\n\nSearch for a counterexample: small cases "
                   f"exhaustively, then larger ones by sampling. Report the smallest counterexample, or \"no counterexample\" with the bound.")


async def test(bus: PageBus, llm, sandbox, claim: dict, page_claims: list[dict], *, verb: str, budget: dict, log=print,
               progress=_nop, request_id: str | None = None) -> list[dict]:
    """A tap on "test examples", "more examples" or "check my example": one evidence event per experiment, the
    mathematician's own examples first. Every path appends at least one event, a failure too."""
    purpose = PURPOSE_OF_VERB.get(verb, "examples")
    kw = dict(turns=int(budget.get("turns", 4)), wall_s=float(budget.get("wall_s", 60)),
              log=log, progress=progress, tools=page_tools(bus, page=getattr(bus, "page", None)), page_calls=int(budget.get("page_calls", 8)))
    from agents.figure import put_on_page
    events = []

    async def append(res: dict, **ids) -> dict:
        ev = await append_evidence(bus, claim["id"], res, **ids)
        if res.get("figure"):
            await put_on_page(bus, claim["id"], {**res["figure"], **{k: res.get(k) for k in ("sandbox", "turns", "model", "seconds", "cost")}},
                              author="experimenter", log=log, evidence_id=ev["id"])
        return ev
    if purpose == "own-example":
        res = await experiment(llm, sandbox, task_for(claim, page_claims, purpose="own-example"), purpose="own-example", **kw)
        return [await append(res, request_id=request_id)]
    mine = [c for c in page_claims if c.get("kind") == "example" and (claim["short"] in (c.get("dependsOn") or [])
                                                                    or (claim.get("ref") and claim["ref"] in (c.get("dependsOn") or []))
                                                                    or c.get("recognitionId") == claim.get("recognitionId"))][:2]
    for ex in mine if verb == "test examples" else []:
        await progress(f"re-running your example “{ex['short']}” first")
        res = await experiment(llm, sandbox, task_for(claim, page_claims, purpose="own-example", example=ex), purpose="own-example", **kw)
        events.append(await append(res, example_id=ex["id"]))
    res = await experiment(llm, sandbox, task_for(claim, page_claims, purpose="examples"), purpose="examples", **kw)
    events.append(await append(res, request_id=request_id))   # the last one closes the request
    return events
