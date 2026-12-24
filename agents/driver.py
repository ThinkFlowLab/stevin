"""The driver: the agents on one page of one board, any example. By default it takes the mathematician's
taps in the browser (invariant 8: nothing blocks); with `--answers` it runs headless from a
scripted answers file.

    ./stevinctl agents start --board sum-free --page 4 [--idle 1800]      (background; stop, status, log)
    uv run python -m agents.driver --board sum-free --page 4 [--idle 1800]
    uv run python -m agents.driver --board sum-free --page 2 --answers tests/fixtures/agents/answers.json
        [--recognitions r-…,r-…] [--oracle <short>=<file.lean>] [--fake tests/fixtures/agents/fake_llm.json] [--dry]

Order per claim: Formaliser (statement and read-back), then the signature, then the proof search, then the
Critic. The Librarian searches on a Literature tap, in a lane of its own, and never unasked. With an
answers file the signature and the search decision come from the file; interactively the Conjecturer's
questions wait for the browser's `answer`, a claim is worked when the browser sends a `request` with the
verb `formalise` or `prove` (a tap on a row), or `reformalise` (the read-back's Re-formalize,
which replaces an unsigned statement by a new one at another temperature); a read-back waiting for its signature
does not hold the driver, the browser's `signature` is one more trigger and the search starts then (R-10).
While idle it also reads every new lasso (a `recognition` event) with the Conjecturer, so its reading and
claims appear in the margin. Jobs on different claims run at once, one job per claim at a time
(`interactive_loop`); the loop ends after `--idle` seconds with nothing running and no request, signature or lasso. The margin is printed at the end and the numbers go to `--out`.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import hashlib
import contextlib
import json
import re
import signal
import sys
import time
import tomllib
from pathlib import Path

from agents import coverage, forecast_live, lean_read, lean_uses, leanfile, portable, since, well_formed
from agents import assemble, cas_route, contexts, chair, tentative, work, sheet, toolkit, tree, conjecturer, critic, exercise, experimenter, faults, figure, formaliser, genius, librarian, planner, retriever, search
from agents import review as review_job
from agents import editing
from agents import fix as fix_round
from agents import notices, plan_edits
from agents import research
from agents import source_review
from agents import assumptions as page_assumptions, definitions, page_lean
from agents.schemas import extract_json
from agents.lean_tools import config as lean_config, lean_tools
from agents.tools import Tool, page_tools, params, run_with_tools
from agents.bus import PageBus, new_id
from agents import papers as papers_job
from agents import report_writer
from kernel import leanid
from agents.kernel_client import KernelClient, WithRepl, given_back
from search import client as services
from agents.context import AT_WORK, MY_WORK, TAP_ANSWERS, working_on, named_rows, note_block, notes_for, outcome_block, page_context, papers_block, route_block, set_page_papers, set_page_render, set_page_sources
from agents.views import limit as view_limit, marked
from server.papers import live as page_papers_live, named_results
from agents.ledger import Budget, Ledger
from server import typed as typed_text
from agents.told import CostBus, Counting, Told, Via
from agents.llm import LLM, FakeLLM, Recording, Replaying, seed_hidden
from corpus.egress import Egress
from sandbox.client import SandboxClient
from server.marks import (ANSWER_VERBS, CRITIC_VERBS, EXERCISE_VERBS, VERIFY_VERBS, EXPERIMENTER_VERBS, FIGURE_VERBS, HINT_VERBS, FORMAL_VERBS, GENIUS_VERBS, LIBRARIAN_VERBS, PLAN_VERBS, REQUEST_VERBS_WORKED, RESEARCH_VERBS,
                          formalisable, lane_of, worked)
from server.negation import negation
from server import consent, pipeline
from server import tutor as tutor_page
from server import defs as page_defs
from server.config import choice_line, choose_kernel, kernel_urls, mathlib_rev, role_config, load_config as load_endpoints
from server import stevinlog
from server.store import parse_log, reading

ROOT = Path(__file__).resolve().parent.parent
WORKED_VERBS = REQUEST_VERBS_WORKED       # server/marks.py names them: the Formaliser's, the Genius's, the Experimenter's


LANES_BUILT = ("formal", "experimenter", "genius", "librarian", "research", "critic", "exercise", "section")      # exercise: Check answer


AGENT_OF_LANE = {"formal": "Formaliser", "genius": "Genius", "experimenter": "Experimenter", "librarian": "Librarian", "critic": "Critic",
                 "research": "Librarian", "papers": "Librarian", "exercise": "Formaliser", "review": "Formaliser", "section": "Chair"}       # a paper's reading (agents/papers.py)


class JobTicker:
    """The live count of a job's model call on its row: what the Chair's panel shows, for every agent that reasons at
    length. Sent through the bus's `notify` (a `ticker` with the row and the lane), passed on by the server to the page's
    browsers and never logged; the row shows the tokens thought and written, the money, the rate and the seconds, and a
    Stop that is the lane's second tap (R-76). A call that writes for an hour must not leave the page silent."""

    def __init__(self, bus, claim_id: str, lane: str, verb: str):
        self.notify = getattr(bus, "notify", None)
        self.claim_id, self.lane, self.verb = claim_id, lane, verb

    async def tick(self, role: str | None, tag: str, c: dict, start: float) -> None:
        if self.notify is None:
            return
        secs = max(0.001, time.monotonic() - start)
        out = int(c.get("thinking") or 0) + int(c.get("answer") or 0)
        await self.notify({"type": "ticker", "claimId": self.claim_id, "lane": self.lane, "verb": self.verb,
                           "agent": AGENT_OF_ROLE.get(role or "", role or "agent"), "tag": tag,
                           "in": int(c.get("in") or 0), "thinking": int(c.get("thinking") or 0), "answer": int(c.get("answer") or 0),
                           "usd": round(float(c.get("usd") or 0), 5), "seconds": round(secs, 1), "rate": round(out / secs),
                           # which call: a row's tree has dozens at once, and the row adds them up
                           "call": f"{tag}@{start:.4f}", **({"final": True} if c.get("final") else {}),
                           # which of the Formaliser's tasks the call is part of: its line on the row's overview (R-291)
                           **({"task": t} if (t := work.live_task()) else {}),
                           # a call asked a second time says why ("no answer for 120 s from …; asked elsewhere")
                           **({"note": str(c["note"])} if c.get("note") else {})})


AGENT_OF_ROLE = {"formaliser": "Formaliser", "planner": "Formaliser (planning)", "genius": "Genius", "critic": "Critic",
                 "verifier": "Critic", "experimenter": "Experimenter", "librarian": "Librarian", "conjecturer": "Conjecturer"}


async def begin_told(ctx: dict, claim: dict, tick=None, lane: str = "formal") -> tuple[dict, Told]:
    """A job's context: the same `ctx` with every model client counted into a fresh `Told`, filled with what the page's
    index lists for this row at this moment (the agents build the same index from the same fold)."""
    told = Told()
    # what the page's jobs share lives on the base ctx, before the copy below, or each job locks and counts on its own
    ctx.setdefault("first_locks", {})
    ctx.setdefault("trees", {})
    ctx.setdefault("background", set())
    ctx.setdefault("certifying", set())          # the tentative proofs' certificate checks (`certify_later`)
    ctx.setdefault("negations", {})
    tree_slots(ctx)
    # a job starts: the installation is in use, so one provider may be probed if none was in the last hour
    # (agents/provider_scan.hourly_probe; it runs beside the job and never holds it)
    from agents.provider_scan import hourly_probe
    probe = asyncio.create_task(hourly_probe(say=ctx.get("log") or (lambda _l: None)))
    ctx["background"].add(probe)
    probe.add_done_callback(ctx["background"].discard)
    state = await ctx["bus"].state()
    await job_papers(ctx["bus"], state)         # the page's papers, and the results its notes name, for this job
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    told.job = new_id("jb")
    if cur:
        page_context(cur, state["claims"], told=told)
        told.statement = cur.get("statementId")
    # the page's models and effort as they stand when the job begins (a `setting` event): a change reaches
    # the next job and leaves this one alone
    settings = state.get("settings") or {}
    llm_with = ctx.get("llm_with")
    llm_for = (lambda role: llm_with(role, settings)) if llm_with else ctx["llm_for"]
    if ctx.get("choice"):
        told.models = ctx["choice"](settings)
    told.consent = consent.stamp()
    # the search services' calls are named in this job's record too: the client has no ctx, so a ContextVar
    # of this job's task, as the page's papers are; a tree node sets its own inside its own task
    told.search_token = services.WENT.set(told.went)
    out = {**ctx, "llm_for": lambda role: Counting(llm_for(role), told, role, tick), "llm_with": None, "bus": CostBus(ctx["bus"], told),
           "told": told,            # the job's own record, for a request it leaves to be charged to it (`forJob`)
           # the page's own bus and kernel: what a check that outlives the job uses (`certify_later`, R-272)
           "page_bus": ctx.get("page_bus", ctx["bus"]), "page_kernel": ctx.get("page_kernel", ctx.get("kernel"))}
    dest = ctx.get("dest") or {}               # where the kernel, the sandbox and the gateway are (driver start, invariant 6)
    for key, comp in (("kernel", "kernel"), ("sandbox", "experiments")):
        if ctx.get(key) is not None and comp in dest:
            out[key] = Via(ctx[key], told, comp, *dest[comp])
    if out.get("kernel") is not None:
        # the job's REPL (kernel/repl.py): one for the job a tap started, the steps of its plan included, which would else
        # wait for the REPL their own row holds; given back in end_told
        bus = ctx["bus"]
        row = ctx["kernel"]
        if isinstance(row, WithRepl):
            out["kernel"] = WithRepl(out["kernel"], row.session, row._waiting)
        else:
            mark = f"{getattr(bus, 'board', '')}/{getattr(bus, 'page', '')}/{claim['id']}/{told.job}"
            out["kernel"] = told.repl = WithRepl(out["kernel"], "j" + hashlib.sha256(mark.encode()).hexdigest()[:24],
                                                 lambda why: say_waiting(bus, claim["id"], lane, why))
    set_page_render(out.get("sandbox"))       # paper.look renders a paper's page there (agents/tools.paper_tools)
    if ctx.get("online") is not None and "literature" in dest:
        import dataclasses
        out["online"] = dataclasses.replace(ctx["online"], egress=Via(ctx["online"].egress, told, "literature", *dest["literature"]))
    return out, told


async def job_papers(bus, state: dict) -> None:
    """Set the page's papers for the job about to run (agents/context.PAGE_PAPERS): the ones on the page and readable, and
    every result a note names in one of them, fetched in full from the server now, so that a note's "use Lemma 4.1 of r1"
    reaches the job as the paper states it (doc/spec/5-agents/papers.md)."""
    papers = page_papers_live(state.get("papers") or [])
    named: dict[str, list[dict]] = {}
    if papers and hasattr(bus, "session"):
        for c in state.get("claims") or []:
            if c.get("kind") != "note":
                continue
            for r in named_results(c.get("prose") or "", papers):
                if not r.get("why"):
                    try:
                        async with bus.session.get(f"{bus.http}/api/pages/{bus.board}/{bus.page}/papers/{r['paperId']}/at",
                                                   params={"at": r["at"]}) as resp:
                            got = await resp.json()
                        if resp.status == 200:
                            r = {**r, "text": got.get("text") or "",        # whole: the prover reads the notes in turns without tools
                                 "source": got.get("source")}
                        else:
                            r = {**r, "why": got.get("error") or f"not found ({resp.status})"}
                    except Exception as e:  # noqa: BLE001
                        r = {**r, "why": f"the paper could not be read: {type(e).__name__}"}
                named.setdefault(c["id"], []).append(r)
    set_page_papers(papers, named)
    set_page_sources(state.get("sources"))


async def say_waiting(bus, claim_id: str, lane: str, why: str | None) -> None:
    """On the row, that its job waits for a Lean and why, and that it goes on (invariant 8: every wait is visible)."""
    agent = AGENT_OF_LANE.get(lane, "agent")
    await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim_id, "author": agent.lower(), "agent": agent, "lane": lane,
                      "text": f"waiting for Lean: {why}" if why else "Lean is free; going on"})


async def stay_here(kernel, every: float = 60.0) -> None:
    """The kernel told that this driver runs, every minute, so that its REPLs are ready before a job needs one."""
    driver = new_id("drv")
    while True:
        with contextlib.suppress(Exception):
            await kernel.repls(driver=driver)
        await asyncio.sleep(every)


async def end_told(ctx: dict, claim: dict, told: Told, *, lane: str, verb: str, status: str, seconds: float, request_id: str | None = None) -> None:
    """The `told` event, the record of what the job was given: written whichever way the job ended, since it is evidence."""
    if told.repl is not None:                  # the job a tap started: its REPL goes to the next (agents/kernel_client.WithRepl)
        told.repl.done()
    if told.search_token is not None:          # the caller's own record catches the caller's searches again
        try:
            services.WENT.reset(told.search_token)
        except ValueError:                      # ended in another context than it began: that context ends with it
            pass
        told.search_token = None
    ev = {"type": "told", "id": new_id("td"), "claimId": claim["id"], "author": "driver", "lane": lane, "verb": verb, "agent": AGENT_OF_LANE.get(lane, "agent"),
          "status": str(status)[:160], "seconds": round(seconds, 1), **told.event()}
    if request_id:
        ev["requestId"] = request_id
    try:
        await ctx["bus"].append(ev)
        ctx["log"](f"{name(claim)}: {verb} · {told.line()} · {ev['seconds']} s")
    except Exception as e:  # noqa: BLE001
        ctx["log"](f"{name(claim)}: the told record was not written: {type(e).__name__}: {e}")


def name(c: dict) -> str:
    """How a log line names a row: its identifier as the page shows it (c3) and its short; a raw claim event has no ref yet."""
    return f"{c['ref']} {c['short']}" if c.get("ref") else c["short"]


def closing_notes(claim_id: str, lane: str, status: str, error: str, cur: dict | None, ended: dict | None = None,
                  first: dict | None = None, count: int = 0, verb: str | None = None) -> list[dict]:
    """The notes that end a job's lane, whichever way the job ended. A fault in its chain (`error`, from agents/faults.py)
    that left the job without what it was asked for: one note that carries it, so the row shows the warning sign,
    with how to recover or why it cannot be, and the time of the first fault (`errorTs`), where "the log"
    opens. A job that did what it was asked despite faults: they were worked around, and the note counts them
    (`retried`). A job that ended without what it was asked for (`ended`, faults.outcome): one note with its `reason` and
    `outputs`, which the row's small print shows. Otherwise the lane's notes still in force are closed with
    the job's status, and a lane with none needs nothing."""
    base = {"type": "progress", "claimId": claim_id, "author": "driver", "lane": lane, "text": str(status)[:160], "done": True}
    why = {k: v for k, v in (ended or {}).items() if v and k in ("reason", "outputs")}
    retried = {}
    if error and faults.delivered(status):
        error, retried = "", {"retried": max(1, count)}
    if error:
        how, why_not = faults.recovery(first, lane=lane, verb=verb)
        why.update({k: v for k, v in (("how", how), ("whyNot", why_not), ("errorTs", (first or {}).get("ts"))) if v})
    if error or why or retried:
        return [{**base, "id": new_id("pg"), "agent": AGENT_OF_LANE.get(lane, "agent"), **({"error": error} if error else {}), **why, **retried}]
    return [{**base, "id": new_id("pg"), "agent": n.get("agent") or "agent"}
            for n in ((cur or {}).get("record") or {}).get("notes") or [] if n.get("lane") == lane]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)
    stevinlog.write(" ".join(str(x) for x in a))          # and into the central log, with this driver's page (main)


def maximal_recognitions(recs: list[dict]) -> list[dict]:
    """The recognitions whose stroke sets are not contained in another's: the lassos of whole blocks."""
    sets = [(r, set(r.get("strokeIds", []))) for r in recs if reading(r)]
    out = []
    for r, s in sets:
        if not any(s < t for _, t in sets):
            if not any(set(o.get("strokeIds", [])) == s for o in out):
                out.append(r)
    return out


async def run(args, report: dict | None = None) -> dict:
    """The run; `report` (the caller's dict) is filled as it goes, so an interrupted run still leaves a record."""
    report = report if report is not None else {}
    loop = asyncio.get_running_loop()
    me = asyncio.current_task()
    try:                                   # stevinctl stop or a kill: cancel the run, the report is written by main()
        loop.add_signal_handler(signal.SIGTERM, lambda: (report.__setitem__("stopped", "SIGTERM"), me.cancel()))
    except (NotImplementedError, RuntimeError):
        pass
    try:
        return await _run(args, report)
    finally:
        await given_back()
        try:
            loop.remove_signal_handler(signal.SIGTERM)
        except (NotImplementedError, RuntimeError):
            pass


async def watch_ceiling(ledger: Ledger, cap: float, reached, every: float = 0.5) -> None:
    """Calls `reached()` once the ledger's cost is at `cap` (`--max-usd`)."""
    while ledger.cost_usd < cap:
        await asyncio.sleep(every)
    reached()


async def _run(args, report: dict) -> dict:
    endpoints = load_endpoints()                               # with this machine's endpoints.local.toml, as the server reads it
    consent.require_stated(endpoints, consent.egress_config(), who="driver")
    budgets = tomllib.loads((ROOT / "config" / "budgets.toml").read_text())
    page_calls = int(budgets.get("tools", {}).get("page_calls", 8))        # the page tools' cap per job, one setting for every agent
    for section in ("genius", "experimenter", "attack"):
        budgets.setdefault(section, {}).setdefault("page_calls", page_calls)
    ledger = Ledger.from_config(budgets.get("session", {}))
    cap = getattr(args, "max_usd", None)
    if cap:                                # a scripted run's own ceiling, for measurements: every
        me = asyncio.current_task()        # job stops once the ledger reaches it; what is in flight then is the overshoot

        def reached():
            report["stopped"] = f"the run's ceiling of ${cap:.2f} was reached (${ledger.cost_usd:.4f})"
            log(report["stopped"] + "; every job stopped")
            report["ledger"] = ledger.summary()
            me.cancel()
        watcher = asyncio.create_task(watch_ceiling(ledger, cap, reached))
        me.add_done_callback(lambda _t: watcher.cancel())
    interactive = not getattr(args, "answers", None)          # taps in the browser unless an answers file scripts them
    answers = conjecturer.Answers(json.loads(Path(args.answers).read_text()) if args.answers else None)
    oracles = dict(o.split("=", 1) for o in (args.oracle or []))
    server = args.server or f"http://127.0.0.1:{endpoints['server']['port']}"
    if getattr(args, "kernel", None):
        kernel_url, passed = args.kernel, []
    else:                                                     # the first kernel fit to use, a server's before the workspace's own,
        urls = consent.allowed_urls(endpoints, "kernel")       # among those consent allows (invariant 6)
        kernel_url, passed = await choose_kernel(urls, mathlib_rev(endpoints)) if urls else ("", [str(consent.Off("kernel"))])
    kernel = KernelClient(kernel_url)
    here = asyncio.create_task(stay_here(kernel))
    asyncio.current_task().add_done_callback(lambda _t: here.cancel())

    llms: dict = {}
    seed_hidden((endpoints.get("models") or {}).get("hidden_reasoning"))   # a driver's first call is covered too

    def llm_for(role: str, settings: dict | None = None):
        """One client per role and model for the whole run (a scripted model's `once` replies must not come back on the
        next call); the page's settings choose the model and the effort (server/config.role_config)."""
        if args.fake:
            key, cfg = (role,), None
        else:
            # the role's table, or its `local` one, as consent allows at this job's start (invariant 6); NotAllowed says why
            try:
                cfg = consent.model_table(role_config(endpoints["agents"], role, settings, hosts=endpoints.get("hosts"),
                                                      upstreams=endpoints.get("upstream")))
            except consent.NotAllowed:
                consent.refused("models", "An agent could not work.")
                raise
            key = (role, cfg["url"], cfg["model"], json.dumps(cfg.get("reasoning"), sort_keys=True))
        if key not in llms:
            llms[key] = FakeLLM(json.loads(Path(args.fake).read_text()), ledger) if args.fake \
                else LLM(cfg, endpoints["proxy"], ledger, name=role, log=log)
            if getattr(args, "replay", None):            # the recorded replies, at a host's latency and speed (llm.Replaying)
                llms[key] = Replaying(llms[key], replayed, role, ledger, latency_s=args.replay_latency, tok_s=args.replay_tps)
            elif getattr(args, "record", None):          # every call written whole (llm.Recording)
                llms[key] = Recording(llms[key], Path(args.record), role)
        return llms[key]

    replayed = [json.loads(x) for x in Path(args.replay).read_text().splitlines() if x.strip()] \
        if getattr(args, "replay", None) else []

    sandbox = SandboxClient(getattr(args, "sandbox", None) or next(iter(consent.allowed_urls(endpoints, "experiments")), ""))
    # the Chair's Python over the page's records: only a sandbox on a machine the author controls, since the
    # records stay where the workspace runs (invariant 6), whatever the consent for experiments
    mine = next((str(e["url"]).rstrip("/") for e in consent.candidates(endpoints, "experiments") if e.get("controlled") is True), "")
    records_sandbox = SandboxClient(getattr(args, "sandbox", None) or mine) if (getattr(args, "sandbox", None) or mine) else None
    lib = endpoints.get("librarian", {})
    online = None
    if lib.get("online") and not args.fake and not getattr(args, "offline", False):     # keyword lookups through the egress gateway
        online = librarian.Online(egress=Egress(), sandbox_url=sandbox.url, services=tuple(lib.get("services", ("arxiv", "zbmath"))),
                                  max_fetch=int(lib.get("max_fetch", 2)), max_lookups=int(lib.get("max_lookups_per_claim", 50)),
                                  max_per_page=int(lib.get("max_lookups_per_page", 500)))

    log(f"kernel {kernel_url}" + "".join(f" · passed over {p}" for p in passed))
    report.update({"date": time.strftime("%Y-%m-%d %H:%M"), "board": args.board, "page": args.page, "claims": [], "fake": bool(args.fake),
                   "kernel": kernel_url,
                   "interactive": interactive, "ledger": ledger.summary()})
    async with PageBus(server, args.board, args.page, author="agents", log=log, branch=getattr(args, "branch", None)) as bus:
        state = await bus.state(strokes=True)
        recs = maximal_recognitions(state.get("recognitions", []))
        if args.recognitions:
            wanted = set(args.recognitions.split(","))
            recs = [r for r in state["recognitions"] if r["id"] in wanted]
        since = int(getattr(args, "since", 0) or 0)
        if since:                                     # started by the server for a lasso: not the page's history
            recs = [r for r in recs if int(r.get("ts") or r.get("t0") or 0) >= since]
        log(f"page {args.board}/{args.page}: {len(state['strokes'])} strokes, {len(state['recognitions'])} recognitions, "
            f"{len(recs)} to read, {len(state.get('claims', []))} claims already")

        # 1. Conjecturer: one reading per recognition not yet read
        claims = list(state.get("claims", []))
        read_ids = {c.get("recognitionId") for c in claims}
        # `llm_with` and `choice`: the page's models and effort, taken at the start of each job (begin_told)
        def dest_of(component: str, url: str) -> tuple[str, bool] | None:
            e = next((e for e in consent.candidates(endpoints, component) if str(e["url"]).rstrip("/") == url.rstrip("/")), None) if url else None
            return (e.get("machine") or e["name"], e.get("controlled") is True) if e else ((url, False) if url else None)
        dest = {k: v for k, v in (("kernel", dest_of("kernel", kernel_url)), ("experiments", dest_of("experiments", sandbox.url)),
                                  ("literature", ("the egress gateway: " + ", ".join(online.services), False) if online else None)) if v}
        ctx = dict(bus=bus, dest=dest, llm_for=llm_for, llm_with=llm_for, choice=lambda st: choice_line(endpoints["agents"], st),
                   kernel=kernel, ledger=ledger, oracles=oracles, log=log, answers=answers,
                   sandbox=sandbox, records_sandbox=records_sandbox, budgets=budgets, online=online, since=since)
        # shared by every job of this driver (each job's ctx is a copy of this one): proof searches at once
        ctx["formal_slots"] = asyncio.Semaphore(int(budgets.get("formal", {}).get("max_concurrent", 8)))
        for r in recs:
            if r["id"] in read_ids:
                continue
            # each reading's own faults, so that one whose call failed says so on its row, as a tap's does below
            claims += await read_lasso({**ctx, "faults": faults.collect()}, r, (await bus.state())["claims"])   # the fold's claims carry their refs
        if args.dry:
            state = await bus.state()
            report.update(ledger=ledger.summary(),
                          claims=[{"ref": c.get("ref"), "short": c["short"], "prose": c["prose"], "marks": c["marks"], "smallPrint": c["smallPrint"]} for c in state["claims"]])
            return report

        # 2. per claim: Formaliser, signature, search, Critic (and the Librarian where the answers file says "literature")
        if interactive:
            report["stopped"] = await interactive_loop(ctx, claims, idle=float(getattr(args, "idle", 1800)), report=report)
        else:
            for claim in list(claims):
                rule = answers.rule(claim)
                if rule.get("skip"):                  # an answers file's rule may leave a claim alone (a run on one row)
                    continue
                t_claim = time.monotonic()
                verb = "prove" if rule.get("search", True) else "formalise"
                ctx_job, told = await begin_told(ctx, claim)
                status = "failed"
                try:
                    if rule.get("literature"):            # a scripted run searches only where the answers file says so, as a tap would
                        await work_librarian(ctx_job, claim, verb="literature", request_id=f"script-{claim['id']}")
                    status = await work_claim(ctx_job, claim, verb=verb, rule=rule, signer=answers.spec.get("signer", "script"),
                                              note=rule.get("note", "search not run in this cut"))
                finally:
                    await end_told(ctx, claim, told, lane="formal", verb=verb, status=status, seconds=time.monotonic() - t_claim)
                report["claims"].append({"ref": claim.get("ref"), "short": claim["short"], "status": status, "seconds": round(time.monotonic() - t_claim, 1)})
            if ctx.get("certifying"):            # the tentative proofs' certificate checks (R-272): the run ends after them
                log(f"waiting for {len(ctx['certifying'])} certificate check(s) in the background")
                await asyncio.gather(*list(ctx["certifying"]), return_exceptions=True)
        state = await bus.state()
    margin = [{"ref": c.get("ref"), "short": c["short"], "prose": c["prose"], "marks": c["marks"], "smallPrint": c["smallPrint"], "complete": c["complete"]}
              for c in state.get("claims", [])]
    for m in margin:
        print(f"  {(m.get('ref') or ''):4s}{m['prose'][:60]:60s}  {' + '.join(m['marks']):16s} · {m['smallPrint']}")
    report.update(margin=margin, ledger=ledger.summary())
    played = [x for x in llms.values() if isinstance(x, Replaying)]
    if played:                                 # how closely the run followed the recording it replayed
        report["replay"] = {x.role: {"served": x.served, "diverged": x.diverged, "missing": x.missing, "left": len(x.rows)}
                            for x in played}
    return report


async def read_lasso(ctx: dict, recognition: dict, claims: list[dict]) -> list[dict]:
    """The Conjecturer on one recognition, with a note on the recognition while it reads (its pending row shows it)."""
    bus, log = ctx["bus"], ctx["log"]
    note = {"type": "progress", "claimId": "", "recognitionId": recognition["id"], "author": "conjecturer", "agent": "Conjecturer"}
    await bus.append({**note, "id": new_id("pg"), "text": "reading the typed text (about 5 s)" if recognition.get("model") == "typed"
                      else "reading the ink, text and image (about 10 s)"})
    llm = ctx["llm_with"]("conjecturer", (await bus.state()).get("settings")) if ctx.get("llm_with") else ctx["llm_for"]("conjecturer")
    out = await conjecturer.read(bus, llm, recognition, claims, ctx["answers"], log=log)
    if not out:
        # a reading that wrote nothing because a call failed says so: the region's row shows the warning sign
        err = faults.summary(ctx.get("faults") or [])
        await bus.append({**note, "id": new_id("pg"), "text": "not read: the chain failed" if err else "no claim written", "done": True,
                          **({"error": err} if err else {})})
    return out


async def old_proof_start(bus, cur: dict, statement: dict) -> str | None:
    """The row's accepted proof of its outdated signed statement (the fold's `outdated`), with the new statement's
    definitions above its body: where a proof search on the new statement starts. None when there is none."""
    was = (cur or {}).get("outdated") or {}
    if not was.get("certificateId"):
        return None
    cert = next((e for e in await _events(bus, "certificate") if e.get("id") == was["certificateId"]), None)
    if not cert or not cert.get("solution"):
        return None
    start = review_job.with_definitions(cert["solution"], statement.get("lean") or "")
    old_theorem = next((e.get("theorem") for e in await _events(bus, "statement") if e.get("id") == was.get("statementId")), None)
    if old_theorem and old_theorem != statement.get("theorem"):
        start = start.replace(old_theorem, statement["theorem"])
    return start


async def release_residue(bus, claim: dict, claims: list[dict], *, log=print) -> int:
    """The row's hidden steps put into a residue row the mathematician has since removed, back to open as a Stop leaves
    them, so that Prove runs them again: otherwise Prove waits for good on steps nothing would run. How many."""
    live = {c["id"] for c in claims}
    out = 0
    for n in tree.latest(await _events(bus, "subgoal"), claim["id"]).values():
        rid = (n.get("residue") or {}).get("claimId")
        if n.get("state") == "residue" and rid and rid not in live:
            await bus.append({**{k: v for k, v in n.items() if k not in ("id", "seq", "ts", "t0", "board", "page", "solution", "part", "residue", "fault")},
                              "type": "subgoal", "id": new_id("sg"), "state": "open", "why": "stopped: its residue was removed"})
            out += 1
    if out:
        log(f"{name(claim)}: {out} hidden steps of a removed residue run again")
    return out


async def reprove(ctx: dict, claim: dict, cur: dict, progress) -> str:
    """A proved row whose accepted proof does not compile on the kernel's toolchain (agents/portable.py): a proof search
    on its signed statement that starts from the old file, told the error, certified anew. The old mark
    stands on its certificate whatever comes of it (invariant 5); an accepted new certificate is the newest, the one
    every job reuses."""
    bus, kernel, ledger, log, llm_for = (ctx[k] for k in ("bus", "kernel", "ledger", "log", "llm_for"))
    cur = next((c for c in (await bus.state())["claims"] if c["id"] == cur["id"]), cur)     # with the `port` just written
    rec = cur.get("record") or {}
    statement = next((e for e in await _events(bus, "statement") if e.get("id") == cur.get("signedStatementId")), None)
    port = rec.get("port") or {}
    if statement is None or not (rec.get("certificate") or {}).get("solution"):
        return "already"
    tc = portable.version(port.get("toolchain"))
    was = portable.version((rec.get("certificate") or {}).get("toolchain"))
    cert_ev = next((e for e in await _events(bus, "certificate") if e.get("id") == (rec.get("certificate") or {}).get("id")), None) or {}
    if cert_ev.get("assembled") and cert_ev.get("assumes"):
        # put together from a tree's steps: the parts that break are searched again, each from its own file, and the
        # row's proof is put together again; a whole assembled file is too much for one search
        got = await reprove_parts(ctx, claim, cur, statement, cert_ev, progress, was=was, tc=tc)
        if got is not None:
            return got
    log(f"{name(claim)}: its proof from {was} does not compile on {tc}; proving it again from the old file")
    await progress("Formaliser", f"proving again on {tc} · the proof accepted on {was} is the first file")
    note = (f"This statement was proved before and its proof accepted on Lean {was}. This kernel runs Lean {tc} with its own "
            f"Mathlib, and that proof no longer compiles there: {port.get('error') or 'an error'}. The proof is your first "
            "file. Change only what the new Mathlib needs (renamed or reshaped lemmas, changed simp sets, elaboration "
            "details); keep its structure.")
    async with ctx.setdefault("formal_slots", asyncio.Semaphore(int(ctx["budgets"].get("formal", {}).get("max_concurrent", 8)))):
        cert = await search.search(bus, llm_for("prover"), kernel, ledger, claim, statement, max_turns=ledger.max_turns_per_claim,
                                   log=log, notes=note, start=rec["certificate"]["solution"], turn_key=f"{claim['id']}#{new_id('se')}",
                                   briefing=prover_briefing(ctx, bus, kernel))
    if not cert or cert.get("type") != "certificate":
        await progress("Formaliser", f"not proved again on {tc}: the {was} proof stands, and no job builds on it", done=True)
        return "search stopped"
    for attempt in (1, 2):
        await progress("Critic", "writing the breakdown" + (" · asking again" if attempt == 2 else ""))
        if await critic.breakdown(bus, llm_for("critic"), claim, statement, cert, log=log) is not None:
            break
    log(f"{name(claim)}: proved again on {tc}")
    return "proved"


async def reprove_parts(ctx: dict, claim: dict, cur: dict, statement: dict, cert_ev: dict, progress, *, was: str, tc: str) -> str | None:
    """An assembled proof that does not compile on the kernel's toolchain, repaired part by part (R-220): each
    hidden step the assembly took is compiled with the plan's toolkit above it; one that fails is searched again as the
    tree searches a step (`certify=False`), from its old file and told the error, and kept as the node's new file; then the
    row's proof is put together from the nodes' newest files and certified (`assembled_certificate`); with no step failing
    (one proved again by an earlier tap) it is only put together and certified. None when a failing part's file is put
    together from lemmas of its own: the whole file is searched instead."""
    bus, kernel, ledger, log, llm_for = (ctx[k] for k in ("bus", "kernel", "ledger", "log", "llm_for"))
    nodes = tree.latest(await _events(bus, "subgoal"), claim["id"])
    cond = next((e for e in await _events(bus, "search") if e.get("id") == cert_ev.get("conditionalId")), None) or {"assumes": cert_ev["assumes"]}
    # the plan's toolkits as the assembly takes them (`toolkit_files`, oldest first, each name once): one stub
    tk_events = await _events(bus, "toolkit")
    files = toolkit_files(tk_events, claim["id"], statement["id"], conditional_plans(cond, nodes))
    names = sorted({x["name"] for e in tk_events if e.get("claimId") == claim["id"] and e.get("file") in files
                    for x in e.get("entries") or [] if x.get("name")})
    if files:                                   # read by Lean as Parts before they are joined into one stub
        pre = toolkit_preludes(tk_events, claim["id"], statement["id"], conditional_plans(cond, nodes))
        await well_formed.read_parts(kernel, [well_formed.item(f, "", statement.get("lean") or "", preludes=[x for x in pre if x != f])
                                              for f in files], log=log)
    stubs = [{"claimId": "toolkit", "ref": "the plan's toolkit", "theorem": names[0], "names": names, "proved": True, "toolkit": True,
              "lean": assemble.assemble(files[:-1], files[-1])}] if files and names else []
    claims = (await bus.state())["claims"]
    residues = {c["id"]: ((c.get("record") or {}).get("certificate") or {}).get("solution") for c in claims
                if "proved" in (c.get("marks") or []) and ((c.get("record") or {}).get("certificate") or {}).get("solution")}
    await read_glue(ctx, claim, statement, cond, nodes, residues)      # each step's files read as Parts before they are joined
    parts = [(a, nodes[a], tree.solution(a, nodes, residues)) for a in cert_ev["assumes"] if a in nodes]
    parts = [(a, n, f) for a, n, f in parts if f]
    await progress("Formaliser", f"compiling the {len(parts)} steps of the proof on {tc}")

    async def fails(n: dict, f: str) -> str | None:
        # the stubs as modules: a step's stored file is a rendered Part, its theorem inside `noncomputable
        # section … end`, and pasted as text the stubs land after it (well_formed.accept)
        part = leanfile.known(f)
        if stubs:
            await assemble.read_for(kernel, f, stubs, n.get("lean") or "")
        mods = assemble.compose_modules(f, stubs, n.get("lean") or "", "P" + leanfile.sha(f)[:12].upper(),
                                        options=part.options if part else None) if stubs else None
        if mods is not None:
            r = await kernel.compile(mods[0], [n["theorem"]], timeout_s=portable.COMPILE_TIMEOUT_S, modules=mods[1],
                                     key="p" + leanfile.sha(claim["id"] + statement["id"])[:20])
        elif stubs:                         # a statement from before the page's namespace: never pasted
            return assemble.OUTSIDE
        else:
            r = await kernel.compile(f, [n["theorem"]], timeout_s=portable.COMPILE_TIMEOUT_S)
        errs = [m for m in r.get("messages") or [] if m.get("severity") == "error"]
        return "\n\n".join(str(e.get("text")) for e in errs) if errs else (None if n["theorem"] in (r.get("axioms") or {}) else f"Lean did not report {n['theorem']}")
    verdicts = await asyncio.gather(*[fails(n, f) for _, n, f in parts])
    broken = [(a, n, f, e) for (a, n, f), e in zip(parts, verdicts) if e]
    if not broken:
        # every step compiles here (a tap before may have proved one again): the row's proof is put together from them;
        # a whole-file search here would hand the prover the whole assembled file again
        log(f"{name(claim)}: every step compiles on {tc}; putting the proof together again")
    if any(n.get("main") for _, n, _, _ in broken):
        log(f"{name(claim)}: a failing step is put together from lemmas of its own; the whole file is searched")
        return None
    if broken:
        log(f"{name(claim)}: {len(broken)} of {len(parts)} steps do not compile on {tc}: " + ", ".join(n.get("item") or n["theorem"] for _, n, _, _ in broken))
    taken = frozenset(n["theorem"] for n in nodes.values()) | frozenset(x for st in stubs for x in st["names"])

    async def again(a: str, n: dict, f: str, err: str) -> dict | None:
        note = (f"This step was proved before and its proof accepted on Lean {was}. This kernel runs Lean {tc} with its own "
                f"Mathlib, and that proof no longer compiles there: {err}. The proof is your first file. Change only what "
                "the new Mathlib needs (renamed or reshaped lemmas, changed simp sets, elaboration details); keep its structure.")
        await progress("Formaliser", f"proving {n.get('item') or n['theorem']} again on {tc} from its {was} file")
        async with ctx.setdefault("formal_slots", asyncio.Semaphore(int(ctx["budgets"].get("formal", {}).get("max_concurrent", 8)))):
            got = await search.search(tree.NodeBus(bus, a), llm_for("prover"), kernel, ledger, node_claim(cur, n), node_statement(n),
                                      max_turns=contexts.CONTEXT_TURNS, log=log, own_names=True, certify=False, start=f, notes=note,
                                      stubs=stubs or None, taken=taken - {n["theorem"]}, turn_key=f"{claim['id']}#{a}#port",
                                      briefing=prover_briefing(ctx, bus, kernel))
        if not got or got.get("status") != "closed" or not got.get("solution"):
            return None
        keep = {k: v for k, v in n.items() if k not in ("seq", "ts", "id", "t0", "board", "page", "solution", "part", "why", "fault")}
        await bus.append({**keep, "type": "subgoal", "id": new_id("sg"), "author": "formaliser", "state": "closed",
                          "solution": got["solution"], **({"part": got["part"]} if got.get("part") else {}),
                          "why": f"proved again on {tc}: its {was} proof did not compile"})
        return got
    done = await asyncio.gather(*[again(*b) for b in broken])
    left = [n.get("item") or n["theorem"] for (_, n, _, _), d in zip(broken, done) if d is None]
    if left:
        await progress("Formaliser", f"not proved again on {tc}: {', '.join(left)} did not close; the {was} proof stands, "
                       "and no job builds on it", done=True)
        return "search stopped"
    await progress("Formaliser", f"every step compiles on {tc}: putting the proof together again")
    how, cert, _ = await assembled_certificate(ctx, claim, statement, (await bus.state())["claims"])
    if not search.proved_by(cert):
        await progress("Formaliser", f"the proof put together on {tc} was refused ({how}); the {was} proof stands", done=True)
        return "search stopped"
    for attempt in (1, 2):
        await progress("Critic", "writing the breakdown" + (" · asking again" if attempt == 2 else ""))
        if await critic.breakdown(bus, llm_for("critic"), claim, statement, cert, log=log) is not None:
            break
    log(f"{name(claim)}: proved again on {tc}, {len(broken)} steps searched again")
    return "proved"


async def certify_copied(ctx: dict, claim: dict, statement_id: str) -> None:
    """A row copied from another page or branch whose statement is not the same file there (server/copy.py): its old
    accepted proof, as copied, through the certificate check against the new statement. No model; nothing borrowed."""
    bus, kernel, log = ctx["bus"], ctx["kernel"], ctx["log"]
    st = next((e for e in await bus.events() if e.get("id") == statement_id), None)
    if not st or not st.get("copiedSolution") or kernel is None:
        return
    res = await kernel.certify(st["name"], st["copiedSolution"], [st["theorem"]], challenge=st.get("lean"))
    await bus.append({"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement_id, "author": "kernel",
                      "accepted": bool(res.get("accepted")), "steps": res.get("steps", []), "seconds": res.get("seconds", {}),
                      "axioms": sorted(search.PERMITTED), "solution": st["copiedSolution"], "turns": 0, "copied": True,
                      "machine": res.get("machine"), "env": res.get("env"), "log": (res.get("log") or "")[-3000:]})
    log(f"{name(claim)}: the copied proof " + ("goes through" if res.get("accepted") else "does not go through") + " against its new statement")


def stating(progress):
    """A row's progress, the Formaliser's stages also on its overview (R-291)."""
    async def both(agent: str, text: str, done: bool = False):
        await progress(agent, text, done)
        if agent == "Formaliser" and not done:
            await work.note("formalise", "running", stage=text)
    return both


async def work_definition(ctx: dict, cur: dict, state: dict, *, verb: str, rule: dict, signer: str | None, progress) -> str:
    """Formalise or Re-formalize on a definition row (R-155): its declarations, read back, to be signed. Never
    a proof search: a definition asserts nothing."""
    bus, llm_for, kernel, log = ctx["bus"], ctx["llm_for"], ctx["kernel"], ctx["log"]
    if verb == "prove":
        log(f"{name(cur)}: a definition is not proved")
        return "not provable"
    earlier = [e for e in await _events(bus, "statement") if e.get("claimId") == cur["id"]]
    # a statement withdrawn stays among those a Re-formalize rejects, but is no statement standing: Formalise
    # on a row whose only statement was withdrawn writes one again
    if verb != "reformalise" and (cur.get("record") or {}).get("statement"):
        log(f"{name(cur)}: formalised already; Re-formalize writes it again")
        return "awaiting signature"
    tutoring = (state.get("page") or {}).get("kind") == "tutor"
    taken = page_defs.signed_names(state.get("definitions") or [], but=cur["id"])
    if tutoring and cur.get("leanName") in taken:
        # no clash on a tutor page: a name taken is refused, and the tutor names its new notion anew
        why = f"{taken[cur['leanName']]['ref']} defines `{cur['leanName']}` already: on a tutor page a new notion takes a new name"
        faults.outcome(why)
        await progress("Formaliser", why, done=True)
        return "name taken"
    await work.note("formalise", "running", stage="begun")     # the row's overview (R-291)
    progress = stating(progress)
    gaps = [e for e in await _events(bus, "gap") if e.get("claimId") == cur["id"]]
    stale = ((cur.get("record") or {}).get("stale") or []) if verb == "reformalise" else []
    rejected = [e.get("decl") or "" for e in earlier] if verb == "reformalise" and not stale else []
    reason = "\n".join(x for x in ([reformalise_reason(cur, state["claims"], earlier)] if verb == "reformalise" else []) if x)
    st = await formaliser.formalise_definition(bus, llm_for("formaliser"), kernel, cur, state, version=len(earlier) + 1, verifier=llm_for("verifier"),
                                               temperature=formaliser.temperature_for(len(earlier) + len(gaps)), log=log,
                                               progress=lambda t: progress("Formaliser", t), rejected=rejected, reason=reason,
                                               page_calls=int(ctx["budgets"].get("tools", {}).get("page_calls", 8)),
                                               lookup=int(ctx["budgets"].get("session", {}).get("briefing_calls", 6)))
    if not st:
        await progress("Formaliser", "no definition that compiles; tap formalise or re-formalize to try again")
        await work.note("formalise", "failed", outcome="no definition that compiles; Formalise or Re-formalize tries again")
        return "no statement"
    work.statement(st["id"])
    if tutoring:                                # read by the Critic in place of a signature
        await progress("Critic", "reading the definition's Lean against its words")
        got = await exercise.read_definition(llm_for("verifier"), cur.get("prose") or "", st)
        await bus.append({"type": "check", "id": new_id("ck"), "claimId": cur["id"], "author": "critic", "stage": "definition",
                          "statementId": st["id"], "agree": got["agree"], "why": got["why"], "model": got.get("model")})
        await work.note("formalise", "done" if got["agree"] else "failed",
                        outcome="stated; the Critic reads it as its words" if got["agree"] else f"the Critic refused it: {got['why']}"[:300])
        return "read" if got["agree"] else "definition refused"
    if signer is not None and rule.get("sign", False):
        await bus.append({"type": "signature", "id": new_id("sg"), "claimId": cur["id"], "statementId": st["id"],
                          "signer": signer, "author": signer})
        await work.note("formalise", "done", outcome="stated and signed")
        return "signed"
    await work.note("formalise", "done", outcome="stated; the definition awaits signature")
    log(f"{name(cur)}: the definition's Lean and read-back are on the page, to be signed")
    return "awaiting signature"


async def work_assumption(ctx: dict, cur: dict, state: dict, *, verb: str, rule: dict, signer: str | None, progress) -> str:
    """Formalise or Re-formalize on an assumption row (agents/assumptions.py): its binders, read back, to be
    signed. Never a proof search: an assumption asserts nothing."""
    bus, llm_for, kernel, log = ctx["bus"], ctx["llm_for"], ctx["kernel"], ctx["log"]
    if verb == "prove":
        log(f"{name(cur)}: an assumption is not proved")
        return "not provable"
    earlier = [e for e in await _events(bus, "statement") if e.get("claimId") == cur["id"]]
    if verb != "reformalise" and (cur.get("record") or {}).get("statement"):
        log(f"{name(cur)}: formalised already; Re-formalize writes it again")
        return "awaiting signature"
    # an assumption that uses a notion waits for the notion's row: its definitions first
    if await formalise_first(ctx, cur, state, kinds=("definition",), rule=rule, signer=signer, progress=progress):
        state = await bus.state()
        cur = next((c for c in state["claims"] if c["id"] == cur["id"]), cur)
    await work.note("formalise", "running", stage="begun")     # the row's overview (R-291)
    progress = stating(progress)
    gaps = [e for e in await _events(bus, "gap") if e.get("claimId") == cur["id"]]
    rejected = [e.get("binders") or "" for e in earlier] if verb == "reformalise" else []
    reason = "\n".join(x for x in ([reformalise_reason(cur, state["claims"], earlier)] if verb == "reformalise" else []) if x)
    st = await formaliser.formalise_assumption(bus, llm_for("formaliser"), kernel, cur, state, version=len(earlier) + 1,
                                               temperature=formaliser.temperature_for(len(earlier) + len(gaps)), log=log,
                                               progress=lambda t: progress("Formaliser", t), rejected=rejected, reason=reason,
                                               page_calls=int(ctx["budgets"].get("tools", {}).get("page_calls", 8)),
                                               lookup=int(ctx["budgets"].get("session", {}).get("briefing_calls", 6)))
    if not st:
        await progress("Formaliser", "no binders that compile; tap formalise or re-formalize to try again")
        await work.note("formalise", "failed", outcome="no binders that compile; Formalise or Re-formalize tries again")
        return "no statement"
    work.statement(st["id"])
    if signer is not None and rule.get("sign", False):
        await bus.append({"type": "signature", "id": new_id("sg"), "claimId": cur["id"], "statementId": st["id"],
                          "signer": signer, "author": signer})
        await work.note("formalise", "done", outcome="stated and signed")
        return "signed"
    await work.note("formalise", "done", outcome="stated; the assumption awaits signature")
    log(f"{name(cur)}: the assumption's Lean and read-back are on the page, to be signed")
    return "awaiting signature"


def in_background(ctx: dict, coro) -> asyncio.Task:
    """A task no job owns any more: registered where a hold, a reset and the end of the driver reach it."""
    task = asyncio.create_task(coro)
    tasks = ctx.setdefault("background", set())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task


_proved_by = search.proved_by       # for the functions whose parameter is named `search`


async def as_task(task: str, coro):
    """`coro` awaited as part of the Formaliser's `task` (agents/work.py): its notes and its calls go on that task's line."""
    with work.doing(task):
        return await coro


def route_kernel(kernel):
    """The computed proof's kernel beside the search: the job's own. A job's files go side by side to its REPL, up to
    `repl_threads` at once (kernel/repl.py), so the route's ladders do not hold up the search's compiles, and a second
    REPL for one job would not fit a small machine, which has one."""
    return kernel


# the computed proofs a job started beside its search (`work_claim`): stopped when the job ends, however it ends
_ROUTES: contextvars.ContextVar[list | None] = contextvars.ContextVar("routes", default=None)


async def route_cert(route: asyncio.Task | None) -> dict | None:
    """What the computed proof running beside the search proved: its certificate or its compiled file, or None."""
    if route is None:
        return None
    try:
        got = await route
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
        return None
    except Exception:  # noqa: BLE001  (the route's failure says nothing about the statement; the search's stands)
        return None
    cert = (got or {}).get("cert")
    return cert if search.proved_by(cert) else None


async def stop_route(route: asyncio.Task | None) -> None:
    """The search proved it, or ended on a conditional proof: the computed proof beside it stops (its record says so)."""
    if route is not None and not route.done():
        route.cancel()
        await asyncio.gather(route, return_exceptions=True)


async def beside_route(route: asyncio.Task | None, searching) -> dict | None:
    """The proof search (`searching`, awaitable) with the computed proof beside it: the first proof either finds ends the
    other. A search that ends without a proof waits for the route; a route that ends without one leaves the search to go
    on. With no route, the search alone."""
    if route is None:
        return await searching
    s = asyncio.ensure_future(searching)
    try:
        while True:
            await asyncio.wait([t for t in (s, route) if not t.done()], return_when=asyncio.FIRST_COMPLETED)
            if route.done() and (got := await route_cert(route)):
                return got                      # the search is stopped below
            if s.done():
                found = s.result()
                if found or route.done():
                    return found if found else await route_cert(route)
                return await route_cert(route) or found
    finally:
        if not s.done():
            s.cancel()
            await asyncio.gather(s, return_exceptions=True)
            if not asyncio.current_task().cancelling():
                await work.note("proof", "stopped", reason="the computed proof proved the row first")


async def prove_trivial(ctx: dict, claim: dict, statement: dict, progress) -> dict | None:
    """A signed trivial statement proved by the trivial step's tactics (R-293): one compile, then proved, dashed, its
    certificate in the background (R-272). None when the file does not compile here (the search then runs as for any
    statement on Prove)."""
    kernel, bus, log = ctx["kernel"], ctx["bus"], ctx["log"]
    await lean_read.outlines(kernel, [statement["lean"]], log=log)     # its header as Lean reads it (search.theorem_parts)
    proof = formaliser.trivial_proof(statement["lean"], statement["theorem"])
    await progress("Formaliser", "trivial: its proof is a computation · one compile")
    c = await kernel.compile(proof, [statement["theorem"]])
    axioms = set((c.get("axioms") or {}).get(statement["theorem"], []))
    if not c.get("ok") or not axioms <= search.PERMITTED:
        log(f"{name(claim)}: the trivial proof does not compile: {formaliser.problem_line(str(c.get('messages'))[:300])}")
        return None
    later = certify_later(ctx, claim, statement)
    cert = await tentative.certified(
        later, bus, claim, statement, solution=proof, axioms=axioms,
        inline=lambda: kernel.certify(statement["name"], proof, [statement["theorem"]], challenge=statement.get("lean")),
        check=lambda background: kernel.certify(statement["name"], proof, [statement["theorem"]], challenge=statement.get("lean"),
                                                background=background),
        extra={"trivial": True}, note="trivial, proved by computation", log=log)
    return cert if search.proved_by(cert) else None


def certify_later(ctx: dict, claim: dict, statement: dict):
    """What a search or the computed proof is given to end at a clean compile (R-272): a call that certifies the compiled
    file in the background, on the page's bus and kernel, since the check outlives the job. None when `[session]
    certify_later` is off: the certificate check runs inline, before the mark, as before."""
    if not (ctx.get("budgets") or {}).get("session", {}).get("certify_later", True):
        return None
    bus, kernel = ctx.get("page_bus", ctx["bus"]), ctx.get("page_kernel", ctx["kernel"])
    log = ctx.get("log", print)

    def later(compiled: dict, check=None) -> asyncio.Task:
        of = ctx.setdefault("certifying_of", {})
        if (now := of.get(compiled["id"])) is not None and not now.done():
            return now                          # this file's check runs already
        of[compiled["id"]] = task = in_background(ctx, tentative.certify(bus, kernel, claim, statement, compiled, check=check, log=log))
        # a scripted run waits for these before it reads the margin (`run`); the interactive loop counts them as busy
        checks = ctx.setdefault("certifying", set())
        checks.add(task)
        task.add_done_callback(checks.discard)
        return task
    return later


def check_again(ctx: dict, claim: dict, statement: dict, ev: dict) -> bool:
    """The certificate check of a compiled file again, in the background as when it compiled (R-272); whether it was
    started (`[session] certify_later` on)."""
    later = certify_later(ctx, claim, statement)
    if later is None:
        return False
    check = None
    if ev.get("assembled") or ev.get("fromTree") or ev.get("planner") or ev.get("fromPage"):
        # a file put together: its check has the assembly's clock, as when it compiled
        kernel, sol = ctx.get("page_kernel", ctx["kernel"]), ev["solution"]

        def check(background: bool):
            return well_formed.certify_whole(kernel, statement, sol, timeout_s=assemble.wall_s(sol), background=background)
    later(ev, check)
    return True


async def certify_unanswered(ctx: dict) -> int:
    """A driver started again certifies the compiled files no certificate answered (a restart cut their check), and those
    whose check ran out on a machine with less memory: each in the background, as when it compiled (R-272). How many."""
    if not ctx["budgets"].get("session", {}).get("certify_later", True) or ctx.get("kernel") is None:
        return 0
    bus = ctx["bus"]
    state = await bus.state()
    claims = {c["id"]: c for c in state.get("claims") or []}
    statements = {e["id"]: e for e in await _events(bus, "statement")}
    n = 0
    searches, certs = await _events(bus, "search"), await _events(bus, "certificate")
    memory = None
    if any(c.get("noVerdict") for c in certs):
        with contextlib.suppress(Exception):    # a kernel that does not say: only what was never checked is checked
            memory = (await ctx["kernel"].info()).get("memory_gib")
    for ev in tentative.unanswered(searches, certs, memory, await _events(bus, "request")):
        claim, statement = claims.get(ev.get("claimId")), statements.get(ev.get("statementId"))
        if claim is None or statement is None:
            continue
        n += check_again(ctx, claim, statement, ev)
    if n:
        ctx.get("log", print)(f"{n} compiled proof{'s' if n != 1 else ''} without a certificate: certifying again")
    return n


def row_lock(ctx: dict, row_id: str) -> asyncio.Lock:
    """One job at a time states a definition or an assumption row: by a claim's Formalise, or a tap on the row itself."""
    return ctx.setdefault("first_locks", {}).setdefault(row_id, asyncio.Lock())


def on_a_lost_version(c: dict, state: dict) -> bool:
    """Whether a row's unsigned newest statement rests on a version of a definition other than the one signed since, which
    `sign_refusal` then holds for good, while the mathematician sees the definition already signed."""
    st = (c.get("record") or {}).get("statement") or {}
    if not st.get("id") or st.get("definition") or c.get("signedStatementId") == st["id"] or c.get("marks", ["open"]) != ["open"]:
        return False
    by_id = {d["claimId"]: d for d in state.get("definitions") or []}
    for want in st.get("defs") or []:
        d = by_id.get(want.get("claimId")) or {}
        if d.get("signed") and d["signed"].get("statementId") != want.get("statementId"):
            return True
    return False


async def restate_lost(ctx: dict, cur: dict, state: dict, progress) -> str:
    """The row stated again on the versions that were signed: by code, else the statement stage, as a review does."""
    bus = ctx["bus"]
    if not on_a_lost_version(cur, state):
        return "stated already"
    await progress("Formaliser", "a definition it rests on was signed in another version: stating it on that one")
    table = list(state.get("definitions") or [])
    rows = definitions.available(table)
    mine = [e for e in await _events(bus, "statement") if e.get("claimId") == cur["id"] and not e.get("equivalence")]
    names = [n for d in cur["record"]["statement"].get("defs") or [] for n in (next((x for x in table if x["claimId"] == d.get("claimId")), {}).get("name"),) if n]
    token = definitions.PAGE_DEFS.set({"table": table, "prose": []})
    try:
        new = await review_job.restate(ctx, cur, mine[-1], rows, table, {"names": names}, version=len(mine) + 1, request_id=None)
    finally:
        definitions.PAGE_DEFS.reset(token)
    return "stated again" if new else "not stated again"


async def formalise_first(ctx: dict, cur: dict, state: dict, *, kinds: tuple[str, ...], rule: dict, signer: str | None,
                          progress) -> list[str]:
    """Definitions and assumptions first (doc/spec/3-statements/definitions-and-assumptions.md): before a claim is
    stated, every prose definition row before it on the page without Lean, then every assumption row before it without
    Lean, each on its own row, so that the claim is stated on their Lean and not beside proposed rows of its own. Before
    an assumption, the definitions only. Returns the refs formalised. One job at a time per row: two claims formalised at
    once share a definition's statement."""
    place = cur.get("place", float("inf"))
    todo = [c for k in kinds for c in sorted(state["claims"], key=lambda c: c.get("place", 0))
            if c.get("kind") == k and c.get("place", float("inf")) < place and not (c.get("record") or {}).get("statement")
            and not c.get("proposedWith")]
    done = []
    for row in todo:
        lock = row_lock(ctx, row["id"])
        if lock.locked():
            await progress("Formaliser", f"waiting for {row.get('ref') or row.get('short')}: another job is stating it")
        async with lock:
            now = next((c for c in (await ctx["bus"].state())["claims"] if c["id"] == row["id"]), None)
            if now is None or (now.get("record") or {}).get("statement"):
                continue                        # forgotten meanwhile, or another job stated it
            ref = now.get("ref") or now.get("short")
            working_on(f"{ref}, first")
            mine = (ctx.get("at_work") or {}).get(MY_WORK.get())
            if mine is not None:
                mine["rows"] = [row["id"]]

            async def told(agent: str, text: str, done_: bool = False, ref=ref):
                await progress(agent, f"{ref} first · {text}")
            state_it = work_definition if now.get("kind") == "definition" else work_assumption
            await work.note("formalise", "running", stage=f"stating {ref} first, the {now.get('kind')} this row uses")
            bound = work.bind(ctx.get("bus"), row["id"], log=ctx.get("log"))     # that row's own overview (R-291)
            try:
                status = await state_it(ctx, now, await ctx["bus"].state(), verb="formalise", rule=rule, signer=signer, progress=told)
            finally:
                work.unbind(bound)
            ctx["log"](f"{name(cur)}: {ref} formalised first: {status}")
            done.append(ref)
    if done:
        definitions.PAGE_DEFS.set(None)         # the job's next statement assembles against the rows as they now stand
        page_assumptions.PAGE_ASSUMPTIONS.set(None)
    return done


async def work_claim(ctx: dict, claim: dict, **kw) -> str:
    """`_work_claim`, and the computed proofs it started beside its search stopped when it ends, however it ends (a
    proof found, a Stop, a failure): none writes to the page after its job (R-271)."""
    routes: list[asyncio.Task] = []
    token = _ROUTES.set(routes)
    bound = work.bind(ctx.get("bus"), claim["id"], log=ctx.get("log"))     # the row's overview of the Formaliser's tasks (R-291)
    try:
        status = await _work_claim(ctx, claim, **kw)
        if work.state_of("proof") == "running":     # how the row's proof search ended, when nothing else said (R-291)
            # another task that proved the row stopped the search; the search's own proof is said as found
            by = next((k for k, why in (("plan", "the plan proved the row first"), ("computed", "the computed proof proved the row first"))
                       if work.state_of(k) == "done" and work.won(k)), None)
            if by:
                await work.note("proof", "stopped", reason=dict(plan="the plan proved the row first", computed="the computed proof proved the row first")[by])
            else:
                await work.note("proof", "done", outcome={"proved": "a proof was found", "refuted": "the negation was proved",
                                                          "conditional": "a proof resting on steps still open"}.get(status, status))
        await work.never_started()
        return status
    except Exception as e:                      # a Stop writes its cancel; a failure is said on the tasks here (R-291)
        await work.failed(f"{type(e).__name__}: {e}")
        raise
    finally:
        _ROUTES.reset(token)
        for r in routes:
            await stop_route(r)
        work.unbind(bound)


async def _work_claim(ctx: dict, claim: dict, *, verb: str, rule: dict | None = None, signer: str | None = None,
                      note: str = "search not run in this cut", accepted: str | None = None) -> str:
    """One claim through Formaliser, signature, search and Critic. With `signer` the signature is
    appended here (answers-file mode, `rule` says whether to sign and formalise); without it the work stops
    at "awaiting signature" and resumes when the browser's signature arrives (R-10). `accepted`: the statement whose
    reading by the Critic takes the place of a signature (a tutor's derived result, R-153, agents/exercise.verify): that
    statement is proved, on the path of any Prove. Returns a status word."""
    bus, llm_for, kernel, ledger, oracles, log = (ctx[k] for k in ("bus", "llm_for", "kernel", "ledger", "oracles", "log"))
    rule = rule or {}
    scripted = signer is not None

    async def progress(agent: str, text: str, done: bool = False):   # the margin's small print while an agent works
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": agent, "agent": agent, "lane": "formal",
                          "text": text, "done": done})

    async def formalising(text: str) -> None:   # the Formaliser's stage, also on the row's overview (R-291)
        await progress("Formaliser", text)
        await work.note("formalise", "running", stage=text)
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if not cur:
        return "gone"
    if verb == "restate":
        return await restate_lost(ctx, cur, state, progress)
    if not formalisable(cur):                   # a question or a diagram: no statement, no note on the page
        log(f"{name(claim)}: a {cur.get('kind')} is not formalised")
        return "not formalisable"
    if cur.get("kind") in ("definition", "assumption"):     # its own Lean or binders, signed once for the page (R-155)
        lock = row_lock(ctx, cur["id"])
        if lock.locked():
            await progress("Formaliser", "waiting: another job is stating this row")
        async with lock:                        # a tap on the row and a claim's definitions first are one writer at a time
            state = await bus.state()
            cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
            if not cur:
                return "gone"
            state_it = work_definition if cur.get("kind") == "definition" else work_assumption
            return await state_it(ctx, cur, state, verb=verb, rule=rule, signer=signer, progress=progress)
    # No Librarian here: it searches on a Literature tap, in its own lane, so a formalise tap never waits on a search
    # whose result the Formaliser does not use.
    if "proved" in cur["marks"] and verb == "prove" and await portable.needs_repair(ctx, cur):
        # its proof, accepted on another toolchain, does not compile on this one: proved again
        return await reprove(ctx, claim, cur, progress)
    if "proved" in cur["marks"] or "refuted" in cur["marks"]:
        rec = cur.get("record") or {}
        rechecking = False
        if verb == "prove" and (ev := tentative.gave_up(await _events(bus, "search"), await _events(bus, "certificate"),
                                                        cur["id"], cur.get("signedStatementId") or cur.get("statementId"))):
            # proved, dashed, its certificate check ended without a verdict: the check again, never a search (R-272)
            st = next((e for e in await _events(bus, "statement") if e["id"] == ev["statementId"]), None)
            if st is not None and (rechecking := check_again(ctx, claim, st, ev)):
                log(f"{name(claim)}: the certificate check of its compiled proof runs again")
        if rec.get("certificate") and not rec.get("breakdown"):
            # the kernel's word stands but its reading was never written (a cancel at a hold; a Critic that
            # answered nothing twice): a tap on the row finishes it rather than doing nothing
            # a tentative proof's record names its compiled file (R-272)
            either = await _events(bus, "certificate") + await _events(bus, "search")
            cert = next((e for e in either if e.get("id") == rec["certificate"]["id"]), None)
            stmts = {e["id"]: e for e in await _events(bus, "statement")}
            statement = stmts.get(cur.get("statementId")) or (stmts.get(cert.get("statementId")) if cert else None)
            if cert and statement:
                log(f"{name(claim)}: already {cur['marks']}, its breakdown missing: writing it")
                for attempt in (1, 2):
                    await progress("Critic", "writing the breakdown" + (" · asking again" if attempt == 2 else ""))
                    if await critic.breakdown(bus, llm_for("critic"), claim, statement, cert, log=log) is not None:
                        return "breakdown written"
                return "breakdown not written"
        if rechecking:
            return "certificate check again"
        log(f"{name(claim)}: already {cur['marks']}")
        return "already"
    if scripted:
        wanted = claim.get("kind") == "claim" or rule.get("formalise") is True
        if not wanted or rule.get("formalise") is False:
            return "not formalised"
    statement = None
    earlier = [e for e in await _events(bus, "statement") if e.get("claimId") == claim["id"]]
    gaps = [e for e in await _events(bus, "gap") if e.get("claimId") == claim["id"]]
    # Re-formalize replaces a signed statement too, as long as nothing is proved of it (R-44): a signed
    # statement can be wrong, and the new version is a new statement, frozen
    # under its own name and signed afresh (R-14); the old signature stays with the old one. A proved or refuted row
    # returned above.
    if verb != "reformalise" and cur.get("statementId"):
        statement = next((e for e in earlier if e["id"] == cur["statementId"]), None)
    if accepted:
        statement = next((e for e in earlier if e["id"] == accepted), statement)
    plan = (cur.get("record") or {}).get("plan") or {}
    if verb == "formalise" and not scripted and plan.get("conditions") and any(not x["stated"] for x in plan["conditions"]):
        # the parent and its adopted steps in one call
        return await work_plan(ctx, cur, reply_id=plan["replyId"], rule=rule, signer=signer)
    if verb == "formalise" and not scripted and statement is None and cur.get("planOf"):
        par = next((c for c in state["claims"] if c["id"] == cur["planOf"]), None)
        if par and par.get("statementId") and ((par.get("record") or {}).get("plan") or {}).get("replyId") == cur.get("replyId"):
            # a step adopted after its parent was stated: alone, shown the parent's and the other steps' statements
            return await work_plan(ctx, par, reply_id=cur["replyId"], only=cur["id"], rule=rule, signer=signer)
    if verb == "prove" and plan.get("waits"):
        # Prove on a parent waits for its own signature and its adopted steps'; the button says so
        why = f"waits for the signature of {', '.join(plan['waits'])}"
        log(f"{name(claim)}: {why}")
        await progress("Formaliser", why, done=True)
        return "waits"
    cands: list[dict] = []
    temperature: float | None = None
    if statement is None:
        await work.note("formalise", "running", stage="begun")     # a new formalisation starts the overview again (R-291)
    if statement is None and await formalise_first(ctx, cur, state, kinds=("definition", "assumption"), rule=rule, signer=signer,
                                                   progress=progress):
        state = await bus.state()
        cur = next((c for c in state["claims"] if c["id"] == claim["id"]), cur)
    if statement is None:
        # the Lemma retriever first: what Mathlib calls the notions of this claim, so the Formaliser names them from the index
        # and not from memory; recorded as `lemmas`, shown on the read-back, and it sets no mark
        await progress("Lemma retriever", "looking for this in Mathlib")
        cands = await retriever.candidates(bus, llm_for("librarian"), cur, record=cur.get("record"), log=log)
        temperature = formaliser.temperature_for(len(earlier) + len(gaps))     # a gap was an attempt too: the next runs warmer
        # What the new statement must not be, and why: this row's earlier statements on a Re-formalize; on a row that
        # formalises a refuted row again, that row's statements, notes and refutation. Whatever the row, every
        # refuted row's counterexample on the page is tried on the new statement.
        rejected, reasons = [], []
        stmts_all = {e["id"]: e for e in await _events(bus, "statement")}
        refuters = page_refuters(state["claims"], stmts_all)
        stale = ((cur.get("record") or {}).get("stale") or []) if verb == "reformalise" else []
        if verb == "reformalise" and cur.get("outdated"):
            # Bring up to date: the page's definitions changed under a proved row; the old statement is not
            # rejected, it is read against the page as it is now
            stale = stale or cur["outdated"]["under"]
        if stale:
            # written with a definition since forgotten or replaced: the earlier statement is not rejected, only read
            # against an older page; the same Lean is a right answer when the change does not reach it
            reasons = [reformalise_reason(cur, state["claims"], earlier), stale_reason(stale, earlier)]
        elif verb == "reformalise":
            rejected, reasons = [e["lean"] for e in earlier], [reformalise_reason(cur, state["claims"], earlier)]
        if cur.get("reformulates") and (verb == "reformalise" or not earlier):
            # a row in place of a refuted one carries that row's history on every formalisation of its own, a
            # Re-formalize included: its statements, notes and refutation, and the kernel tries the old counterexample
            # on every new statement
            old = next((c for c in state["claims"] if c["id"] == cur["reformulates"]), None)
            if old:
                theirs = [e for e in stmts_all.values() if e.get("claimId") == old["id"]]
                rejected += [e["lean"] for e in theirs]
                reasons.append(reformalise_reason(old, state["claims"], theirs))
        if cur.get("answerOf"):
            reasons.append(ANSWER_RULE)      # a question's answer stated as a claim
        reason = "\n".join(x for x in reasons if x)
        statement = await formaliser.formalise(bus, llm_for("formaliser"), kernel, cur, state["claims"], log=log, verifier=llm_for("verifier"),
                                               version=len(earlier) + 1, temperature=temperature, page_calls=int(ctx["budgets"].get("tools", {}).get("page_calls", 8)),
                                               progress=formalising,
                                               mathlib=retriever.prompt_block(cands, purpose="formalise"),
                                               # Re-formalize: every earlier statement of the row was rejected; shown
                                               # under the claim as rejected, and refused by a gate
                                               rejected=rejected, reason=reason, refuters=refuters,
                                               lookup=int(ctx["budgets"].get("session", {}).get("briefing_calls", 6)),
                                               sage_llm=llm_for("sage") if pipeline.load() == "sage" else None,
                                               # the step before Sage (R-293), but not again on a Re-formalize of a trivial statement:
                                               # that tap says it is not trivial
                                               trivial_step=verb != "reformalise" or not (earlier and earlier[-1].get("trivial")))
    if statement and statement.get("gap") and statement.get("type") != "statement":
        # A record, not a note: a note ends with the job, and the row would read "waiting for the agents" for good, with
        # the detail's Sign and Re-formalize disabled and the tap worked again by every restarted driver.
        await bus.append({"type": "gap", "id": new_id("gp"), "claimId": claim["id"], "author": "formaliser", "text": statement["gap"],
                          "version": len(earlier) + len(gaps) + 1, "temperature": temperature, "model": statement.get("model"),
                          # what was searched for the gap, what came back, and the Formaliser's reason none fits
                          **{k: statement[k] for k in ("searched", "found", "why", "unchecked") if statement.get(k)}})
        await work.note("formalise", "done", outcome="Mathlib has nothing to state it with", note=str(statement["gap"])[:300])
        return "gap"
    if not statement:
        await progress("Formaliser", "no statement that compiles; tap formalise or re-formalize to try again")
        await work.note("formalise", "failed", outcome="no statement that compiles")
        return "no statement"
    work.statement(statement["id"])
    if temperature is not None:                 # formalised in this job: its end
        await work.note("formalise", "done", outcome="the statement awaits signature"
                        if cur.get("signedStatementId") != statement["id"] and not scripted else "stated")
    if verb == "reformalise":
        log(f"{name(claim)}: formalised again at temperature {statement.get('temperature')}; the read-back is on the page")
        return "awaiting signature"
    if cur.get("signedStatementId") != statement["id"] and cur.get("residueStatementId") != statement["id"] \
            and statement["id"] != accepted:
        # (a residue's statement, derived by code, stands in for a signature, R-180; the Critic's reading of a tutor's
        # derived result, R-153)
        if scripted:
            if not rule.get("sign", False):
                log(f"{name(claim)}: not signed by the answers file; stays open")
                return "not signed"
            await bus.append({"type": "signature", "id": new_id("sg"), "claimId": claim["id"], "statementId": statement["id"],
                              "signer": signer, "author": signer})
        else:
            log(f"{name(claim)}: read-back on the page; the search starts when it is signed")
            return "awaiting signature"
        ready = await bus.wait_for(lambda m: m.get("type") == "search" and m.get("claimId") == claim["id"]
                                   and m.get("status") in ("ready", "stopped"), 500)
        if not ready or ready.get("status") != "ready":
            log(f"{name(claim)}: challenge not ready: {ready and ready.get('note')}")
            return "challenge not ready"
    else:
        last = (cur.get("record") or {}).get("search")
        if last and last.get("status") == "stopped" and not last.get("turn") and "challenge" in (last.get("note") or ""):
            log(f"{name(claim)}: challenge not ready: {last.get('note')}")
            return "challenge not ready"
    cert = None
    treed = False
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), cur)
    oracle = claim["short"] in oracles or any(k in claim["short"] for k in oracles)
    if not oracle and statement.get("trivial"):
        # a trivial statement, signed: its proof is the trivial step's tactics, on any verb; no search (R-293); on the
        # overview, the deciding stage's (R-291)
        t_ = time.monotonic()
        await work.note("deciding", "running")
        cert = await prove_trivial(ctx, claim, statement, progress)
        await work.note("deciding", "done", seconds=round(time.monotonic() - t_, 1),
                        outcome="trivial: proved by computation" if cert else "trivial, but its proof did not compile here")
    # the page's closed hidden steps, compared with the row beside the retriever: a few compiles, no model
    side = asyncio.create_task(close_from_trees(ctx, claim, statement)) if not oracle and not cert and verb == "prove" else None
    if not oracle and not cert and (verb == "prove" or scripted) and not retriever.tried(cur.get("record"), statement["id"]):
        # The first stage of Prove: a signed statement that
        # already is a theorem of Mathlib ends `proved` by one compile turn and the certificate check. Once per statement.
        cands = cands or ((cur.get("record") or {}).get("lemmas") or {}).get("candidates") or \
            await retriever.candidates(bus, llm_for("librarian"), cur, statement=statement, record=cur.get("record"), log=log)
        cands = await retriever.by_goal(bus, kernel, claim, statement, cands, progress=progress, log=log)     # what concludes exactly this, from Loogle
        t_ = time.monotonic()
        await work.note("closing", "running")
        cert = await retriever.close(bus, kernel, claim, statement, cands, progress=progress, log=log,
                                     later=certify_later(ctx, claim, statement))
        await work.note("closing", "done", seconds=round(time.monotonic() - t_, 1),
                        outcome=f"closed by {cert.get('decl')}" if cert else "not closed by a Mathlib declaration")
        if not cert:                            # one that decides by computation as stated: no model, no search (R-70)
            t_ = time.monotonic()
            await work.note("deciding", "running")
            cert = await retriever.close_by_deciding(bus, kernel, claim, statement, cands, progress=progress, log=log,
                                                     later=certify_later(ctx, claim, statement))
            await work.note("deciding", "done", seconds=round(time.monotonic() - t_, 1),
                            outcome=f"decided by `{cert.get('decided')}`" if cert else
                            "not decided by `decide`, `decide +kernel`, `omega`, `norm_num`")
    if side is not None:
        if cert:
            side.cancel()
            await asyncio.gather(side, return_exceptions=True)
        else:
            try:
                cert = await side
            except Exception as e:  # noqa: BLE001  (a comparison that fails says nothing; the search goes on)
                log(f"{name(claim)}: not compared with the page's closed steps: {e!r}"[:200])
            if cert:
                log(f"{name(claim)}: proved from a closed step of {cert['fromTree'].get('title')}: no search")
    if cert and cert.get("fromTree") and side is not None:
        await work.note("page", "done", outcome=f"follows from a closed step of {cert['fromTree'].get('title') or 'a tree'}")
    if not cert and not oracle and verb == "prove":
        # the page may have proved it already, in other notation: a few seconds before any search
        t_ = time.monotonic()
        await work.note("page", "running")
        cert = await search.close_from_page(bus, kernel, claim, statement,
                                            search.proved_on_page(await portable.usable(ctx, (await bus.state())["claims"]),
                                                                  exclude=claim["id"], limit=None),
                                            progress=progress, log=log, later=certify_later(ctx, claim, statement))
        await work.note("page", "done", seconds=round(time.monotonic() - t_, 1),
                        outcome="proved from a proved row of the page" if cert else "not proved by the page's proved rows")
    computed = None
    route = None                                # the computed proof running beside the search
    if not cert and not oracle and verb == "prove" and ctx["budgets"].get("session", {}).get("computed_proof", True) \
            and not cas_route.tried(await _events(bus, "computed"), statement["id"]):
        # a proof's structure from a model once, its values from SymPy, its routine steps closed by code (R-271)
        attempt = cas_route.attempt(bus, llm_for("formaliser"), route_kernel(kernel), ctx.get("sandbox"), claim, statement,
                                    progress=progress, log=log, certify_later=certify_later(ctx, claim, statement))
        if (ctx.get("budgets") or {}).get("session", {}).get("computed_beside", True):
            # beside the search, so that a statement the route cannot close waits for it not at all: the first proof
            # either finds ends the other
            route = asyncio.create_task(as_task("computed", attempt))
            if (owned := _ROUTES.get()) is not None:
                owned.append(route)
        else:
            got = await as_task("computed", attempt)
            cert, computed = got["cert"], got["lead"]
    if cert:
        pass                                    # Mathlib or the page had it: the breakdown below says whose theorem it is
    elif oracle:
        key = next(k for k in oracles if k in claim["short"])
        src = Path(oracles[key]).read_text()
        c = await kernel.certify(statement["name"], src, [statement["theorem"]], challenge=statement.get("lean"))
        cert = await bus.append({"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement["id"],
                                 "author": "kernel", "accepted": bool(c.get("accepted")), "steps": c.get("steps", []), "seconds": c.get("seconds", {}),
                                 "axioms": sorted(search.PERMITTED), "solution": src, "turns": 0, "oracle": True, "machine": c.get("machine"), "env": c.get("env")})
        if not cert["accepted"]:
            cert = None
    elif verb == "prove":
        await progress("Formaliser", "proof search starting")
        put, again = await misread_steps(kernel, await _events(bus, "search"), await _events(bus, "subgoal"), claim["id"],
                                         statement["id"], statement["theorem"], statement["lean"])
        if again:
            for e in put:
                await bus.append(e)
            await bus.append(again)
            log(f"{name(claim)}: the conditional proof uses {', '.join(e.get('item') or e['theorem'] for e in put)}, set aside "
                "as unused: run now")
        if (again := doubled_steps(await _events(bus, "search"), await _events(bus, "subgoal"), claim["id"], statement["id"])):
            await bus.append(again)
            log(f"{name(claim)}: the conditional proof rested on two steps of one name: {again['note']}")
        # The page's own proved statements go with the search, or a page decomposed into steps has each step proved and
        # then re-derived inside the next. Read again here, not from the state fetched at
        # the top of this job: a sibling often finishes while this claim waits for its signature.
        now = (await bus.state())["claims"]
        cur_now = next((c for c in now if c["id"] == claim["id"]), cur)
        named = named_rows(cur_now, now)
        now_ok = await portable.usable(ctx, now)       # a proof from another toolchain only if it compiles here
        if (gone := [r for r in portable.left_out(now, now_ok) if r != cur_now.get("ref")]):
            log(f"{name(claim)}: left out, their proofs do not compile on this toolchain: " + ", ".join(gone))
        rows_ok = search.proved_on_page(now_ok, exclude=claim["id"], limit=None)
        # each proved row's accepted file read by Lean as a Part, once: the prover is shown its declarations
        # (`search.proved_text`)
        await well_formed.read_parts(kernel, [well_formed.item(d["solution"], d["theorem"], d.get("lean") or "") for d in rows_ok],
                                     log=log)
        siblings, by_statement, left_out = search.split_proved(rows_ok, named=named, own=statement["lean"])
        if siblings:
            log(f"{name(claim)}: {len(siblings)} proved on this page go with the search: " + ", ".join(d["short"] for d in siblings))
        if by_statement:
            log(f"{name(claim)}: {len(by_statement)} more go by statement, their proofs put in afterwards: "
                + ", ".join(d["ref"] or d["theorem"] for d in by_statement))
        if left_out:
            log(f"{name(claim)}: {search.left_line(left_out)}")
        # A row of a plan (R-91): a proof already found from the earlier steps' statements is put together once they are
        # proved, and certified whole; otherwise the search is given those statements as stubs, so every step is searched
        # at once instead of one after another.
        if await plan_conditional(ctx, claim, statement, now):
            await progress("Formaliser", "proved from its plan's lemmas · waiting for their proofs", done=True)
            return "conditional"
        how, assembled, whole = await assembled_certificate(ctx, claim, statement, now)
        if how == "waiting" and await release_residue(bus, claim, now, log=log):
            cur_now = next((c for c in (await bus.state())["claims"] if c["id"] == claim["id"]), cur_now)
        tree_now = (cur_now.get("record") or {}).get("tree") or {}
        if how == "waiting" and claim["id"] not in ctx.get("trees", {}) and any(tree.unfinished(n) for n in tree_now.get("nodes") or []):
            # a tree a restart, a Stop or a failure left unfinished: Prove runs those nodes again, its closed ones kept
            got = await work_tree(ctx, claim, statement, cur_now, now, cands=cands, stubs=plan_stubs(now, cur_now,
                                  {e["id"]: e for e in await _events(bus, "statement")})[0], run_parent=None, resume=True)
            if got == "conditional":
                return "conditional"
            if isinstance(got, dict) and search.proved_by(got):
                # the tree's proof stands: no search after it, or the row is searched and certified a second time
                assembled, how = got, "done"
            else:
                return "search stopped"
        if how == "waiting" and (newer := newer_plan(cur_now)):
            # the plan the waiting proof rests on ended, and the selected answer is another plan: Prove works that one,
            # rather than say "waiting" for good
            log(f"{name(claim)}: the conditional proof rests on an earlier plan whose tree ended; the selected plan {newer} goes on")
        elif how == "waiting":
            await progress("Formaliser", "conditional proof kept · waiting for the steps it uses to be proved", done=True)
            return "conditional"
        if search.proved_by(assembled):
            log(f"{name(claim)}: assembled with {assembled.get('assumes')} and " + ("compiled, certificate pending" if search.is_compiled(assembled) else "certified"))
            cert = assembled
        else:
            if assembled:
                log(f"{name(claim)}: the assembled file was refused; searching on from it")
            stubs, in_plan = plan_stubs(now, cur_now, {e["id"]: e for e in await _events(bus, "statement")})
            if stubs:
                log(f"{name(claim)}: the plan's earlier steps go with the search as stubs: " + ", ".join(s["ref"] or s["theorem"] for s in stubs))
            stubs = stubs + [d for d in by_statement if d["theorem"] not in {s["theorem"] for s in stubs}]
            stubs, clashing = assemble.compatible(stubs, statement["lean"])
            if clashing:
                log(f"{name(claim)}: left out of the stubs, their definitions worded otherwise than this row's: "
                    + ", ".join(s.get("ref") or s["theorem"] for s in clashing))
                # an adopted step the parent's statement cannot use shows a warning sign of its own
                conds = {x["claimId"] for x in ((cur_now.get("record") or {}).get("plan") or {}).get("conditions") or []}
                for s_ in clashing:
                    if s_.get("claimId") in conds:
                        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": s_["claimId"], "author": "formaliser",
                                          "agent": "Formaliser", "lane": "formal", "done": True,
                                          "text": f"{cur_now.get('ref')}'s statement cannot use this row",
                                          "error": (f"{cur_now.get('ref')}'s statement cannot use this row: its definitions are worded "
                                                    "otherwise. Forget it and adopt from a new plan, or Re-formalize it")})
            before, before_file = await earlier_search(bus, claim, statement)
            if before:
                log(f"{name(claim)}: an earlier search on this statement stopped; this one starts from its last file")
            # a row proved under definitions the page has replaced since: its old proof, under the new
            # definitions, is the prover's first file; a small change of a definition then costs a turn or two
            first = None if whole else await old_proof_start(bus, cur_now, statement)
            if first:
                log(f"{name(claim)}: proved before under a definition since replaced; the old proof is the first file")
            if not whole and not first and computed:
                first = computed["file"]            # the computed proof's file, its open steps `sorry` (R-271)
                log(f"{name(claim)}: the search starts from the computed proof's file")
            run = new_id("se")                  # 40 turns per search, not per row

            await since.enrich(bus, [cur_now, *now], now=now)     # the route's answers, then and now (R-221)

            async def parent_search(use: list[dict], after_first=None) -> dict | None:
                # the capable model's cheat sheet when the prover is a cheaper model (R-196), told the last attempt on
                # this statement, and whether the prover is given that file again: the earlier search's note shows it
                attempt = await last_attempt(bus, claim["id"], statement_id=statement["id"])
                sh = await sheet_for(ctx, llm_for("prover"), llm_for("sheet"), statement, step_text=cur_now.get("prose") or "",
                                     route=route_block(cur_now, now), attempt=attempt,
                                     given_again=given_again(before, before_file, attempt))

                async def one(on_turn, *, turns: int, sheet_text: str, start: str | None):
                    return await search.search(
                        bus, llm_for("prover"), kernel, ledger, claim, statement,
                        max_turns=turns, log=log, lemmas=retriever.prompt_block(cands, purpose="prove"),
                        proved=search.proved_block(siblings, left=left_out),
                        notes="\n\n".join(x for x in (row_notes(ctx, cur_now, now), papers_block(whole=True), before,
                                                         (computed or {}).get("note") if start and start == (computed or {}).get("file") else "") if x),
                        route=route_block(cur_now, now),
                        stubs=[] if whole else use, own_names=in_plan or bool(use), start=start, on_turn=on_turn,
                        turn_key=f"{claim['id']}#{run}", briefing=prover_briefing(ctx, bus, kernel),
                        left_out=[] if whole else [{"ref": s.get("ref") or s["theorem"], "names": s["names"]} for s in clashing],
                        sheet=sheet_text, restart=False, certify_later=certify_later(ctx, claim, statement))

                async def next_sheet(attempt: dict) -> str:
                    sh = await sheet_for(ctx, llm_for("prover"), llm_for("sheet"), statement, step_text=cur_now.get("prose") or "",
                                         route=route_block(cur_now, now), attempt=attempt)
                    return sh.get("text", "")
                async with ctx.setdefault("formal_slots", asyncio.Semaphore(int(ctx["budgets"].get("formal", {}).get("max_concurrent", 8)))):
                    # the computed proof beside the search, when it runs: the first proof either finds ends the other (R-271)
                    return await beside_route(route, prove_or_refute(ctx, claim, statement, lambda on_turn: row_contexts(
                        ctx, claim, statement, one, on_turn=on_turn, sheet_text=sh.get("text", ""),
                        start=whole or first, next_sheet=next_sheet, after_first=after_first)))
            hidden = [h for h in ((cur_now.get("record") or {}).get("plan") or {}).get("hidden") or [] if h.get("kind") == "claim"]
            if hidden and not whole:
                # the row's hidden steps: Prove starts the tree; the row's search runs inside it
                await work.note("plan", "running", stage="the row's plan: its hidden steps as a tree, the row's search inside it")
                with work.doing("plan"):
                    got = await work_tree(ctx, claim, statement, cur_now, now, cands=cands, stubs=stubs, run_parent=parent_search)
                await work.note("plan", "done", outcome="proved by the plan's steps" if isinstance(got, dict) and _proved_by(got)
                                else "proved, resting on steps still open" if got == "conditional" else "the plan's tree ended open")
                treed = True
                if got == "conditional":
                    await stop_route(route)
                    return "conditional"
                cert = got if isinstance(got, dict) else None
            elif await plan_failed_before(bus, claim, statement):
                # a plan of this row died: no search without a plan again; Ideas makes the next one; the computed
                # proof, if it runs, may still close it
                cert = await route_cert(route)
                if not cert:
                    await progress("Formaliser", "the last plan failed: a new plan first (Ideas) · no search without a plan", done=True)
                    return "search stopped"
            elif verb == "prove" and plans_early(ctx) and not plan_reply(cur, statement["id"]) \
                    and not await planned_in_tree(bus, claim, statement):
                # a row without a plan: its first context alone; when that finds nothing, the next contexts and the plan
                # beside them, the first proof ending the other (R-115)
                async def plan() -> dict | str | None:
                    now_ = (await bus.state())["claims"]
                    return await work_tree(ctx, claim, statement, next((c for c in now_ if c["id"] == claim["id"]), cur_now), now_,
                                           cands=cands, stubs=[], run_parent=None, beside=True)
                got, treed = await plan_beside(ctx, claim, lambda after: parent_search(stubs, after_first=after), plan)
                if got == "conditional" or (isinstance(got, dict) and got.get("type") == "search" and not search.is_compiled(got)):
                    return "conditional"        # waits for the steps it used (R-91), or for the adopted rows
                # an accepted certificate, or a compiled file whose certificate is pending (R-272)
                cert = got if isinstance(got, dict) and search.proved_by(got) else None
                if treed and not cert and not (cert := await route_cert(route)):     # the computed proof may still close it
                    return "search stopped · the tree ended open"
            else:
                cert = await parent_search(stubs)
                if cert and cert.get("type") == "search" and not search.is_compiled(cert):   # conditional: it waits for the steps it used (R-91)
                    await stop_route(route)
                    return "conditional"
    else:
        await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                          "author": "formaliser", "status": "skipped", "turn": 0, "maxTurns": 0,
                          "note": note if scripted else "signed · tap prove to search"})
        return "signed"
    if cert:
        await stop_route(route)
    elif route is not None:
        cert = await route_cert(route)          # the search ended without a proof: the computed proof's, when it closes
    if cert:
        # A proof no human can read is not finished (invariant 7), so a claim whose breakdown never lands stays incomplete
        # for good: a Critic's reply can come back all reasoning, `breakdown` then returns None, and nothing is left to make
        # "breakdown pending" change. The call is worth a second try.
        for attempt in (1, 2):
            await progress("Critic", "writing the breakdown" + (" · asking again" if attempt == 2 else ""))
            if await critic.breakdown(bus, llm_for("critic"), claim, statement, cert, log=log) is not None:
                break
            log(f"{name(claim)}: no breakdown on attempt {attempt}" + ("; the proof stands, its reading does not" if attempt == 2 else ""))
        return "refuted" if cert.get("statementId") != statement["id"] else "proved"
    if verb == "prove" and not treed and not plan_reply(cur, statement["id"]) and not await planned_in_tree(bus, claim, statement):
        # the search stopped without a proof: it plans, once per signed statement (R-115), and the plan's lemmas are
        # hidden steps of the row's tree, never rows
        now = (await bus.state())["claims"]
        cur_now = next((c for c in now if c["id"] == claim["id"]), cur)
        got = await work_tree(ctx, claim, statement, cur_now, now, cands=cands, stubs=[], run_parent=None)
        if got == "conditional":
            return "conditional"
        if isinstance(got, dict) and search.proved_by(got):
            for attempt in (1, 2):
                await progress("Critic", "writing the breakdown" + (" · asking again" if attempt == 2 else ""))
                if await critic.breakdown(bus, llm_for("critic"), claim, statement, got, log=log) is not None:
                    break
            return "proved"
        return "search stopped · the tree ended open"
    return "search stopped"


def row_notes(ctx: dict, cur: dict, claims: list[dict]) -> str:
    """What the prover and the planner are told about a row besides its statement: the mathematician's notes on it, and
    for a tutor's derived result the tutor's proof (`ctx["tutor_proof"]`, by row, set by agents/exercise.verify)."""
    return "\n\n".join(x for x in (note_block(cur, claims), (ctx.get("tutor_proof") or {}).get(cur.get("id"), "")) if x)


async def planned_in_tree(bus, claim: dict, statement: dict) -> bool:
    """The row's search planned already on this statement: its lemmas are nodes of origin planner (once per statement)."""
    return any(e.get("origin") == "planner" and e.get("level") == 1
               for e in latest_nodes(await _events(bus, "subgoal"), claim["id"], statement["id"]).values())


BRIEFING_TOOLS = ("mathlib.search", "mathlib.get", "page.get", "paper.search", "paper.get")


async def last_attempt(bus, claim_id: str, node_id: str | None = None, *, statement_id: str | None = None) -> dict | None:
    """The prover's last file, the compiler's last message and the file's event (`fileId`) on a row (or one node of its
    tree), or None: what a cheat sheet written after a failure is told (agents/sheet.py). `declined`: the last reply was
    in words, with no Lean (`search.is_decline`), and `file` is that reply. `statement_id`: of that statement's searches
    only (a row's search on its negation and its searches on earlier statements share its claim and its node)."""
    mine = [e for e in await _events(bus, "search") if e.get("claimId") == claim_id and e.get("node") == node_id and e.get("file")
            and (statement_id is None or e.get("statementId") == statement_id)]
    if not mine:
        return None
    kept = await bus.event(mine[-1]["file"]) if hasattr(bus, "event") else None
    text = (kept or {}).get("text") or ""
    return {"file": text, "message": mine[-1].get("lastMessage") or "", "fileId": mine[-1]["file"],
            **({"declined": True} if search.is_decline(kept) else {})} if text else None


def last_reply(kept: dict | None) -> str:
    """What a row's planner is told of the prover's last reply (`kept`, its output event): its file, or its words when
    it replied with no Lean (`search.is_decline`)."""
    if not kept or not kept.get("text"):
        return ""
    if search.is_decline(kept):
        return "The prover's last reply was in words, with no Lean file:\n" + kept["text"].strip()
    return "The prover's last file:\n```lean\n" + kept["text"].strip() + "\n```"


def plan_notions(nodes: list[dict]) -> str:
    """The plan's own notions (a step's `def`s named after the row, shared by the steps), once each, as the steps state
    them: each node's statement as Lean's outline lists its commands (the caller asked Lean first, `read_notions`)."""
    seen, out = set(), []
    for n in nodes:
        own = set(n.get("ownDefs") or [])
        if not own or not n.get("lean"):
            continue
        for c, text, _ in assemble._commands(n["lean"], lean_read.cached(n["lean"])):
            name = assemble._bare(c.get("name") or "")
            if name and name in own and name not in seen:
                seen.add(name)
                out.append(text.strip())
    return "\n\n".join(out)


async def read_notions(kernel, nodes: list[dict]) -> None:
    """Ask Lean for the outlines `plan_notions` reads: each node's statement that has notions of its own."""
    await lean_read.outlines(kernel, [n["lean"] for n in nodes if n.get("ownDefs") and n.get("lean")])


async def make_toolkit(ctx: dict, claim: dict, statement: dict, nodes: list[dict], rows: list[dict], *,
                       have: dict | None = None, attempt: dict | None = None, t=None, reply_id: str | None = None) -> dict | None:
    """The plan's toolkit (agents/toolkit.py), or what a failure adds to it; recorded as a `toolkit` event on the row.
    Returns the toolkit standing after it ({"entries", "file"}), `have` when nothing was added. With `t` (a tree's nodes
    extending it at once): the planner's long call outside the tree's lock, what it added merged under the lock
    onto the toolkit as it then stands, and `t.toolkit` set there."""
    bus, kernel, log = ctx["bus"], ctx["kernel"], ctx["log"]
    await read_notions(ctx["kernel"], nodes)
    defs = plan_notions(nodes)
    body = "\n\n".join([defs] + [page_lean.parse(n["lean"])["body"] for n in nodes])
    sections = [{"names": r["names"], "decl": r["decl"]} for r in definitions.needed(rows, [body])]
    try:
        got = await toolkit.write(ctx["llm_for"]("toolkit"), kernel, statement, nodes,
                                  tools=lean_tools(kernel, search=services, log=log, keep=ctx["bus"].append, claim_id=claim["id"]), sections=sections, defs=defs,
                                  permitted=frozenset(search.PERMITTED), have=(have or {}).get("entries"), attempt=attempt, log=log,
                                  meta=META_TOOLKIT)
    except Exception as e:  # noqa: BLE001  (a tree without a toolkit is a tree as before)
        log(f"toolkit: {statement['theorem']}: {e!r}"[:200])
        return t.toolkit if t is not None else have

    async def record(got: dict) -> dict:
        await bus.append({"type": "toolkit", "id": new_id("tk"), "claimId": claim["id"], "statementId": statement["id"],
                          "author": "planner", "file": got["file"], **({"replyId": reply_id} if reply_id else {}),
                          "entries": [{k: e[k] for k in ("name", "kind", "use", "lean", "meta", "statement", "inner") if k in e}
                                      for e in got["entries"]],
                          "dropped": got["dropped"][:16], "cost": round(float(got.get("cost") or 0), 4), "added": bool(have)})
        return {"entries": got["entries"], "file": got["file"]}
    if t is None:
        return await record(got) if got else have
    async with t.toolkit_lock:
        now = t.toolkit
        if not got:
            return now
        if now is not have and (now or {}).get("file") != (have or {}).get("file"):
            old = {e["name"] for e in (have or {}).get("entries") or []}
            cost = got.get("cost")
            got = await toolkit.merge(kernel, (now or {}).get("entries") or [], [e for e in got["entries"] if e["name"] not in old],
                                      sections=sections, defs=defs, permitted=frozenset(search.PERMITTED), log=log)
            if not got:
                return now
            got["cost"] = cost
        t.toolkit = await record(got)
        return t.toolkit


# the metaprogramming toolkit (R-197): the gate is robustness, not the soundness boundary;
# a declaration that skips the kernel is refused by the replays (tests/fixtures/lean/exploit14, exploit15)
META_TOOLKIT = True


def cheap_prover(prover, planner_llm) -> bool:
    """The prover runs on another model than the planner (the page's `prover_model`)."""
    a, b = getattr(prover, "model", None), getattr(planner_llm, "model", None)
    return bool(a and b and a != b)


async def sheet_for(ctx: dict, prover, planner_llm, statement: dict, *, step_text: str = "", route: str = "",
                    attempt: dict | None = None, tk: dict | None = None, given_again: bool = False) -> dict:
    """The capable model's cheat sheet for the prover (R-196), only when the prover runs on another model than
    the planner (the page's `prover_model`): {} otherwise, and when the sheet could not be written. Never in the way of
    the search it serves. `given_again`: the prover is given `attempt`'s file and message again (`sheet.request`)."""
    if not cheap_prover(prover, planner_llm) or ctx.get("kernel") is None or not attempt:
        return {}                               # only after a failure: a sheet up front helps less
    try:
        entries = (tk or {}).get("entries") or []
        return await sheet.write(planner_llm, statement, step_text=step_text, route=route, attempt=attempt, toolkit=toolkit.listing(entries),
                                 own=toolkit.statements(entries), log=ctx["log"], kernel=ctx.get("kernel"),
                                 stubs=[toolkit.stub(tk)] if entries else None, given_again=given_again)
    except Exception as e:  # noqa: BLE001  (a search without a sheet is a search as before)
        ctx["log"](f"sheet: {statement.get('theorem')}: {e!r}"[:200])
        return {}


def prover_briefing(ctx: dict, bus, kernel) -> dict | None:
    """The tools of the prover's briefing turn (R-79): Mathlib's names and the page's rows, and the
    page's papers once it has them; capped by [session] briefing_calls. None without a kernel to look names up against."""
    calls = int(ctx["budgets"].get("session", {}).get("briefing_calls", 6))
    if not calls or kernel is None:
        return None
    tools = [t for t in lean_tools(kernel, search=services, log=ctx.get("log", print)) + page_tools(bus, page=getattr(bus, "page", None))
             if t.name in BRIEFING_TOOLS]
    return {"tools": tools, "calls": calls}


async def work_librarian(ctx: dict, claim: dict, *, verb: str = "literature", request_id: str | None = None) -> str:
    """A tap on Literature, on any row: the Librarian looks, and may ask outside as the page's setting allows, since a tap
    asked it to. The job always ends in a `literature` event. Nothing is searched for unasked."""
    bus, log = ctx["bus"], ctx["log"]

    async def progress(text: str, done: bool = False):
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "librarian", "agent": "Librarian",
                          "lane": "librarian", "text": text, "done": done})
    await progress("searching the literature")
    exp = ctx.get("budgets", {}).get("experimenter", {})
    summary = await librarian.literature(bus, ctx["llm_for"]("librarian"), claim, request_id=request_id or f"script-{claim['id']}",
                                         online=ctx.get("online"), second=ctx["llm_for"]("verifier"), log=log,
                                         # a claim may be an instance of a classical theorem: the Experimenter settles the algebra
                                         # between the two forms and the Critic reads the passage once more with it (librarian._named_reading)
                                         tools={"experimenter_llm": ctx["llm_for"]("experimenter"), "sandbox": ctx.get("sandbox"),
                                                "experiment_kw": dict(wall_s=float(exp.get("wall_s", 60)))})
    return f"{len(summary['found'])} found" if summary["found"] else "nothing found"


async def work_experiment(ctx: dict, claim: dict, *, verb: str, request_id: str | None = None) -> str:
    """A tap on one of the Experimenter's verbs: programs in the sandbox, `evidence` on the record, no mark (R-7)."""
    bus, log = ctx["bus"], ctx["log"]

    async def progress(text: str, done: bool = False):
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "experimenter", "agent": "Experimenter",
                          "lane": "experimenter", "text": text, "done": done})
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if not cur:
        return "gone"
    events = await experimenter.test(bus, ctx["llm_for"]("experimenter"), ctx["sandbox"], cur, state["claims"], verb=verb,
                                     budget=ctx["budgets"].get("experimenter", {}), log=log, progress=progress, request_id=request_id)
    return "; ".join(e["status"] for e in events)


def plan_of(claims: list[dict], reply_id: str, parent: dict | None) -> list[dict]:
    """The rows of a plan (R-90): the claim steps adopted from one reply, in the reply's order, then the row the
    reply answers when that row is a claim or an example itself. Derived from the fold every time, never stored."""
    steps = sorted([c for c in claims if c.get("replyId") == reply_id and (c.get("kind") or "claim") == "claim"
                    and str(c.get("item") or "").startswith("s")],         # a row adopted from `further` is no step of it
                   key=formaliser.item_number)
    return steps + ([parent] if parent and formalisable(parent) else [])


def refutation(c: dict, statements: dict) -> dict | None:
    """{row, lean, proof} for a row the kernel refuted: its signed statement and the proof of its negation (the fold keeps
    the certificate the mark rests on). None for any other row."""
    cert = (c.get("record") or {}).get("certificate") or {}
    st = statements.get(c.get("signedStatementId"))
    if "refuted" not in (c.get("marks") or []) or not cert.get("solution") or not st:
        return None
    return {"row": c, "lean": st["lean"], "proof": cert["solution"]}


def page_refuters(claims: list[dict], statements: dict) -> list[str]:
    """The counterexample of every refuted row of the page, as `formaliser.refuted_by` tries it on each new statement
    (a row that restates a refuted claim without a link to it tends to take over its flaw, and the old counterexample
    refuses most such statements). One compile per refuted row per statement, at once."""
    return [b for c in claims if (r := refutation(c, statements)) and (b := formaliser.labelled_body(c.get("ref") or c["id"], r["proof"]))]


def plan_split(chain: list[dict], statements: dict) -> tuple[list[tuple[dict, str]], list[dict], list[dict]]:
    """(the plan's rows that stand, with their Lean; the refuted ones; the rows to state). A refuted statement is never the
    model the others follow (given as "not to be changed", it is taken over by every new step): the call is shown it
    with its refutation. A proved or refuted row is not stated again."""
    refuted = [r for c in chain if (r := refutation(c, statements))]
    gone = {r["row"]["id"] for r in refuted}
    fixed = [(c, statements[c["statementId"]]["lean"]) for c in chain if c.get("statementId") in statements and c["id"] not in gone]
    # a refuted row stays the record of what was refuted: shown to the call as a warning, never
    # stated again in place; "Re-formalize as a new row" formalises it again
    todo = [c for c in chain if not c.get("statementId") and c["id"] not in gone and "proved" not in (c.get("marks") or [])]
    return fixed, refuted, todo


def plan_stubs(claims: list[dict], cur: dict, statements: dict) -> tuple[list[dict], bool]:
    """(the stubs a proof search on `cur` is given, whether `cur` is a row of a plan) (R-91). A step's stubs are the
    plan's earlier steps, the plan's own row's are all its steps: those signed on their newest statement and not yet
    proved (a proved one goes as the Lean the kernel accepted, search.proved_block)."""
    if cur.get("replyId"):
        rows = plan_of(claims, cur["replyId"], None)
        ids = [r["id"] for r in rows]
        if cur["id"] not in ids:
            return [], False
        earlier = rows[:ids.index(cur["id"])]
    else:
        # the parent's: the adopted steps of its selected answer; an old page's "formalise plan" reply else
        sel = ((cur.get("record") or {}).get("plan") or {}).get("replyId")
        plans = [sel] if sel else [r.get("replyId") for r in (cur.get("record") or {}).get("requests") or []
                                   if r.get("verb") in PLAN_VERBS and r.get("replyId")]
        if not plans:
            return [], False
        earlier = plan_of(claims, plans[-1], None)
    stubs = []
    for r in earlier:
        sid, st = r.get("signedStatementId"), statements.get(r.get("signedStatementId"))
        if {"proved", "refuted"} & set(r.get("marks") or []) or not st or sid != r.get("statementId"):
            continue
        stubs.append({"claimId": r["id"], "ref": r.get("ref"), "theorem": st["theorem"], "lean": st["lean"]})
    return stubs, True


def offered_unexplained(c: dict) -> str | None:
    """The certificate of a proof a program offered (R-262) that made the row `proved` and has no breakdown yet, by id:
    the Critic writes it unasked, since a proved row without its breakdown is incomplete (invariant 7)."""
    rec = c.get("record") or {}
    cert = rec.get("certificate") or {}
    if cert.get("offerId") and "proved" in (c.get("marks") or []) and not rec.get("breakdown"):
        return cert.get("id")
    return None


def conditional_ready(c: dict, claims: list[dict]) -> bool:
    """A row whose newest search is a conditional proof (R-91) and every row it used is proved now: it can be put together."""
    s = (c.get("record") or {}).get("conditional") or {}
    if not s or s.get("statementId") != c.get("signedStatementId") or "proved" in (c.get("marks") or []):
        return False
    if c.get("outdated"):
        # its signed statement rests on a definition or assumption an accepted change replaced (the fold's `outdated`): a
        # certificate of it cannot bring the mark back, so nothing is put together by itself; Bring up to date is the tap,
        # or it is assembled again at every driver start
        return False
    cert = (c.get("record") or {}).get("certificate") or {}
    if cert.get("conditionalId") == s.get("id") and any(st.get("ok") is False for st in cert.get("steps") or []):
        return False        # its assembly was refused: put together again only from a new conditional proof, or on a tap
    by_id = {x["id"]: x for x in claims}
    nodes = {n["node"]: n for n in ((c.get("record") or {}).get("tree") or {}).get("nodes") or []}
    proved = {x["id"] for x in claims if "proved" in (x.get("marks") or [])}
    return all((a in by_id and a in proved) or tree.node_ready(a, nodes, proved) for a in s.get("assumes") or [])


def toolkit_files(events: list[dict], claim_id: str, statement_id: str, plan: str | list[str] | None = None) -> list[str]:
    """Every file of the row's `toolkit` events on this statement, oldest first: a node closed on entries a later
    event lost still assembles, each declaration taken once by name. A plan's toolkit is kept to its own plans: events
    that name a plan count only for `plan` (one, or every plan the assembly's parts come from; by default the newest
    plan named): a step closed under an earlier plan may use that plan's toolkit, and
    with the newest plan's toolkit alone the assembly is refused for the unknown name."""
    return [e["file"] for e in _toolkit_events(events, claim_id, statement_id, plan)]


def _toolkit_events(events: list[dict], claim_id: str, statement_id: str, plan: str | list[str] | None = None) -> list[dict]:
    """The `toolkit` events whose files `toolkit_files` gives, oldest first."""
    mine = [e for e in events if e.get("type") == "toolkit" and e.get("claimId") == claim_id
            and e.get("statementId") == statement_id and e.get("file")]
    plans = [plan] if isinstance(plan, str) else list(plan or [])
    plans = plans or [p for p in [next((e["replyId"] for e in reversed(mine) if e.get("replyId")), None)] if p]
    return [e for e in mine if not plans or e.get("replyId") in (*plans, None)]


def toolkit_preludes(events: list[dict], claim_id: str, statement_id: str, plan: str | list[str] | None = None) -> list[str]:
    """The files of `toolkit_files` a text of the assembly is read after (`read_glue`), without those a later file
    holds whole: a toolkit extended is recorded again with everything it had, so a plan extended fifty times records
    fifty growing copies, and read before every text they made a request hundreds of MB. Held whole means, by the
    events' own records, every entry of the older file (its name and its Lean) is among the later file's entries; an
    event without entries is always kept."""
    evs = _toolkit_events(events, claim_id, statement_id, plan)
    sets = [{(x.get("name"), x.get("lean")) for x in e.get("entries") or [] if x.get("name")} or None for e in evs]
    keep: list[str] = []
    for i, e in enumerate(evs):
        if sets[i] is not None and any(s is not None and sets[i] <= s for s in sets[i + 1:]):
            continue
        if e["file"] not in keep:
            keep.append(e["file"])
    return keep


async def notions_differ(kernel, parts: list[str]) -> str | None:
    """A notion of one name that the kernel's hash tells apart in a tree's files, or None. Assembly takes the first of a
    name, so a difference may change the steps that used the other; said, and not refused: the hash is finer than the
    meaning (a notion with a type ascription hashes otherwise and the whole proof certifies), and the certificate
    check, which judges the assembled file, is what decides. A refusal then says this too."""
    for n, versions in page_lean.notion_versions(parts).items():
        hashes = set()
        for _, file in versions:
            got = ((await kernel.compile(file, [], inspect=True)).get("inspect") or {}).get(n) or {}
            if got.get("hash"):
                hashes.add(got["hash"])
        if len(hashes) > 1:
            return f"the steps state `{n}` differently, and its first statement stands in the assembled proof"
    return None


async def misread_steps(kernel, searches: list[dict], subgoals: list[dict], claim_id: str, statement_id: str,
                        theorem: str, statement_lean: str = "") -> tuple[list[dict], dict | None]:
    """(the subgoal events that put back, as stated, a step of the row's newest conditional proof that its record set aside
    as unused although the proof names it; that conditional proof recorded again with every step it names), or ([], None).
    An older record may not read `…_s2.2.2` as a use of s2, set the step aside and leave the assembly refused for
    "Unknown identifier"; Prove repairs such a record before it assembles."""
    conds = [e for e in searches if e.get("claimId") == claim_id and e.get("statementId") == statement_id
             and e.get("status") == "conditional" and not e.get("node") and e.get("solution")]
    if not conds:
        return [], None
    cond = conds[-1]
    assumes = list(cond.get("assumes") or [])
    nodes = tree.latest(subgoals, claim_id)
    plan = conditional_plan(cond, nodes)
    unused = [n for n in nodes.values() if n.get("level") == 1 and n.get("state") == "unused" and n.get("lean")
              and n.get("statementId") == statement_id and n["node"] not in assumes and (plan is None or n.get("replyId") == plan)]
    if not unused or not leanid.namespaced(cond["solution"]):
        return [], None
    # what the conditional proof uses, as Lean says it: the proof composed with every step of its plan
    plan_steps = [{"claimId": n["node"], "theorem": n["theorem"], "lean": n["lean"]} for n in nodes.values()
                  if n.get("level") == 1 and n.get("lean") and n.get("statementId") == statement_id
                  and (plan is None or n.get("replyId") == plan)]
    used = {s["claimId"] for s in await lean_uses.used(kernel, cond["solution"], theorem, plan_steps, statement_lean=statement_lean)}
    missed = [n for n in unused if n["node"] in used]
    if not missed:
        return [], None
    put = [{**{k: v for k, v in n.items() if k not in ("id", "seq", "ts", "t0", "solution", "main", "why")},
            "type": "subgoal", "id": new_id("sg"), "state": "stated", "why": "the plan's proof uses it: read again"} for n in missed]
    again = {**{k: v for k, v in cond.items() if k not in ("id", "seq", "ts", "t0")}, "id": new_id("se"),
             "assumes": assumes + [n["node"] for n in missed], "replaces": cond["id"],
             "note": f"{cond.get('note') or ''} · read again: it uses {', '.join(n.get('item') or n['theorem'] for n in missed)} too"}
    return put, again


def doubled_steps(searches: list[dict], subgoals: list[dict], claim_id: str, statement_id: str) -> dict | None:
    """The row's newest conditional proof recorded again without the steps that share a theorem name with an earlier
    plan's step it also rests on, or None. An older record names a new plan's step by its item alone, so a plan resting
    on an earlier plan's proved steps can hold two of one name (two `…_s3`); the plan's proof was told the earlier one as
    a proved fact by that name, so the earlier plan's step is kept and the other dropped. Lean judges the assembly that
    follows."""
    conds = [e for e in searches if e.get("claimId") == claim_id and e.get("statementId") == statement_id
             and e.get("status") == "conditional" and not e.get("node") and e.get("solution")]
    if not conds:
        return None
    cond = conds[-1]
    nodes = tree.latest(subgoals, claim_id)

    def rank(a: str) -> int:                    # when the node was made (`nd-<ms>-…`): the earlier plan's first
        m = re.match(r"nd-(\d+)-", a)
        return int(m.group(1)) if m else 2 ** 62
    keep: dict[str, str] = {}
    for a in cond.get("assumes") or []:
        n = nodes.get(a)
        if n and n.get("theorem") and (n["theorem"] not in keep or rank(a) < rank(keep[n["theorem"]])):
            keep[n["theorem"]] = a
    dropped = [a for a in cond.get("assumes") or [] if a in nodes and nodes[a].get("theorem") and keep.get(nodes[a]["theorem"]) != a]
    if not dropped:
        return None
    return {**{k: v for k, v in cond.items() if k not in ("id", "seq", "ts", "t0")}, "id": new_id("se"), "replaces": cond["id"],
            "assumes": [a for a in cond["assumes"] if a not in dropped],
            "note": f"{cond.get('note') or ''} · read again: {', '.join(nodes[a]['theorem'] for a in dropped)} named twice, the "
                    "earlier plan's proved step kept"}


async def row_names(bus, claim_id: str) -> set[str]:
    """The theorem names every node of a row's tree holds, from its records: what a new lemma may not be named."""
    return {n["theorem"] for n in tree.latest(await _events(bus, "subgoal"), claim_id).values() if n.get("theorem")}


def newer_plan(cur: dict) -> str | None:
    """The selected answer's id when the row's newest conditional proof rests on another plan and nothing of that plan's
    tree is left to run again (its leaves ended open, or it was stopped), else None: Prove then works the selected plan
    instead of waiting for steps nobody will prove."""
    rec = cur.get("record") or {}
    sel = (rec.get("plan") or {}).get("replyId")
    cond = rec.get("conditional") or {}
    nodes = {n["node"]: n for n in (rec.get("tree") or {}).get("nodes") or []}
    if not sel or not cond or any(tree.unfinished(n) for n in nodes.values()):
        return None
    on = conditional_plan(cond, nodes)
    return sel if on and on != sel else None


def conditional_plans(cond: dict, nodes: dict[str, dict]) -> list[str]:
    """Every plan (answer) the steps of a conditional proof come from, in order, each once: a plan made after another
    may reuse its closed steps, and their proofs use their own plan's toolkit."""
    out: list[str] = []
    for a in cond.get("assumes") or []:
        r = (nodes.get(a) or {}).get("replyId")
        if r and r not in out:
            out.append(r)
    return out


def conditional_plan(cond: dict, nodes: dict[str, dict]) -> str | None:
    """The plan (the answer) a conditional proof rests on: the newest answer among the steps it uses (a plan made after
    another may reuse its closed steps), None for one that names none."""
    plans = [nodes[a].get("replyId") for a in cond.get("assumes") or [] if a in nodes and nodes[a].get("replyId")]
    return plans[-1] if plans else None


def node_plan(n: dict, nodes: dict[str, dict]) -> str | None:
    """The plan (the answer) a node of a tree comes from: its own, or the one of the step above it it is a lemma of."""
    seen: set[str] = set()
    while n and n.get("node") not in seen:
        if n.get("replyId"):
            return n["replyId"]
        seen.add(n.get("node"))
        n = nodes.get(n.get("parentNode") or "")
    return None


def node_toolkit(tk_events: list[dict], n: dict, nodes: dict[str, dict]) -> dict:
    """A closed node's plan toolkit, which its file's proofs may use (R-197): {"toolkit": the files, oldest first,
    "preludes": the ones a text is read after}; empty when its tree has none. A fact joined by a bridge takes them, or
    a proof that uses the toolkit does not compile alone."""
    if not n.get("claimId") or not n.get("statementId"):
        return {}
    plan = node_plan(n, nodes)
    files = toolkit_files(tk_events, n["claimId"], n["statementId"], plan)
    return {"toolkit": files, "preludes": toolkit_preludes(tk_events, n["claimId"], n["statementId"], plan)} if files else {}


async def read_glue(ctx: dict, claim: dict, statement: dict, last: dict, nodes: dict[str, dict], residues: dict[str, str]) -> None:
    """Every text a row's assembly takes made a Part by Lean before it is put together: the Parts the records carry
    first, then, in one parse-only Lean run, the rest (older records, the planner's files, the toolkit, the bridges and
    projections code writes to join a node). A text Lean
    cannot read is never joined: the assembly ends on the row's warning sign (`assemble.NotRead`)."""
    bus = ctx["bus"]
    evs = [e for t in ("search", "subgoal", "certificate") for e in await _events(bus, t)]
    leanfile.learn(evs)
    tk_events = await _events(bus, "toolkit")
    toolkits = toolkit_files(tk_events, claim["id"], statement["id"], conditional_plans(last, nodes))
    # read after the toolkit's newest whole files only, never after every copy of it (`toolkit_preludes`)
    preludes = toolkit_preludes(tk_events, claim["id"], statement["id"], conditional_plans(last, nodes))
    items = [well_formed.item(f, "", statement.get("lean") or "", preludes=[x for x in preludes if x != f]) for f in toolkits]
    for n in nodes.values():
        # a node's files, and the files code writes to join it (a stored bridge, a residue leaf's projection)
        for t in (n.get("solution"), n.get("main"), n.get("bridge"), tree.projection_of(n)):
            if t:
                items.append(well_formed.item(t, n.get("theorem") or "", n.get("lean") or "", preludes=preludes))
    items += [well_formed.item(t, "", "", preludes=preludes) for t in residues.values() if t]
    stubs = {nodes[a]["theorem"] for a in last.get("assumes") or [] if a in nodes and nodes[a].get("theorem")}
    items.append(well_formed.item(last.get("solution") or "", statement.get("theorem") or "", statement.get("lean") or "",
                                  preludes=preludes, stubs=stubs))
    try:
        n = await well_formed.read_parts(ctx["kernel"], items, log=ctx["log"])
        if n:
            ctx["log"](f"{claim.get('short') or claim['id']}: {n} files read by Lean as parts")
    except Exception as e:  # noqa: BLE001
        ctx["log"](f"{claim.get('short') or claim['id']}: files not read as parts: {e!r}"[:200])


async def assembled_certificate(ctx: dict, claim: dict, statement: dict, claims: list[dict]) -> tuple[str, dict | None, str | None]:
    """("none" | "waiting" | "done", the certificate event, the assembled file) for a row whose newest search on this
    statement was conditional: its proof put together with the accepted proofs of the steps it used (agents/assemble.py)
    and sent through the whole certificate check against its own signed statement."""
    bus, kernel = ctx["bus"], ctx["kernel"]
    mine = [e for e in await _events(bus, "search") if e.get("claimId") == claim["id"] and not e.get("node")]
    last = mine[-1] if mine else None
    if last and last.get("status") != "conditional" and last.get("statementId") == statement["id"]:
        # a conditional proof stands whatever came after it on the same statement: a job a restart cut, a search
        # stopped by a tap: Prove after a restart goes on with the tree its conditional proof rests on, not afresh
        last = next((e for e in reversed(mine) if e.get("status") == "conditional" and e.get("statementId") == statement["id"]), last)
    if not last or last.get("status") != "conditional" or last.get("statementId") != statement["id"]:
        return "none", None, None
    claims_all, claims = claims, await portable.usable(ctx, claims)     # a step's proof only if it compiles here
    by_id = {c["id"]: c for c in claims}
    nodes = tree.latest(await _events(bus, "subgoal"), claim["id"])      # the tree's nodes, their files and plans
    # every proved row's accepted solution: a residue's, and an adopted step's that a node uses or says the same as
    residues = {c["id"]: ((c.get("record") or {}).get("certificate") or {}).get("solution") for c in claims
                if "proved" in (c.get("marks") or []) and ((c.get("record") or {}).get("certificate") or {}).get("solution")}

    # the same, as the files each proof is made of (`proof_files`): what the namespaced writer takes, never a joined file
    residue_files = {c["id"]: proof_files((c.get("record") or {}).get("certificate") or {}) for c in claims if c["id"] in residues}

    def leaves_of(cond: dict) -> list[list[str]] | None:
        """For each step the conditional proof assumes, the files its proof is made of (a proved row's parts, a node's
        leaves); None when one is missing."""
        out = []
        for a in cond.get("assumes") or []:
            u = by_id.get(a)
            if u is not None and a in residue_files:
                out.append(residue_files[a])
            elif a in nodes and (got := tree.leaves(a, nodes, residue_files)) is not None:
                out.append(got)
            else:
                return None
        return out

    def parts_of(cond: dict) -> list[str] | None:
        out = []
        for a in cond.get("assumes") or []:
            u = by_id.get(a)
            if u is not None and "proved" in (u.get("marks") or []) and ((u.get("record") or {}).get("certificate") or {}).get("solution"):
                out.append(u["record"]["certificate"]["solution"])
            elif a in nodes and (sol := tree.solution(a, nodes, residues)):
                out.append(sol)        # a hidden step's file: closed in the tree, or from a proved residue by projection
            else:
                return None
        return out

    # the newest conditional proof whose steps are all proved; an older one stands as well as a newer: an earlier plan's
    # proof can be complete while a later plan still waits on its residue
    replaced = {e["replaces"] for e in mine if e.get("replaces")}    # a record read again (misread_steps) never stands
    conds = [e for e in reversed(mine) if e.get("status") == "conditional" and e.get("statementId") == statement["id"]
             and e.get("id") not in replaced]
    parts = None
    for cond in [last] + [e for e in conds if e is not last]:
        await read_glue(ctx, claim, statement, cond, nodes, residues)
        parts = parts_of(cond)
        if parts is not None:
            if cond is not last:
                ctx["log"](f"{claim.get('short') or claim['id']}: the newest conditional proof waits; an older one is complete ({cond['id']})")
            last = cond
            break
    if parts is None:
        gone = {c["id"]: c for c in claims_all if c["id"] not in by_id and portable.reusable_candidate(c)}
        stale = [gone[a] for a in last.get("assumes") or [] if a in gone]
        if stale:
            refs = ", ".join(c.get("ref") or c["id"] for c in stale)
            await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "formaliser", "agent": "Formaliser",
                              "lane": "formal", "done": True, "text": f"waiting for {refs} to be proved again on this toolchain",
                              "error": (f"the proof uses {refs}, whose proof does not compile on this toolchain: "
                                        f"tap Prove on {refs} to prove it again, then Prove here")})
        return "waiting", None, None
    used = [by_id[a] for a in last.get("assumes") or [] if a in by_id]
    # the plan's toolkit first (R-197): its theorems and macros are in the nodes' files' proofs
    files = toolkit_files(await _events(bus, "toolkit"), claim["id"], statement["id"], conditional_plans(last, nodes)) + parts
    differ = await notions_differ(kernel, files)
    if differ:
        ctx["log"](f"{claim.get('short') or claim['id']}: {differ}")
    # one file, each part with a namespace of its own (doc/spec/4-proof/assembly-and-reuse.md), the steps' theorems and
    # the definitions their statements declare at Page; the Parts joined in one namespace when the writer refuses (R-256)
    public = {nodes[a]["theorem"] for a in last.get("assumes") or [] if a in nodes and nodes[a].get("theorem")} | {
        d for a in last.get("assumes") or [] if a in nodes for d in nodes[a].get("ownDefs") or []} | {statement["theorem"]}
    # the steps as the files they are made of, each with a namespace of its own however deep in the tree it sits
    kits = files[:len(files) - len(parts)]
    leaf = leaves_of(last)
    together = await well_formed.put_together(kernel, [*kits, *(x for xs in (leaf or [[p] for p in parts]) for x in xs),
                                                       last.get("solution") or ""], public, log=ctx["log"]) \
        if namespaced_assembly() else None
    labelled = [("the plan's toolkit", f) for f in files[:len(files) - len(parts)]] + [
        (part_label(a, by_id, nodes), f) for a, f in zip(last.get("assumes") or [], parts)]
    try:
        whole = together[0] if together else assemble.assemble(files, last.get("solution") or "")
    except assemble.NotRead as e:          # never joined by its text: the row says which part Lean did not read
        raise e.named(labelled + [("the row's conditional proof", last.get("solution") or "")]) from None
    if together:
        # a namespaced file is never read back as a Part (leanfile.normalise refuses its namespaces): the Part kept
        # beside it, which a later assembly that reuses this proof takes, is its parts joined in one namespace
        leanfile.remember(whole, leanfile.join_part(together[1]))
    sha = hashlib.sha256(whole.encode()).hexdigest()[:16]
    here_tc = portable.version(tc_) if (tc_ := await portable.here(ctx)) else None
    cross_hashes = here_tc is not None and any(assemble._toolchain(nodes[a].get("typeHash") or "") not in (None, here_tc) for a in last.get("assumes") or [] if a in nodes)
    # a refusal is final for its file, or the tree, the residue's second chance and the loop's restart each certify it
    # again: only a run that died (`runtime`) may be sent again
    refused = next((e for e in reversed(await _events(bus, "certificate")) if e.get("claimId") == claim["id"]
                    and e.get("statementId") == statement["id"] and e.get("solutionSha") == sha and not e.get("accepted")
                    and not e.get("noVerdict") and (e.get("failure") or {}).get("kind") != "runtime"
                    # a type-hash refusal of steps hashed on another toolchain is code's own misreading
                    # (assemble.postcondition): no verdict on the proof, and a compile to redo
                    and not (cross_hashes and e.get("precheck") and "type hash changed" in str((e.get("failure") or {}).get("message")))), None)
    if refused is not None:
        ctx["log"](f"{claim.get('short') or claim['id']}: this assembled file was refused before ({refused['id']}): not sent again")
        return "done", refused, whole
    # this file proved, dashed, already, its certificate pending (R-272): not put through the check a second time
    answered = tentative.answered(await _events(bus, "certificate"))
    pending = next((e for e in reversed(await _events(bus, "search")) if e.get("status") == "compiled"
                    and e.get("claimId") == claim["id"] and e.get("statementId") == statement["id"] and e.get("solutionSha") == sha
                    and e.get("id") not in answered), None)
    if pending is not None:
        return "done", pending, whole
    expected = {nodes[a]["theorem"]: nodes[a].get("typeHash") for a in last.get("assumes") or [] if a in nodes and nodes[a].get("theorem")}
    shown = labelled + [("the row's conditional proof", last.get("solution") or "")]
    at_page, wall = (together[2] if together else None), assemble.wall_s(whole)
    measured: set[str] = set()

    async def precheck():
        bad, axioms = await well_formed.put_together_refusal(kernel, statement, whole, parts=shown, expected=expected,
                                                            timeout_s=wall, at_page=at_page)
        measured.update(axioms)
        return bad

    # a file put together is checked for well-formedness first; then proved, dashed, its certificate in the background
    # (R-272), or the whole check now when that is off
    later = certify_later(ctx, claim, statement)
    if later is not None and (bad := await precheck()) is not None:
        cert = await bus.append(tentative.certificate_event(claim, statement, bad, solution=whole, axioms=search.PERMITTED,
                                                            sha=sha, extra=assembled_fields(last, whole, together)))
    else:
        cert = await tentative.certified(
            later, bus, claim, statement, solution=whole, axioms=measured if later is not None else search.PERMITTED,
            inline=lambda: well_formed.certify_put_together(kernel, statement, whole, parts=shown, expected=expected,
                                                            timeout_s=wall, at_page=at_page),
            check=lambda background: well_formed.certify_whole(kernel, statement, whole, timeout_s=wall, background=background),
            extra=assembled_fields(last, whole, together), note="put together from its steps' proofs", log=ctx["log"])
    if differ and cert.get("type") == "certificate" and not cert.get("accepted"):
        faults.fault("Formaliser (assembly)", differ)
    return "done", cert, whole


def assembled_fields(last: dict, whole: str, together) -> dict:
    """What an assembled proof's certificate (or its compiled file, R-272) says of it: the conditional proof it was put
    together from, the steps it assumes, the Part Lean read it as, and the parts a namespaced file holds, in order (what
    a later assembly relinks the proof from)."""
    return {"assembled": True, "conditionalId": last.get("id"), "assumes": list(last.get("assumes") or []),
            **({"part": p.as_dict()} if (p := leanfile.known(whole)) else {}),
            **({"parts": [q.as_dict() for q in together[1]], "namespaced": True} if together else {})}


def proof_files(cert: dict) -> list[str]:
    """A proved row's proof as the files it is made of, in order: the parts recorded beside a namespaced file, each
    rendered and remembered as the Part it is; otherwise its one file."""
    if cert.get("parts"):
        out = []
        for d in cert["parts"]:
            p = leanfile.Part.from_dict(d)
            text = leanfile.render_part(p)
            leanfile.remember(text, p)
            out.append(text)
        return out
    return [cert["solution"]] if cert.get("solution") else []


def namespaced_assembly() -> bool:
    """Whether a row's proof is put together as one file with a namespace per part (`[kernel] namespaced`, on unless
    the installation turns it off); off, its parts are joined by `leanfile.join` as before."""
    return bool(load_endpoints().get("kernel", {}).get("namespaced", True))


def part_label(a: str, by_id: dict, nodes: dict) -> str:
    """How a part of an assembly is named on the row's warning sign: a row by its short name, a node by its theorem."""
    if a in by_id:
        return by_id[a].get("short") or a
    n = nodes.get(a) or {}
    return n.get("ref") or n.get("theorem") or a


def plan_reply(c: dict, statement_id: str) -> dict | None:
    """The planning stage's reply on a stuck row for this signed statement, if it has one."""
    r = ((c.get("record") or {}).get("replies") or {}).get("plan")
    return r if r and r.get("statementId") == statement_id else None


def plan_signed(c: dict, claims: list[dict]) -> bool:
    """A stuck row whose plan (a skeleton that compiled) has every lemma signed on its newest statement, and no conditional
    proof from it yet: the skeleton's proof can be kept as conditional (R-91)."""
    r = plan_reply(c, c.get("signedStatementId") or "")
    if not r or r.get("outcome") != "answered" or "proved" in (c.get("marks") or []) or c.get("outdated"):
        return False        # an outdated row (its mark from a statement an accepted change left behind) waits for Bring up to date
    rows = plan_of(claims, r["id"], None)
    s = (c.get("record") or {}).get("search") or {}
    return bool(rows) and all(x.get("signedStatementId") and x["signedStatementId"] == x.get("statementId") for x in rows) \
        and not (s.get("status") == "conditional" and s.get("statementId") == c.get("signedStatementId"))


async def plan_conditional(ctx: dict, claim: dict, statement: dict, claims: list[dict]) -> dict | None:
    """The stuck row's proof from its plan's signed lemmas: the skeleton's proof with the planner's lemma names
    turned into the rows' theorem names, compiled below the lemmas' signed statements as stubs, kept as a `conditional`
    search when it rests on them alone. Put together and certified once they are proved, as every plan (R-91)."""
    bus, kernel, log = ctx["bus"], ctx["kernel"], ctx["log"]
    cur = next((c for c in claims if c["id"] == claim["id"]), None)
    if not cur or not plan_signed(cur, claims):
        return None
    reply = plan_reply(cur, statement["id"])
    events = await _events(bus, "reply")
    whole = next((e for e in events if e.get("id") == reply["id"]), None)
    if not whole:
        return None
    rows = plan_of(claims, reply["id"], None)
    stmts = {e["id"]: e for e in await _events(bus, "statement")}
    names = {}
    stubs = []
    for row in rows:
        st = stmts.get(row["signedStatementId"])
        n = formaliser.item_number(row) - 1
        if not st or n >= len(whole.get("steps") or []):
            return None
        names[whole["steps"][n].get("name") or ""] = st["theorem"]
        stubs.append({"claimId": row["id"], "ref": row.get("ref"), "theorem": st["theorem"], "lean": st["lean"]})
    main = planner.rename_refs(whole.get("main") or "", names)
    cand = planner.preamble_of(statement) + "\n" + main + planner.trailer_of(statement)
    composed, extra, _ = await assemble.with_stubs(kernel, cand, stubs, statement["lean"], f"conditional {statement['theorem']}")
    c = await kernel.compile(composed, [statement["theorem"]], inspect=True, **extra)
    errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
    ax = set((c.get("axioms") or {}).get(statement["theorem"], []))
    if errors or not ("sorryAx" in ax and ax - {"sorryAx"} <= search.PERMITTED):
        log(f"{name(claim)}: the plan's proof did not compile below its signed lemmas: {(errors[0].get('text') if errors else sorted(ax))!s:.200}")
        return None
    on = lean_uses.of(await lean_uses.readable(kernel, composed, [statement["theorem"]], c), statement["theorem"], stubs) or stubs
    log(f"{name(claim)}: proved from its plan's lemmas {[s['ref'] for s in on]}; waiting for their proofs")
    return await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"], "author": "formaliser",
                             "status": "conditional", "turn": 0, "maxTurns": 0, "note": "proved from its plan's lemmas; waiting for their proofs",
                             "lastMessage": "", "assumes": [s["claimId"] for s in on], "solution": cand, "plan": reply["id"]})


async def work_planning(ctx: dict, claim: dict, statement: dict, cands: list[dict]) -> str:
    """The planning stage of a stopped search (R-115, doc/spec/4-proof/proof-plans.md): a skeleton of
    helper lemmas that compiles with the signed theorem proved from them, each lemma tried by automation (a status only),
    as a `reply` of mode plan; the server writes the lemmas as helper claims, each stated here with its read-back and
    frozen as a challenge, to be signed together; the open ones are attacked."""
    bus, kernel, log, llm_for = ctx["bus"], ctx["kernel"], ctx["log"], ctx["llm_for"]

    async def progress(text: str, done: bool = False):
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "formaliser", "agent": "Formaliser",
                          "lane": "formal", "text": text, "done": done})
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if not cur:
        return "gone"
    last = (cur.get("record") or {}).get("search") or {}
    mine = [e for e in await _events(bus, "search") if e.get("claimId") == claim["id"] and e.get("statementId") == statement["id"]]
    tail = next((e for e in reversed(mine) if e.get("file")), None)
    kept = await bus.event(tail["file"]) if tail else None
    context = "\n\n".join(x for x in [
        f"The proof search stopped: {last.get('note') or 'without a proof'}.",
        route_block(cur, state["claims"]), row_notes(ctx, cur, state["claims"]), retriever.prompt_block(cands, purpose="prove"),
        last_reply(kept)] if x)
    tools = lean_tools(kernel, search=services, log=log, keep=bus.append, claim_id=claim["id"]) + page_tools(bus, page=getattr(bus, "page", None))
    await progress("the search stopped · planning a decomposition into lemmas")
    got = await planner.plan(llm_for("planner"), kernel, statement, tools=tools, context=context, log=log,
                             lean_calls=int(lean_config()["calls"]), page_calls=int(ctx["budgets"].get("tools", {}).get("page_calls", 8)),
                             progress=progress, taken=await row_names(bus, claim["id"]))
    base = {"type": "reply", "id": new_id("rp"), "claimId": claim["id"], "author": "formaliser", "mode": "plan", "statementId": statement["id"],
            "further": [], "objections": [], "rounds": int(got.get("turns") or 1), "model": got.get("model")}
    if got.get("proved"):
        cert = await certify_plan(ctx, claim, statement, got["proved"], label="the planner's proof")
        await progress("the planner proved it outright; " + (
            "the certificate check runs in the background" if search.is_compiled(cert) else
            "the certificate check " + ("passed" if cert["accepted"] else "refused it")), done=True)
        if search.proved_by(cert):
            await critic.breakdown(bus, llm_for("critic"), claim, statement, cert, log=log)
            return "proved"
        return "search stopped"
    if not got.get("skeleton"):
        why = got.get("gap") or got.get("failed") or "no skeleton compiled"
        await bus.append({**base, "outcome": "unanswered", "restated": f"A plan for {cur.get('ref')}", "short": f"No plan: {why}", "steps": []})
        await progress(f"no plan: {why[:160]}", done=True)
        faults.outcome(f"no plan: {why}")
        return "no plan"
    pre = planner.preamble_of(statement)
    # no label: the four labels say how the Genius stands behind a step of its answer, and "assumed" (used without
    # argument) says the opposite of a lemma still to be proved
    steps = [{"kind": "claim", "text": planner.lemma_source(l), "name": l["name"],
              "lean": f"{pre}\n{planner.lemma_source(l)} := by\n  sorry\n{planner.trailer_of(statement)}",
              **{k: l[k] for k in ("status", "suggestion", "goal") if l.get(k)}} for l in got["lemmas"]]
    auto = sum(1 for l in got["lemmas"] if l.get("status") == "closes by automation")
    reply = await bus.append({**base, "outcome": "answered", "restated": f"A plan for {cur.get('ref')}",
                              "short": f"{len(steps)} lemmas, and {cur.get('ref')} compiles from them; {auto} close by automation.",
                              "steps": steps, "skeleton": got["skeleton"], "main": got["main"]})
    await progress(f"a plan of {len(steps)} lemmas · stating them")
    rows = []
    for _ in range(20):                          # the server writes the rows with the reply; the fold has them after the ack
        rows = plan_of((await bus.state())["claims"], reply["id"], None)
        if len(rows) == len(steps):
            break
        await asyncio.sleep(0.25)

    async def state_row(row: dict) -> dict | None:
        step = steps[formaliser.item_number(row) - 1]
        theorem = formaliser.theorem_name_for(row["short"])
        await lean_read.outlines(kernel, [step["lean"]], log=log)
        lean = formaliser.rename_theorem(step["lean"], theorem)
        rb, (mod, v) = await asyncio.gather(formaliser.readback(llm_for("formaliser"), lean),
                                            formaliser._build_challenge(kernel, row["short"], lean, 1, log))
        if not mod:
            return None
        return await bus.append({"type": "statement", "id": new_id("st"), "claimId": row["id"], "author": "formaliser", "version": v,
                                 "name": mod, "theorem": theorem, "lean": lean, "readback": rb, "audit": [], "gaps": [],
                                 "temperature": None, "preambleDecls": 0, "preambleList": [], "compileSeconds": None, "attempts": 0,
                                 "model": got.get("model"), "plan": reply["id"], "helper": True})
    stated = await asyncio.gather(*[state_row(r) for r in rows])
    # falsification before proof time: each lemma automation did not close is attacked (the Critic, a second program
    # confirming a counterexample); a filter on the mathematics, the negation search stays the check on the Lean
    for row, step in zip(rows, steps):
        if step.get("status") != "closes by automation":
            await bus.append({"type": "request", "id": new_id("rq"), "claimId": row["id"], "author": "formaliser", "by": "driver", "verb": "attack",
                              "t0": int(time.time() * 1000), "why": f"a lemma of {cur.get('ref')}'s plan, before any proof search"})
    await progress(f"a plan of {len(steps)} lemmas, {sum(1 for x in stated if x)} stated · sign them to search", done=True)
    return "planned"


TREE_NOTE = ("This is a hidden step of a proof plan, searched on its own: prove exactly this theorem. A step of the plan "
             "that is true as the plan means it may still be false as stated; if you find it false, say so in words instead "
             "of a file: that ends this search, and ")
# how the note ends: in a step's first round its words are a lead for one more attack (`tree.Tree._run`); after that
# they go to the planner, where the step is planned
TREE_NOTE_AGAIN = TREE_NOTE + "a planner that plans the step reads what you wrote."
TREE_NOTE += "what you wrote is put to the test."


def node_claim(parent: dict, node: dict) -> dict:
    """The row as a node's jobs see it: the parent's id (its page context), the node's words and Lean."""
    return {"id": parent["id"], "short": node["theorem"][-30:].strip("_").replace("_", "-").lower() or "node", "kind": "claim",
            "prose": tree.words(node), "symbols": {}, "dependsOn": [],
            "record": {"statement": {"lean": node["lean"]}}, "ref": f"{parent.get('ref')}: {node.get('title') or node['theorem']}"}


def node_statement(node: dict) -> dict:
    return {"id": f"st-{node['node']}", "theorem": node["theorem"], "lean": node["lean"], "name": None}


def node_route(parent: dict, node: dict, reply: dict | None, claims: list[dict]) -> str:
    """A hidden step's route: its own step and the Critic's objections on it first, then the row's."""
    head = ""
    if reply and node.get("item") and node.get("level") == 1:
        n = int(node["item"][1:])
        st = (reply.get("steps") or [{}] * n)[n - 1] if n <= len(reply.get("steps") or []) else {}
        objs = [o for o in reply.get("objections") or [] if o.get("step") == n]
        head = (f"This hidden step is {parent.get('ref')}.{n} of the answer on {parent.get('ref')}: {st.get('text') or ''}"
                + "".join(f"\n  the Critic objects: {o.get('text')}" for o in objs)
                + (f"\n  {reply['since']}" if reply.get("since") else ""))   # then and now (agents/since.py, R-221)
    return "\n\n".join(x for x in (head, route_block(parent, claims)) if x)


def node_notes(parent: dict, node: dict, claims: list[dict]) -> str:
    """A note on the step first (c1.3, bound to this answer), then the row's notes (C2: a note on c1 steers all its work)."""
    brief = (parent.get("record") or {}).get("brief") or []
    mine = [n for n in brief if any(b.get("item") == node.get("item") and b.get("replyId") == node.get("replyId") for b in n.get("steps") or [])]
    first = "".join(f"\n- {n.get('ref')} (on this step): {n.get('prose')}" for n in mine)
    return "\n\n".join(x for x in (("Notes on this step:" + first) if first else "", note_block(parent, claims)) if x)


async def state_hidden(ctx: dict, parent: dict, statement: dict, reply: dict, items: list[dict], conditions: list[dict],
                       rows: list[dict], al: dict[str, str], assumption_rows: list[dict],
                       hidden_defs: list[dict] = (), plan: dict | None = None,
                       kept: list[dict] = (), taken: set[str] | frozenset = frozenset()) -> dict[str, tuple[dict | None, str | None]]:
    """The hidden steps stated in one call, given the signed parent and the adopted steps' signed
    statements; each checked by code and the kernel, and one that fails asked again alone, once. {item: (got, why)}.
    With `plan` (R-194): the plan's graph is told (each step's `uses`, the answer's `claimFrom`), and
    the plan's proof the same call writes is compiled with the steps as one file (`planner.plan_file`), asked again twice
    told why it failed; `plan` gets {skeleton, file, uses: [items and adopted claimIds]} or {why} or {proved}."""
    from agents.prompts import TREE_STATE
    llm, kernel = ctx["llm_for"]("formaliser"), ctx["kernel"]
    steps = reply.get("steps") or []
    names = ", ".join(f"{v} ({r['ref']})" for r in assumption_rows for v in r["vars"]) or "none"
    al_line = ("These page definitions are aliases: never use them in a hidden step, write them out: "
               + "; ".join(f"`{n}` is `{e}`" for n, e in al.items()) + ".") if al else ""
    defs_hidden = [f"- {steps[int(h['item'][1:]) - 1].get('text')}" for h in hidden_defs if int(h["item"][1:]) <= len(steps)]
    lines = []
    cond_of = {x.get("item"): x for x in conditions if x.get("item")}
    taken = set(taken) | {k["theorem"] for k in kept if k.get("fact") and k.get("theorem")}
    name_of = {h["item"]: tree.theorem_for(statement["theorem"], h["item"], taken) for h in items}

    def named(u: str) -> str:
        # a used step by the theorem the plan's proof names it by: a hidden step's, or an adopted step's signed one
        return f"{u} = {cond_of[u]['theorem']}" if u in cond_of else f"{u} = {name_of.get(u) or tree.theorem_for(statement['theorem'], u, taken)}"
    for h in items:
        n = int(h["item"][1:])
        st = steps[n - 1] if n <= len(steps) else {}
        lines.append(f"- item {h['item']}, theorem {name_of[h['item']]}: {st.get('text') or ''}"
                     + (f" (hypotheses: {'; '.join(st['hypotheses'])})" if st.get("hypotheses") else "")
                     + (f" (uses: {', '.join(named(u) for u in st['uses'])})" if st.get("uses") else ""))
    claim_from = reply.get("claimFrom") or []
    user = ("The signed claim, frozen:\n```lean\n" + statement["lean"].strip() + "\n```\n\n"
            + ("The adopted steps, signed:\n" + "\n".join(f"```lean\n{c['lean'].strip()}\n```" for c in conditions) + "\n\n" if conditions else "")
            + (("Proved by the kernel in earlier trees: the plan's proof and the steps may use each by its theorem name; never "
                "state one again as a step:\n" + "\n".join(f"```lean\n{page_lean.parse(k['lean'])['body'].strip()}\n```" for k in kept
                                                           if k.get("fact")) + "\n\n") if any(k.get("fact") for k in kept) else "")
            + (definitions.told_block(rows) + "\n\n" if rows else "")
            + (("Definition steps of the plan, not on the page: write each into the steps that use it, as a notion of the step's "
                "own:\n" + "\n".join(defs_hidden) + "\n\n") if defs_hidden else "")
            + "The plan's argument: " + (reply.get("short") or "")
            + (f"\n{reply['since']}" if reply.get("since") else "")       # then and now (agents/since.py, R-221)
            + "\n\nState these hidden steps:\n" + "\n".join(lines)
            + (f"\n\nThe claim follows from: {', '.join(named(u) for u in claim_from)}." if claim_from else ""))
    messages = [{"role": "system", "content": TREE_STATE.format(assumption_names=names, aliases=al_line, row=statement["theorem"])},
                {"role": "user", "content": user}]
    # with lean.try: without it, hidden steps fail on "failed to synthesize instance" even told the compiler's error
    tools = lean_tools(kernel, search=services, log=ctx["log"], keep=ctx["bus"].append, claim_id=parent["id"])
    r, err = await run_with_tools(llm, messages, tools, tag="formaliser.tree", lean_calls=int(lean_config()["calls"]),
                                  page_calls=0, log=ctx["log"], temperature=0.2)
    r = r or {"content": ""}
    got = tree.parse_steps(r.get("content") or "")
    out: dict[str, tuple[dict | None, str | None]] = {}

    own_hash = await type_hash(ctx, statement["lean"], statement["theorem"])

    def itself(res: dict | None) -> str | None:
        # a hidden step that is the row's own statement proves nothing: the row's search would be conditional on it at
        # once; the same statement is the same elaborated type (Lean's `typeHash`), whatever its words
        if res and own_hash and res.get("typeHash") == own_hash:
            return "this step is the claim itself, word for word: state only what the claim's proof needs from it, or nothing"
        return None

    async def one(h: dict) -> None:
        theorem = name_of[h["item"]]
        res, why = await tree.check(kernel, got.get(h["item"], ""), theorem, rows, al, prefix=statement["theorem"])
        if (w := itself(res)):
            res, why = None, w
        again = messages + [{"role": "assistant", "content": r.get("content") or ""}]
        for _ in range(2):                      # asked again alone, twice, each time told the compiler's error
            if res is not None:
                break
            again = again + [{"role": "user", "content": f"Item {h['item']} was refused: {why}\nReply with ONLY "
                              f'{{"steps": [{{"item": "{h["item"]}", "lean": "..."}}]}}, corrected.'}]
            r2, _ = await run_with_tools(llm, again, tools, tag="formaliser.tree", lean_calls=6, page_calls=0, log=ctx["log"],
                                         temperature=0.2)
            r2 = r2 or {"content": ""}
            again = again + [{"role": "assistant", "content": r2.get("content") or ""}]
            res, why = await tree.check(kernel, tree.parse_steps(r2.get("content") or "").get(h["item"], ""), theorem, rows, al,
                                        prefix=statement["theorem"])
            if (w := itself(res)):
                res, why = None, w
        if res is None:
            ctx["log"](f"tree: {theorem} not stated: {str(why)[:200]}")
        out[h["item"]] = (res, why)
    await asyncio.gather(*(one(h) for h in items))
    if plan is not None:
        await plan_whole(ctx, statement, r, messages, tools, out, list(conditions) + list(kept), rows, al, itself, plan, err=err,
                         name_of=name_of)
    return out


def proved_facts(latest: dict[str, dict], sols: dict[str, str], level1: list[dict]) -> list[dict]:
    """Hidden steps and lemmas the kernel closed under this statement, in earlier trees (R-193: facts the next
    plan may use by name): as stubs of the plan file, keyed by their node, so that the row's assembly takes their files."""
    mine = {n["node"] for n in level1}
    return [{**tree.stub(e), "ref": e.get("title") or e["theorem"], "fact": True} for e in latest.values()
            if e["node"] in sols and e.get("lean") and e["node"] not in mine and e.get("state") == "closed"]


async def plan_whole(ctx: dict, statement: dict, r: dict, messages: list[dict], tools, out: dict, conditions: list[dict],
                     rows: list[dict], al: dict[str, str], itself, plan: dict, err: str | None = None,
                     name_of: dict[str, str] | None = None) -> None:
    """The plan compiled as one file before any search (R-194): the stated steps and the adopted
    ones with `sorry`, the signed claim with the plan's proof. Refused, the Formaliser is asked again twice, told why, and
    may state steps again (a hypothesis a step needs from another is in its statement)."""
    kernel = ctx["kernel"]
    d = extract_json(r.get("content") or "") or {}
    skeleton = str(d.get("skeleton") or "") if isinstance(d, dict) else ""
    again = messages + [{"role": "assistant", "content": r.get("content") or ""}]
    # the Formaliser's model that did not answer is a failure, never the plan's verdict: slow hosts can lose the stating
    # call, and the plan would be taken as dead; cf. R-190
    unanswered = err if err and str(err).startswith("the model did not answer") else None
    for attempt in range(3):
        stubs = [{"claimId": item, "ref": item, "theorem": res["theorem"], "lean": res["lean"]}
                 for item, (res, _) in out.items() if res is not None]
        got = await planner.plan_file(kernel, statement, stubs, conditions, skeleton)
        if not got.get("why") or attempt == 2:
            break
        ctx["log"](f"tree: the plan of {statement['theorem']} refused: {got['why'][:200]}")
        # edited, not asked again whole: the skeleton as the model wrote it is changed by plan.edit
        # and the plan checked at once; the refusal's lines are the skeleton's (agents/plan_edits.py)
        pieces = {"skeleton": skeleton}

        async def check(pieces=pieces) -> str:
            now = [{"claimId": item, "ref": item, "theorem": res["theorem"], "lean": res["lean"]}
                   for item, (res, _) in out.items() if res is not None]
            g = await planner.plan_file(kernel, statement, now, conditions, pieces["skeleton"])
            if g.get("why"):
                return "The plan as one file is still refused: " + plan_edits.own_lines(g["why"], pieces, g.get("compiled", ""))
            return "The plan as one file compiles" + (": the skeleton proves the claim outright." if g.get("proved")
                                                      else f", resting on {', '.join(g['uses'])}.")
        whole = '{"skeleton": "<the plan\'s proof, corrected>", "steps": [<only the steps you state again, as before>]}'
        again = again + [{"role": "user", "content": plan_edits.asked(
            "The plan as one file was refused: " + plan_edits.own_lines(got["why"], pieces, got.get("compiled", "")), pieces, whole,
            ctx["llm_for"]("formaliser"))}]
        r2, e2 = await run_with_tools(ctx["llm_for"]("formaliser"), again, tools + [plan_edits.edit_tool(pieces, check)],
                                      tag="formaliser.tree", lean_calls=6, page_calls=0, log=ctx["log"], temperature=0.2)
        unanswered = e2 if r2 is None and e2 and str(e2).startswith("the model did not answer") else None
        r2 = r2 or {"content": ""}
        again = again + [{"role": "assistant", "content": r2.get("content") or ""}]
        d2 = extract_json(r2.get("content") or "") or {}
        if isinstance(d2, dict) and d2.get("skeleton"):
            skeleton = str(d2["skeleton"])                 # sent whole again
        else:
            skeleton = pieces["skeleton"]                  # edited ({"done": true}), or unchanged
        for item, lean in tree.parse_steps(r2.get("content") or "").items():
            if item in out:
                res, why = await tree.check(kernel, lean, (name_of or {}).get(item) or tree.theorem_for(statement["theorem"], item),
                                            rows, al, prefix=statement["theorem"])
                if res is not None and not itself(res):
                    out[item] = (res, None)
    plan.clear()
    plan.update(got, skeleton=skeleton)
    if got.get("why") and unanswered:
        plan.pop("why")
        plan["failed"] = unanswered
    ctx["log"](f"tree: the plan of {statement['theorem']} as one file: "
               + (f"refused: {got['why'][:200]}" if got.get("why") else "proves the claim outright" if got.get("proved")
                  else f"compiles, resting on {', '.join(got['uses'])}"))


def tree_callbacks(ctx: dict, parent: dict, statement: dict, reply: dict | None) -> dict:
    """What a node's jobs do, on the page's agents: the Critic's attack, the 10-turn search, the planner, the restatement,
    the second program's check against the row above (agents/tree.Tree).
    Where it shows a statement's text to a model, a rule on text (R-237) for showing only."""
    bus, llm_for, kernel, ledger, log, budgets = (ctx[k] for k in ("bus", "llm_for", "kernel", "ledger", "log", "budgets"))
    exp = budgets.get("experimenter", {})

    def L(node: dict | None, role: str):
        """The model client of a node's own job, counted into its `told` (begin), else the row's job's."""
        return ((node or {}).get("_ctx") or ctx)["llm_for"](role)

    async def begin(t: "tree.Tree", node: dict) -> None:
        # each node is a job of its own: its own told record, keyed by the node, its cost on the node
        node["_ctx"], node["_told"] = await begin_told(ctx, parent)

    async def end(t: "tree.Tree", node: dict, state: str, seconds: float) -> None:
        told = node.get("_told")
        if told is None:
            return
        # a node a stop cut says what it was doing; one that ended by itself keeps its own state
        said = node.get("_cut") if state == "stopped" and node.get("_cut") else state
        await end_told({**ctx, "bus": tree.NodeBus(bus, node["node"])}, parent, told, lane="formal", verb="node",
                       status=f"{node['theorem']}: {said}", seconds=seconds)
        await t.put(node, cost=round(told.cost, 4))

    async def attack(t: "tree.Tree", node: dict, lead: str = "") -> str | None:
        """The Critic's attack on a step; its witness only when a second program confirmed it. `lead`: the prover's
        argument that the step is false, after a decline (`tree.Tree._run`)."""
        if node.get("_auto"):                   # automation closed it in the planner's triage: nothing to refute
            return None
        claims = (await bus.state())["claims"]
        tools = {"sandbox": ctx.get("sandbox"), "experimenter_llm": L(node, "experimenter"),
                 "experiment_kw": dict(turns=int(exp.get("turns", 4)), wall_s=float(exp.get("wall_s", 60)))}
        reply_ = await critic.attack(tree.NodeBus(bus, node["node"]), L(node, "verifier"), tools, node_claim(parent, node), claims,
                                     budget=budgets.get("attack", {}), log=log, **({"lead": lead} if lead else {}))
        w = reply_.get("witness") or {}
        return w.get("text") if reply_.get("outcome") == "counterexample" and w.get("verdict") == "confirmed" else None

    async def fitted(t: "tree.Tree", node: dict) -> tuple[dict | None, list[dict]]:
        """The plan's toolkit as it compiles above this step (toolkit.fit), once per toolkit and statement of the step."""
        tk = getattr(t, "toolkit", None)
        if not tk or not node.get("lean"):
            return tk, []
        key = (hashlib.sha256(tk["file"].encode()).hexdigest(), hashlib.sha256(node["lean"].encode()).hexdigest())
        cache = t.__dict__.setdefault("_fits", {})
        if key not in cache:
            try:
                got, out = await toolkit.fit(kernel, tk, node["lean"])
            except Exception as e:  # noqa: BLE001  (the check failed: the toolkit as it is, as before it existed)
                log(f"toolkit: {node.get('theorem')}: not checked above the step: {e!r}"[:200])
                got, out = tk, []
            if out:
                log(f"toolkit: {node.get('theorem')}: {len(out)} entr{'y' if len(out) == 1 else 'ies'} left out above it: "
                    + "; ".join(f"{d['name']}: {d['why']}" for d in out)[:300])
            cache[key] = (got or None, out)
        return cache[key]

    async def run_search(t: "tree.Tree", node: dict) -> dict | None:
        claims = (await bus.state())["claims"]
        cur = next((c for c in claims if c["id"] == parent["id"]), parent)
        route = node_route(cur, node, reply, claims)
        tk, tk_out = await fitted(t, node)
        told_tk = ("The plan's toolkit, compiled above your file: use these by name, never declare them again.\n"
                   + toolkit.listing(tk["entries"])
                   + (f"\n({len(tk_out)} of its entries do not compile above this step and are left out: "
                      + ", ".join(d["name"] for d in tk_out) + ")" if tk_out else "")) if tk else ""
        async def closed_facts(args: dict) -> str:
            lines = [f"{s['theorem']}: {' '.join(page_lean.parse(s['lean'])['body'].split())}" for s in await facts_all(t, node)]
            return "\n".join(lines) or "Nothing else is closed yet."
        pull = Tool("page.closed_facts", closed_facts, counted=False, kind="view", description="What the kernel has closed on this "
                    "page: other steps of this proof, the steps and lemmas closed under an earlier plan, and proved rows. Name "
                    "one in your file and code puts its proof above it.", parameters=params(()))
        before = [f for f in await facts_all(t, node) if f.get("earlier")]
        told_before = (f"The kernel closed {len(before)} step{'s' if len(before) != 1 else ''} and lemmas on this page under an "
                       "earlier plan. page.closed_facts lists them with their statements: where this step follows from them, "
                       "name them in your file instead of proving them again.") if before else ""

        async def facts(cand: str) -> list[dict]:
            return await facts_named(t, node, cand, context=[toolkit.stub(tk)] if tk else [])
        brief = prover_briefing(ctx, bus, kernel)
        if brief is not None:
            brief = {**brief, "tools": [*brief["tools"], pull]}
        taken = {n["theorem"] for n in t.nodes.values()} | {c["theorem"] for c in getattr(t, "conditions", None) or []} \
            | {n for e in (tk or {}).get("entries") or [] for n in [e.get("name")] if n} | {f["theorem"] for f in before}
        return await search.search(tree.NodeBus(bus, node["node"]), L(node, "prover"), kernel, ledger, node_claim(cur, node),
                                   node_statement(node), max_turns=contexts.of(ctx["budgets"])[1], log=log, own_names=True, certify=False,
                                   decline_ends=True, taken=frozenset(taken - {node["theorem"]}), facts=facts,
                                   notes="\n\n".join(x for x in (TREE_NOTE if node.get("_round", 1) == 1 and not node.get("_lead_attacked")
                                                              else TREE_NOTE_AGAIN, node_notes(cur, node, claims), told_tk, told_before) if x),
                                   stubs=[toolkit.stub(tk)] if tk else None,
                                   route=route, turn_key=f"{parent['id']}#{node['node']}",
                                   briefing=brief, sheet=node.get("sheet") or "", restart=False, start=node.pop("_start", None))

    def facts_now(t: "tree.Tree", node: dict, rows: list[dict] = ()) -> list[dict]:
        """Closed siblings and other closed nodes of the tree, and the proved rows' certificates, as stubs that carry their
        proofs. Not the node itself, what stands above it, or what is planned under it (those use it, or it them)."""
        up, x = set(), node
        while x is not None:
            up.add(x["node"])
            x = t.nodes.get(x.get("parentNode"))
        out = [{"claimId": n["node"], "ref": n.get("title") or n["theorem"], "theorem": n["theorem"], "lean": t.solutions[n["node"]]}
               for n in t.nodes.values() if n["state"] == "closed" and n["node"] not in up and n["node"] in t.solutions]
        return out + [{"claimId": c["id"], "ref": c.get("ref"), "theorem": ((c.get("record") or {}).get("statement") or {}).get("theorem"),
                       "lean": c["record"]["certificate"]["solution"]} for c in rows
                      if "proved" in (c.get("marks") or []) and c["id"] != parent["id"] and ((c.get("record") or {}).get("certificate") or {}).get("solution")
                      and ((c.get("record") or {}).get("statement") or {}).get("theorem")]

    async def facts_all(t: "tree.Tree", node: dict, rows: list[dict] = ()) -> list[dict]:
        """`facts_now`, and after them the closed nodes of the page's other trees (`earlier`: an earlier plan's steps and
        lemmas on this row, another row's tree), each with its whole file: a step of a new plan is proved from what the
        kernel closed before it. One fact for a name: the running tree's first."""
        out = facts_now(t, node, rows)
        names = {f["theorem"] for f in out} | {node["theorem"]}
        for f in closed_facts_on_page(await _events(bus, "subgoal"), [], skip=above(t, node)):
            if f["key"] in t.nodes or f["theorem"] in names:
                continue
            names.add(f["theorem"])
            out.append({"claimId": f["key"], "ref": f["ref"], "theorem": f["theorem"], "lean": f["solution"], "earlier": True})
        return out

    async def facts_named(t: "tree.Tree", node: dict, cand: str, context: list[dict] = ()) -> list[dict]:
        claims = await portable.usable(ctx, (await bus.state())["claims"])     # a proof from another toolchain only if it compiles here
        pool = await facts_all(t, node, claims)
        try:
            return await lean_uses.used(kernel, cand, node["theorem"], pool, context=context, statement_lean=node.get("lean") or "")       # by Lean
        except lean_uses.LeanUnread:
            # Lean could be asked but read no theorem: the prover's file does not compile so far, or declares it
            # elsewhere (a second `namespace Page`). That is the turn's feedback, not a failure of the workspace: no
            # fact goes above it, and the turn's own compile gives the prover its errors. A file that compiles with errors
            # is read leniently (`lean_uses.of`)
            return []

    async def second(t: "tree.Tree", node: dict) -> bool:
        """After this node's search failed, what its next context is given, as a row's (`row_contexts`): with a cheaper
        prover (cheap-prover-rollout A1; the bench's 18/18) a sheet written after that failure and the toolkit extended
        after it, both outside the slots; else, or when no sheet is written, that failure's last file to start from (none
        after a decline). False when the search left no attempt, so there is nothing to give."""
        attempt = await last_attempt(bus, parent["id"], node["node"])
        if not attempt:
            return False
        node["_start"] = None if attempt.get("declined") else attempt.get("file")
        if not cheap_prover(L(node, "prover"), L(node, "sheet")):
            return True
        claims = (await bus.state())["claims"]
        await t.put(node, state="searching", why="the planner writes a sheet after that failure")
        state_ = await bus.state()
        # the toolkit addition is this node's money: charged to the node it serves
        await make_toolkit({**ctx, "llm_for": (node.get("_ctx") or ctx)["llm_for"]}, parent, statement,
                           [n for n in t.nodes.values() if n.get("level") == 1 and n.get("lean")],
                           definitions.available(state_.get("definitions") or []), have=getattr(t, "toolkit", None), attempt=attempt,
                           t=t, reply_id=(reply or {}).get("id"))
        tk, _ = await fitted(t, node)
        sh = await sheet_for(ctx, L(node, "prover"), L(node, "sheet"), node_statement(node), step_text=tree.words(node) if node.get("_text") or node.get("_since") else "",
                             route=node_route(next((c for c in claims if c["id"] == parent["id"]), parent), node, reply, claims),
                             attempt=attempt, tk=tk)
        if sh:
            node["_start"] = None                   # a sheet: a fresh context, not the old file
            await t.put(node, sheet=sh["text"], why=None)
        return True

    async def plan(t: "tree.Tree", node: dict) -> dict | None:
        """Where it shows a statement's text to a model, a rule on text (R-237) for showing only."""
        st = {"lean": node["lean"], "theorem": node["theorem"]}
        failed = node.get("_failed") or []
        if "node" not in node:                  # the row's own stopped search: what work_planning was told (R-115)
            state = await bus.state()
            cur = next((c for c in state["claims"] if c["id"] == parent["id"]), parent)
            last = (cur.get("record") or {}).get("search") or {}
            mine = [e for e in await _events(bus, "search") if e.get("claimId") == parent["id"] and e.get("statementId") == statement["id"]]
            tail = next((e for e in reversed(mine) if e.get("file")), None)
            kept = await bus.event(tail["file"]) if tail and hasattr(bus, "event") else None
            context = "\n\n".join(x for x in [
                f"The proof search stopped: {last.get('note') or 'without a proof'}.", route_block(cur, state["claims"]),
                row_notes(ctx, cur, state["claims"]), last_reply(kept)] if x)
        else:
            attempt = await last_attempt(bus, parent["id"], node["node"])
            context = "\n\n".join(x for x in [
                f"A hidden step of {parent.get('ref')}'s proof: its 10-turn search stopped without a proof.",
                # what the prover was handed and what it tried last (R-196): the plan is the capable model's
                ("The cheat sheet the prover had:\n" + node["sheet"]) if node.get("sheet") else "",
                ("The prover replied in words, with no Lean file, as it is told to when it finds the step false as "
                 "stated:\n" + attempt["file"].strip()) if attempt and attempt.get("declined") else
                ("The prover's last file:\n```lean\n" + attempt["file"] + "\n```\nThe compiler's last message: "
                 + attempt["message"]) if attempt else "",
                ("Lemmas of your last plan for it were refuted twice, so false: do not lean on them.\n"
                 + "\n".join(f"- {k['theorem']}: counterexample {k.get('counterexample')}" for k in failed)) if failed else ""] if x)
        written: list[str] = []                 # the planner's own files, its lemma proofs kept from them
        tools = lean_tools(kernel, search=services, log=log, keep=ctx["bus"].append, claim_id=parent["id"], on_file=written.append)

        async def closed_for_plan(args: dict) -> str:
            """What the kernel has closed on the page, pulled by the planner (R-208): statements only.
            What the planner is shown of a closed fact: a rule on text (R-237) for showing only; a fact's identity is
            its `typeHash`."""
            state_ = await bus.state()
            up = above(t, node) if "node" in node else set()
            seen, lines = set(), []
            # what stands above the skeleton is used by name and told apart (`planner.stubs_told`): never listed here,
            # where a fact is to be stated as a lemma
            standing = {n for s_ in stubs for n in [s_.get("theorem"), *(s_.get("names") or [])] if n}
            for f in closed_facts_on_page(await _events(bus, "subgoal"), await portable.usable(ctx, state_["claims"]), skip=up):
                if f["theorem"] in standing:
                    continue
                # what the planner is shown of a closed fact: its statement's text (a rule on text, R-237, only shown;
                # a fact's identity is its `typeHash`, the text the key only for a fact stated before hashes were kept)
                head = " ".join(page_lean.parse(f["lean"])["body"].split())
                head = re.sub(r"\s*:=\s*by\s+sorry\s*$", "", head)
                key = f.get("typeHash") or re.sub(rf"\b{re.escape(f['theorem'])}\b", "", head)
                if key in seen:
                    continue
                seen.add(key)
                lines.append(f"- {f['ref']}: {head}")
            return ("Closed by the kernel on this page (state one as a lemma of your plan, its statement as here, and code "
                    "takes its proof: it is never searched):\n" + "\n".join(lines)) if lines else "Nothing is closed on this page yet."
        tools = tools + [Tool("page.closed_facts", closed_for_plan, counted=False, kind="view", parameters=params(()),
                              description="What the kernel has closed on this page: hidden steps of every tree and proved rows. "
                              "A lemma of your plan stated as one of them is closed by its proof, never searched.")]
        # the row's adopted steps, signed, go with every plan of its tree, or the planner states one again as a lemma of
        # its own and the row rests on that copy
        tk = (await fitted(t, node))[0] if "node" in node else getattr(t, "toolkit", None)
        stubs = (getattr(t, "conditions", None) or []) + proved_stubs(node) + ([toolkit.stub(tk)] if tk else [])
        got = await planner.plan(L(node, "planner"), kernel, st, tools=tools, context=context, log=log,
                                 lean_calls=int(lean_config()["calls"]), page_calls=int(budgets.get("tools", {}).get("page_calls", 8)),
                                 stubs=stubs,
                                 files=written, taken=(await row_names(bus, parent["id"])) - {node.get("theorem")})
        if got.get("uses"):
            got["uses"] = [u for u in got["uses"] if u != "toolkit"]        # code above every file, not a step it waits on
        if got.get("proved"):
            return {"proved": got["proved"]}
        if got.get("cls"):                      # the planner's model did not answer: a failure, not its word
            return {"failed": got["failed"], "cls": got["cls"]}
        if not got.get("skeleton"):
            return {"why": got.get("gap") or got.get("failed") or "no skeleton compiled"}
        # `mainUses`: the lemmas the plan's proof uses, as Lean's `inspect` says; without it every lemma is needed and the
        # row rests on steps its proof never uses
        return {"lemmas": [{**l, **({"_auto": True} if l.get("status") == "closes by automation" else {})} for l in got["lemmas"]],
                "main": planner.preamble_of(st) + "\n" + got["main"] + planner.trailer_of(st), "uses": got.get("uses") or [],
                **({"mainUses": list(got["mainUses"])} if got.get("mainUses") is not None else {})}

    def proved_stubs(node: dict) -> list[dict]:
        """Lemmas of the node's last plan the kernel closed, for its new plan to use by name, marked so (`lastPlan`) for
        `planner.stubs_told`."""
        return [{"claimId": k["node"], "ref": k.get("title") or k["theorem"], "theorem": k["theorem"], "lean": k["lean"],
                 "lastPlan": True} for k in node.get("_proved") or []]

    async def restate(t: "tree.Tree", node: dict, witness: str, *, planner: bool = False) -> str | None:
        """The step stated again, once: after a counterexample a second program confirmed (`witness`), or on the
        planner's word that it cannot be proved as stated (`planner`, `witness` its reason), which no program checked."""
        from agents.prompts import TREE_RESTATE
        state = await bus.state()
        rows = definitions.available(state.get("definitions") or [])
        a_rows = page_assumptions.rows_of(state.get("assumptions") or [])
        drift_lines = ""
        if a_rows:
            try:
                d = await page_assumptions.drift(kernel, node["lean"], node["theorem"], a_rows, rows)
                from server.assumptions import drift_line
                drift_lines = drift_line(d)
                node["drift"] = drift_lines or None
            except Exception as e:  # noqa: BLE001  (a comparison that fails says nothing)
                log(f"tree: drift of {node['theorem']}: {e!r}"[:200])
        user = (f"The step: {tree.words(node)}\n\nAs stated:\n```lean\n{node['lean'].strip()}\n```\n\n"
                + (f"The planner could not plan a proof of it and says why: {witness}. No program checked this.\n" if planner
                   else f"The counterexample, confirmed by a second program: {witness}\n")
                + (f"\nAgainst the page's signed assumptions it {drift_lines}: where the failure comes of one it lacks, that "
                   "is the missing hypothesis to restore.\n" if drift_lines else ""))

        async def check(text: str) -> tuple[dict | None, str]:
            d = extract_json(text or "") or {}
            lean = page_lean.parse(str(d.get("lean") or ""))["body"] if isinstance(d, dict) else ""
            # the plan's shared notions are named after the row, as when the step was first stated, or a step stated
            # again is refused for naming the row's notion and so taken as false
            return await tree.check(kernel, lean, node["theorem"], rows, tree.aliases(rows), prefix=statement["theorem"])
        got, why = await tree.state_again(L(node, "formaliser"), [{"role": "system", "content": TREE_RESTATE}, {"role": "user", "content": user}],
                                          check, log=lambda m: log(f"tree: {node['theorem']} {m}"))
        if got is None:
            node["_restate_failed"] = why[:300]
            return None
        # the restated statement's own type hash, as Lean read it in `check`: the tree puts it on the node in place of the
        # old one, or the assembly compares the step with the statement it no longer has
        node["_restatedHash"] = got.get("typeHash")
        if t is None:
            return got["lean"]
        async with t.plan_lock:                 # the plan as it stands, a sibling's restatement included
            why_not = await fits_above(t, node, got["lean"])
            if why_not:
                node["_restate_failed"] = why_not[:300]
                return None
            node["lean"] = got["lean"]          # written here: the next sibling's check reads it
        return got["lean"]

    def stubs_with(rows: list[dict], node: dict, lean: str, key: str) -> list[dict]:
        return [{"claimId": k[key] if k.get(key) else k["node"], "ref": k.get("title") or k["theorem"], "theorem": k["theorem"],
                 "lean": lean if k["node"] == node["node"] else k["lean"]} for k in rows]

    async def adapted(t: "tree.Tree", node: dict, st: dict, old_proof: str, stubs: list[dict], lean: str, why: str) -> str | None:
        return await planner.adapt(L(node, "planner"), st, old_proof, stubs, {"theorem": node["theorem"], "old": node["lean"], "new": lean},
                                   why, tools=lean_tools(kernel, search=services, log=log, keep=ctx["bus"].append, claim_id=parent["id"]), lean_calls=int(lean_config()["calls"]), log=log)

    async def fits_above(t: "tree.Tree", node: dict, lean: str) -> str | None:
        """Why this restatement cannot stand, or None. It must fit the proof above it; if it does not, that proof is adapted
        once, automatically, its closed siblings kept (no tap on Prove), and the restatement is refused only when that
        fails."""
        parent_ = t.nodes.get(node.get("parentNode")) if node.get("parentNode") else None
        if parent_ is not None and (parent_.get("main") or parent_.get("_main")):
            # a lemma of a planned node: as a step must fit the plan's, or the node's proof from its lemmas no longer
            # compiles
            main = parent_.get("main") or parent_.get("_main")
            rows_ = [k for k in t.nodes.values() if k.get("parentNode") == parent_["node"] and k.get("lean")
                     and k["state"] not in ("unused", "superseded")]
            lemmas_ = [{**k, "lean": lean if k["node"] == node["node"] else k["lean"]} for k in rows_]
            why_p = await planner.fits_parent(kernel, {**parent_, "main": main}, lemmas_)
            if not why_p:
                return None
            log(f"tree: {node['theorem']} stated again no longer fits {parent_['theorem']}'s proof: {why_p[:160]}")
            st = {"lean": parent_["lean"], "theorem": parent_["theorem"]}
            proof = await adapted(t, node, st, main, stubs_with(rows_, node, lean, "node"), lean, why_p)
            if proof:
                await lean_read.outlines(kernel, [st["lean"]], log=log)
                new = planner.skeleton_file(st, proof)[0]
                why2 = await planner.fits_parent(kernel, {**parent_, "main": new}, lemmas_)
                if not why2:
                    log(f"tree: {parent_['theorem']}'s proof adapted to {node['theorem']} stated again")
                    parent_["_main"] = new
                    await t.put(parent_, main=new)
                    return None
                why_p = why2
            return f"stated again, it no longer fits {parent_['theorem']}'s proof from its lemmas: {why_p}"
        if getattr(t, "skeleton", None) and node.get("level") == 1 and node.get("item"):
            # a step of a plan compiled as one file: its restatement must still fit the plan's proof (R-194)
            rows_ = [n for n in t.nodes.values() if n.get("level") == 1 and n.get("item") and n.get("lean")
                     and n["state"] not in ("unused", "superseded")]
            steps_ = stubs_with(rows_, node, lean, "item")
            fits = await planner.plan_file(kernel, statement, steps_, list(t.conditions), t.skeleton)
            if not fits.get("why"):
                return None
            log(f"tree: {node['theorem']} stated again no longer fits the plan's proof: {fits['why'][:160]}")
            proof = await adapted(t, node, statement, t.skeleton, list(t.conditions) + steps_, lean, fits["why"])
            if proof:
                fits2 = await planner.plan_file(kernel, statement, steps_, list(t.conditions), proof)
                if fits2.get("file"):
                    log(f"tree: the plan's proof adapted to {node['theorem']} stated again")
                    t.skeleton = proof
                    by_item = {n["item"]: n["node"] for n in rows_}
                    # the row's assembly reads the newest conditional search's proof
                    await bus.append({"type": "search", "id": new_id("se"), "claimId": parent["id"], "statementId": statement["id"],
                                      "author": "formaliser", "status": "conditional", "turn": 0, "maxTurns": 0, "plan": True,
                                      "note": f"the plan's proof adapted to {node.get('title') or node['theorem']} stated again",
                                      "lastMessage": "", "skeleton": proof, "solution": fits2["file"],
                                      "assumes": [by_item.get(u, u) for u in fits2["uses"]]})
                    return None
                fits = fits2 if fits2.get("why") else fits
            return f"stated again, it no longer fits the plan's proof: {fits['why']}"
        return None

    async def recheck(t: "tree.Tree", node: dict, witness: str) -> None:
        """The lesson of a false step of the answer: its counterexample tried against the row itself; confirmed, the
        negation's search starts on the row (R-93), and only the kernel may then refute it (invariant 1)."""
        if node.get("level") != 1 or node.get("origin") != "answer" or ctx.get("sandbox") is None:
            return
        task = (f"The statement: {parent.get('prose')}\n\nIts Lean, signed:\n```lean\n{statement['lean'].strip()}\n```\n\n"
                "Does this witness satisfy the statement's hypotheses and break its conclusion?")
        spent = {"usd": 0.0, "model": None}
        check = await experimenter.recheck(L(node, "experimenter"), ctx["sandbox"], task, witness,
                                           wall_s=float(exp.get("wall_s", 60)), spent=spent, log=log)
        # what the next plan is told of the false step: wrong in itself (it breaks the row) or only as stated
        await t.put(node, rowCheck=check.get("verdict") or "not re-checked")
        if check.get("verdict") == "confirmed":
            log(f"{name(parent)}: the counterexample of {node['theorem']} breaks the row itself; its negation is searched")
            t.tasks.append(asyncio.create_task(refute(ctx, parent, statement, turns=int(budgets.get("formal", {}).get("refute_turns", 20)))))

    async def follows(text: str, theorem: str, stubs: list[dict]) -> bool:
        """`theorem` compiles from the stubs alone: no error, nothing but the permitted axioms and the stubs' `sorry`."""
        composed, extra, _ = await assemble.with_stubs(kernel, text, stubs, text, f"follows {theorem}")
        c = await kernel.compile(composed, [theorem], **extra)
        if any(m.get("severity") == "error" for m in c.get("messages") or []):
            return False
        ax = (c.get("axioms") or {}).get(theorem)
        return ax is not None and set(ax) - search.PERMITTED <= {"sorryAx"}

    async def link(t: "tree.Tree", node: dict) -> dict | None:
        """The adopted step a node says the same as, so that a tree's lemma and the adopted row saying it do not each
        work alone: each way by the kernel, the node stated from
        the row (`sameAs`: ready once the row is proved) and the row from the node (`gives`: the node's proof goes to the
        row). Only the steps whose statements share most of the node's names are compared."""
        for c in tree.likely_same(node, t.conditions):
            await lean_read.outlines(kernel, [node["lean"], c["lean"]], log=log)
            fwd = tree.bridge_file(node["lean"], node["theorem"], c["theorem"])
            back = tree.bridge_file(c["lean"], c["theorem"], node["theorem"])
            a, b = await asyncio.gather(follows(fwd, node["theorem"], [c]), follows(back, c["theorem"], [tree.stub(node)]))
            if a or b:
                log(f"tree: {node['theorem']} {'is' if a and b else 'follows from' if a else 'gives'} {c.get('ref')}")
                return {"sameAs": c["claimId"] if a else None, "gives": c["claimId"] if b else None, "ref": c.get("ref"),
                        "bridge": fwd if a else None}
        return None

    async def on_closed(t: "tree.Tree", node: dict) -> None:
        """A closed node's proof given to the adopted step it states (`gives`): its file and the bridge to the row's signed
        statement, through the whole certificate check. The row's mark is the mark rules' (invariant 1), its breakdown
        the Critic's (invariant 7)."""
        state = await bus.state()
        row = next((c for c in state["claims"] if c["id"] == node["gives"]), None)
        if not row or {"proved", "refuted"} & set(row.get("marks") or []) or row.get("signedStatementId") != row.get("statementId"):
            return
        st = next((e for e in await _events(bus, "statement") if e["id"] == row.get("signedStatementId")), None)
        sol = t.solutions.get(node["node"])
        if not st or not sol:
            return
        await lean_read.outlines(kernel, [st["lean"]], log=log)
        bridge = tree.bridge_file(st["lean"], st["theorem"], node["theorem"])
        # the node's proof and the bridge code wrote, each read by Lean as a Part before they are joined
        await well_formed.read_parts(kernel, [well_formed.item(sol, node["theorem"], node.get("lean") or ""),
                                              well_formed.item(bridge, st["theorem"], st["lean"])], log=log)
        try:
            whole = assemble.assemble([sol], bridge)
        except assemble.NotRead as e:      # the row is not given this proof; the tree goes on, and the row says why
            faults.fault(f"Formaliser (giving {node['theorem']} to {row.get('ref') or row['id']})", str(e))
            return
        await give_row(ctx, row, st, whole, source=parent, node=node)

    def above(t: "tree.Tree", node: dict) -> set[str]:
        up, x = set(), node
        while x is not None:
            up.add(x["node"])
            x = t.nodes.get(x.get("parentNode"))
        return up

    async def compare(t: "tree.Tree", node: dict) -> dict | None:
        """The gate at stating: the closed fact of the page (any tree's closed node, a proved row) the
        stated node follows from by the kernel, and the whole file; else the file a deciding tactic proves it in as stated
        (`decided`, `retriever.decides`); None when neither. Never the node itself or what stands above it, whose proofs
        would rest on it."""
        state = await bus.state()
        pool = closed_facts_on_page(await _events(bus, "subgoal"), await portable.usable(ctx, state["claims"]), skip=above(t, node),
                                    toolkits=await _events(bus, "toolkit"))
        got = await same_as_closed(ctx, node["lean"], node["theorem"], pool, type_h=node.get("typeHash"),
                                   defs=page_def_names(state), log=log)
        if not got:
            # a step that decides by computation as stated (R-70): closed by the tactic, never attacked or searched
            decided = await retriever.decides(kernel, node["lean"], node["theorem"], log=log)
            return {"solution": decided[1], "decided": decided[0]} if decided else None
        f, whole = got
        return {"solution": whole, "ref": f["ref"]}

    async def cover(t: "tree.Tree", x: dict) -> None:
        """The gate at closure: the closed node compared with every node still open on the page,
        each of the page's trees, and with every signed row not yet proved; what follows from it is closed by its proof, a
        row through the certificate check (`give_row`). At most 4 of each, by type hash, then by conclusion."""
        sol = t.solutions.get(x["node"])
        if not sol or not x.get("lean") or x.get("uses") or x.get("sameAs"):
            return
        fact = {"key": x["node"], "kind": "node", "ref": x.get("title") or x["theorem"], "theorem": x["theorem"], "lean": x["lean"],
                "solution": sol, "typeHash": x.get("typeHash"),
                **node_toolkit(await _events(bus, "toolkit"), {**x, "claimId": t.parent["id"], "statementId": t.statement["id"]}, t.nodes)}
        state = await bus.state()
        defs = page_def_names(state)
        trees = [t] + [o for o in (ctx.get("trees") or {}).values() if o is not t]
        opens = [{"theorem": n["theorem"], "lean": n["lean"], "typeHash": n.get("typeHash"), "pair": (tr, n)}
                 for tr in trees for n in list(tr.nodes.values())
                 if n["state"] in NOT_CLOSED and n.get("lean") and not n.get("kept") and n["node"] != x["node"]]
        for c in tree.candidates(fact, opens):
            tr, n = c["pair"]
            whole = await bridged(kernel, n["lean"], n["theorem"], fact, defs)
            if whole and await tr.close_from(n, whole, fact["ref"]):
                log(f"tree: {n['theorem']} closed by {x['theorem']}'s proof, which says the same")
        stmts = {e["id"]: e for e in await _events(bus, "statement")}
        rows = []
        for c in state["claims"]:
            if {"proved", "refuted"} & set(c.get("marks") or []) or not c.get("signedStatementId") \
                    or c.get("signedStatementId") != c.get("statementId") or not (st := stmts.get(c["signedStatementId"])):
                continue
            if c.get("kind") in ("definition", "assumption") or not st.get("theorem"):
                continue                        # nothing to prove: its statement names no theorem (the kernel answers HTTP 400)
            if any(n.get("sameAs") == c["id"] or n.get("gives") == c["id"] for n in t.nodes.values()):
                continue                        # R-188's link already gives this row its proof
            rows.append({"theorem": st["theorem"], "lean": st["lean"], "pair": (c, st)})
        if fact.get("typeHash"):
            for r in rows:
                r["typeHash"] = await type_hash(ctx, r["lean"], r["theorem"])
        for c in tree.candidates(fact, rows):
            row, st = c["pair"]
            whole = await bridged(kernel, st["lean"], st["theorem"], fact, defs)
            if whole:
                await give_row(ctx, row, st, whole, source=parent, node=x)

    async def readback(t: "tree.Tree", node: dict) -> str:
        """The node's statement in textbook notation, from its Lean, told the read-backs of the page definitions it uses
        (step 0a), as a signed statement's is."""
        state = await bus.state()
        rows = definitions.available(state.get("definitions") or [])
        body = page_lean.parse(node["lean"])["body"]
        uses = sorted({n for r in definitions.needed(rows, [body]) for n in r["names"]})
        token = definitions.PAGE_DEFS.set(definitions.page_defs(state))     # a Prove job sets none of its own
        try:
            return await formaliser.readback(L(node, "formaliser"), body, uses)
        finally:
            definitions.PAGE_DEFS.reset(token)

    async def coverage_(t: "tree.Tree", node: dict) -> dict | None:
        """The stated step looked up in Mathlib by the page's prover model (doc/spec/4-proof/forecast.md), on the
        node's own job, so its money is the node's; off with `[forecast] coverage = false`."""
        if not budgets.get("forecast", {}).get("coverage", True) or node.get("_auto"):
            return None
        tools = lean_tools(kernel, search=services, log=log, keep=bus.append, claim_id=parent["id"])
        return await coverage.lookup(L(node, "prover"), tools, node, area=str(getattr(bus, "board", "") or ""), log=log)
    return {"attack": attack, "search": run_search, "second": second, "plan": plan, "restate": restate, "recheck": recheck, "begin": begin, "end": end,
            "link": link, "on_closed": on_closed, "readback": readback, "coverage": coverage_, "compare": compare, "cover": cover}


def tree_slots(ctx: dict) -> asyncio.Semaphore:
    """How many nodes search at once on this page: the kernel's slots, no cap per tree."""
    if "tree_slots" not in ctx:
        n = int(((ctx.get("kernel_info") or {}).get("slots")) or ctx.get("budgets", {}).get("formal", {}).get("max_concurrent", 8))
        ctx["tree_slots"] = asyncio.Semaphore(max(1, n))
    return ctx["tree_slots"]


def latest_nodes(events: list[dict], claim_id: str, statement_id: str | None = None) -> dict[str, dict]:
    """{node: its newest subgoal event} of a row's trees (on one statement when given)."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "subgoal" and e.get("claimId") == claim_id and (statement_id is None or e.get("statementId") == statement_id):
            out[e["node"]] = e
    return out


def node_solutions(events: list[dict], claim_id: str) -> dict[str, str]:
    """{node: its file} of every closed node under a row: what an assembly takes for a node it used."""
    sols: dict[str, str] = {}
    for e in events:
        if e.get("type") == "subgoal" and e.get("claimId") == claim_id and e.get("solution"):
            sols[e["node"]] = e["solution"]
    return {n: s for n, s in sols.items() if latest_nodes(events, claim_id).get(n, {}).get("state") == "closed"}


async def give_row(ctx: dict, row: dict, st: dict, whole: str, *, source: dict, node: dict, stop: bool = True,
                   breakdown: bool = True) -> dict | None:
    """A closed node's proof, bridged to a row's signed statement, through the whole certificate check (R-188): one
    certificate (a row proved meanwhile gets none); accepted, the row's other attempts stop (unless `stop` is
    off: the row's own Prove asked) and the Critic writes the breakdown. The row's mark is the mark rules' (invariant 1)."""
    bus, kernel, log = ctx["bus"], ctx["kernel"], ctx["log"]
    shown, wall = [(f"the proof of {node.get('ref') or node.get('theorem')}", whole)], assemble.wall_s(whole)
    fields = {"fromTree": {"claimId": source["id"], "ref": source.get("ref"), "node": node["node"],
                           "title": node.get("title") or node["theorem"]}}

    async def proved_meanwhile() -> bool:
        now = next((x for x in (await bus.state())["claims"] if x["id"] == row["id"]), row)
        if "proved" in (now.get("marks") or []):
            log(f"{name(row)}: proved meanwhile; {node['theorem']}'s proof not written as a second certificate")   # one result per row
            return True
        return False

    later = certify_later(ctx, row, st)
    bad, measured = (await well_formed.put_together_refusal(kernel, st, whole, parts=shown, timeout_s=wall)) if later is not None else (None, set())
    if bad is not None:
        cert = await bus.append(tentative.certificate_event(row, st, bad, solution=whole, axioms=search.PERMITTED, extra=fields))
    elif later is not None and measured <= search.PERMITTED:
        # well formed: the row proved, dashed, now, its certificate in the background (R-272)
        if await proved_meanwhile():
            return None
        cert = await tentative.certified(
            later, bus, row, st, solution=whole, axioms=measured, inline=None,
            check=lambda background: well_formed.certify_whole(kernel, st, whole, timeout_s=wall, background=background),
            extra=fields, note=f"given the proof of {node['theorem']} from {source.get('ref')}'s tree", log=log)
    else:
        c = await well_formed.certify_put_together(kernel, st, whole, parts=shown, timeout_s=wall)
        if c.get("accepted") and await proved_meanwhile():
            return None
        cert = await bus.append(tentative.certificate_event(row, st, c, solution=whole, axioms=search.PERMITTED, extra=fields))
    log(f"{name(row)}: given the proof of {node['theorem']} from {source.get('ref')}'s tree: "
        f"{'compiled, certificate pending' if search.is_compiled(cert) else 'accepted' if cert.get('accepted') else 'refused'}")
    if search.proved_by(cert):
        if stop:
            # a sound proof stops every other attempt on the claim, whatever its provenance
            await bus.append({"type": "progress", "id": new_id("pg"), "claimId": row["id"], "author": "formaliser", "agent": "Formaliser",
                              "lane": "formal", "done": True, "text": f"proved by {source.get('ref')}'s tree: this search stops"})
            if (stop_ := ctx.get("stop_row")) is not None:
                stop_(row, f"stopped: {source.get('ref')}'s tree proved it")
        if breakdown:
            await critic.breakdown(bus, ctx["llm_for"]("critic"), row, st, cert, log=log)
    return cert


async def close_from_trees(ctx: dict, claim: dict, statement: dict) -> dict | None:
    """Prove's comparison of the signed row with the closed nodes of every tree on the page,
    beside the Lemma retriever: the certificate when the row follows from one by the kernel, else None. The page's proved
    rows are `search.close_from_page`'s."""
    bus = ctx["bus"]
    state = await bus.state()
    pool = [f for f in closed_facts_on_page(await _events(bus, "subgoal"), state["claims"], toolkits=await _events(bus, "toolkit"))
            if f["kind"] == "node"]
    if not pool:
        return None
    th = await type_hash(ctx, statement["lean"], statement["theorem"]) if any(f.get("typeHash") for f in pool) else None
    got = await same_as_closed(ctx, statement["lean"], statement["theorem"], pool, type_h=th, defs=page_def_names(state), log=ctx["log"])
    if not got:
        return None
    f, whole = got
    source = next((c for c in state["claims"] if c["id"] == f.get("claimId")), {"id": f.get("claimId"), "ref": f.get("claimId")})
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), claim)
    cert = await give_row(ctx, cur, statement, whole, source=source, node={"node": f["key"], "theorem": f["theorem"], "title": f["ref"]},
                          stop=False, breakdown=False)
    return cert if search.proved_by(cert) else None


# ---- closed work reused ----

NOT_CLOSED = ("stated", "attacking", "restating", "searching", "planning", "planned", "open")


def closed_facts_on_page(events: list[dict], claims: list[dict], *, skip: set[str] | frozenset = frozenset(),
                         toolkits: list[dict] = ()) -> list[dict]:
    """Every closed node of every tree on the page with its file, and every proved row with its accepted proof:
    {key, kind, ref, theorem, lean (the statement), solution, typeHash?}. Left out before any compile: a node resting on
    adopted steps (`uses`, `sameAs`), whose file is not whole without them, and the nodes in `skip` (the node compared and
    what stands above it, whose proofs would rest on it)."""
    latest: dict[str, dict] = {}
    sols: dict[str, str] = {}
    for e in events:
        if e.get("type") == "subgoal":
            latest[e["node"]] = e
            if e.get("solution"):
                sols[e["node"]] = e["solution"]
    out = []
    for nid, e in latest.items():
        if nid in skip or e.get("state") != "closed" or nid not in sols or not e.get("lean") or e.get("uses") or e.get("sameAs"):
            continue
        out.append({"key": nid, "kind": "node", "claimId": e.get("claimId"), "ref": e.get("title") or e["theorem"],
                    "theorem": e["theorem"], "lean": e["lean"], "solution": sols[nid], "typeHash": e.get("typeHash"),
                    **(node_toolkit(list(toolkits), e, latest) if toolkits else {})})
    for d in search.proved_on_page(claims, limit=None):
        if d.get("lean"):
            out.append({"key": d["claimId"], "kind": "row", "ref": d.get("ref") or d["short"], "theorem": d["theorem"],
                        "lean": d["lean"], "solution": d["solution"]})
    return out


def page_def_names(state: dict) -> list[str]:
    return [n for r in definitions.available(state.get("definitions") or []) for n in r["names"]]


async def type_hash(ctx: dict, lean: str, theorem: str) -> str | None:
    """The elaborated type's hash of a statement (`kernel/decls.py` `typeHash`), cached per driver by the statement's text:
    one compile, once."""
    cache = ctx.setdefault("type_hashes", {})
    key = hashlib.sha256(lean.encode()).hexdigest()
    if key not in cache:
        try:
            c = await ctx["kernel"].compile(lean, [theorem], inspect=True)
            cache[key] = ((c.get("inspect") or {}).get(theorem.rsplit(".", 1)[-1]) or {}).get("typeHash")
        except Exception as e:  # noqa: BLE001  (no hash: the ranking decides)
            ctx["log"](f"type hash of {theorem}: {e!r}"[:200])
            cache[key] = None
    return cache[key]


async def bridged(kernel, lean: str, theorem: str, fact: dict, defs: list[str]) -> str | None:
    """`theorem` (stated in `lean`) proved from the fact's proof by the bridge, as one whole file, compiled: the file when it
    compiles with nothing but the permitted axioms, else None. Never a model."""
    try:
        await lean_read.outlines(kernel, [lean], log=log)
        bridge = tree.bridge_file(lean, theorem, fact["theorem"], defs)
        # the fact's proof and the bridge code wrote, each read by Lean as a Part before they are joined
        # the fact's plan toolkit first, as the row's own assembly puts it (R-197): the fact's proofs may use it
        toolkit, pre = list(fact.get("toolkit") or []), list(fact.get("preludes") or [])
        await well_formed.read_parts(kernel, [*[well_formed.item(f, "", "", preludes=[x for x in pre if x != f]) for f in toolkit],
                                              well_formed.item(fact["solution"], fact["theorem"], fact.get("lean") or "", preludes=pre),
                                              well_formed.item(bridge, theorem, lean)], log=log)
        whole = assemble.assemble([*toolkit, fact["solution"]], bridge)
    except assemble.NotRead as e:
        log(f"bridge to {theorem} from {fact['theorem']}: {e}"[:300])
        return None
    except ValueError:
        return None
    c = await kernel.compile(whole, [theorem], timeout_s=assemble.wall_s(whole, 120.0))
    errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
    if errors:
        # usually a statement that does not follow from the fact; said, so a bridge that should have held is seen
        log(f"bridge to {theorem} from {fact['theorem']}: does not compile: {str(errors[0].get('text') or '')[:200]}")
        return None
    ax = (c.get("axioms") or {}).get(theorem)
    return whole if ax is not None and set(ax) <= search.PERMITTED else None


async def same_as_closed(ctx: dict, lean: str, theorem: str, pool: list[dict], *, type_h: str | None = None,
                         defs: list[str] = (), log=print) -> tuple[dict, str] | None:
    """(the fact, the whole file) for the first closed fact of `pool` the statement follows from, by the kernel: an equal type
    hash first, then the best by conclusion, at most 4."""
    if type_h:
        for f in pool:
            if f.get("kind") == "row" and "typeHash" not in f:
                f["typeHash"] = await type_hash(ctx, f["lean"], f["theorem"])
    me = {"theorem": theorem, "lean": lean, "typeHash": type_h}
    for f in tree.candidates(me, pool):
        whole = await bridged(ctx["kernel"], lean, theorem, f, list(defs))
        if whole:
            log(f"{theorem} follows from {f['ref']} ({f['kind']}, closed): no search")
            return f, whole
    return None


async def tree_tick(t: "tree.Tree", claim: dict) -> None:
    """What changed on the page while a tree runs: a step adopted or selected meanwhile is compared with the nodes at work and
    linked to them (`link` ran at a node's start only, and two searches of one step never met); a row a node says the
    same as, proved meanwhile, stops the node."""
    state = await t.bus.state()
    claims = {c["id"]: c for c in state["claims"]}
    cur = claims.get(claim["id"]) or {}
    have = {c["claimId"] for c in t.conditions}
    new = [x for x in ((cur.get("record") or {}).get("plan") or {}).get("conditions") or [] if x["claimId"] not in have]
    if new:
        stmts = {e["id"]: e for e in await _events(t.bus, "statement")}
        for x in new:
            row, st = claims.get(x["claimId"]), None
            st = stmts.get((row or {}).get("signedStatementId"))
            if st:
                t.conditions.append({"claimId": x["claimId"], "ref": row.get("ref"), "theorem": st["theorem"], "lean": st["lean"], "item": x.get("item")})
        if len(t.conditions) > len(have):
            for n in [n for n in t.nodes.values() if n["state"] in tree.LIVE and not n.get("sameAs") and not n.get("gives")]:
                await t.linked(n)
    for n in [n for n in t.nodes.values() if n.get("sameAs") and n["state"] in tree.LIVE]:
        row = claims.get(n["sameAs"]) or {}
        if "proved" in (row.get("marks") or []):
            await t.row_proved(n["sameAs"], row.get("ref"))


async def tree_ticks(t: "tree.Tree", claim: dict, every: float = 5.0) -> None:
    """`tree_tick` while any of the tree's jobs runs."""
    while any(not x.done() for x in t.tasks):
        try:
            await tree_tick(t, claim)
        except Exception as e:  # noqa: BLE001  (the tree goes on as it would have)
            t.log(f"tree: the page not read for what changed: {e!r}"[:200])
        await asyncio.sleep(every)


async def work_tree(ctx: dict, claim: dict, statement: dict, cur: dict, claims: list[dict], *, cands: list[dict],
                    stubs: list[dict], run_parent, resume: bool = False, beside: bool = False) -> dict | str | None:
    """Prove on a row with hidden steps: the hidden steps stated in one call and started each as
    a job of its own, Prove started on every adopted step not proved or searching, and the row searched with the adopted
    and the hidden steps as stubs. Returns the certificate of the assembled proof, "conditional" while adopted rows are
    still to be proved, or None (the tree ended with leaves open, or the row's own search found nothing). `beside`: planned
    while the row's next search contexts run (`plan_beside`), which cancels it when they prove the row first."""
    bus, log = ctx["bus"], ctx["log"]
    rec = cur.get("record") or {}
    plan = rec.get("plan") or {}
    await since.enrich(bus, [cur], now=claims)   # its plan's steps, then and now in the rows they name (R-221)
    reply = next((a for a in rec.get("answers") or [] if a.get("id") == plan.get("replyId")), None)

    async def note(text: str, done: bool = False) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "formaliser", "agent": "Formaliser",
                          "lane": "formal", "text": text, "done": done})
    if not leanid.namespaced(statement["lean"]):
        # a plan's steps are modules a file in the page's namespace imports: such a statement is formalised again first;
        # its own search, without steps, goes on
        await note(f"no plan: {assemble.OUTSIDE}")
        log(f"{name(claim)}: no plan, {assemble.OUTSIDE}")
        return None
    state = await bus.state()
    rows = definitions.available(state.get("definitions") or [])
    al = tree.aliases(rows)
    cbs = tree_callbacks(ctx, cur, statement, reply)
    t = tree.Tree(ctx, cur, statement, reply=reply, slots=tree_slots(ctx), attack=cbs["attack"], search=cbs["search"],
                  plan=cbs["plan"], restate=cbs["restate"], recheck=cbs["recheck"], on_false=cbs["recheck"], log=log,
                  begin=cbs.get("begin"), end=cbs.get("end"), link=cbs.get("link"), on_closed=cbs.get("on_closed"),
                  compare=cbs.get("compare"), cover=cbs.get("cover"),
                  readback=cbs.get("readback"), second=cbs.get("second"), coverage=cbs.get("coverage"))
    ctx.setdefault("trees", {})[claim["id"]] = t
    tk_ev = next((e for e in reversed(await _events(bus, "toolkit")) if e.get("claimId") == claim["id"]
                  and e.get("statementId") == statement["id"]), None)
    if tk_ev and (reply or {}).get("id") and not await plan_failed_before(bus, claim, statement, reply["id"]):
        # a tree taken up again keeps its toolkit; an entry recorded before Lean described it is read once
        t.toolkit = {"entries": await toolkit.describe(ctx["kernel"], tk_ev.get("entries") or []), "file": tk_ev.get("file") or ""}
    beside: dict = {}

    async def on_dead(t_: "tree.Tree", node: dict) -> None:
        # the plan cannot close: the row's own search beside the tree stops with its siblings
        if (task := beside.get("task")) is not None and not task.done():
            task.cancel()
    t.on_dead = on_dead
    events = await _events(bus, "subgoal")
    # work kept on its answer: a step closed under this statement and answer before is not searched again
    sols = node_solutions(events, claim["id"])
    latest = latest_nodes(events, claim["id"], statement["id"])
    earlier = latest.values()
    hidden = [h for h in plan.get("hidden") or [] if h.get("kind") == "claim"]
    if reply and await plan_failed_before(bus, claim, statement, reply["id"]):
        # this answer's plan died: its stopped steps are not run, nor its false ones stated again
        await note("this plan failed: a new plan first (Ideas) · its proved steps are kept", done=True)
        return None
    dead = next((e for e in latest.values() if reply and e.get("level") == 1 and e.get("replyId") == reply["id"]
                 and e.get("state") in ("false", "dead")), None)
    if dead:
        # a step of this plan was false before a plan's end stopped anything (an older tree): the plan is dead now, its
        # unfinished steps stopped, not run again (R-192)
        for e in latest.values():
            if tree.unfinished(e) or e.get("state") == "planned":
                await t.put(t.kept_node(e), state="stopped", why=f"{dead.get('title') or dead['theorem']} is {dead['state']}: the plan cannot close")
        t.dead = {"node": dead["node"], "title": dead.get("title") or dead["theorem"], "state": dead["state"]}
        return await plan_ended(ctx, t, cur, statement, note)
    item_of = {x["claimId"]: x.get("item") for x in plan.get("conditions") or []}
    conditions = [{**s, "item": item_of[s["claimId"]]} for s in stubs if s["claimId"] in item_of]
    t.conditions = conditions                   # told to every plan in the tree, compared with every node
    level1: list[dict] = []
    todo = []
    earlier = list(earlier)
    cut = [e for e in earlier if tree.unfinished(e)]     # cut by a restart or a Stop, or left open by a failure
    for e in earlier:                           # a cut node's old lemmas: superseded, the node plans anew
        if e.get("level", 1) > 1 and e.get("state") not in ("closed", "superseded") and any(c["node"] == e.get("parentNode") for c in cut):
            await bus.append({**{k: v for k, v in e.items() if k not in ("id", "seq", "ts", "t0", "solution")},
                              "type": "subgoal", "id": new_id("sg"), "state": "superseded", "why": "cut off; the node above runs again"})

    def again(e: dict) -> dict | None:
        """A level-1 node of this statement as it stands: kept when closed, run again when a restart, a Stop or a failure
        left it unfinished, and its plan kept when only lemmas below it are (tree.Tree.rebuilt)."""
        return t.rebuilt(e, latest, sols)
    for h in hidden:
        if any(e.get("level") == 1 and e.get("item") == h["item"] and e.get("replyId") == (reply or {}).get("id")
               and e.get("state") == "unused" for e in earlier):
            continue                            # set aside when the row's proof was found without it: not run again
        prev = next((e for e in earlier if e.get("level") == 1 and e.get("item") == h["item"] and e.get("replyId") == (reply or {}).get("id")
                     and (n := again(e))), None)
        if prev:
            level1.append(n)
        else:
            todo.append(h)
    prev_cond = next((e for e in reversed(await _events(bus, "search")) if e.get("claimId") == claim["id"]
                      and e.get("statementId") == statement["id"] and e.get("status") == "conditional" and not e.get("node")), None)
    if prev_cond and prev_cond.get("skeleton") and reply:
        t.skeleton = prev_cond["skeleton"]      # a tree taken up again checks a restatement against its plan too
    if resume and prev_cond:
        # the row's proof is found already: a step it does not rest on is not stated now
        rests = set(prev_cond.get("assumes") or [])
        todo = [h for h in todo if any(e.get("level") == 1 and e.get("item") == h["item"] and e["node"] in rests for e in earlier)]
    if resume and prev_cond and prev_cond.get("tree"):
        # the row's own stopped search planned into the tree before: its lemmas resumed, never planned twice
        for e in earlier:
            if e.get("level") == 1 and e.get("origin") == "planner" and (n := again(e)):
                level1.append(n)
    whole: dict = {}
    if todo:
        await note(f"stating {len(todo)} hidden step{'s' if len(todo) != 1 else ''} of the plan")
        taken = {e["theorem"] for e in earlier if e.get("theorem") and e.get("replyId") != (reply or {}).get("id")}
        stated = await state_hidden(ctx, cur, statement, reply or {}, todo, conditions, rows, al,
                                    page_assumptions.rows_of(state.get("assumptions") or []),
                                    [h for h in plan.get("hidden") or [] if h.get("kind") == "definition"], plan=whole,
                                    kept=[{**tree.stub(n), "claimId": n["item"]} for n in level1 if n.get("item") and n.get("lean")]
                                    + proved_facts(latest, sols, level1), taken=taken)
        for h in todo:
            for e in earlier:                   # the step's earlier node, open or failed: superseded by the new one
                if e.get("level") == 1 and e.get("item") == h["item"] and e.get("state") not in ("closed", "superseded", "false"):
                    await bus.append({**{k: v for k, v in e.items() if k not in ("id", "seq", "ts", "t0", "solution")},
                                      "type": "subgoal", "id": new_id("sg"), "state": "superseded", "why": "stated again"})
            got, why = stated.get(h["item"], (None, "not stated"))
            n_ = int(h["item"][1:])
            step = ((reply or {}).get("steps") or [{}] * n_)[n_ - 1] if reply and n_ <= len(reply.get("steps") or []) else {}
            if got is None:
                node = t.new_node(level=1, theorem=tree.theorem_for(statement["theorem"], h["item"], taken), lean="", title=h.get("title") or step.get("title"),
                                  origin="answer", item=h["item"], text=step.get("text") or "")
                await t.put(node, state="open", why=f"not stated: {why}"[:300])
                continue
            node = t.new_node(level=1, theorem=got["theorem"], lean=got["lean"], title=h.get("title") or step.get("title"),
                              origin="answer", item=h["item"], text=step.get("text") or "", own_defs=got["ownDefs"])
            if got.get("typeHash"):
                node["typeHash"] = got["typeHash"]
            await t.put(node, state="stated")
            level1.append(node)
    planned = None
    if todo and whole:
        # the plan compiled as one file before any search (R-194): the row's proof is its skeleton, conditional
        # on the steps it names; a step it does not name is not searched; a plan that does not prove the claim is dead
        by_item = {n.get("item"): n for n in level1 if n.get("item")}
        if whole.get("proved"):
            return await certify_plan(ctx, claim, statement, whole["proved"])
        if whole.get("failed"):
            # the model did not answer, so nothing was judged: the plan stands, stated again at the next Prove
            for n in level1:
                if n["state"] != "closed":
                    await t.put(n, state="superseded", why="the plan's proof was not written: stated again at the next Prove")
            text = f"the plan's proof was not written: {whole['failed'][:200]}"
            await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": "formaliser", "agent": "Formaliser",
                              "lane": "formal", "done": True, "text": text,
                              "error": f"{text}. The plan is not judged: tap Prove to state it again"})
            return None
        if whole.get("why"):
            for n in level1:
                if n["state"] != "closed":
                    await t.put(n, state="stopped", why="the plan does not prove the claim")
            t.dead = {"title": "the plan as one file", "text": f"the plan does not prove the claim: {whole['why'][:300]}"}
            return await plan_ended(ctx, t, cur, statement, note)
        used = list(whole.get("uses") or [])
        for n in level1:
            if n.get("item") and n["item"] not in used and n["state"] != "closed":
                await t.put(n, state="unused", why="the plan's proof does not use it")
        t.skeleton = whole.get("skeleton")
        # the capable model's toolkit for a cheaper prover (R-197), before any step is searched
        if cheap_prover(ctx["llm_for"]("prover"), ctx["llm_for"]("toolkit")):
            await note("the plan compiles · the planner writes the toolkit for the prover")
            t.toolkit = await make_toolkit(ctx, claim, statement, [n for n in level1 if n["state"] != "unused" and n.get("lean")], rows,
                                           reply_id=(reply or {}).get("id"))
        planned = await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                                    "author": "formaliser", "status": "conditional", "turn": 0, "maxTurns": 0, "plan": True,
                                    "note": "proved from its plan, compiled as one file: waits for the steps it uses", "lastMessage": "",
                                    "skeleton": whole.get("skeleton"), "assumes": [by_item[u]["node"] if u in by_item else u for u in used], "solution": whole["file"]})
    # Prove on every adopted step not proved or searching; their searches run on, each with its own Stop
    by_id = {c["id"]: c for c in claims}
    for x in plan.get("conditions") or []:
        row = by_id.get(x["claimId"])
        if not row or {"proved", "refuted"} & set(row.get("marks") or []):
            continue
        if any(r.get("verb") == "prove" and not request_done(r, row.get("record") or {}) for r in (row.get("record") or {}).get("requests") or []):
            continue
        await bus.append({"type": "request", "id": new_id("rq"), "claimId": row["id"], "author": "formaliser", "by": "driver", "verb": "prove",
                          "t0": int(time.time() * 1000), "why": f"an adopted step of {cur.get('ref')}'s plan, started with its tree"})
    if (t.toolkit is None and not planned and prev_cond and prev_cond.get("plan") and level1
            and cheap_prover(ctx["llm_for"]("prover"), ctx["llm_for"]("toolkit"))):
        # a tree taken up again with a cheaper prover and no toolkit yet: written first
        await note("the tree goes on · the planner writes the toolkit for the prover first")
        t.toolkit = await make_toolkit(ctx, claim, statement, [n for n in level1 if n.get("lean") and n["state"] != "unused"], rows,
                                       reply_id=(reply or {}).get("id"))
    # the Prove's forecast from the facts there are: the steps stated, the plan compiled; then as the tree goes
    rid, told = (reply or {}).get("id"), ctx.get("told")
    if rid:
        if told is not None:
            told.forecast = {"replyId": rid, "first": None}

        async def first_forecast():
            ev = await forecast_live.emit(ctx, claim["id"], rid, "prove", told=told)
            if told is not None and ev and told.forecast is not None:
                told.forecast["first"] = ev
        in_background(ctx, first_forecast())
        t.on_change = forecast_live.Watch(ctx, claim["id"], rid, told).changed
    for n in level1:
        if n["state"] not in ("closed", "unused"):
            t.start(n)
    in_background(ctx, tree_ticks(t, claim))
    if resume and level1:
        await note(f"the tree goes on: {sum(1 for n in level1 if n['state'] != 'closed')} node(s) run again, "
                   f"{sum(1 for n in level1 if n['state'] == 'closed')} kept")
    if planned:
        k = sum(1 for n in level1 if n["state"] != "unused")
        await note(f"the plan compiles as one file · {k} hidden step{'s' if k != 1 else ''} searched, each on its own")
    elif level1:
        await note(f"the tree: {len(level1)} hidden step{'s' if len(level1) != 1 else ''} · the row searched beside them")
    elif run_parent is None:
        await note("the first search found nothing · planning a decomposition into lemmas beside the next search" if beside
                   else "the search stopped · planning a decomposition into lemmas, hidden in the tree")
    try:
        found = prev_cond if resume and prev_cond else planned
        if run_parent and not found and t.dead is None:
            beside["task"] = asyncio.create_task(run_parent(conditions + [tree.stub(n) for n in level1 if n.get("lean")]))
            try:
                found = await beside["task"]
            except asyncio.CancelledError:
                if t.dead is None or asyncio.current_task().cancelling():
                    raise                       # a Stop, not the plan's end
                found = None
        if t.dead is not None:
            await watch(t, claim)
            return await plan_ended(ctx, t, cur, statement, note)
        if search.proved_by(found):       # an accepted certificate, or a compiled file whose certificate is pending (R-272)
            for task in t.tasks:            # proved without needing them: the tree is not needed
                task.cancel()
            for n in t.nodes.values():
                if n["state"] in tree.LIVE:
                    await t.put(n, state="superseded", why="the row was proved without it")
            return found
        if not (found and found.get("type") == "search" and found.get("status") == "conditional"):
            if await plan_failed_before(bus, claim, statement):
                # a plan of this row died before: never searched or planned without a plan of the Genius again
                await note("the last plan failed: Ideas first · no search without a plan", done=True)
                return None
            # the row's own search stopped: its planner's lemmas go into the tree, not into the margin (F, R-115 reversed)
            got = await cbs["plan"](t, {"lean": statement["lean"], "theorem": statement["theorem"]})
            if not (got and (got.get("lemmas") or got.get("uses") or got.get("proved"))):
                # said on the row, as the planning stage said it (R-115): a gap names what Mathlib lacks
                why = (got or {}).get("why") or "no skeleton compiled"
                faults.outcome(f"no plan: {why}")
                await note(f"no plan: {why[:200]}", done=True)
                return None
            if got.get("proved"):           # the planner proved the row outright: certified as any proof
                return await certify_plan(ctx, claim, statement, got["proved"], label="the planner's proof")
            if got and (got.get("lemmas") or got.get("uses")):
                kids = [t.new_node(level=1, theorem=l["name"], lean=tree.lemma_lean(statement, l), title=l.get("title") or l["name"],
                                   origin="planner") for l in got.get("lemmas") or []]
                for k, l in zip(kids, got["lemmas"]):
                    k["_auto"] = l.get("_auto")
                    if l.get("typeHash"):
                        k["typeHash"] = l["typeHash"]
                    await t.put(k, state="stated")
                # the proofs the planner wrote and the kernel compiled are kept, and the row rests only on the lemmas its
                # proof uses: the others are never searched
                await t.keep_lemmas(kids, got["lemmas"], statement)
                need = tree.needed_kids({"main": got["main"], "lemmaUses": got.get("mainUses")}, kids, t.nodes)
                for k in kids:
                    if k in need and k["state"] not in ("closed", "planned"):
                        t.start(k)
                found = await bus.append({"type": "search", "id": new_id("se"), "claimId": claim["id"], "statementId": statement["id"],
                                          "author": "formaliser", "status": "conditional", "turn": 0, "maxTurns": 0,
                                          "note": "proved from its planner's lemmas, hidden in the tree", "lastMessage": "",
                                          "assumes": [k["node"] for k in need] + list(got.get("uses") or []), "solution": got["main"],
                                          "tree": True})
        if found and found.get("type") == "search" and found.get("status") == "conditional":
            # the row's proof says which steps it rests on: the others are not run to their end
            if (aside := await t.set_aside(list(found.get("assumes") or []))):
                log(f"{name(claim)}: {len(aside)} hidden step(s) not used by the row's proof: stopped")
        await watch(t, claim)
        if t.dead is not None:
            return await plan_ended(ctx, t, cur, statement, note)
        if not (found and found.get("type") == "search" and found.get("status") == "conditional"):
            await note("the tree ended without a proof of the row", done=True)
            return None
        await t.settle_all()                    # what follows by use closed before the row is put together
        how, cert, _ = await assembled_certificate(ctx, claim, statement, (await bus.state())["claims"])
        if how == "done" and search.proved_by(cert):
            return cert
        if how == "waiting" and not t.open_leaves():
            await note("the tree is closed · waiting for the adopted steps' proofs", done=True)
            return "conditional"
        if how == "done" and cert and not t.open_leaves():
            # every step proved and the assembled file refused: no residue to make and no plan dead, so neither Ideas nor
            # Prove again on the same file
            await refused_assembly(cert, note)
            return None
        await note(f"the tree ended with {len(t.open_leaves())} leaves open", done=True)
        if (await make_residue(ctx, t, cur, statement, stopped=False)) == "residue":
            return "conditional"
        return None
    except asyncio.CancelledError:
        # what each live node was doing, before the cancel resets it
        doing = {nid: tree.cut_why(n["state"], n.get("_round")) for nid, n in t.nodes.items() if n["state"] in tree.LIVE}
        for task in t.tasks:
            task.cancel()
        await asyncio.gather(*t.tasks, return_exceptions=True)
        if claim["id"] in ctx.get("outrun", set()):
            # the row's search beside the plan proved it first (`plan_beside`): not a Stop, so no residue
            for nid in doing:                   # the nodes live before the cancel, whatever their tasks wrote since
                with contextlib.suppress(Exception):
                    await t.put(t.nodes[nid], state="superseded", why="the row was proved without it")
            raise
        for nid, n in t.nodes.items():
            if n["state"] in tree.LIVE:
                with contextlib.suppress(Exception):
                    await t.put(n, state="open", why=doing.get(nid) or "stopped")
        # Stop writes the residue (H, a written case of R-76): what the stopped job's own work leaves open, as one row;
        # in a task of its own, so that the Stop itself is not held up
        if any(e.get("status") == "conditional" and e.get("statementId") == statement["id"]
               for e in await _events(bus, "search") if e.get("claimId") == claim["id"]):
            in_background(ctx, make_residue(ctx, t, cur, statement, stopped=True))
        raise
    finally:
        ctx.get("trees", {}).pop(claim["id"], None)


async def refused_assembly(cert: dict, note) -> None:
    """A row's assembled proof the certificate check refused, every step of it proved: the job ends on the row's warning
    sign, saying why (the checker's classified failure, else the failing step's detail). A file the prover or our glue got
    wrong is ours ("workspace"); a checker that panicked or died is a service's."""
    failure = cert.get("failure") or {}
    step = next((s for s in cert.get("steps") or [] if s.get("ok") is False), {})
    why = failure.get("message") or f"{step.get('name') or 'the check'}: {str(step.get('detail') or '')[:200]}"
    text = f"every step is proved, but the assembled proof was refused: {why}"
    faults.fault("Formaliser (assembly)", text, cls="service" if failure.get("kind") in ("tool", "runtime", "service") else "workspace")
    faults.outcome(text)
    await note(text, done=True)


PLAN_DEAD = "the plan is dead"


async def certify_plan(ctx: dict, claim: dict, statement: dict, file: str, *, label: str = "the plan's proof") -> dict:
    """A plan's proof (or the planner's) that proves the claim without any of its steps: certified as any proof, its
    certificate in the background once Lean has said the file is well formed (R-272); the certificate event, or the
    compiled one."""
    kernel = ctx["kernel"]
    measured: set[str] = set()
    later = certify_later(ctx, claim, statement)
    if later is not None:
        bad, axioms = await well_formed.put_together_refusal(kernel, statement, file, parts=[(label, file)])
        measured.update(axioms)
        if bad is not None:
            return await ctx["bus"].append(tentative.certificate_event(claim, statement, bad, solution=file,
                                                                       axioms=search.PERMITTED, extra={"planner": True}))
    return await tentative.certified(
        later, ctx["bus"], claim, statement, solution=file, axioms=measured if later is not None else search.PERMITTED,
        inline=lambda: well_formed.certify_put_together(kernel, statement, file, parts=[(label, file)]),
        check=lambda background: well_formed.certify_whole(kernel, statement, file, background=background),
        extra={"planner": True}, note="proved by the planner's file", log=ctx["log"])


async def plan_failed_before(bus, claim: dict, statement: dict, reply_id: str | None = None) -> bool:
    """A plan of this row on this statement ended dead (the `ideas` request the driver wrote for it); with `reply_id`,
    that answer's plan."""
    return any(r.get("claimId") == claim["id"] and str(r.get("why") or "").startswith(PLAN_DEAD)
               and r.get("statementId") in (None, statement["id"]) and (reply_id is None or r.get("replyId") == reply_id)
               for r in await _events(bus, "request"))


async def plan_ended(ctx: dict, t: "tree.Tree", parent: dict, statement: dict, note) -> None:
    """A step of the row's plan was taken as false (or left dead): the plan cannot close. Its siblings are stopped
    already (tree.Tree.stop_siblings), the closed and false nodes kept as facts; no residue is made of a dead plan, and
    the Genius is asked for ideas again at once, told what failed (context.outcome_block). Prove on the new plan is the
    mathematician's tap."""
    bus = ctx["bus"]
    d = t.dead or {}
    kept = sum(1 for n in t.nodes.values() if n["state"] == "closed")
    stopped = sum(1 for n in t.nodes.values() if n["state"] == "stopped")
    word = "false" if d.get("state") == "false" else "dead"
    what = d.get("text") or f"{d.get('title')} is {word}: the plan cannot close"
    ctx["log"](f"{name(parent)}: the plan is dead ({what}): {stopped} stopped, {kept} proved kept")
    failed = [f"{n.get('title') or n['theorem']}: {n['state']}" for n in t.nodes.values() if n["state"] in ("false", "dead")]
    await bus.append({"type": "request", "id": new_id("rq"), "claimId": parent["id"], "author": "formaliser", "by": "driver", "verb": "ideas",
                      "t0": int(time.time() * 1000), "statementId": statement["id"], "replyId": (t.reply or {}).get("id"),
                      "why": f"{PLAN_DEAD}: {what}; ideas again, told what failed and what stands",
                      "failed": failed or [what],          # every one: the Genius is told them all
                      # the automatic Ideas call is a cost of the dead plan's job
                      **({"forJob": ctx["told"].job} if ctx.get("told") is not None and ctx["told"].job else {})})
    await note(f"{what} · {stopped} step{'s' if stopped != 1 else ''} stopped, {kept} proved kept · the Genius is asked for "
               "ideas again", done=True)


async def make_residue(ctx: dict, t: "tree.Tree", parent: dict, statement: dict, *, stopped: bool) -> str:
    """The residue: what the row's proof still rests on, the open leaves, as ONE claim row whose Lean
    is derived by code (their conjunction, each closed over its own hypotheses as stated), never signed, read back,
    attacked, and searched like any claim. Where the leaves are more than 4 or their conjunction more than 2 000
    characters, a planned node stands for the leaves below it (`server.plans.residue_nodes`); where that does not fit
    either, no residue: the Genius is asked for ideas again with what failed, at once when the tree ended by itself, offered in the
    row's detail after a Stop. Returns what was done."""
    from server import plans as page_plans
    bus, kernel, log, llm_for = ctx["bus"], ctx["kernel"], ctx["log"], ctx["llm_for"]
    await t.settle_all()                        # the second chance: what follows by use is closed first
    how, cert, _ = await assembled_certificate(ctx, parent, statement, (await bus.state())["claims"])
    if how == "done" and search.proved_by(cert):
        log(f"{name(parent)}: proved from its tree once what follows by use was closed: no residue")
        return "proved"
    leaves = [n for n in t.open_leaves() if n.get("lean")]
    taken = [e for e in await _events(bus, "statement") if e.get("residue") and e.get("claimId")]
    theorem = f"{statement['theorem']}_residue" + (str(len(taken) + 1) if taken else "")
    # the nodes it is made of: the open leaves, a planned node standing for those below it where they are too many
    open_leaves = leaves
    leaves, lean, why = page_plans.residue_nodes(list(t.nodes.values()), open_leaves, theorem)
    if why is None:
        c = await kernel.compile(lean, [theorem])
        if any(m.get("severity") == "error" for m in c.get("messages") or []):
            why = "its Lean did not compile: " + str(next(m.get("text") for m in c["messages"] if m.get("severity") == "error"))[:200]
    if why:
        log(f"{name(parent)}: no residue: {why}")
        text = f"no residue: {why}"
        if stopped:
            text += " · tap Ideas: the Genius is told what failed, to group the steps better"
        else:
            failed = [n.get("title") or n["theorem"] for n in open_leaves]
            job = ctx.get("told")
            await bus.append({"type": "request", "id": new_id("rq"), "claimId": parent["id"], "author": "formaliser", "by": "driver", "verb": "ideas",
                              "t0": int(time.time() * 1000), "why": f"the residue would be too big ({why}): ideas again, told what failed",
                              "failed": failed, "statementId": statement["id"], "replyId": (t.reply or {}).get("id"),
                              **({"forJob": job.job} if job is not None and getattr(job, "job", None) else {})})
            text += " · the Genius is asked for ideas again, told what failed"
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": parent["id"], "author": "formaliser", "agent": "Formaliser",
                          "lane": "formal", "text": text, "done": True})
        return "too big"
    short = f"{parent['short'][:22]}-residue" + (str(len(taken) + 1) if taken else "")
    # "Under a1" only when every leaf's hypotheses on the page's variables are a1's: the kernel's drift check finds
    # nothing more and nothing less in any leaf
    under: list[str] = []
    state = await bus.state()
    a_rows = page_assumptions.rows_of(state.get("assumptions") or [])
    if a_rows:
        rows_d = definitions.available(state.get("definitions") or [])
        try:
            drifts = [await page_assumptions.drift(kernel, n["lean"], n["theorem"], a_rows, rows_d) for n in leaves]
            if all(d and d.get("rows") and not d.get("items") for d in drifts):
                under = sorted({r for d in drifts for r in d["rows"]})
        except Exception as e:  # noqa: BLE001  (a comparison that fails says nothing)
            log(f"{name(parent)}: the residue's drift could not be read: {e!r}"[:200])
    rb = await formaliser.readback(llm_for("formaliser"), page_lean.parse(lean)["body"])
    mod, v = await formaliser._build_challenge(kernel, short, lean, 1, log)
    if not mod:
        log(f"{name(parent)}: the residue's challenge was not built")
        return "not built"
    row = await bus.append({"type": "claim", "id": new_id("c"), "author": "formaliser", "strokeIds": parent.get("strokeIds") or [],
                            "short": short, "prose": rb.split("\n\n")[0] or f"What {parent.get('ref')}'s proof still rests on",
                            "symbols": {}, "dependsOn": [], "kind": "claim", "buttons": ["ideas", "prove", "literature", "attack"],
                            "residueOf": parent["id"]})
    await bus.append({"type": "statement", "id": new_id("st"), "claimId": row["id"], "author": "formaliser", "version": v, "name": mod,
                      "theorem": theorem, "lean": lean, "readback": rb, "audit": [], "gaps": [], "temperature": None, "preambleDecls": 0,
                      "preambleList": [], "compileSeconds": None, "attempts": 0, "residue": True, "residueOf": parent["id"],
                      "leaves": [n["node"] for n in leaves], **({"underAssumptions": under} if under else {})})
    for k, n in enumerate(leaves):
        await t.put(n, state="residue", residue={"claimId": row["id"], "theorem": theorem, "k": k, "n": len(leaves)},
                    why=f"in the residue, {len(leaves)} leaves")
        # a planned node in the residue stands for what was open below it: its closed lemmas stay facts of the page
        for x in page_plans.below(list(t.nodes.values()), n["node"]):
            if x["state"] not in tree.KEPT:
                await t.put(x, state="unused", why=f"{n.get('title') or n['theorem']} above it is in the residue")
    await bus.append({"type": "request", "id": new_id("rq"), "claimId": row["id"], "author": "formaliser", "by": "driver", "verb": "attack",
                      "t0": int(time.time() * 1000), "why": f"the residue of {parent.get('ref')}'s tree, before any proof search"})
    log(f"{name(parent)}: the residue of {len(leaves)} leaves is a row of its own")
    return "residue"


async def watch(t: "tree.Tree", claim: dict) -> None:
    """Waits for the tree's jobs; a row signed anew meanwhile ends the tree without a residue, its nodes superseded."""
    bus = t.bus
    while True:
        live = [x for x in t.tasks if not x.done()]
        if not live:
            break
        await asyncio.wait(live, timeout=5)
        cur = next((c for c in (await bus.state())["claims"] if c["id"] == claim["id"]), None)
        if cur is None or cur.get("signedStatementId") != t.statement["id"]:
            for x in t.tasks:
                x.cancel()
            await asyncio.gather(*t.tasks, return_exceptions=True)
            for n in t.nodes.values():
                if n["state"] not in ("closed", "false"):
                    await t.put(n, state="superseded", why="the row was signed anew")
            t.ctx["log"](f"{name(claim)}: signed anew while its tree ran: the tree ends, no residue")
            return
    await asyncio.gather(*t.tasks, return_exceptions=True)


ANSWER_RULE = ("This claim states the answer to a question on the page, as the Genius gave it, to be checked by the kernel. "
               "State it completely: a 'find all' or 'determine every' answer says that these are solutions AND that there are no "
               "others (an `↔`, or an equality of sets); an extremal answer says the value is attained and is the least or the "
               "greatest (`IsLeast`, `IsGreatest`). 'These are solutions' without 'and no others' is the usual failure. The "
               "read-back must say 'exactly these' where the answer is a list.")


REFUTE_NOTE = ("The frozen statement is the NEGATION of a statement the mathematician signed, whose proof search has not "
               "succeeded after many turns: the signed statement may be false as stated, often through a case it leaves open "
               "(n = 0 or 1, an empty set, a zero function, a constant 0). Prove the negation by a counterexample: `intro h`, "
               "apply `h` to small concrete values, discharge its hypotheses with `simp`, `decide`, `omega` or `norm_num`, and "
               "derive `False` from its conclusion. Try the degenerate cases first.")


async def refute(ctx: dict, claim: dict, statement: dict, *, turns: int) -> dict | None:
    """One negation's search per statement (two false steps, or a step and the row's own search, each started one, up
    to 20 turns each): a second asker waits for the first, whose job owns it. Stopped with its owner, it answers nothing."""
    running = ctx.setdefault("negations", {})
    if (task := running.get(statement["id"])) is not None and not task.done():
        got = await asyncio.wait({task})
        t_ = next(iter(got[0]))
        return None if t_.cancelled() or t_.exception() else t_.result()
    task = asyncio.create_task(refute_once(ctx, claim, statement, turns=turns))
    running[statement["id"]] = task
    task.add_done_callback(lambda _: running.pop(statement["id"], None))
    try:
        return await task
    except asyncio.CancelledError:
        task.cancel()
        raise


async def refute_once(ctx: dict, claim: dict, statement: dict, *, turns: int) -> dict | None:
    """A search on the negation of the signed statement, beside a proof search that is getting nowhere. The
    negation is derived in code (server/negation.py), frozen as its own challenge and written as a `negation` event; a
    certificate of it is `refuted` by the mark rules. Returns that certificate, or None."""
    bus, kernel, ledger, log = ctx["bus"], ctx["kernel"], ctx["ledger"], ctx["log"]
    lean = negation(statement["lean"], statement["theorem"])
    if not lean:
        log(f"{name(claim)}: the signed statement's negation could not be derived; no refutation")
        return None
    # Lean confirms the negation by building its challenge: `¬ (type_of% @theorem)` is Lean's own elaboration of the
    # signed statement, negated. A challenge of its own name (`…Neg2`): an earlier derivation's frozen text
    # (`…Neg`) is never certified for this one
    module = statement["name"] + "Neg2"
    status, d = await kernel.add_challenge(module, lean)
    if status not in (200, 409) or (status == 200 and not d.get("built")):
        log(f"{name(claim)}: the negation's challenge was not built: {str(d)[:200]}")
        faults.fault("Formaliser (negation)", f"Lean did not build the signed statement's negation: {str(d)[:200]}")
        return None
    neg = await bus.append({"type": "negation", "id": new_id("ng"), "claimId": claim["id"], "author": "formaliser",
                            "negationOf": statement["id"], "name": module, "theorem": statement["theorem"] + "_neg", "lean": lean})
    log(f"{name(claim)}: trying the negation beside the proof search, {turns} turns")
    sh = await sheet_for(ctx, ctx["llm_for"]("prover"), ctx["llm_for"]("sheet"), neg, step_text="the negation of " + (claim.get("prose") or ""))
    return await search.search(bus, ctx["llm_for"]("prover"), kernel, ledger, claim, neg, max_turns=turns, log=log,
                               notes=REFUTE_NOTE, turn_key=claim["id"] + "#negation#" + new_id("se"), negation=True,
                               sheet=sh.get("text", ""))


def earlier_search_note(searches: list[dict], files: dict[str, str], declined: set[str] | frozenset = frozenset()) -> str:
    """What a new search on a statement is told of the last one that stopped on it: why it stopped,
    its last proof file (with the helpers that compiled in it), without the page's frame as code wrote it around the file
    (`leanfile.declarations`, R-235), and its last error, so that it goes on from there. `declined`: the files that are a
    reply in words (`search.is_decline`), told as words, with no compiler message."""
    stopped = [s for s in searches if s.get("status") == "stopped"]
    if not stopped:
        return ""
    s = stopped[-1]
    shown = earlier_file(searches, files)
    words = shown in declined
    parts = [f"An earlier proof search on this statement stopped after {s.get('turn', 0)} turns: {s.get('note') or 'no reason given'}. "
             "Go on from where it stopped; do not repeat what failed."]
    if s.get("lastMessage") and not words:
        parts.append("Its last compiler message:\n" + str(s["lastMessage"]))
    if shown and words:
        parts.append("Its last reply was in words, with no Lean file:\n" + files[shown].strip())
    elif shown and (last_file := leanfile.declarations(files[shown])).strip():
        parts.append("Its last proof file:\n```lean\n" + last_file.strip() + "\n```")
    return "\n\n".join(parts)


def given_again(note: str, note_file: str | None, attempt: dict | None) -> bool:
    """Whether a row's prover is given the attempt a cheat sheet is told of: the earlier search's note (`note`) is sent
    and shows that attempt's file (`note_file`, the file's event, as `last_attempt`'s `fileId`)."""
    return bool(note and note_file and attempt and attempt.get("fileId") == note_file)


def earlier_file(searches: list[dict], files: dict[str, str]) -> str | None:
    """The event of the file `earlier_search_note` shows: the newest search record's file that is kept."""
    return next((x["file"] for x in reversed(searches) if x.get("file") in files), None)


async def earlier_search(bus: PageBus, claim: dict, statement: dict) -> tuple[str, str | None]:
    """(what a new search on the statement is told of the last one that stopped, the event of the file it shows)."""
    try:
        searches = [e for e in await _events(bus, "search") if e.get("claimId") == claim["id"] and e.get("statementId") == statement["id"]]
        if not any(s.get("status") == "stopped" for s in searches):
            return "", None
        want = {s.get("file") for s in searches if s.get("file")}
        outs = [e for e in await _events(bus, "output") if e["id"] in want]
        files = {e["id"]: e.get("text") or "" for e in outs}
        declined = {e["id"] for e in outs if search.is_decline(e)}
    except Exception as e:  # noqa: BLE001  (a page that cannot be read gives no hint; the search runs as before)
        log(f"{name(claim)}: the earlier search could not be read: {type(e).__name__}: {e}")
        return "", None
    note = earlier_search_note(searches, files, declined)
    return note, (earlier_file(searches, files) if note else None)


async def row_contexts(ctx: dict, claim: dict, statement: dict, one, *, on_turn, sheet_text: str, start: str | None,
                       next_sheet, after_first=None) -> dict | None:
    """A row's proof search: the contexts of a hidden step's (agents/contexts.py), at most `[formal] contexts` of
    `[formal] context_turns` turns. The first starts as the search always did (`start`, the sheet when there is one);
    each after it, when the one before stopped without a proof, is given a sheet the planner writes from that context's
    last file and message (`next_sheet(attempt)`), or, when no sheet can be written, that file to start from. The
    search on the negation starts when the first context ends (`on_turn`). `one(on_turn, turns=, sheet_text=, start=)`
    runs one context. `after_first()`: called once when the first context stopped without a proof and the next opens:
    the row's plan starts then, beside the next context (`plan_beside`). Returns what the last context returned."""
    n, per = contexts.of(ctx["budgets"])
    given = {"sheet": sheet_text, "start": start}

    async def run(k: int) -> dict | None:
        # the row's overview (R-291): which context, its turns noted by the search itself
        await work.note("proof", "running", context=k + 1, contexts=n, turn=0, of=per)
        with work.doing("proof", context=k + 1, contexts=n):
            return await one(on_turn, turns=per, sheet_text=given["sheet"], start=given["start"])

    async def next_(k: int, got: dict | None) -> bool:
        mine = [e for e in await _events(ctx["bus"], "search") if e.get("claimId") == claim["id"] and e.get("statementId") == statement["id"]
                and not e.get("node")]
        last = mine[-1] if mine else {}
        if last.get("status") != "stopped" or str(last.get("note") or "").startswith("budget"):
            return False                        # a hold, the turn limit of the ledger, a model gone: no next context
        if k == 0:
            await on_turn(10**9)                # the negation's search starts beside the next context
            if after_first is not None:
                after_first()                   # and the row's plan, beside them
        attempt = await last_attempt(ctx["bus"], claim["id"], statement_id=statement["id"])
        if not attempt:
            return False
        given["sheet"] = await next_sheet(attempt)
        given["start"] = None if given["sheet"] or attempt.get("declined") else attempt["file"]
        ctx["log"](f"{name(claim)}: context {k + 2} of {n}, "
                   + ("with a sheet written after that failure" if given["sheet"] else "from the last file" if given["start"] else "fresh"))
        return True
    return await contexts.over(n, run, bool, next_)


def plans_early(ctx: dict) -> bool:
    """The gear's Money setting `plan_early` (server/spending.py, on by default): a row's plan starts beside its search once
    the first context fails (`plan_beside`); off, the contexts run to their end first and the row plans after them, as one
    after another. Read at each row's Prove, so a change applies from the next. `ctx["plan_early"]`: a test's."""
    if "plan_early" in ctx:
        return bool(ctx["plan_early"])
    from server import spending
    return spending.load()["plan_early"]


async def plan_beside(ctx: dict, claim: dict, search, plan) -> tuple[dict | str | None, bool]:
    """A row without a plan (R-115): `search(after_first)` runs its contexts, and calls `after_first()` when the first
    stopped without a proof; `plan()` (the planner and the tree) starts then, beside the next contexts. The first to
    prove ends the other: a certificate (or a conditional proof) of the search, or the tree's accepted proof or
    "conditional". Returns (what won, else None when both ended without a proof; whether the plan started). When the
    search ends without a proof before its first context failed (one context, a budget), the plan never started: the
    caller plans afterwards, as before."""
    side: dict = {}
    started = asyncio.Event()

    async def planning():
        """The plan as a task of the row's overview (R-291)."""
        await work.note("plan", "running", stage="the planner writes the proof's steps")
        with work.doing("plan"):
            r = await plan()
        await work.note("plan", "done", outcome="proved by the plan's steps" if isinstance(r, dict) and _proved_by(r)
                        else "proved, resting on steps still open" if r == "conditional" else "the plan's tree ended open")
        return r

    def after_first() -> None:
        if "plan" not in side:
            side["plan"] = asyncio.create_task(planning())
            started.set()

    await work.note("plan", "waiting", until="when the first context of the proof search ends without a proof")

    def won_search(r) -> bool:
        return bool(r) and isinstance(r, dict) and bool(r.get("accepted") or r.get("type") == "search")

    def won_plan(r) -> bool:
        return r == "conditional" or (isinstance(r, dict) and _proved_by(r))

    a = asyncio.create_task(search(after_first))
    waiter = asyncio.create_task(started.wait())
    out = None
    try:
        while True:
            watch = [t for t in (a, side.get("plan"), waiter) if t and not t.done()]
            await asyncio.wait(watch, return_when=asyncio.FIRST_COMPLETED)
            b = side.get("plan")
            if b is not None and b.done() and won_plan(b.result()):
                out = (b.result(), True)
            elif a.done() and won_search(a.result()):
                out = (a.result(), b is not None)
            elif a.done() and b is None:
                out = (a.result(), False)
            elif a.done() and b.done():
                out = (None, True)
            if out is not None:
                return out
    finally:
        b = side.get("plan")
        if out is not None and b is not None and not b.done():
            ctx.setdefault("outrun", set()).add(claim["id"])    # the tree reads it: superseded, not stopped
        losing = [t for t in (a, b, waiter) if t is not None and not t.done()]
        for t in losing:
            t.cancel()
        await asyncio.gather(*losing, return_exceptions=True)
        ctx.get("outrun", set()).discard(claim["id"])
        if not asyncio.current_task().cancelling():
            if b is not None and b in losing:
                await work.note("plan", "stopped", reason="the proof search found a proof first")
            if a in losing:
                await work.note("proof", "stopped", reason="the plan proved the row first")


async def prove_or_refute(ctx: dict, claim: dict, statement: dict, run_search) -> dict | None:
    """The proof search, and from its `refute_after_turns`-th turn a search on the negation beside it (a
    signed statement can still be false). The first certificate either finds ends both; a conditional proof
    ends the proof side as before. `run_search(on_turn)` starts the proof search.
    The negation's search also starts at the prover's first decline, and when the proof search ends without a proof
    before it began: a prover that says a statement is false and gives up early must not leave the negation untried."""
    fcfg = ctx["budgets"].get("formal", {})
    after, turns = int(fcfg.get("refute_after_turns", 30)), int(fcfg.get("refute_turns", 20))
    if claim.get("answerOf"):
        after = 1                       # an injected answer is the statement most likely to be false: its negation from the start
    side: dict = {}

    begun = asyncio.Event()                     # wakes the wait below when the negation's search starts

    async def negating(why: str) -> dict | None:
        """The negation's search as a task of the row's overview (R-291): why it started, its turns, how it ended."""
        await work.note("negation", "running", reason=why, turn=0, of=turns)
        with work.doing("negation"):
            r = await refute(ctx, claim, statement, turns=turns)
        await work.note("negation", "done", outcome="the negation is proved: the statement is false" if r and r.get("accepted")
                        else "the negation was not proved")
        return r

    def start(why: str) -> None:
        if "task" not in side:
            side["task"] = asyncio.create_task(negating(why))
            begun.set()

    async def on_turn(turn: int, declined: bool = False) -> None:
        if after and (turn >= after or declined):
            start("the prover said the statement is false" if declined
                  else "the first context of the proof search ended without a proof" if turn >= 10**9
                  else "from the first turn: a Genius answer is the statement most likely to be false" if claim.get("answerOf")
                  else f"after {turn} turns of the proof search")

    if after:
        await work.note("negation", "waiting", until="from the first turn (a Genius answer)" if claim.get("answerOf")
                        else f"after {after} turns of the proof search, or when the prover says it is false")

    def value(t: asyncio.Task):
        """What a side ended with: a Budget ends that side only. Any other error of the proof search is the job's (it
        fails, said on the row's warning sign), never "no proof": taken as one, it started the negation's search
        beside a proof the server had refused to record. The negation's own error is said, and its side ends."""
        try:
            return t.result()
        except (asyncio.CancelledError, Budget):
            return None
        except Exception as e:  # noqa: BLE001
            if t is proof:
                raise
            ctx.get("log", print)(f"{name(claim)}: the search on the negation failed: {type(e).__name__}: {e}"[:300])
            faults.fault(f"Formaliser ({name(claim)}: the negation)", f"{type(e).__name__}: {e}")
            return None

    proof = asyncio.create_task(run_search(on_turn))
    waiter = asyncio.create_task(begun.wait())
    try:
        while True:
            watch = [t for t in (proof, side.get("task")) if t and not t.done()] + ([waiter] if not waiter.done() else [])
            await asyncio.wait(watch, return_when=asyncio.FIRST_COMPLETED)
            other = side.get("task")                # read after the wait: the proof search starts it on its 30th turn
            if other and other.done() and (r := value(other)) and r.get("accepted"):
                return r                        # refuted: the proof search is stopped below
            if proof.done():
                found = value(proof)
                if after and not found and not other:
                    start("the proof search ended without a proof")     # before the negation's turn came
                    other = side["task"]
                if found and (found.get("accepted") or found.get("type") == "search") or not other or other.done():
                    return found
                await asyncio.wait([other])     # the proof search gave up: the negation has its turns to the end
                r = value(other)
                return r if r and r.get("accepted") else found
    finally:                                    # the side that lost stops before the job ends, so nothing writes after it
        losing = [t for t in (proof, side.get("task"), waiter) if t and not t.done()]
        for t in losing:
            t.cancel()
        await asyncio.gather(*losing, return_exceptions=True)
        if not asyncio.current_task().cancelling():
            if side.get("task") in losing:
                await work.note("negation", "stopped", reason="the proof search found a proof first")
            if proof in losing:
                await work.note("proof", "stopped", reason="the negation was proved first")


def reformalise_reason(cur: dict, claims: list[dict], earlier: list[dict]) -> str:
    """Why the earlier statement is being replaced, for the Formaliser to read under the claim: the mathematician's notes on
    the row, and when the kernel refuted it, the proof of its negation."""
    notes = "".join(f"\n- {n.get('ref')}: {n.get('prose')}" for n in notes_for(cur, claims))
    r = refutation(cur, {e["id"]: e for e in earlier})
    return ((f"The mathematician's notes on this row:{notes}\n" if notes else "")
            + (f"The kernel refuted the signed statement by proving its negation:\n```lean\n{r['proof'].strip()}\n```\n" if r else "")).strip()


def stale_reason(stale: list[dict], earlier: list[dict]) -> str:
    """For a Re-formalize of a row whose statement was written with a definition since forgotten or replaced: what changed,
    and that the earlier statement may stand if the change does not touch it."""
    what = "; ".join(f"{s.get('ref')} {s.get('why')}" for s in stale)
    lean = earlier[-1]["lean"].strip() if earlier else ""
    return (f"The earlier statement was written with definitions the page has changed since ({what}). State the claim as the "
            "page now reads. If the earlier statement already says exactly that, state it again unchanged:\n"
            f"```lean\n{lean}\n```") if lean else ""


async def work_plan(ctx: dict, parent: dict, *, request_id: str | None = None, reply_id: str | None = None,
                    only: str | None = None, rule: dict | None = None, signer: str | None = None) -> str:
    """The parent's Formalise (R-90): the
    parent and every adopted step of its selected answer (`reply_id`) without a statement get one, all from one call of
    the Formaliser (formaliser.formalise_chain), so that the same object has the same name and type throughout; each then
    awaits its own signature (R-10). Rows already stated are given to the call as they stand; a row already proved is left
    alone. `only`: a step adopted after the parent was stated, formalised alone, shown the others' statements."""
    bus, llm_for, kernel, log = (ctx[k] for k in ("bus", "llm_for", "kernel", "log"))
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == parent["id"]), None)
    if not cur:
        return "gone"
    if reply_id is None:
        req = next((r for r in (cur.get("record") or {}).get("requests") or [] if r.get("id") == request_id), None)
        reply_id = (req or {}).get("replyId")
    if not reply_id:
        return "no plan named"

    async def first_note(agent: str, text: str, done: bool = False) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": cur["id"], "author": agent, "agent": agent,
                          "lane": "formal", "text": text, "done": done})
    if await formalise_first(ctx, cur, state, kinds=("definition", "assumption"), rule=rule or {}, signer=signer, progress=first_note):
        state = await bus.state()
        cur = next((c for c in state["claims"] if c["id"] == parent["id"]), cur)
    chain = plan_of(state["claims"], reply_id, cur)
    stmts = {e["id"]: e for e in await _events(bus, "statement")}
    fixed, refuted, todo = plan_split(chain, stmts)
    if only:
        todo = [c for c in todo if c["id"] == only]
    if not todo:
        return "every row of the plan is stated"

    async def note(c: dict, text: str, done: bool = False) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": c["id"], "author": "Formaliser", "agent": "Formaliser",
                          "lane": "formal", "text": text, "done": done})
    working_on(f"the plan's {len(todo)} rows")
    mine = (ctx.get("at_work") or {}).get(MY_WORK.get())
    if mine is not None:
        mine["rows"] = [c["id"] for c in todo]
    ctx.setdefault("plan_rows", {})[cur["id"]] = {c["id"] for c in todo}          # a forget of every one of them stops the job
    for c in todo:
        if c["id"] != cur["id"]:                # the job's own row has the lane's note already, closed by the driver
            # what is happening, in the present: a step's own Formalise must not read as done by the parent's
            par = cur.get("ref") or cur["short"]
            await note(c, f"formalising, shown {par}'s statement" if only else f"formalising, in one call with {par}")
    earlier = [e for e in stmts.values()]
    gaps_all = await _events(bus, "gap")
    versions = {c["id"]: len([e for e in earlier if e.get("claimId") == c["id"]]) + 1 for c in todo}
    sketch = next((c.get("sketch") for c in chain if c.get("sketch")), None) or {}
    try:
        got = await formaliser.formalise_chain(bus, llm_for("formaliser"), kernel, cur, todo, state["claims"], fixed=fixed, refuted=refuted, verifier=llm_for("verifier"),
                                               versions=versions, argument=sketch.get("argument") or "", log=log,
                                               refuters=page_refuters(state["claims"], stmts),
                                               # a step formalised alone has the job's notes in its own detail, not
                                               # its parent's, which would read "reading the Lean back" for good
                                               progress=lambda t: note(todo[0] if only else cur, t),
                                               page_calls=int(ctx["budgets"].get("tools", {}).get("page_calls", 8)), sage_llm=llm_for("sage") if pipeline.load() == "sage" else None,
                                               row_tasks=ctx.setdefault("plan_row_tasks", {}))
    finally:
        for c in todo:
            if c["id"] != cur["id"]:
                await note(c, "stated" if only else f"stated with {cur.get('ref') or cur['short']}", done=True)
    stated = 0
    for c in todo:
        r = got.get(c["id"])
        if r and r.get("type") == "statement":
            stated += 1
        elif r and r.get("gap"):
            n = len([e for e in earlier if e.get("claimId") == c["id"]]) + len([g for g in gaps_all if g.get("claimId") == c["id"]]) + 1
            await bus.append({"type": "gap", "id": new_id("gp"), "claimId": c["id"], "author": "formaliser", "text": r["gap"],
                              "version": n, "temperature": 0.2, "model": r.get("model")})
    log(f"{name(cur)}: plan of {len(chain)} rows, {stated} of {len(todo)} stated; awaiting signatures")
    return f"{stated} of {len(todo)} statements · each awaits its signature"


async def work_genius(ctx: dict, claim: dict, *, verb: str, request_id: str | None = None) -> str:
    """A question's answer ("answer": unasked, R-53, or with the request of a question the Chair wrote for the
    mathematician) or a tap on "ideas": one `reply` under the claim."""
    bus, log, llm_for, budgets = ctx["bus"], ctx["log"], ctx["llm_for"], ctx["budgets"]

    async def progress(agent: str, text: str, done: bool = False):
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": agent.lower(), "agent": agent,
                          "lane": "genius", "text": text, "done": done})
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if not cur:
        return "gone"
    exp, fig = budgets.get("experimenter", {}), budgets.get("figure", {})
    tools = {"online": ctx.get("online"), "sandbox": ctx.get("sandbox"), "verifier_llm": llm_for("verifier"), "experimenter_llm": llm_for("experimenter"), "librarian_llm": llm_for("librarian"),
             "kernel": ctx.get("kernel"), "search": services,
             "experiment_kw": dict(turns=int(exp.get("turns", 4)), wall_s=float(exp.get("wall_s", 60))),
             "figure_kw": dict(turns=int(fig.get("turns", 3)), wall_s=float(fig.get("wall_s", 60)))}
    earlier = ((cur.get("record") or {}).get("replies") or {}).get("answer")
    prior = (f"A quick answer from memory was shown to the mathematician, who asked you to try harder: “{earlier.get('short')}” Treat it as a hint, "
             f"not as a fact.") if verb == "try harder" and earlier else None
    if verb == "ideas":
        # a new Ideas is told the previous selected answer and what became of it: its objections still
        # standing, and per step adopted, hidden, proved, refuted or turns spent, not just the word "ideas" in the index
        rec_ = cur.get("record") or {}
        await since.enrich(bus, [cur], now=state["claims"])     # the earlier answers, then and now (R-221)
        asked = next((e for e in await _events(bus, "request") if e.get("id") == request_id), None) if request_id else None
        before = outcome_block(cur, state["claims"], (rec_.get("tree") or {}).get("nodes"),
                               evidence=[e for e in await _events(bus, "evidence") if e.get("claimId") == cur["id"] and e.get("node")],
                               search=rec_.get("search"), failed=list((asked or {}).get("failed") or []))
        if before:
            prior = (f"{before}\n\nDo not lean on a step that failed; group the steps and judge their difficulty again in the light "
                     "of what became of them. Build on what the kernel proved, by name; split a step that was too big; state again "
                     "what was only wrong as stated.")
            if costly_before(rec_):
                prior += ("\n\nAn earlier plan's forecast said its Prove would go past the hold or not fit today. Give a plan "
                          "whose costly steps are avoided or replaced: for example a route that names a Mathlib theorem instead "
                          "of an explicit computation, or fewer and larger steps where the costly ones were concrete. Say in "
                          "your short what you changed and why.")
    bound = work.bind(bus, cur["id"], log=log, author="genius")      # the row's overview of the Genius's stages (R-294)
    try:
        async with ctx["genius_slots"]:                 # a few at a time: the thorough stage is a long reasoning call and a verification loop
            reply = await genius.answer(bus, llm_for("genius"), llm_for("verifier"), tools, cur, state["claims"],
                                        mode="ideas" if verb == "ideas" else "answer", request_id=request_id, thorough=verb == "try harder", prior=prior,
                                        asked=verb != "answer" or request_id is not None,   # a tap, "answer" included; an unasked answer is not
                                        budget=budgets.get("genius", {}), log=log, progress=progress)
    except Exception as e:
        await work.failed(f"{type(e).__name__}: {e}")
        raise
    finally:
        work.unbind(bound)
    if verb != "answer" and reply.get("id") and reply.get("steps") and cur.get("kind") != "question":
        # the plan's forecast, from the rates: where its Prove would most likely end (doc/spec/4-proof/forecast.md)
        in_background(ctx, forecast_live.emit(ctx, cur["id"], reply["id"], "plan"))
    return f"{reply['outcome']}, " + ("quick" if reply.get("stage") == "quick" else f"{reply['rounds']} rounds")


def costly_before(rec: dict) -> bool:
    """An earlier plan on the row whose last forecast was a red cross or a warning sign (doc/spec/4-proof/forecast.md)."""
    return any(((a.get("forecast") or {}).get("sign") in ("cross", "warn")) for a in rec.get("answers") or [])


async def work_attack(ctx: dict, claim: dict, *, request_id: str | None = None) -> str:
    """A tap on "attack": the Critic, on the page's Critic model, tries to break the row; one `reply` of mode
    "attack" under it, on a lane of its own."""
    bus, llm_for, budgets = ctx["bus"], ctx["llm_for"], ctx["budgets"]

    async def progress(agent: str, text: str, done: bool = False):
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": agent.lower(), "agent": agent,
                          "lane": "critic", "text": text, "done": done})
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim["id"]), None)
    if not cur:
        return "gone"
    exp = budgets.get("experimenter", {})
    tools = {"sandbox": ctx.get("sandbox"), "experimenter_llm": llm_for("experimenter"),
             "experiment_kw": dict(turns=int(exp.get("turns", 4)), wall_s=float(exp.get("wall_s", 60)))}
    reply = await critic.attack(bus, llm_for("verifier"), tools, cur, state["claims"], request_id=request_id,
                                budget=budgets.get("attack", {}),
                                log=ctx["log"], progress=progress)
    return reply["outcome"]


async def work_redraw(ctx: dict, claim: dict, *, request_id: str | None = None) -> str:
    """A tap on Redraw: the row's ink read again and drawn again beside it, by whoever drew it."""
    bus = ctx["bus"]

    async def progress(agent: str, text: str) -> None:
        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": claim["id"], "author": agent.lower(), "agent": agent,
                          "lane": "genius", "text": text, "done": False})
    fig = ctx["budgets"].get("figure", {})
    return await figure.redraw(bus, claim, llm_for=ctx["llm_for"], sandbox=ctx.get("sandbox"), request_id=request_id, log=ctx["log"],
                               progress=progress, figure_kw=dict(turns=int(fig.get("turns", 3)), wall_s=float(fig.get("wall_s", 60))))


def request_done(request: dict, record: dict) -> bool:
    """A request the agents finished: a certificate, or a stopped or skipped search, for the claim is newer
    than it; for a formalise or a re-formalise, a newer statement; for any formal verb, a newer `gap` (the
    Formaliser's word that Mathlib has nothing to state the claim with). Requests live in the fold, so a restarted
    driver must not work them again (a replayed formalise tap, already answered by its statement, would be undone by the
    Re-formalize tap replayed after it on the same lane); a search left `running` by a driver that died is not finished
    and is taken up again."""
    t = int(request.get("t0") or 0)
    if request.get("ended"):                       # its job left its `told`, whatever came of it
        return True
    if request.get("verb") in HINT_VERBS:          # a hint ends in its hint, or in its job's record
        return any(h.get("requestId") == request.get("id") for h in (record or {}).get("hints") or []) \
            or any(d.get("requestId") == request.get("id") for d in (record or {}).get("told") or [])
    if request.get("verb") in EXERCISE_VERBS + VERIFY_VERBS:      # Check answer, verify: in its job's record, whatever came of it
        return any(d.get("requestId") == request.get("id") for d in (record or {}).get("told") or [])
    if request.get("verb") in PLAN_VERBS:          # a plan's job ends in its record, whatever it stated
        return any(d.get("requestId") == request.get("id") for d in (record or {}).get("told") or [])
    if request.get("verb") in FIGURE_VERBS:        # a Redraw ended: its figure is on the page, or its job left its record
        return any(f.get("requestId") == request.get("id") for f in (record or {}).get("figures") or []) \
            or any(d.get("requestId") == request.get("id") for d in (record or {}).get("told") or [])
    if request.get("verb") in GENIUS_VERBS + CRITIC_VERBS + ANSWER_VERBS:
        return any(r.get("requestId") == request.get("id") for r in ((record or {}).get("replies") or {}).values())
    if request.get("verb") in EXPERIMENTER_VERBS:
        return any(e.get("requestId") == request.get("id") for e in (record or {}).get("evidence") or [])
    if request.get("verb") in LIBRARIAN_VERBS + RESEARCH_VERBS:
        return any(l.get("requestId") == request.get("id") for l in (record or {}).get("literature") or [])
    gap = (record or {}).get("gap")
    if gap and int(gap.get("t0") or 0) >= t:
        return True
    statement = (record or {}).get("statement")
    if statement and int(statement.get("t0") or 0) >= t and request.get("verb") in ("formalise", "reformalise"):
        return True                             # both ask for a statement, and a newer one answers them
    if request.get("verb") == "reformalise":    # only a new statement (or a gap, above) answers a re-formalization
        return False
    # A formalise tap on a row already signed is answered by the skipped search that says so: otherwise it counts as
    # unanswered, a restarted driver works it again, and a Re-formalize tapped meanwhile lands on that job as a second
    # tap, an undo, and is lost.
    cert = (record or {}).get("certificate")
    if cert and int(cert.get("t0") or 0) >= t:
        return True
    search = (record or {}).get("search")
    return bool(search and int(search.get("t0") or 0) >= t and search.get("status") in ("stopped", "skipped", "conditional"))


def tap_stops(tap: str | None, running_answers: str | None) -> bool:
    """Whether a tap on a busy lane stops the job running there (R-76: a second tap on a running verb stops it). Only when
    that job answers a tap of its own; a job no tap started (a signature's closing turn, an assembly, a plan's lemmas
    signed) is not the verb tapped twice, so the tap waits for it and then runs. A call with no
    tap of its own (a signature resuming its verb) never stops anything here: its caller queues it."""
    return bool(running_answers) or not tap


async def interactive_loop(ctx: dict, claims: list[dict], *, idle: float, report: dict) -> str:
    """Work as the page asks (plan M5), and nothing blocks (`doc/spec/8-invariants/invariant-8.md`): every trigger is its
    own task. A `request` with a worked verb (taken from the fold too, so a tap before this process
    started counts) starts that claim's job; a `signature` resumes the claim's last worked verb; a new
    lasso goes to the Conjecturer at once. Jobs on different claims run concurrently, one job per claim at
    a time with the next verb queued; the kernel's own semaphore is the only serialisation. Every other
    verb is logged once as not in this cut. Returns why the loop ended: idle with nothing running, or
    the budget."""
    bus, log = ctx["bus"], ctx["log"]
    # shared with every job's copy of ctx (begin_told): a plan's rows and its steps' own tasks, which a forget reaches
    ctx.setdefault("plan_rows", {})
    ctx.setdefault("plan_row_tasks", {})
    register: dict = ctx.setdefault("at_work", {})     # one record per running thing (agents/context.AT_WORK): every task inherits it
    AT_WORK.set(register)
    TAP_ANSWERS.set(tap_answers := ctx.setdefault("tap_answers", {}))
    notices.listen(bus, log=log)                # a refusal for want of consent, in any job: the Chair's notice (R-107)
    definitions.PAGE_LOCK.set(asyncio.Lock())   # one writer per definition's name (formaliser.settled)
    restated: set[str] = set()                  # statements left on a version that lost, taken up (`restate_lost`)
    handled: set[str] = set()
    noted: set[str] = set()
    seen_recs: set[str] = set()
    seen_sigs: set[str] = set()
    seen_certs: set[str] = set()
    seen_forgets: set[str] = set()              # the bus keeps every event in its inbox: each one is handled once
    jobs: dict[tuple, asyncio.Task] = {}        # (claim id, lane) -> the running job
    queued: dict[tuple, list] = {}              # (claim id, lane) -> [(claim, verb, why, request id)] to run after the current job
    reads: set[asyncio.Task] = set()
    stop: list[str] = []
    asked: set[str] = set()                     # questions given to the Genius by this driver
    reviewed: set[str] = set()                  # the reviews of a change whose work this driver started (agents/review.py)
    review_run: list = [None]                   # (the review, its job, its lane's key): the job stops when the review closes
    offered: set[str] = set()                   # copied statements whose old proof was offered to the kernel
    explained: set[str] = set()                 # certificates of proofs a program offered whose breakdown this run asked for
    resets_seen: set[str] = set()               # resets of the page this driver has acted on (or that came before it)
    start_seq = int((await bus.state()).get("seq") or 0)
    ctx.setdefault("background", set())
    await certify_unanswered(ctx)               # a restart cut their check: certified again, in the background (R-272)
    gcfg = ctx["budgets"].get("genius", {})
    since = int(ctx.get("since") or 0)
    ctx.setdefault("genius_slots", asyncio.Semaphore(int(gcfg.get("max_concurrent", 2))))
    seen_claims: set[str] = set()
    job_ids: dict[tuple, str] = {}              # (claim, lane) -> the running job's id, which an undo names
    job_request: dict[tuple, tuple] = {}        # (claim, lane) -> (the request its running job answers, when it began)
    undoing: set = set()                        # lanes being undone right now
    undo_taps: dict[tuple, list] = {}           # and the taps that asked for it, withdrawn together
    # the Chair (agents/chair.py): one turn at a time on the page's `chair` lane; a message sent while a turn
    # runs stops it, and the next turn answers every message since the Chair's last reply, unless the turn has acted: then
    # it is a task (doc/spec/5-agents/chair.md) and the message goes in at its next step. The Critic's readings
    # of a reply, asked for in the thread, are tasks of their own.
    chair_seen: set[str] = set()
    chair_turn: list = [None]
    chair_task: list = [None]                   # the running turn's chair.Task: its inbox, the jobs it started
    # a tutor page has two conversations (R-284): the lesson, the tutor's, on the turn above, and the Chair's beside it,
    # one turn at a time of its own, so that a question to the Chair never stops a step of the lesson nor waits for it
    aside_turn: list = [None]
    aside_task: list = [None]
    aside_stopping = False                      # the Chair's turn beside the lesson was stopped by the mathematician's button
    critics: set[asyncio.Task] = set()
    ccfg = ctx["budgets"].get("chair", {})

    def chair_llm(role: str):
        return ctx["llm_with"](role, chair_settings[0]) if ctx.get("llm_with") else ctx["llm_for"](role)

    async def chair_kw(aside: bool = False) -> dict:
        """What a Chair turn is given beside its model: on a tutor page the tutor's caps ([tutor] over
        [chair]), the Critic that reads a reply stating a result before it is shown, and what it draws with. The Chair's
        own turn beside the lesson (`aside`, R-284) is given what it has on a research page."""
        st = await bus.state()
        if aside:
            return {"budget": ccfg, "aside": True}
        if not tutor_page.is_tutor(st):
            return {"budget": ccfg}
        fig = ctx["budgets"].get("figure", {})
        # and what looks up the results it remembers before the reply is shown (R-152), as the Genius's are
        return {"budget": {**ccfg, **ctx["budgets"].get("tutor", {})}, "critic_llm": chair_llm("verifier"),
                "librarian_llm": chair_llm("librarian"), "online": ctx.get("online"),
                "experimenter_llm": chair_llm("experimenter"), "figure_sandbox": ctx.get("sandbox"),
                "figure_kw": dict(turns=int(fig.get("turns", 3)), wall_s=float(fig.get("wall_s", 60)))}
    chair_settings: list = [None]

    watches: dict[str, dict] = {}               # a Chair reply that started work, until that work has ended and it has followed up
    offers_asked: set[str] = set()              # the choices of definitions the Chair was asked about in this run
    sources_gone_on: set = set()                # (reply, last fetch's end) the Chair was given a turn on in this run (R-289)
    stopping = False                            # the turn running was stopped by the mathematician's button
    seen_stops: set[str] = set()
    seen_halts: set[str] = set()                # "cancel all" at a hold (R-108): every job here, as a second tap
    halted: set = set()                         # the readings a cancel-all stopped: each says so on its region

    def watch(out: dict | None) -> None:
        """A reply that started work it did not wait for: followed up when that work has ended."""
        if out and any(not s.get("wrote") and not s.get("waited") for s in out.get("started") or []):
            watches[out["id"]] = out

    def slot(aside: bool) -> tuple[list, list]:
        """The turn and the task of one of the page's conversations: the Chair's beside a lesson, or the page's own."""
        return (aside_turn, aside_task) if aside else (chair_turn, chair_task)

    def leftovers(task, aside: bool = False) -> None:
        """Messages that came after a task's last step: a turn of their own."""
        if task.inbox:
            slot(aside)[0][0] = asyncio.create_task(chair_job(list(task.inbox), aside))

    async def chair_job(says: list[dict], aside: bool = False) -> None:
        task = slot(aside)[1][0] = chair.Task()
        mark = {"aside": True} if aside else {}
        set_page_render(ctx.get("records_sandbox"))     # paper.look: the Chair's own sandbox, on a machine the author controls
        try:
            out = await chair.turn(bus, chair_llm("chair"), says, log=log, task=task, sandbox=ctx.get("records_sandbox"),
                                   kernel=ctx.get("kernel"), search=services, **(await chair_kw(aside)))
            watch(out)
            leftovers(task, aside)
        except asyncio.CancelledError:
            log(f"chair: the turn on {len(says)} message(s) ended: "
                + ("stopped by the mathematician" if (aside_stopping if aside else stopping) else "a new message came"))
            if asyncio.current_task() in halted:    # cancelled at a hold: the thread says so, and a new message asks again
                halted.discard(asyncio.current_task())
                with contextlib.suppress(Exception):
                    await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "reply", "sayIds": [s["id"] for s in says],
                                      "text": "Cancelled with all agent work at a hold. Write again to have it answered; these messages go with it.",
                                      "cancelled": True, **mark})
            raise
        except Exception as e:  # noqa: BLE001
            faults.fault("Chair", f"{type(e).__name__}: {e}")
            await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "reply", "sayIds": [s["id"] for s in says],
                              "text": f"I could not answer: {type(e).__name__}: {e}.", "error": f"{type(e).__name__}: {e}", **mark})

    async def followup_job(reply: dict) -> None:
        """The work a Chair reply started has ended: the Chair checks the outcome, and may start the next step, in the
        conversation the reply is in."""
        aside = bool(reply.get("aside"))
        try:
            task = slot(aside)[1][0] = chair.Task()
            set_page_render(ctx.get("records_sandbox"))
            out = await chair.follow_up(bus, chair_llm("chair"), reply, log=log, task=task, **(await chair_kw(aside)))
            watch(out)
            leftovers(task, aside)
        except asyncio.CancelledError:
            if not (aside_stopping if aside else stopping):       # the mathematician wrote meanwhile: it follows up after that turn
                watches[reply.get("watchKey") or reply["id"]] = reply
            raise
        except Exception as e:  # noqa: BLE001
            faults.fault("Chair (following up)", f"{type(e).__name__}: {e}")

    async def sources_job(reply_id: str, srcs: list[dict], key) -> None:
        """Fetches a Chair reply proposed have ended: the Chair goes on with the request, unasked (R-289)."""
        try:
            task = chair_task[0] = chair.Task()
            set_page_render(ctx.get("records_sandbox"))
            out = await chair.sources_follow_up(bus, chair_llm("chair"), reply_id, srcs, log=log, task=task, **(await chair_kw()))
            watch(out)
            leftovers(task)
        except asyncio.CancelledError:
            if not stopping:                         # the mathematician wrote meanwhile: it goes on after that turn
                sources_gone_on.discard(key)
            raise
        except Exception as e:  # noqa: BLE001
            faults.fault("Chair (going on from a fetch)", f"{type(e).__name__}: {e}")

    async def offers_job(choice: dict) -> None:
        """Two or more offers to replace one signed definition: the Chair explains the choice, unasked."""
        try:
            chair_task[0] = task = chair.Task()
            await chair.offer_choice(bus, chair_llm("chair"), choice, log=log, task=task, **(await chair_kw()))
            leftovers(task)
        except asyncio.CancelledError:
            offers_asked.discard(choice["key"])      # the mathematician wrote meanwhile: asked again after that turn
            raise
        except Exception as e:  # noqa: BLE001
            faults.fault("Chair (a choice of definitions)", f"{type(e).__name__}: {e}")

    fixing: list = [None]                       # the running Fix's id (R-265), while this driver runs its rounds
    fix_settled: set = set()                    # Chair turns of a Fix seen done: the next scan, with their requests, decides

    async def fix_job(fx: dict, round_: int) -> None:
        """One round of a Fix: a Chair turn on the Fix's goal, its changes accepted in advance by the tap."""
        try:
            chair_task[0] = task = chair.Task()
            await chair.turn(bus, chair_llm("chair"), [fix_round.goal(fx, round_)], log=log, task=task,
                             sandbox=ctx.get("records_sandbox"), kernel=ctx.get("kernel"), search=services,
                             fix={"id": fx["active"]["id"], "round": round_}, **(await chair_kw()))
            leftovers(task)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            faults.fault("Chair (Fix)", f"{type(e).__name__}: {e}")

    async def fix_scan(state: dict) -> None:
        """A running Fix: when the page is quiet (no Chair turn, no job), its next round, or its end."""
        fx = state.get("fix") or {}
        act = fx.get("active")
        fixing[0] = act["id"] if act else None
        if not act:
            return
        turn_ = chair_turn[0]
        if turn_ and not turn_.done():
            return
        if turn_ is not None and id(turn_) not in fix_settled:
            fix_settled.add(id(turn_))          # the turn just ended: its requests reach the fold by the next scan
            return
        if any(not t.done() for t in jobs.values()) or queued:
            return
        step, why = fix_round.next_step(state, await bus.events())
        if step == "round":
            log(f"fix: round {fx['rounds'] + 1} of {fx['maxRounds']}")
            chair_turn[0] = asyncio.create_task(fix_job(fx, fx["rounds"] + 1))
        elif step == "end":
            log(f"fix: ended ({why})")
            await fix_round.end(bus, why, new_id=new_id)
            fixing[0] = None

    async def critic_job(say: dict) -> None:
        try:
            await chair.critic(bus, chair_llm("verifier"), say, budget=ccfg, log=log)
        except asyncio.CancelledError:
            if asyncio.current_task() in halted:    # cancelled at a hold: the reply offers the Critic again
                halted.discard(asyncio.current_task())
                with contextlib.suppress(Exception):
                    await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "critic", "sayIds": [say["id"]],
                                      "replyTo": say.get("critic"), "text": "The Critic's reading was cancelled at a hold.", "cancelled": True})
            raise
        except Exception as e:  # noqa: BLE001
            faults.fault("Critic (reading the Chair)", f"{type(e).__name__}: {e}")

    def chair_scan(state: dict) -> None:
        """Messages to the Chair the loop has not seen: a turn for those since its last reply, a reading for each Critic ask."""
        thread = state.get("thread") or []
        chair_settings[0] = state.get("settings")
        idle = not (chair_turn[0] and not chair_turn[0].done())
        wait_ms = float(ccfg.get("followup_wait_s", 1200)) * 1000
        answered = {e.get("situation") for e in thread if e["type"] == "chair" and e.get("situation") and not e.get("cancelled")}
        for choice in state.get("offerChoices") or []:   # a choice of definitions waits for the mathematician: the Chair speaks first
            if idle and choice["key"] not in answered and choice["key"] not in offers_asked:
                offers_asked.add(choice["key"])
                chair_turn[0] = asyncio.create_task(offers_job(choice))
                idle = False
        beside_idle = not (aside_turn[0] and not aside_turn[0].done())
        for rid, reply in list(watches.items()):         # work the Chair started has ended: its follow-up, one at a time
            late = time.time() * 1000 - int(reply.get("t0") or 0) > wait_ms     # or it never ends: follow up with what is there
            if not (late or chair.finished(reply, state)):
                continue
            if reply.get("aside") and beside_idle:       # in the conversation the reply is in (R-284)
                del watches[rid]
                aside_turn[0] = asyncio.create_task(followup_job(reply))
                beside_idle = False
            elif not reply.get("aside") and idle:
                del watches[rid]
                chair_turn[0] = asyncio.create_task(followup_job(reply))
                idle = False
        for rid, srcs in chair.sources_to_follow(state, since):    # fetches it proposed have ended: it goes on, one at a time
            key = (rid, max(int(x.get("updated") or 0) for x in srcs))
            if idle and key not in sources_gone_on:
                sources_gone_on.add(key)
                chair_turn[0] = asyncio.create_task(sources_job(rid, srcs, key))
                idle = False
        fresh = [e for e in thread if e["type"] == "say" and e["id"] not in chair_seen and int(e.get("ts") or 0) >= since]
        if not fresh:
            return
        chair_seen.update(e["id"] for e in fresh)
        fresh = [e for e in fresh if not e.get("stopReason")]   # why a turn was stopped: context for the next one, no turn of its own
        if not fresh:
            return
        for e in fresh:
            if e.get("critic"):
                t = asyncio.create_task(critic_job(e))
                critics.add(t)
                t.add_done_callback(critics.discard)
        nonlocal stopping, aside_stopping
        stopping = False
        # each conversation of the page on its own turn: the page's (a tutor page's lesson), and the Chair's beside a lesson
        for aside, mine in ((False, tutor_page.lesson(thread)), (True, tutor_page.asides(thread))):
            new = [e for e in fresh if not e.get("critic") and bool(e.get("aside")) == aside]
            if not new:
                continue
            # a reply cancelled at a hold answered nothing: the messages before it go with the next turn
            last = max((i for i, e in enumerate(mine) if e["type"] == "chair" and e.get("role", "reply") == "reply" and not e.get("cancelled")), default=-1)
            says = [e for e in mine[last + 1:] if e["type"] == "say" and not e.get("critic")]
            if aside:
                aside_stopping = False
            if not says:
                continue
            turn_, task_ = slot(aside)
            running = turn_[0]
            if running and not running.done() and task_[0] is not None and task_[0].acting:
                # a task goes on: what came is read at its next step, the answer to it in the task's reply
                task_[0].inbox += new
                log(f"chair: {len(new)} message(s) during a task, read at its next step")
                continue
            if running and not running.done():
                running.cancel()
            turn_[0] = asyncio.create_task(chair_job(says, aside))

    async def job(claim: dict, verb: str, why: str, request_id: str | None = None) -> None:
        t_claim = time.monotonic()
        key = (claim["id"], lane_of(verb))
        # which tap this job answers and when it began: a second tap names the tap when it undoes it, and the wall clock
        # bounds what the undo may take back to this job's own life (server/store.withdrawn)
        job_request[key] = (request_id, int(time.time() * 1000))
        log(f"{name(claim)}: {verb} ({why})")
        register[key] = {"ref": claim.get("ref") or claim.get("short"), "agent": AGENT_OF_LANE.get(key[1], "driver"), "verb": verb, "since": time.time()}
        MY_WORK.set(key)
        failed = faults.collect()                          # what goes wrong anywhere in this job's chain (agents/faults.py)
        # every model call of this job is counted, its first prompt kept, and its tokens shown live on the row
        ctx_job, told = await begin_told(ctx, claim, JobTicker(bus, claim["id"], key[1], verb).tick, lane=key[1])
        job_ids[key] = told.job
        if key[1] == "formal":
            told.pipeline = pipeline.load()               # which statement stage this job ran under (the gear's)
        status = "cancelled"
        try:
            if key[1] == "librarian":
                status = await work_librarian(ctx_job, claim, verb=verb, request_id=request_id)
            elif key[1] == "research":          # a long search under a budget target (agents/research.py)
                tap = next((r for r in (claim.get("record") or {}).get("requests") or [] if r.get("id") == request_id), None)
                status = await research.work(ctx_job, claim, request_id=request_id or f"script-{claim['id']}", told=told, request=tap)
            elif key[1] == "experimenter":
                status = await work_experiment(ctx_job, claim, verb=verb, request_id=request_id)
            elif verb in FIGURE_VERBS:
                status = await work_redraw(ctx_job, claim, request_id=request_id)
            elif verb in PLAN_VERBS:
                status = await work_plan(ctx_job, claim, request_id=request_id)
            elif verb in HINT_VERBS:            # an exercise's hint, on the Genius's lane
                status = await exercise.hint(ctx_job, claim, request_id=request_id)
            elif verb in VERIFY_VERBS:          # a tutor's derived result proved (R-153)
                status = await exercise.verify(ctx_job, claim, request_id=request_id, briefing=prover_briefing(ctx_job, ctx_job["bus"], ctx_job.get("kernel")))
            elif key[1] == "exercise":          # Check answer (R-148)
                status = await exercise.check(ctx_job, claim, request_id=request_id, briefing=prover_briefing(ctx_job, ctx_job["bus"], ctx_job.get("kernel")))
            elif key[1] == "genius":
                status = await work_genius(ctx_job, claim, verb=verb, request_id=request_id)
            elif key[1] == "critic":
                status = await work_attack(ctx_job, claim, request_id=request_id)
            elif key[1] == "section":           # an editing note's section (R-282): no tap starts it
                try:
                    status = await editing.write_section(ctx_job, claim)
                finally:                        # judged or not, the fold says whether it still waits: a note forgotten
                    asked.discard(claim["id"])  # meanwhile and brought back is taken up again
            elif key[1] == "review":            # a reviewed change (agents/review.py): no tap starts it
                status = await review_job.work(ctx_job, claim, request_id=request_id)
            else:
                status = await work_claim(ctx_job, claim, verb=verb)
        except (assemble.OutsidePage, assemble.NotRead) as e:   # what stopped it, said on the row (formalise again; a part Lean did not read)
            status = f"stopped: {e}"
            faults.fault(f"{AGENT_OF_LANE.get(key[1], 'driver')} ({name(claim)}: {verb})", str(e))
        except Exception as e:  # noqa: BLE001
            status = f"failed: {type(e).__name__}"          # the fault is the log line (agents/faults.py)
            faults.fault(f"{AGENT_OF_LANE.get(key[1], 'driver')} ({name(claim)}: {verb})", f"{type(e).__name__}: {e}")
        finally:                                # the record of what the job was told, whichever way it ended (a second tap included)
            register.pop(key, None)
            await end_told(ctx, claim, told, lane=key[1], verb=verb, status=status, seconds=time.monotonic() - t_claim, request_id=request_id)
            if told.forecast:                   # the Prove's last forecast, set against where it ended: awaited, at most
                # 15 s, so that a driver ending with its jobs (a scripted run's ceiling) still writes it
                with contextlib.suppress(Exception, asyncio.TimeoutError):
                    await asyncio.wait_for(forecast_live.end(ctx_job, claim["id"], told.forecast["replyId"], told, status=status,
                                                             first=told.forecast.get("first")), 15)
        log(f"{name(claim)}: {status}")
        # in the report before anything more is awaited: a page closed while the closing notes are written cancels the job
        # there, and its status is known already
        report["claims"].append({"ref": claim.get("ref"), "short": claim["short"], "verb": verb, "status": status, "seconds": round(time.monotonic() - t_claim, 1)})
        try:                                    # a lane's note must not outlive its job, whichever way the job ended
            cur = next((c for c in (await bus.state())["claims"] if c["id"] == claim["id"]), None)
            mine = [f for f in failed if f.get("kind") != "degraded"]
            for ev in closing_notes(claim["id"], key[1], status, faults.summary(failed), cur, faults.ended(), faults.first(failed), len(mine), verb):
                await bus.append(ev)
        except Exception as e:  # noqa: BLE001
            log(f"{name(claim)}: closing the {key[1]} note failed: {type(e).__name__}: {e}")
        job_request.pop(key, None)
        job_ids.pop(key, None)
        next_up(key)

    def next_up(key: tuple) -> None:
        """The lane's next waiting verb, if the lane is free: a queue, where one slot would be overwritten and stranded
        by a cancel."""
        waiting = queued.get(key)
        if waiting and not stop:
            claim, verb, why, rid = waiting.pop(0)
            if not waiting:
                queued.pop(key, None)
            job_request[key] = (rid, int(time.time() * 1000))
            jobs[key] = asyncio.create_task(job(claim, verb, why, rid))

    def enqueue(key: tuple, claim: dict, verb: str, why: str, rid: str | None) -> None:
        """Behind the running job; the same verb again takes the older one's place, as a newer tap does (`pending`)."""
        waiting = queued.setdefault(key, [])
        waiting[:] = [w for w in waiting if w[1] != verb]
        waiting.append((claim, verb, why, rid))

    def drop_queue(key: tuple) -> list[str]:
        """What waited on a lane, taken back with it: the requests, so that no later scan works them."""
        return [w[3] for w in queued.pop(key, []) if w[3]]

    async def undo(claim: dict, key: tuple, running: asyncio.Task, why: str = "stopped by a second tap") -> None:
        """A verb tapped on a lane that is already busy is an undo: the job stops and the row goes
        back to what it was before the tap that started it. Nothing new runs — tap once more for that. Only this lane is
        touched; the others go on working (invariant 8). The `cancel` event names both taps, the one being undone and the
        one that undid it, so neither is left standing in the fold for a later session to work (server/store.withdrawn)."""
        was, since = job_request.pop(key, (None, None))
        job = job_ids.pop(key, None)
        dropped = drop_queue(key)
        if not running.done():
            running.cancel()
            with contextlib.suppress(BaseException):        # its own error, if it had one, dies with it
                await running
        # every tap that landed while this ran is withdrawn with it, so an impatient hand does not leave a request behind
        taps = undo_taps.pop(key, [])
        undoing.discard(key)
        ev = {"type": "cancel", "id": new_id("cn"), "claimId": claim["id"], "author": "driver",
              "lane": key[1], "requestIds": [r for r in [was, *taps, *dropped] if r]}
        if since is not None:
            ev["since"] = since
        if job:
            ev["job"] = job
        await bus.append(ev)
        # what the kernel accepted, its breakdown and a verified passage stay (store.withdrawn): a tap finishes the rest
        log(f"{name(claim)}: {key[1]} {why}; the agent's own work in it is taken back, the kernel's word stays")

    def stop_row(claim: dict, why: str) -> None:
        """A row's own Prove stopped by code, as by a second tap, with why."""
        key = (claim["id"], "formal")
        running = jobs.get(key)
        if running and not running.done() and running is not asyncio.current_task() and key not in undoing:
            undoing.add(key)
            jobs[key] = asyncio.create_task(undo(claim, key, running, why=why))
    ctx["stop_row"] = stop_row

    async def end_task_jobs(task, state: dict) -> None:
        """Stop ends a Chair task and the jobs it started: each one undone as by a second tap, and a tap of the
        task's not yet taken up withdrawn, so no later scan works it. What the kernel accepted stays."""
        for s in (task.started if task else []):
            rid = s.get("requestId")
            if not rid:
                continue
            key = (s["claimId"], lane_of("answer" if s["verb"] == "ask" else s["verb"]))
            running = jobs.get(key)
            claim = next((k for k in state["claims"] if k["id"] == key[0]), {"id": key[0], "short": key[0]})
            if running and not running.done() and job_request.get(key, (None, None))[0] == rid and key not in undoing:
                undoing.add(key)
                jobs[key] = asyncio.create_task(undo(claim, key, running, why="stopped with the Chair's task"))
            elif rid not in handled:
                handled.add(rid)
                await bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1], "requestIds": [rid]})

    def told_chair(rid: str | None, word: str) -> None:
        fut = tap_answers.get(rid)
        if fut is not None and not fut.done():
            fut.set_result(word)

    def dispatch(c: dict, verb: str, why: str, request_id: str | None = None, by: str | None = None, stop: bool = False,
                 seen: dict | None = None, cancels: str | None = None) -> None:
        claim = next((k for k in claims if k["id"] == c["id"]), c)
        key = (claim["id"], lane_of(verb))
        running = jobs.get(key)
        if stop and cancels and not (running and not running.done() and job_request.get(key, (None, None))[0] == cancels):
            # a 🛑 names the tap it cancels: one waiting behind another job is taken out of the queue and the
            # running job goes on, not queued again; one never started or ended already is withdrawn
            waiting = queued.get(key) or []
            was_queued = any(w[3] == cancels for w in waiting)
            if was_queued:
                waiting[:] = [w for w in waiting if w[3] != cancels]
                if not waiting:
                    queued.pop(key, None)
            handled.add(cancels)
            log(f"{name(claim)}: '{verb}' cancelled " + ("while it waited for the job before it" if was_queued else "before it ran"))
            asyncio.create_task(bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1],
                                            "requestIds": [r for r in (cancels, request_id) if r]}))
            return
        if stop and not (running and not running.done()):
            # a Stop (the live line's button) only ever stops: with nothing running it starts nothing
            log(f"{name(claim)}: a Stop on '{verb}' with nothing running on the {key[1]} lane; nothing to do")
            asyncio.create_task(bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1],
                                            "requestIds": [request_id] if request_id else []}))
            return
        if running and not running.done() and by == "chair":
            # the Chair's tap never stops a job (R-76 is the mathematician's): a lane at work keeps its job
            log(f"{name(claim)}: the Chair asked for '{verb}' while the {key[1]} lane was at work; left as it is")
            told_chair(request_id, "left")
            asyncio.create_task(bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1],
                                            "requestIds": [request_id] if request_id else []}))
            return
        told_chair(request_id, "started")
        if running and not running.done() and not stop and seen is not None and key[1] not in (seen.get("lanes") or []):
            # the tap never saw this job (another tab, a tablet back on the network), so it is no second tap and
            # it cannot be a first: refused, and the row says so
            log(f"{name(claim)}: '{verb}' from a page that did not see the {key[1]} job running; left as it is")
            asyncio.create_task(bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1],
                                            "requestIds": [request_id] if request_id else []}))
            asyncio.create_task(bus.append({"type": "progress", "id": new_id("pg"), "claimId": key[0], "author": "driver", "agent": "driver", "lane": key[1],
                                            "text": "this was running already, so the tap started nothing; tap again to stop it"}))
            return
        if running and not running.done() and not stop and key not in undoing and (
                by == "driver" or not request_id or (register.get(key) or {}).get("verb") == "answer"
                or not tap_stops(request_id, job_request.get(key, (None, None))[0])):
            # the driver's own request or a scan is nobody's second tap (races B2, C2): it waits as well
            # a question's answer has no button to tap a second time, whether it was asked through the Chair or not: waited for.
            # the job running was started by no tap (a signature's closing turn, an assembly, a plan's lemmas signed), so this
            # tap is a first tap, not a second: it waits for that job and then runs; as a second tap it would stop the
            # signature's job and leave the row reading "proof search queued" for good
            enqueue(key, claim, verb, why, request_id)
            log(f"{name(claim)}: '{verb}' waits for the {key[1]} job no tap started (a question's answer, an assembly, a plan's lemmas)")
            return
        if running and not running.done():
            undo_taps.setdefault(key, []).append(request_id)
            if key not in undoing:              # taps during an undo join it; they do not start a second one
                undoing.add(key)
                # the job itself is handed over: jobs[key] is about to be the undo, and an undo must not cancel itself
                jobs[key] = asyncio.create_task(undo(claim, key, running, **({"why": "stopped by its Stop"} if stop else {})))
        else:
            # which tap the job answers is known from now, before the job has run a line: a Stop or a second tap in between
            # names it, so that a Stop right after a tap finds the job it started
            job_request[key] = (request_id, int(time.time() * 1000))
            jobs[key] = asyncio.create_task(job(claim, verb, why, request_id))

    def registered(key: tuple, ref, agent: str, verb: str, coro) -> asyncio.Task:
        """A running thing that is not a lane's job, in the register for as long as it runs."""
        register[key] = {"ref": ref, "agent": agent, "verb": verb, "since": time.time()}
        task = asyncio.create_task(coro)
        task.add_done_callback(lambda _: register.pop(key, None))
        return task

    seen_lassos: set[str] = set()
    paper_jobs: dict[str, asyncio.Task] = {}        # a page's papers being read (2026-10-13, agents/papers.py), by paper id
    seen_papers: set[str] = set()                   # the paper and Retry events already taken up

    def paper_scan(state: dict) -> None:
        """Papers waiting for their reading (attached, or Retry tapped): each read once at a time, as its own job."""
        for p in state.get("papers") or []:
            if p.get("forgotten") or p.get("state") != "queued" or not p.get("sha256"):
                continue
            running = paper_jobs.get(p["id"])
            if running and not running.done():
                continue
            log(f"paper {p.get('ref')} ({p.get('format')}, {p.get('bytes')} bytes): reading")
            paper_jobs[p["id"]] = registered(("paper", p["id"]), p.get("ref"), "Librarian", "reading a paper",
                                             papers_job.read_paper(ctx, p, ctx["budgets"].get("papers", {})))

    review_jobs: dict[str, asyncio.Task] = {}       # the page's sources being reviewed (R-290, agents/source_review.py), by review id

    def review_scan(state: dict) -> None:
        """Reviews of a Lean source the mathematician tapped: each its own job. One running that this driver has no job
        for was cut by a restart: it ends failed, saying so, and is not run again unasked (it may be what stopped it)."""
        for rv in state.get("reviews") or []:
            running = review_jobs.get(rv["id"])
            if running is not None:
                continue
            if rv.get("state") == "running":
                review_jobs[rv["id"]] = asyncio.create_task(bus.append({
                    "type": "reviewState", "id": new_id("rs"), "reviewId": rv["id"], "author": "formaliser", "t0": int(time.time() * 1000),
                    "state": "failed", "reason": "restart", "error": "the workspace restarted while it was being reviewed; ask the Chair again"}))
                continue
            if rv.get("state") != "queued":
                continue
            log(f"review {rv.get('ref')}: {rv.get('theorem')} in {rv.get('path')}")
            review_jobs[rv["id"]] = registered(("review", rv["id"]), rv.get("theorem"), "Formaliser", "reviewing a source",
                                               source_review.run(ctx, rv, ctx["budgets"].get("source_review", {})))

    report_jobs: dict[str, asyncio.Task] = {}       # the page's reports being written (agents/report_writer.py)
    report_seen: set = set()                        # the reports (and askings) already taken up, or found cut off
    seen_reports: set[str] = set()                  # the report events taken from the inbox
    report_why: dict[str, str] = ctx.setdefault("report_stop_why", {})

    def report_scan(state: dict) -> None:
        """A report asked for (the Report button, the Chair's page.do report): written as its own job. While the Chair asks
        the mathematician about the story, their next messages to the Chair are the answers, which this takes before the
        Chair's own scan sees them; a tap on Report then (`go`) writes with what there is. A second tap stops it (R-76)."""
        rcfg = ctx["budgets"].get("report", {})
        thread = state.get("thread") or []

        def start(r: dict, interview=None, may_ask=True, answers=()) -> None:
            settings = state.get("settings")
            llm_for = (lambda role: ctx["llm_with"](role, settings)) if ctx.get("llm_with") else ctx["llm_for"]
            log(f"report {r['id']}: writing" + (" from the mathematician's answers" if answers else " (asked to go on)" if not may_ask else ""))
            report_jobs[r["id"]] = registered(("report", r["id"]), "the page", "Chair", "report", report_writer.run(
                ctx, r, llm_for=llm_for, interview=interview, may_ask=may_ask, answers=list(answers), budget=rcfg))

        async def end(rid: str, status: str, **why) -> None:
            with contextlib.suppress(Exception):
                await bus.append({"type": "report", "id": new_id("rs"), "reportId": rid, "status": status, "author": "chair", **why})
        for r in state.get("reports") or []:
            rid, st = r["id"], r["status"]
            running = report_jobs.get(rid)
            if running and not running.done():
                if r.get("stopAsked"):
                    report_why[rid] = "stopped by a second tap"
                    running.cancel()
                continue
            if st == "requested" and rid not in report_seen:
                report_seen.add(rid)
                if r.get("stopAsked"):
                    asyncio.create_task(end(rid, "stopped", why="stopped by a second tap before it began"))
                else:
                    start(r)
            elif st == "running" and rid not in report_seen and running is None:
                report_seen.add(rid)            # a job this driver never ran: cut off when the last driver ended
                asyncio.create_task(end(rid, "failed", error="cut off: the page's driver ended while it was written (a restart); tap Report again"))
            elif st == "asking":
                key = (rid, r.get("updated"))
                if key in report_seen:
                    continue
                if r.get("stopAsked"):
                    report_seen.add(key)
                    asyncio.create_task(end(rid, "stopped", why="stopped while the Chair was asking"))
                    continue
                said = [m for m in thread if m.get("type") == "say" and int(m.get("ts") or 0) > int(r.get("updated") or 0)
                        and not m.get("critic") and not m.get("stopReason")]
                if said or r.get("go"):
                    report_seen.add(key)
                    chair_seen.update(m["id"] for m in said)      # the answers are the report's, not a turn of the Chair's
                    qa = [("\n".join(r.get("questions") or []), "\n".join(m.get("text") or "" for m in said))] if said else None
                    start(r, interview=qa, may_ask=False, answers=[m["id"] for m in said])

    async def read_ink(region: dict, state: dict) -> None:
        """A lasso of handwriting, read by the Conjecturer from its image (no recogniser, R-29): its reading is the
        record, then the rows. Typed text held whole in it goes along as exact (server/typed.lasso_reading)."""
        failed = faults.collect()
        lasso = {"lassoId": region["lassoId"], "strokeIds": region["strokeIds"]}
        try:
            await _read_ink(region, state, failed, lasso)
        except asyncio.CancelledError:
            if asyncio.current_task() in halted:   # cancelled at a hold: the region says so, and a new lasso reads it
                halted.discard(asyncio.current_task())
                with contextlib.suppress(Exception):
                    await bus.append({"type": "recognition", "id": new_id("r"), "lassoId": region["lassoId"], "strokeIds": region["strokeIds"],
                                      "author": "conjecturer", "kind": "group", "error": "not read · cancelled · lasso it again"})
            raise

    async def _read_ink(region: dict, state: dict, failed, lasso: dict) -> None:
        try:
            log(f"lasso {region['lassoId']}: {len(region['strokeIds'])} strokes; the Conjecturer reads the image")
            llm = ctx["llm_with"]("conjecturer", state.get("settings")) if ctx.get("llm_with") else ctx["llm_for"]("conjecturer")
            known = typed_text.lasso_reading(state, region["strokeIds"]).get("known") or []
            _rec, rows = await conjecturer.read_ink(bus, llm, lasso, state["claims"], known=known, log=log)
            claims.extend(rows)
        except Exception as e:  # noqa: BLE001
            faults.fault(f"Conjecturer (reading lasso {region['lassoId']})", f"{type(e).__name__}: {e}")
            try:
                await bus.append({"type": "recognition", "id": new_id("r"), "lassoId": region["lassoId"], "strokeIds": region["strokeIds"],
                                  "author": "conjecturer", "kind": "group", "error": f"not read: {faults.summary(failed) or type(e).__name__}"})
            except Exception:  # noqa: BLE001
                pass

    def lasso_scan(state: dict) -> None:
        """Lassoed regions waiting for their reading: each one read once, as its own task."""
        for g in state.get("regions") or []:
            if g.get("state") != "recognising" or g.get("recognitionId") or g.get("figure") or g["lassoId"] in seen_lassos or not g.get("strokeIds"):
                continue
            seen_lassos.add(g["lassoId"])
            t = asyncio.create_task(read_ink(g, state))
            reads.add(t)
            t.add_done_callback(reads.discard)

    async def read(rec: dict) -> None:
        if rec.get("error"):                    # a failed reading marks its region; there is nothing to read
            return
        if rec.get("author") == "conjecturer":   # its own reading of the image, with its rows already written
            return
        failed = faults.collect()
        try:
            state = await bus.state()
            if any(c.get("recognitionId") == rec["id"] for c in state["claims"]):
                return
            if rec.get("lassoId") and not any(r["lassoId"] == rec["lassoId"] for r in state.get("regions", [])):
                return                          # the region was forgotten before the Conjecturer got to it
            log(f"lasso {rec['id']}: {rec.get('kind')} of {len(rec.get('strokeIds', []))} strokes; reading")
            claims.extend(await read_lasso({**ctx, "faults": failed}, rec, state["claims"]))
        except Exception as e:  # noqa: BLE001
            faults.fault(f"Conjecturer (reading lasso {rec['id']})", f"{type(e).__name__}: {e}")
            try:
                await bus.append({"type": "progress", "id": new_id("pg"), "claimId": "", "recognitionId": rec["id"], "author": "conjecturer",
                                  "agent": "Conjecturer", "text": "not read: the chain failed", "done": True, "error": faults.summary(failed)})
            except Exception:  # noqa: BLE001
                pass

    def busy() -> bool:
        return (bool(fixing[0]) or any(not t.done() for t in jobs.values()) or any(not t.done() for t in reads) or any(not t.done() for t in critics)
                or any(not t.done() for t in paper_jobs.values())
                or any(not t.done() for t in report_jobs.values()) or any(not t.done() for t in ctx["background"])
                or bool(chair_turn[0] and not chair_turn[0].done()) or bool(aside_turn[0] and not aside_turn[0].done()) or bool(watches))

    async def take_signature(c: dict, m: dict) -> None:
        """A signature on row `c` (the event `m`, or the fold's record of it): Prove when it asks for the proof, else a note."""
        # a signature from "Sign and prove the plan" asks for the proof at once: a prove tap
        # sent after it would land on the lane while the signature's own job runs, and be an undo
        formal = [r["verb"] for r in (c.get("record") or {}).get("requests", []) if r["verb"] in ("formalise", "prove")]
        verb = "prove" if m.get("prove") else formal[-1] if formal else "formalise"
        st = (c.get("record") or {}).get("statement") or {}
        if st.get("trivial") and st.get("id") == m.get("statementId"):
            verb = "prove"          # Sign on a trivial statement starts its certificate check: nothing to search for (R-293)
        running = jobs.get((c["id"], "formal"))
        if verb != "prove":
            # the signature is Formalise's last step, so the Formaliser does not go on after signing: no job follows it;
            # the closing turn with one Mathlib theorem opens Prove instead (work_formal)
            await bus.append({"type": "search", "id": new_id("se"), "claimId": c["id"], "statementId": m.get("statementId"),
                              "author": "formaliser", "status": "skipped", "turn": 0, "maxTurns": 0,
                              "note": "signed · tap prove to search"})
            log(f"{name(c)}: signed; Prove starts the search")
        elif running and not running.done():
            # a signature is never a stop (R-76 is for taps): it waits for the job still closing on the lane,
            # often the one that wrote the statement a moment ago
            enqueue((c["id"], "formal"), c, verb, "signed", None)
        else:
            dispatch(c, verb, "signed")

    last = time.monotonic()                     # the idle clock: nothing from the page and nothing running since then
    assembling: set = set()                     # (claim, conditional search) put together, or being
    try:
        while not stop:
            state = await bus.state()
            set_page_papers(page_papers_live(state.get("papers") or []))    # what a task started now inherits (the Chair's)
            set_page_sources(state.get("sources"))
            lasso_scan(state)
            paper_scan(state)
            review_scan(state)
            for key in list(queued):            # a job cancelled before its end leaves its lane free with verbs still waiting
                if key not in jobs or jobs[key].done():
                    next_up(key)
            report_scan(state)                  # before the Chair's: an answer to the report's questions is the report's
            chair_scan(state)
            for c in state["claims"]:           # a copied row's old proof offered to the kernel, before any search (server/copy.py)
                st_ = (c.get("record") or {}).get("statement") or {}
                if st_.get("copiedFrom") and not (c.get("record") or {}).get("certificate") and st_.get("id") not in offered:
                    offered.add(st_["id"])
                    in_background(ctx, certify_copied(ctx, c, st_["id"]))
            for r in (state.get("history") or {}).get("resets") or []:
                # a reset of this branch to an earlier commit: every job started before it is cut, and
                # ends as a job cut off by a restart does, on its row's warning sign with the reason
                if r["id"] in resets_seen or (r.get("branch") or "main") != (getattr(bus, "branch", None) or "main"):
                    continue
                resets_seen.add(r["id"])
                if int(r.get("seq") or 0) <= start_seq:
                    continue
                for key, t in list(jobs.items()):
                    if not t.done():
                        t.cancel()
                        await bus.append({"type": "progress", "id": new_id("pg"), "claimId": key[0], "author": "driver",
                                          "agent": AGENT_OF_LANE.get(key[1], "driver"), "lane": key[1], "done": True,
                                          "text": "stopped: the page went back to an earlier commit",
                                          "error": f"cut by a reset to commit {r.get('toCommit')}: what it was working on is discarded"})
                        log(f"{key[0]}: {key[1]} job cut by the reset {r['id']}")
                for key in list(queued):
                    await bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1],
                                      "requestIds": drop_queue(key)})
                # whatever else writes to the page goes with them, or it lands on the page that went back
                live_papers = {p["id"] for p in state.get("papers") or [] if not p.get("forgotten")}
                for pid, t in paper_jobs.items():
                    if pid not in live_papers and not t.done():
                        t.cancel()
                for rid, t in report_jobs.items():
                    if not t.done():
                        report_why[rid] = "cut by the page going back to an earlier commit"
                        t.cancel()
                if chair_turn[0] and not chair_turn[0].done():
                    stopping = True
                if aside_turn[0] and not aside_turn[0].done():
                    aside_stopping = True
                for t in [chair_turn[0], aside_turn[0], *critics, *reads, *ctx["background"]]:
                    if t and not t.done():
                        t.cancel()
                watches.clear()
            pend = state.get("pending") or {}
            if review_run[0] and not review_run[0][1].done() and (not pend.get("review") or pend.get("reviewId") != review_run[0][0]):
                # its review closed, or opened anew: what it was about no longer stands (races C1, C2). What it wrote stays
                rkey = review_run[0][2]
                review_run[0][1].cancel()
                with contextlib.suppress(BaseException):
                    await review_run[0][1]
                await bus.append({"type": "progress", "id": new_id("pg"), "claimId": rkey[0], "author": "driver", "agent": "Formaliser",
                                  "lane": rkey[1], "done": True, "text": "stopped: the review closed"})
                log(f"{rkey[0]}: the review's job stopped: its review closed")
            if (pend.get("review") and pend.get("reviewId") not in reviewed and pend.get("clashes")
                    and not (review_run[0] and not review_run[0][1].done())):
                reviewed.add(pend["reviewId"])      # Revise opened the review: its work runs once per opening, as its own job
                first_row = next((c for c in state["claims"] if c["id"] == pend["clashes"][0]["claimId"]), None)
                if first_row:
                    dispatch(first_row, "review", "the review of a change is open")
                    rkey = (first_row["id"], "review")
                    review_run[0] = (pend["reviewId"], jobs[rkey], rkey)
            for c in state["claims"]:
                # a statement left on a version of a definition that lost: stated again by code
                sid = c.get("statementId")
                if sid not in restated and not state.get("pending") and on_a_lost_version(c, state):
                    restated.add(sid)
                    dispatch(c, "restate", "a definition it rests on was signed in another version")
                # a proof a program offered, accepted by the kernel: the Critic's breakdown, by the path a Prove on a proved
                # row without one takes (work_claim), as a job of the formal lane; once per certificate in this run
                ce_id = offered_unexplained(c)
                if ce_id and ce_id not in explained:
                    explained.add(ce_id)
                    dispatch(c, "prove", "a proof a program offered was accepted: its breakdown")
                # a conditional proof whose steps are all proved now is put together and certified (R-91), as its own job
                s = (c.get("record") or {}).get("conditional") or {}
                if conditional_ready(c, state["claims"]) and (c["id"], s.get("id")) not in assembling:
                    running = jobs.get((c["id"], "formal"))
                    if not running or running.done():
                        assembling.add((c["id"], s.get("id")))
                        dispatch(c, "prove", "the steps it uses are proved")
                # a stuck row whose plan's lemmas are all signed: its proof from them is kept as conditional
                if plan_signed(c, state["claims"]) and (c["id"], "plan", c.get("signedStatementId")) not in assembling:
                    running = jobs.get((c["id"], "formal"))
                    if not running or running.done():
                        assembling.add((c["id"], "plan", c.get("signedStatementId")))
                        dispatch(c, "prove", "its plan's lemmas are signed")
                # a "Sign and prove" that started this driver: the signature came before the
                # driver's socket, so it never arrives on the bus; taken from the fold, once, if at or after `since`
                sg = (c.get("record") or {}).get("signature") or {}
                if since and sg.get("prove") and sg.get("id") not in seen_sigs and int(sg.get("ts") or 0) >= since:
                    seen_sigs.add(sg["id"])
                    await take_signature(c, dict(sg, claimId=c["id"]))
                # A question is answered unasked, at once, as its own job (R-53): those written since this driver was
                # started for the page. Older ones take a tap on "ideas". No cap per session: the hold is the guard.
                if (c.get("kind") == "question" and c["id"] not in asked and not ((c.get("record") or {}).get("replies") or {}).get("answer")
                        and int(c.get("ts") or 0) >= since):
                    asked.add(c["id"])
                    # one the Chair wrote for the mathematician has its request, logged with the row: worked below, as a tap
                    if not any(r["verb"] == "answer" and not r.get("stop") for r in (c.get("record") or {}).get("requests", [])):
                        dispatch(c, "answer", "a question on the page")
                # An editing note is acted on at once (R-282): the Chair writes its section, or it is flagged, once; a
                # note the fold says is still waiting for it, whenever it was written, is taken up by the next driver too
                if c.get("kind") == "note" and (c.get("editing") or {}).get("writing") and c["id"] not in asked:
                    asked.add(c["id"])
                    dispatch(c, "section", "an editing note on the page")
                # Several open taps for one lane found in one scan (a driver starting on a page whose earlier taps were never
                # answered): only the newest is worked; the older ones are set aside, never taken for a second
                # tap, which would stop the job the newest one just started.
                pending = [r for r in (c.get("record") or {}).get("requests", []) if r["id"] not in handled and not request_done(r, c.get("record"))]
                newest = {lane_of(r["verb"]): r["id"] for r in pending if worked(c, r["verb"]) and not r.get("stop")}
                for r in pending:
                    if worked(c, r["verb"]) and not r.get("stop") and newest.get(lane_of(r["verb"])) != r["id"]:
                        handled.add(r["id"])
                        log(f"{name(c)}: an older '{r['verb']}' tap set aside for the newer one")
                for r in pending:
                    if r["id"] in handled:
                        continue
                    handled.add(r["id"])
                    if r.get("stop") is True:           # a Stop stops whatever runs on its lane, and starts nothing
                        dispatch(c, r["verb"], f"stopped by {r.get('author', '?')}", r["id"], stop=True, cancels=r.get("cancels"))
                        continue
                    if r["verb"] in FORMAL_VERBS and not formalisable(c):
                        continue                        # an old tap on a definition, a question or a diagram
                    if worked(c, r["verb"]) and lane_of(r["verb"]) in LANES_BUILT:
                        dispatch(c, r["verb"], f"requested by {r.get('author', '?')}", r["id"], by=r.get("by"), seen=r.get("seen"))
                        # a research task tapped on a Chair reply's proposal: the Chair follows it up when it ends (R-65)
                        # (the newest reply whose research proposal on this row the log has a tap on)
                        reply = next((e for e in reversed(state.get("thread") or []) if r["verb"] == "research" and e.get("type") == "chair"
                                      and any(p.get("kind") == "research" and p.get("row") == c.get("ref") and p.get("id") in (e.get("taken") or [])
                                              for p in e.get("proposals") or [])), None)
                        if reply is not None and int(r.get("t0") or 0) >= since:
                            tapped = chair.tapped_research(r, c, reply)
                            watches[tapped["watchKey"]] = tapped
                    elif r["verb"] in REQUEST_VERBS_WORKED and lane_of(r["verb"]) in LANES_BUILT:
                        # a verb the agents work, but not on this row (Ideas on an assumption, a stale tab's tap): answered at
                        # once with a cancel, so that its button, a cancel since it was tapped, gives way
                        log(f"{name(c)}: '{r['verb']}' is not worked on this {c.get('kind') or 'claim'} row; the tap withdrawn")
                        await bus.append({"type": "cancel", "id": new_id("cn"), "claimId": c["id"], "author": "driver",
                                          "lane": lane_of(r["verb"]), "requestIds": [r["id"]]})
                    elif r["id"] not in noted:
                        noted.add(r["id"])
                        log(f"{name(c)}: '{r['verb']}' requested; not in this cut")
            await fix_scan(state)
            if busy():
                last = time.monotonic()
            elif time.monotonic() - last >= idle:
                log("idle: nothing from the page; stopping")
                break
            m = await bus.wait_for(lambda m: (m.get("type") == "request" and m.get("verb") in WORKED_VERBS and m.get("id") not in handled)
                                   or (m.get("type") == "recognition" and m.get("id") not in seen_recs)
                                   or (m.get("type") == "lasso" and m.get("region") and m.get("id") not in seen_lassos)   # read at the top
                                   or (m.get("type") == "say" and m.get("id") not in chair_seen)          # the Chair: taken up at the top
                                   or (m.get("type") == "stop" and m.get("id") not in seen_stops)
                                   or (m.get("type") == "halt" and m.get("id") not in seen_halts)
                                   or (m.get("type") == "signature" and m.get("id") not in seen_sigs)
                                   or (m.get("type") == "forget" and m.get("id") not in seen_forgets)
                                   or (m.get("type") == "claim" and m.get("id") not in seen_claims)     # an adopted step, a new question
                                   or (m.get("type") == "certificate" and m.get("accepted") and m.get("id") not in seen_certs)   # a step proved
                                   or (search.is_compiled(m) and m.get("id") not in seen_certs)          # tentatively (R-272)
                                   or (m.get("type") in ("paper", "paperState") and m.get("id") not in seen_papers
                                       and (m["type"] == "paper" or m.get("state") == "queued"))      # read at the top
                                   or (m.get("type") == "report" and m.get("id") not in seen_reports)     # taken up at the top
                                   or m.get("type") == "fix"                                              # a Fix: its rounds at the top
                                   or m.get("type") == "closed", 5)
            if m is None:
                continue
            last = time.monotonic()
            if m.get("type") == "closed" or bus.closed:
                stop.append(f"page closed: {m.get('reason') or bus.closed}")
                log(stop[-1])
                break
            if m.get("type") == "stop":             # the mathematician's stop button: the Chair's turn ends now, its stream closed
                seen_stops.add(m["id"])
                turn_, task_ = slot(bool(m.get("aside")))      # the turn of the conversation the Stop was tapped in (R-284)
                running = turn_[0]
                if running and not running.done():
                    if m.get("aside"):
                        aside_stopping = True
                    else:
                        stopping = True
                    running.cancel()
                    log(f"chair: stopped by the mathematician ({len(m.get('sayIds') or [])} message(s))")
                    await end_task_jobs(task_[0], state)
                continue
            if m.get("type") == "halt" and m.get("claimId"):
                # a row's Stop: every job of that row undone as by a second tap, whatever its lane; its
                # waiting taps and those not taken up yet withdrawn; every other row works on
                seen_halts.add(m["id"])
                cid = m["claimId"]
                claim = next((k for k in state["claims"] if k["id"] == cid), {"id": cid, "short": cid})
                for key, running in list(jobs.items()):
                    if key[0] == cid and not running.done() and key not in undoing:
                        undoing.add(key)
                        jobs[key] = asyncio.create_task(undo(claim, key, running, why="stopped by the row's Stop"))
                for key in [k for k in queued if k[0] == cid]:
                    await bus.append({"type": "cancel", "id": new_id("cn"), "claimId": cid, "author": "driver", "lane": key[1],
                                      "requestIds": drop_queue(key)})
                row_task = ctx.get("plan_row_tasks", {}).get(cid)
                if row_task and not row_task.done():
                    row_task.cancel()
                now = next((k for k in (await bus.state())["claims"] if k["id"] == cid), None)
                rec = (now or {}).get("record") or {}
                left = [r for r in rec.get("requests", []) if r["id"] not in handled and not r.get("stop") and not request_done(r, rec)]
                for r in left:
                    handled.add(r["id"])
                for lane in {lane_of(r["verb"]) for r in left}:
                    await bus.append({"type": "cancel", "id": new_id("cn"), "claimId": cid, "author": "driver", "lane": lane,
                                      "requestIds": [r["id"] for r in left if lane_of(r["verb"]) == lane]})
                log(f"{name(claim)}: the row's Stop: every job on it undone, {len(left)} tap(s) not taken up withdrawn")
                continue
            if m.get("type") == "halt":             # "cancel all" at a hold: every running job undone as by a second tap (R-76)
                seen_halts.add(m["id"])
                for key, running in list(jobs.items()):
                    if running.done() or key in undoing:
                        continue
                    claim = next((k for k in state["claims"] if k["id"] == key[0]), {"id": key[0], "short": key[0]})
                    undoing.add(key)
                    jobs[key] = asyncio.create_task(undo(claim, key, running, why="cancelled at a hold"))
                for key in list(queued):
                    await bus.append({"type": "cancel", "id": new_id("cn"), "claimId": key[0], "author": "driver", "lane": key[1],
                                      "requestIds": drop_queue(key)})
                for t in [*paper_jobs.values(), *ctx["background"]]:
                    if not t.done():
                        t.cancel()
                for rid, t in report_jobs.items():
                    if not t.done():
                        report_why[rid] = "cancelled with all agent work at a hold"
                        t.cancel()
                for t in [chair_turn[0], aside_turn[0], *critics, *reads]:
                    if t and not t.done():
                        if t is chair_turn[0]:
                            stopping = True
                        if t is aside_turn[0]:
                            aside_stopping = True
                        halted.add(t)
                        t.cancel()
                watches.clear()
                log(f"cancel all ({m.get('reason') or 'at a hold'}): {len(jobs)} lane(s) undone, the Chair and the readings stopped")
                continue
            if m.get("type") == "lasso":
                # scanned here on a state that holds it, then seen whatever the scan did: a region read already (typed text,
                # read milliseconds after its lasso) or forgotten is skipped by the scan, or the loop takes the same lasso
                # again and again, never the reading behind it in the inbox
                lasso_scan(await bus.state())
                seen_lassos.add(m["id"])
                continue
            if m.get("type") == "report":           # asked for, stopped or told to go on: the scan at the top takes it up
                seen_reports.add(m["id"])
                continue
            if m.get("type") in ("paper", "paperState"):     # a paper to read: the scan at the top takes it up
                seen_papers.add(m["id"])
                continue
            if m.get("type") == "certificate" or search.is_compiled(m):   # a step proved: the scan at the top puts together what now can be
                seen_certs.add(m["id"])
                continue
            if m.get("type") == "claim":            # the scan at the top of the loop takes it up
                seen_claims.add(m["id"])
                continue
            if m.get("type") == "forget":           # a forgotten claim costs nothing more: its job stops, its next verb is dropped
                seen_forgets.add(m["id"])
                reading = paper_jobs.get(m.get("paperId") or "")
                if reading and not reading.done():           # a forgotten paper is not read on
                    reading.cancel()
                    log(f"paper {m.get('paperId')} forgotten; its reading stopped")
                cid = m.get("claimId")
                row_task = ctx.get("plan_row_tasks", {}).get(cid)
                if row_task and not row_task.done():            # a plan's step formalised in a job on another row
                    row_task.cancel()
                    log(f"claim {cid} forgotten; its statement in the plan's job stopped")
                plans = [(a, rows) for a, rows in ctx.get("plan_rows", {}).items() if cid in rows]
                live = {c["id"] for c in (await bus.state())["claims"]} - {cid} if plans else set()
                for anchor, rows in plans:
                    plan_job = jobs.get((anchor, "formal"))
                    if not (rows & live) and plan_job and not plan_job.done():
                        jobs.pop((anchor, "formal"), None)
                        plan_job.cancel()
                        log(f"every row of {anchor}'s plan forgotten; its job stopped")
                for key in [k for k in list(jobs) + list(queued) if k[0] == cid]:      # every lane of the claim
                    queued.pop(key, None)
                    running = jobs.pop(key, None)
                    if running and not running.done():
                        running.cancel()
                        log(f"claim {cid} forgotten; its {key[1]} job stopped")
                continue
            if m.get("type") == "signature":
                if m["id"] in seen_sigs:          # taken up from the fold at the top of the loop already
                    continue
                seen_sigs.add(m["id"])
                c = next((k for k in state["claims"] if k["id"] == m.get("claimId")), None)
                if c:
                    await take_signature(c, m)
            elif m.get("type") == "recognition":
                seen_recs.add(m["id"])
                t = asyncio.create_task(read(m))
                reads.add(t)
                t.add_done_callback(reads.discard)
            # a request arriving over the socket is picked up from the fold at the top of the loop
    finally:                                    # every way out, cancellation included, ends the jobs
        for t in [chair_turn[0], aside_turn[0], *critics]:
            if t and not t.done():
                t.cancel()
        for rid, t in report_jobs.items():
            if not t.done():
                report_why.setdefault(rid, "the page's driver stopped (a restart, or the page closed); tap Report again")
        for t in list(jobs.values()) + list(reads) + list(paper_jobs.values()) + list(report_jobs.values()):
            if not t.done():
                t.cancel()
    return stop[0] if stop else "idle"


async def _events(bus: PageBus, kind: str) -> list[dict]:
    """The page's events of one kind: of this driver's branch (`bus.events`), not the whole page's log."""
    return [e for e in await bus.events() if e.get("type") == kind]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default="sum-free")
    ap.add_argument("--page", default="1")
    ap.add_argument("--branch", default=None, help="a branch's working copy (server/history.py); main when absent")
    ap.add_argument("--answers", help="a scripted answers file: run headless instead of taking taps from the browser")
    ap.add_argument("--idle", type=float, default=1800, help="stop after this many seconds with nothing from the page and nothing running")
    ap.add_argument("--kernel", help="kernel service URL (default from config/endpoints.toml)")
    ap.add_argument("--sandbox", help="sandbox service URL (default from config/endpoints.toml)")
    ap.add_argument("--offline", action="store_true", help="the Librarian stays with the local index whatever the configuration says")
    ap.add_argument("--since", type=int, default=0, help="read only lassos at or after this server clock (ms); the server passes the lasso that called")
    ap.add_argument("--recognitions", help="comma-separated recognition ids to read (default: the maximal lassos)")
    ap.add_argument("--oracle", action="append", help="<claim short or substring>=<lean file with the proof>")
    ap.add_argument("--fake", help="canned LLM replies (json) instead of the proxy")
    ap.add_argument("--record", help="append every model call, request and reply whole, to this JSONL file")
    ap.add_argument("--replay", help="serve the model calls a --record run wrote instead of calling a host")
    ap.add_argument("--replay-latency", type=float, default=0.5, help="seconds before a replayed reply's first token")
    ap.add_argument("--replay-tps", type=float, default=100.0, help="a replayed reply's output tokens a second")
    ap.add_argument("--dry", action="store_true", help="stop after the Conjecturer")
    ap.add_argument("--server")
    ap.add_argument("--max-usd", type=float, default=None, help="stop every job once this run's model calls cost this much")
    ap.add_argument("--out", help="where the report goes (default logs/drivers/<board>-<page>-<YYYYMMDD-HHMMSS>.json)")
    args = ap.parse_args(argv)
    stevinlog.setup("driver", board=args.board, page=str(args.page))
    if not args.out:
        # one file per driver, never overwritten, so that a later test on the same page leaves a session's ledger alone.
        # The installation's runtime output, beside its logs; `agents/report.py` adds up a page's reports of a day.
        args.out = str(ROOT / "logs" / "drivers" / f"{args.board}-{args.page}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    report: dict = {"date": time.strftime("%Y-%m-%d %H:%M"), "board": args.board, "page": args.page, "claims": []}
    try:
        asyncio.run(run(args, report))
    except KeyboardInterrupt:
        report.setdefault("stopped", "interrupted (Ctrl-C)")
        print("interrupted; writing the report")
    except asyncio.CancelledError:
        report.setdefault("stopped", "cancelled")
    except Exception as e:                 # the driver itself fell: the server sees the exit and closes the page's notes on it
        import traceback
        stevinlog.write(f"the driver stopped: {type(e).__name__}: {e}\n{traceback.format_exc()[-3000:]}", level="error")
        report.setdefault("stopped", f"{type(e).__name__}: {e}")
        raise
    finally:                               # the record survives every way out, so a live run loses no numbers
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1, ensure_ascii=False))
        print(f"report: {args.out}\nledger: {json.dumps(report.get('ledger'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
