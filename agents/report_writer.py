"""The page written up as a technical report (doc/spec/5-agents/report.md): a
job of the page's driver on the lane `report`, asked for by the Report button or the Chair's `page.do report`.

The Chair writes it, the Critic reads it, code builds every fact in it (server/report_tex.py):
1. the outline: the Chair reads the page as the report will state it (`report_tex.facts`), its history and the
   conversation, and replies with a title, the story and a plan per section, or, when it cannot tell what the story is,
   with questions to the mathematician (the interview). The questions go into the Chair's
   conversation and the job ends `asking`; the mathematician's next messages to the Chair are the answers, and the job
   starts again from them. A tap on Report while it asks writes with what there is.
2. the sections, one turn each, a LaTeX fragment with the facts by macro; each goes to the server, which applies the
   gates and compiles the whole report with it (`POST …/reports/{id}/try`); what fails goes back, `section_turns` in
   all, after which the section is code's (`report_tex.default_prose`) with a note saying so.
3. the Critic's reading: the draft with every macro replaced by what it says (`report_tex.plain`), read
   against the record on the Critic's model in a fresh context; each section it objects to is revised once and read
   again, and what it still objects to stays in the report as a note under the section and on the `done` event.
4. the server builds the report with the plots drawn again, compiles it and keeps the bundle (`PUT …/reports/{id}`).

Nothing waits on the mathematician (invariant 8): the job ends while it asks. The model may be off (consent, a hold):
then the report is code's, and the `done` event says why."""

from __future__ import annotations

import asyncio
import json
import re
import time

from agents.bus import new_id
from agents.genius import Spent
from agents.prompts import (LEARNING_MACROS, LEARNING_OUTLINE, LEARNING_SECTION_NOTE, MARGIN_MACROS, MARGIN_SECTIONS_NOTE, MARGIN_SHAPE,
                            REPORT_CRITIC, REPORT_FIX, REPORT_INTERVIEW, REPORT_MACROS, REPORT_OUTLINE, REPORT_RESULTS_NOTE, REPORT_REVISE,
                            REPORT_RULES, REPORT_SECTION, REPORT_SECTIONS_JSON, REPORT_SHAPE, page_tools_block)

RESEARCH_SECTIONS = "abstract | introduction | related | background | results | discussion | conclusion"
from agents.schemas import extract_json
from agents.tools import page_tools, run_with_tools
from server import report_tex as rt
from server.reports import MAX_QUESTIONS            # R-140: at most four
from server.timeline import timeline

LATEX = re.compile(r"```(?:latex|tex)?\s*\n(.*?)```", re.S)


def fragment(text: str | None) -> str | None:
    """The LaTeX of a section reply: the fenced block, else the whole reply when it has no fence."""
    if not text:
        return None
    m = LATEX.search(text)
    out = (m.group(1) if m else text).strip()
    return out or None


def thread_text(thread: list[dict]) -> str:
    lines = []
    for m in thread:
        who = "The mathematician" if m.get("type") == "say" else "The Critic" if m.get("role") == "critic" else "The Chair"
        if m.get("type") in ("say", "chair") and m.get("text") and m.get("role") != "notice":
            # a tutor page's conversation with the Chair beside the lesson (R-284) is said as such
            lines.append(f"{who}{' (beside the lesson)' if m.get('aside') else ''}: {m['text']}")
    # whole: the page tools do not reach the conversation, so the writer and the Critic read it all
    return "\n".join(lines) or "(no conversation)"


def material(p: rt.Page, bib: dict, events: list[dict], interview: list[tuple[str, str]] | None = None) -> str:
    """What the writer reads: the page as the report will state it, the sources it may cite, the history, the
    conversation, and the mathematician's answers to the interview."""
    hist = timeline(events, cap_chars=10**9)           # whole: no tool reaches the history
    keys = "\n".join(f"  {k}: {rt.bib_line(bib, k)}" for k in bib)
    out = (f"The page: board {p.board}, page {p.page}, as it stands at event {p.seq}.\n\n"
           f"Its rows, as the report states them (identifier [mark] kind: text, and what stands behind it):\n{rt.facts(p)}\n\n"
           f"The bibliography (\\cite keys):\n{keys}\n\n"
           f"The page's history:\n{hist}\n\nThe conversation with the Chair:\n{thread_text(p.thread)}")
    if rt.outline_of(p):
        out += "\n\n" + margin_text(p)
    if interview:
        out += "\n\nYou asked the mathematician about the story; their answers:\n" + "\n".join(f"Q: {q}\nA: {a}" for q, a in interview)
    return out


def margin_text(p: rt.Page) -> str:
    """The margin's sections as the report's outline, for the writer and the Critic: each with its key, title,
    connecting prose and rows in order, then the rows no section holds."""
    out = ["The page's margin, the report's outline (each section's key, title, its connecting prose and its rows in order):"]
    for s in rt.outline_of(p):
        out.append(f"[{s['key']}] {s['title']}")
        for part in s["body"]:
            out.append(f"  row {part['row']}" if "row" in part else f"  prose: {part['text']}")
    out.append(f"[{rt.OTHER}] {rt.headings_of(p)[rt.OTHER]}: " + (", ".join(rt.unplaced(p)) or "no row; the table of every row and how the page was worked"))
    return "\n".join(out)


def outline_json(p: rt.Page) -> str:
    """The outline's `sections` object for a page that follows the margin: its keys in order."""
    return json.dumps({k: ("<what it says>" if k == "abstract" else f"<what the section {rt.headings_of(p).get(k, k)!r} says around its rows>"
                           if k not in ("other", "conclusion") else "...") for k in rt.sections_of(p)}, ensure_ascii=False)


class Server:
    """The server's side of the job: the gates and a compile of a draft, and the final build. Through the page bus's
    session, which carries the drivers' token (server/origin.py)."""

    as_of: int | None = None

    def __init__(self, bus, rid: str):
        self.bus, self.rid = bus, rid

    def url(self, tail: str = "") -> str:
        return f"{self.bus.http}/api/pages/{self.bus.board}/{self.bus.page}/reports/{self.rid}{tail}"

    async def draft(self, prose: dict, title: str | None) -> dict:
        async with self.bus.session.post(self.url("/try"), json={"prose": prose, "title": title, "asOf": self.as_of}) as r:
            out = await r.json(content_type=None)
            if r.status != 200:       # the workspace failed to build it: nothing the prose could fix, so the job fails saying why
                raise RuntimeError(f"the server did not build the draft: {r.status} {json.dumps(out)[:300]}")
            return out

    async def final(self, prose: dict, title: str | None, notes: dict, objections: list[dict] | None = None) -> dict:
        body = {"prose": prose, "title": title, "notes": notes, "objections": objections or [], "asOf": self.as_of}
        async with self.bus.session.put(self.url(), json=body) as r:
            out = await r.json()
            if r.status != 200:
                raise RuntimeError(f"the server did not build the report: {r.status} {json.dumps(out)[:300]}")
            return out


def refusal(got: dict) -> str | None:
    """Why a draft cannot go in, from the server's try: the gates, else TeX's errors; None when it compiled."""
    if got.get("gates"):
        return "The checks refused it:\n" + "\n".join(f"- {g}" for g in got["gates"])
    if got.get("errors"):
        return "LaTeX stopped on it:\n" + "\n".join(f"- {e}" for e in got["errors"])
    if not got.get("pdf") and got.get("why") and "sandbox" not in got["why"] and "TeX" in got["why"]:
        return f"LaTeX wrote no PDF: {got['why']}"
    return None


class Writer:
    def __init__(self, ctx: dict, report: dict, *, server=None, budget: dict | None = None):
        self.ctx, self.report, self.rid = ctx, report, report["id"]
        self.bus, self.log = ctx["bus"], ctx["log"]
        self.server = server or Server(self.bus, self.rid)
        self.budget = budget or {}
        self.spent = Spent()
        self.calls = 0
        self.used: list[dict] = []
        self.prompt = ""
        self.models: set[str] = set()
        self.last_why: str | None = None
        self.rows: list[dict] = []                # the page's rows the job read, for its told record

    async def stage(self, text: str, **extra) -> None:
        await self.bus.append({"type": "report", "id": new_id("rs"), "reportId": self.rid, "status": "running", "stage": text[:200],
                               "author": "chair", **extra})
        self.log(f"report {self.rid}: {text}")

    async def ask(self, llm, messages: list[dict], tag: str, *, tools: bool = True, short: bool = False) -> str | None:
        """One model turn with the page tools. `short`: a section's turn, a short turn against a compiler (LaTeX here),
        as the prover's compile turns are: reasoning off, since a section's turn after a LaTeX error can reason for
        minutes and well over 100 000 tokens; no token limit of its own (R-109)."""
        page_calls = int(self.budget.get("page_calls", 8)) if tools else 0
        self.last_why = None
        kw = {"reasoning": {"enabled": False}} if short else {}
        notify = getattr(self.bus, "notify", None)
        if notify is not None:                    # the call's live count on the strip, as every job's on its row (never logged)
            start = time.monotonic()

            async def tick(c: dict) -> None:
                await notify({"type": "ticker", "reportId": self.rid, "agent": "Chair", "tag": tag, "thinking": int(c.get("thinking") or 0),
                              "answer": int(c.get("answer") or 0), "usd": round(float(c.get("usd") or 0), 5),
                              "seconds": round(time.monotonic() - start, 1), **({"final": True} if c.get("final") else {})})
            kw["on_tokens"] = tick
        r, why = await run_with_tools(llm, messages, page_tools(self.bus, page=getattr(self.bus, "page", None)) if tools else [],
                                      tag=tag, page_calls=page_calls, spent=self.spent, used=self.used, log=self.log, **kw)
        self.calls += 1
        self.models.add(getattr(llm, "model", "?"))
        if r is None:
            self.log(f"report {self.rid}: {tag} failed: {why}")
            self.last_why = why
            return None
        if r.get("content") is not None:
            messages.append({"role": "assistant", "content": r["content"]})
        return r.get("content")

    learning = False                            # a tutor page's report (R-149): set by write() from the page
    margin: rt.Page | None = None               # the page, when its report follows the margin's sections (R-139)
    headings = rt.HEADINGS

    def macros(self) -> str:
        return REPORT_MACROS + (LEARNING_MACROS if self.learning else "") + (MARGIN_MACROS if self.margin else "")

    async def outline(self, llm, mat: str, may_ask: bool) -> dict | None:
        shape, sections = (MARGIN_SHAPE, outline_json(self.margin)) if self.margin else (REPORT_SHAPE, REPORT_SECTIONS_JSON)
        system = ((LEARNING_OUTLINE if self.learning else REPORT_OUTLINE.replace("{shape}", shape).replace("{sections}", sections))
                  .replace("{interview}", REPORT_INTERVIEW if may_ask else "")
                  .replace("{macros}", self.macros()).replace("{page_tools}", page_tools_block(int(self.budget.get("page_calls", 8)))))
        messages = [{"role": "system", "content": system}, {"role": "user", "content": mat}]
        self.prompt = system + "\n\n" + mat
        for attempt in range(2):
            d = extract_json(await self.ask(llm, messages, "report.outline") or "")
            if isinstance(d, dict) and may_ask and isinstance(d.get("interview"), list):
                qs = [q.strip() for q in d["interview"] if isinstance(q, str) and q.strip()]
                if len(qs) > MAX_QUESTIONS:        # refused and the model told, never cut (R-111, R-140)
                    if attempt:
                        self.log(f"report {self.rid}: {len(qs)} questions again, at most {MAX_QUESTIONS}: written from the page")
                        return await self.outline(llm, mat, False)
                    messages.append({"role": "user", "content": f"You asked {len(qs)} questions; ask at most {MAX_QUESTIONS}, the ones "
                                                                "the story most depends on. Reply with ONLY the JSON object."})
                    continue
                if qs:
                    return {"interview": qs}
            if isinstance(d, dict) and isinstance(d.get("sections"), dict):
                return d
            if self.last_why:                     # the call failed (the model off, a hold cancelled): no second try
                return None
            messages.append({"role": "user", "content": "Reply with ONLY the JSON object of the outline."})
        return None

    async def section(self, llm, sec: str, plan: dict, mat: str, prose: dict, title: str, extra: str | None = None,
                      current: str | None = None) -> tuple[str | None, str | None]:
        """One section written, through the gates and a compile: (its LaTeX, None) or (None, why it did not pass)."""
        system = (REPORT_SECTION.replace("{macros}", self.macros()).replace("{rules}", REPORT_RULES + ("\n\n" + LEARNING_SECTION_NOTE if self.learning else ""))
                  .replace("{sections_note}", MARGIN_SECTIONS_NOTE if self.margin else REPORT_RESULTS_NOTE)
                  .replace("{page_tools}", page_tools_block(int(self.budget.get("page_calls", 8)))))
        heading = self.headings.get(sec, "Abstract")
        done = "\n\n".join(f"[{self.headings.get(k, 'Abstract')}]\n{v}" for k, v in prose.items()) or "(none yet)"
        ask = (f"{mat}\n\nThe report's title: {title}\nIts story: {plan.get('story')}\nThe outline: {json.dumps(plan.get('sections'), ensure_ascii=False)}\n\n"
               f"The sections written so far:\n{done}\n\nWrite the section: {heading} ({sec}). Its plan: {(plan.get('sections') or {}).get(sec, '')}")
        held = next((s for s in rt.outline_of(self.margin) if s["key"] == sec), None) if self.margin else None
        if held is not None:
            ask += "\n\nIt is the margin's section " + sec + ", whose rows are, in order: " + ", ".join(held["rows"]) + "."
        elif self.margin and sec == rt.OTHER:
            ask += "\n\nThe rows no section holds, in order: " + (", ".join(rt.unplaced(self.margin)) or "none") + "."
        if current is not None:
            ask += f"\n\nThe section as it stands:\n```latex\n{current}\n```\n\n{extra}"
        messages = [{"role": "system", "content": system}, {"role": "user", "content": ask}]
        why = "no reply"
        for turn in range(int(self.budget.get("section_turns", 3))):
            text = fragment(await self.ask(llm, messages, f"report.section.{sec}", short=True))
            if text is None:
                why = f"the model did not reply: {self.last_why or 'no LaTeX'}"
                if messages[-1]["role"] != "assistant":
                    break
                messages.append({"role": "user", "content": REPORT_FIX.format(why="It held no LaTeX block.")})
                continue
            got = await self.server.draft({**prose, sec: text}, title)
            why = refusal(got)
            if why is None:
                return text, None
            self.log(f"report {self.rid}: {sec}, turn {turn + 1}: {why[:200]}")
            messages.append({"role": "user", "content": REPORT_FIX.format(why=why)})
        return None, why

    async def critic(self, llm, mat: str, prose: dict, p: rt.Page, bib: dict, only: set[str] | None = None) -> list[dict]:
        draft = "\n\n".join(f"[{k}]\n{rt.plain(v, p, bib)}" for k, v in prose.items() if only is None or k in only)
        critic = (REPORT_CRITIC.replace(RESEARCH_SECTIONS, " | ".join(rt.LEARNING_SECTIONS)) if self.learning
                  else REPORT_CRITIC.replace(RESEARCH_SECTIONS, " | ".join(rt.sections_of(self.margin))) if self.margin else REPORT_CRITIC)
        messages = [{"role": "system", "content": critic},
                    {"role": "user", "content": f"The record.\n{mat}\n\nThe report's prose, section by section:\n{draft}"}]
        d = extract_json(await self.ask(llm, messages, "report.critic", tools=False) or "")
        if not isinstance(d, dict):
            return []
        out = []
        for o in d.get("objections") or []:
            if isinstance(o, dict) and o.get("section") in prose and isinstance(o.get("why"), str):
                if only is None or o["section"] in only:
                    out.append({"section": o["section"], "quote": str(o.get("quote") or ""), "text": o["why"]})
        return out                                   # every one (R-111)


def objection_note(o: dict) -> str:
    q = f"“{o.get('quote')}” " if o.get("quote") else ""
    return f"The Critic, an open objection: {q}{o['text']}"


async def write(ctx: dict, report: dict, *, llm_for, interview: list[tuple[str, str]] | None = None, may_ask: bool = True,
                server=None, budget: dict | None = None, answers: list[str] | None = None) -> dict:
    """The job. Returns what its last `report` event said ({status, ...}); every outcome is on the page as an event."""
    w = Writer(ctx, report, server=server, budget=budget)
    bus = w.bus
    t0 = time.monotonic()
    await w.stage("reading the page", **({"answers": answers} if answers else {}))
    events = await bus.events()
    w.server.as_of = max((int(e.get("seq") or 0) for e in events), default=None)     # its facts are of this moment too
    p = rt.Page(bus.board, bus.page, events)
    w.rows = p.rows
    w.learning, w.headings = rt.learning(p), rt.headings_of(p)
    w.margin = p if rt.outline_of(p) else None
    bib = rt.bibliography(p, {})
    mat = material(p, bib, events, interview)
    chair, critic_llm = llm_for("chair"), llm_for("verifier")
    prose: dict[str, str] = {}
    notes: dict[str, list[str]] = {}
    title = None
    fallback = None
    objections: list[dict] = []
    await w.stage("the outline")
    plan = await w.outline(chair, mat, may_ask)
    if plan and plan.get("interview"):
        qs = plan["interview"]
        text = ("Before I write the report, I need to know the story you want it to tell:\n"
                + "\n".join(f"{i}. {q}" for i, q in enumerate(qs, 1))
                + "\n\nYour next message to me answers these, and I write it then. Tap Report again to have it written with what the page says.")
        ch = await bus.append({"type": "chair", "id": new_id("ch"), "author": "chair", "role": "reply", "sayIds": [], "text": text,
                               "reportId": w.rid, "model": ", ".join(sorted(w.models)), "seconds": round(w.spent.seconds, 1), "cost": round(w.spent.usd, 5)})
        out = {"status": "asking", "questions": qs, "chairId": ch["id"]}
        await bus.append({"type": "report", "id": new_id("rs"), "reportId": w.rid, "author": "chair", **out,
                          "seconds": round(time.monotonic() - t0, 1), "cost": round(w.spent.usd, 5)})
        await told(w, "asking: " + "; ".join(qs)[:150], t0)
        return out
    if plan is None:
        fallback = f"the Chair wrote no outline ({w.last_why or 'no reply'}): the report's prose is code's"
    else:
        title = str(plan.get("title") or "") or None
        secs = rt.sections_of(p)
        for k, sec in enumerate(secs, 1):
            await w.stage(f"section {k} of {len(secs)}: {w.headings.get(sec, 'Abstract')}")
            text, why = await w.section(chair, sec, plan, mat, prose, title or "")
            if text is not None:
                prose[sec] = text
            else:
                notes.setdefault(sec, []).append(f"The Chair's text for this section did not pass the checks ({rt.clip(why, 300)}); "
                                                 "what stands here is written by code from the record.")
        # the Critic reads the draft against the record; a section it objects to is revised once and read again
        if prose:
            await w.stage("the Critic reads the draft")
            objections = await w.critic(critic_llm, mat, prose, p, bib)
            by_sec: dict[str, list[dict]] = {}
            for o in objections:
                by_sec.setdefault(o["section"], []).append(o)
            if by_sec:
                await w.stage(f"revising {', '.join(w.headings.get(s, 'Abstract') for s in by_sec)} after the Critic's reading")
                revised = set()
                for sec, objs in by_sec.items():
                    extra = REPORT_REVISE.format(objections="\n".join(f"- {('“' + o['quote'] + '”: ') if o['quote'] else ''}{o['text']}" for o in objs))
                    text, _ = await w.section(chair, sec, plan, mat, {k: v for k, v in prose.items() if k != sec}, title or "",
                                              extra=extra, current=prose[sec])
                    if text is not None:
                        prose[sec] = text
                        revised.add(sec)
                still = [o for o in objections if o["section"] not in revised]
                if revised:
                    await w.stage("the Critic reads the revised sections")
                    still += await w.critic(critic_llm, mat, prose, p, bib, only=revised)
                objections = still              # each a footnote on the sentence it quotes (the server places them)
    await w.stage("compiling, with the plots drawn again by their programs")
    got = await w.server.final(prose, title, notes, objections)
    out = {"status": "done", "pages": int(got.get("pages") or 0), "pdf": bool(got.get("pdf")), "bytes": int(got.get("bytes") or 0),
           "objections": [{"section": o["section"], "text": objection_note(o)} for o in objections],
           "seconds": round(time.monotonic() - t0, 1), "cost": round(w.spent.usd, 5)}
    if fallback:
        out["fallback"] = fallback[:600]
    if not got.get("pdf"):
        out["why"] = str(got.get("why") or "no PDF")[:600]
    await bus.append({"type": "report", "id": new_id("rs"), "reportId": w.rid, "author": "chair", **out})
    await told(w, f"done: {out['pages']} pages, {len(objections)} open objections" + (f"; {fallback}" if fallback else ""), t0)
    return out


async def told(w: Writer, status: str, t0: float) -> None:
    """The job's `told` record (lane `report`): what it was given and what it cost."""
    try:
        await w.bus.append({"type": "told", "id": new_id("td"), "claimId": "", "author": "driver", "lane": "report", "agent": "Chair",
                            "verb": "report", "status": status[:160], "seconds": round(time.monotonic() - t0, 1), "calls": w.calls,
                            "cost": round(w.spent.usd, 5), "models": ", ".join(sorted(w.models))[:300], "prompt": w.prompt,
                            "told": {"index": [c["ref"] for c in w.rows][:200], "definitions": [c["ref"] for c in w.rows if c.get("kind") == "definition"][:200],
                                     "notes": [c["ref"] for c in w.rows if c.get("kind") == "note"][:200], "chars": len(w.prompt)},
                            "pulled": [{"tool": u["tool"], "args": u["asked"], "chars": u.get("chars", len(u.get("summary") or ""))} for u in w.used],
                            "reportId": w.rid})
    except Exception as e:  # noqa: BLE001 (the record of the job is evidence; its failure is logged, the report stands)
        w.log(f"report {w.rid}: the told record was not written: {type(e).__name__}: {e}")


async def run(ctx: dict, report: dict, *, llm_for, interview=None, may_ask: bool = True, server=None, budget=None, answers=None) -> str:
    """The job as the driver runs it: whichever way it ends, the report's last event says so."""
    bus = ctx["bus"]
    try:
        out = await write(ctx, report, llm_for=llm_for, interview=interview, may_ask=may_ask, server=server, budget=budget, answers=answers)
        return out["status"]
    except asyncio.CancelledError:
        with _quiet():
            await bus.append({"type": "report", "id": new_id("rs"), "reportId": report["id"], "status": "stopped", "author": "chair",
                              "why": (ctx.get("report_stop_why") or {}).get(report["id"]) or "stopped by a second tap"})
        raise
    except Exception as e:  # noqa: BLE001
        ctx["log"](f"report {report['id']}: failed: {type(e).__name__}: {e}")
        with _quiet():
            await bus.append({"type": "report", "id": new_id("rs"), "reportId": report["id"], "status": "failed", "author": "chair",
                              "error": f"{type(e).__name__}: {e}"[:600]})
        return "failed"


class _quiet:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return exc[0] is not None and issubclass(exc[0], Exception)
