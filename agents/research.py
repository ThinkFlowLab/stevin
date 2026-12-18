"""The research task (doc/spec/5-agents/librarian.md, R-277): a long search of the literature on a row, under a budget
target, by a research loop that reaches nothing but Stevin's tools.

A tap on Research, or the Chair's proposal confirmed by a tap (R-65), starts it. It runs in four parts:

1. **The gate.** Web research must be ticked (R-166) and the loop installed (`./stevinctl setup research`, its own venv
   under research/); else the task does not start and the Chair's conversation says why (R-107).
2. **The question clarified.** The Genius says what is asked and what a proof would need, the row's Lean statement is
   read, the Experimenter computes small cases when the Genius names some, and the Librarian writes the plan. Each is one
   model call, counted in the task.
3. **The loop.** LangChain's Deep Agents (research/loop.py) in a network namespace of its own with no interface
   (`unshare -rn`). Its one way out is a Unix socket this module serves: `/v1/chat/completions`, a relay to the page's
   model through the job's counting client (the row shows the money, the day's limit and the hold apply), and `/mcp`,
   Stevin's tools: the search adapter (R-276), the research fetch route (R-275), the Librarian's shelf, the Genius, the
   Formaliser's comparison and the sandbox. Every refusal reaches the model with its reason (decision 21).
4. **The findings.** The works the report cites by arXiv identifier are fetched to the Librarian's shelf and read for a
   verbatim passage as a Literature tap reads (R-6); a passage both readers take the same way makes a row of its own
   (R-66). The task ends in one `literature` event of kind `research`: every query, refused ones apart (R-65, R-276), the
   report, the verdict, what it cost.

The budget is a target, not a limit (R-50): at 80 % of its dollars or minutes every tool answer says to write up, at
100 % no tool is offered any more; nothing running is cut. Only the day's limit, the hold and Stop cut it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path

from aiohttp import web

from agents.bus import new_id
from agents.search_adapter import SERVICES, WAYS, Adapter, tell
from server import consent

ROOT = Path(__file__).resolve().parent.parent
LOOP = ROOT / "research" / "loop.py"
PYTHON = ROOT / "research" / ".venv" / "bin" / "python"
VERB = "research"
INSTALL = "./stevinctl setup research"
PAGE_CHARS = 20_000             # of a fetched page's text, given to the model
ANSWER_CHARS = 30_000           # of any tool's answer
QUERIES_MAX, FETCHES_MAX = 300, 200        # kept in the task's record
REPORT_CHARS, PLAN_CHARS = 40_000, 4_000
WRAP_AT = 0.8                   # of the budget: write up
NOTES_EVERY_S = 20              # the row's notes are read again at most this often
PROGRESS_EVERY_S = 4
MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
ARXIV_IN = re.compile(r"(?:arxiv(?:\.org/(?:abs|pdf)/|:\s?))((?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}))(?:v\d+)?", re.I)
VERDICT = re.compile(r"^\W*verdict:\s*(stated|related|not found)\b", re.I | re.M)


def installed() -> bool:
    return PYTHON.exists() and LOOP.exists()


_CONFINE: list = []


def confinement() -> tuple[list[str] | None, str]:
    """(the argv prefix that runs the loop with no network, or None; why not). A namespace of its own with no interface:
    the loop reaches the driver's socket through the file system and nothing else."""
    if not _CONFINE:
        unshare = shutil.which("unshare")
        if not unshare:
            _CONFINE.append((None, "unshare is not installed (util-linux)"))
        else:
            try:
                r = subprocess.run([unshare, "-rn", "true"], capture_output=True, text=True, timeout=10)
                _CONFINE.append(([unshare, "-rn", "--"], "") if r.returncode == 0 else
                                (None, f"this system does not let a user make a network namespace ({' '.join((r.stderr or '').split())[:200]})"))
            except (OSError, subprocess.TimeoutExpired) as e:
                _CONFINE.append((None, f"unshare could not run: {type(e).__name__}"))
    return _CONFINE[0]


def budget_of(budgets: dict | None = None) -> tuple[float, float]:
    """The task's target ($, minutes): config/budgets.toml [research]."""
    if budgets is None:
        import tomllib
        budgets = tomllib.loads((ROOT / "config" / "budgets.toml").read_text())
    b = budgets.get("research") or {}
    return float(b.get("usd", 2.0)), float(b.get("minutes", 20))


class Budget:
    """The task's target: its dollars (the job's counted calls) and its minutes, whichever is nearer spent."""

    def __init__(self, told, usd: float, minutes: float):
        self.told, self.usd, self.minutes, self.t0 = told, usd, minutes, time.monotonic()

    def spent(self) -> float:
        return max(self.told.cost / self.usd if self.usd > 0 else 0.0, (time.monotonic() - self.t0) / 60 / self.minutes if self.minutes > 0 else 0.0)

    def words(self) -> str:
        return f"${self.told.cost:.2f} of ${self.usd:.2f}, {int((time.monotonic() - self.t0) / 60)} of {int(self.minutes)} minutes"

    def state(self) -> str:
        s = self.spent()
        return "spent" if s >= 1 else "wrap" if s >= WRAP_AT else "ok"


def page_text(pages: list[dict]) -> str:
    return "\n\n".join(p.get("text") or "" for p in pages).strip()


FETCH_ADVICE = {"own-route": "Use the tool it names.", "search-page": "Use the search tool instead.",
                "query-length": "Shorten the URL's query string, or use the search tool.", "url-length": "Use a shorter URL.",
                "consent": "The Chair's conversation tells the mathematician; do not fetch again.", "zone": "Do not fetch again.",
                "paused": "Read another page, or this one later.", "capped": "No page is read through this route again today.",
                "redirects": "Use another URL for the same work.", "too-large": "Use a smaller page or another URL for the work.",
                "content-type": "Only pages and PDFs are read.", "address": "That host may not be reached.",
                "scheme": "Only http and https on ports 80 and 443.", "url": "Give a whole URL.",
                "web-proxy": "This computer reaches the web only through a proxy, which the route does not use: do not fetch again."}


def tell_fetch(r: dict) -> str:
    """A refused fetch, as the model reads it: nothing was read, why, and what to do (R-275, decision 21)."""
    why = str(r.get("error") or f"HTTP {r.get('status')}")
    more = []
    if r.get("limit") is not None:
        more.append(f"limit {r['limit']}" + (f", this one {r['length']}" if r.get("length") is not None else ""))
    if r.get("use"):
        more.append(f"use {r['use']}")
    if r.get("redirectedTo"):
        more.append(f"redirected to {r['redirectedTo']}")
    if r.get("retryAfter") is not None:
        more.append(f"ask again after {r['retryAfter']} s")
    reason = r.get("reason") or ("paused" if r.get("paused") else "capped" if r.get("capped") else None)
    if reason:
        return (f"Refused ({reason}), and nothing was read: {why}" + (f" ({'; '.join(more)})" if more else "") + ". "
                + FETCH_ADVICE.get(reason, "")).strip()
    return f"Not read: {why}. This says nothing about what the page holds."


def flat(message: dict) -> dict:
    """A message as Stevin's model client takes it: content as text. LangChain sends a tool's answer, and Deep Agents a
    system prompt, as a list of text blocks (with cache marks Stevin's client sets by itself); their texts, joined."""
    c = message.get("content")
    if isinstance(c, list):
        message = {**message, "content": "\n\n".join(str(b.get("text") or "") if isinstance(b, dict) else str(b) for b in c
                                                     if not isinstance(b, dict) or b.get("type", "text") == "text")}
    return message


class Task:
    """One research task's tools, its record and its budget, as the loop reaches them through the socket."""

    def __init__(self, ctx: dict, claim: dict, request_id: str, told, question: str):
        self.ctx, self.claim, self.request_id, self.told, self.question = ctx, claim, request_id, told, question
        self.bus, self.log = ctx["bus"], ctx.get("log", print)
        usd, minutes = budget_of(ctx.get("budgets") or {})
        self.budget = Budget(told, usd, minutes)
        online = ctx.get("online")
        if online is None:
            from agents import librarian
            from corpus.egress import Egress
            online = librarian.Online(egress=Egress(), sandbox_url=getattr(ctx.get("sandbox"), "url", "") or "")
        self.online = online
        self.llm = ctx["llm_for"]("research")
        self.adapter = Adapter(online.egress, ctx["llm_for"]("librarian"), usd_left=self.usd_left)
        self.fetches: list[dict] = []
        self.calls = 0
        self.wrapped_told = False
        self.notes_seen: set[str] = set()
        self.notes_at = 0.0
        self.progress_at = 0.0
        self.lean, self.readback = self._statement()

    def usd_left(self) -> float:
        return max(0.0, self.budget.usd - self.told.cost)

    def _statement(self) -> tuple[str | None, str | None]:
        st = (self.claim.get("record") or {}).get("statement") or {}
        return st.get("lean"), st.get("readback")

    async def progress(self, text: str, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.progress_at < PROGRESS_EVERY_S:
            return
        self.progress_at = now
        await self.bus.append({"type": "progress", "id": new_id("pg"), "claimId": self.claim["id"], "author": "librarian",
                               "agent": "Librarian", "lane": "research", "text": text[:200], "done": False})

    async def new_notes(self) -> str:
        """The mathematician's notes on the row added since the task began, once each (§5.2: the plan may be changed
        while the task runs; it does not wait for that)."""
        now = time.monotonic()
        if now - self.notes_at < NOTES_EVERY_S:
            return ""
        self.notes_at = now
        from agents.context import notes_for
        try:
            st = await self.bus.state()
        except Exception:  # noqa: BLE001
            return ""
        claims = st.get("claims") or []
        row = next((c for c in claims if c["id"] == self.claim["id"]), None)
        if row is None:
            return ""
        fresh = [n for n in notes_for(row, claims) if n.get("id") not in self.notes_seen]
        self.notes_seen |= {n.get("id") for n in fresh}
        return "\n".join(f"The mathematician's note on the row: {n.get('prose')}" for n in fresh if n.get("prose"))

    def remember_notes(self, claims: list[dict]) -> None:
        from agents.context import notes_for
        row = next((c for c in claims if c["id"] == self.claim["id"]), self.claim)
        self.notes_seen = {n.get("id") for n in notes_for(row, claims)}

    # ---- the tools ------------------------------------------------------------------------------------------------

    def tools(self) -> dict[str, dict]:
        services = ", ".join(f"{k} ({what})" for k, (_, _, what) in SERVICES.items())
        s = lambda **props: {"type": "object", "properties": {k: {"type": "string", **v} for k, v in props.items()},
                             "required": list(props)}
        return {
            "search": {"description": f"One search of one service through Stevin's search adapter. Services: {services}. "
                                      f"Every service but theorems takes keywords of at most {self.adapter.limit} characters.",
                       "schema": s(service={"enum": list(SERVICES), "description": "the service"},
                                   query={"description": "for theorems one sentence stating the theorem; else a few keywords"}),
                       "run": self.t_search},
            "cites": {"description": "What a work cites (references) or what cites it (citations), by its arXiv identifier, DOI or Zbl number.",
                      "schema": s(work={"description": "arXiv:2401.12345, 10.1112/… or Zbl 1191.11025"},
                                  way={"enum": list(WAYS), "description": "references or citations"}),
                      "run": self.t_cites},
            "fetch_page": {"description": "One web page or PDF by its URL, as text. Services with a search of their own "
                                          "(arXiv, zbMATH, Crossref, Semantic Scholar, GitHub …) are refused here: use their tool.",
                           "schema": s(url={"description": "an http or https URL"}), "run": self.t_fetch},
            "get_paper": {"description": "Keep a paper by its arXiv identifier on Stevin's shelf, where Stevin checks a "
                                         "quotation from it. At most 3 per task.",
                          "schema": s(id={"description": "an arXiv identifier, such as 2401.12345 or math/0601001"}), "run": self.t_paper},
            "ask_genius": {"description": "Ask Stevin's mathematician model a question about the mathematics: names, "
                                          "reformulations, what a proof needs.",
                           "schema": s(question={"description": "the question"}), "run": self.t_genius},
            "compare_statements": {"description": "Whether a statement found in the literature implies the row's statement, "
                                                  "and how their hypotheses differ.",
                                   "schema": s(found={"description": "the statement found, as the work states it"}), "run": self.t_compare},
            "run_program": {"description": "Run a short Python program in Stevin's sandbox (no network, 60 s) and return what it prints.",
                            "schema": s(program={"description": "the Python program"}), "run": self.t_program},
        }

    async def call(self, name: str, args: dict) -> str:
        """A tool's answer as the model reads it, with the budget's word and the mathematician's new notes."""
        tool = self.tools().get(name)
        if tool is None:
            return f"Refused: there is no tool {name}."
        self.calls += 1
        state = self.budget.state()
        if state == "spent":
            return (f"Refused (budget): the task's budget is spent ({self.budget.words()}): no further search or tool is offered. "
                    "Write the report now, with what you have.")
        missing = [k for k in tool["schema"]["required"] if not isinstance(args.get(k), str) or not args[k].strip()]
        if missing:
            return f"Refused: {name} needs {', '.join(missing)}."
        try:
            out = await tool["run"](args)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  (a tool that fails says so to the model; the log keeps the rest)
            self.log(f"research: {name} failed: {type(e).__name__}: {e}")
            out = f"{name} failed: {type(e).__name__}. This says nothing about the literature."
        out = out[:ANSWER_CHARS]
        if self.budget.state() != "ok":
            out += (f"\n\n[Stevin: {self.budget.words()} spent of the task's target. Write the report now; at the target no tool "
                    "is offered any more.]")
        notes = await self.new_notes()
        return out + (f"\n\n[{notes}]" if notes else "")

    async def t_search(self, a: dict) -> str:
        service = a["service"].strip()
        if service not in SERVICES:
            return f"Refused: the services are {', '.join(SERVICES)}."
        await self.progress(f"searching {SERVICES[service][1]}: {a['query'][:120]}")
        return tell(await self.adapter.search(service, a["query"]))

    async def t_cites(self, a: dict) -> str:
        if a["way"] not in WAYS:
            return f"Refused: way is {' or '.join(WAYS)}."
        await self.progress(f"following {a['way']} of {a['work'][:80]}")
        answer = await self.adapter.cites(a["work"], a["way"])
        return tell(answer)

    async def t_fetch(self, a: dict) -> str:
        url = a["url"].strip()
        query = urllib.parse.urlsplit(url).query if "://" in url else ""
        entry = {"url": url[:300], **({"possibleSearch": True} if query else {})}
        self.fetches.append(entry)
        await self.progress(f"reading {url[:150]}")
        r = await asyncio.to_thread(self.online.egress.read_page, url, self.told.job or "")
        if r.get("status") != 200:
            entry.update(outcome="refused" if r.get("refused") or r.get("paused") or r.get("capped") else "failed",
                         **({"reason": r["reason"]} if r.get("reason") else {}))
            return tell_fetch(r)
        kind = str(r.get("type") or "").split(";")[0].strip().lower()
        fmt = "pdf" if "pdf" in kind else "html" if "html" in kind or "xml" in kind else None
        body = r.get("body") or b""
        if fmt is None:                 # plain text, markdown, JSON: read as they are
            text = body.decode("utf-8", "replace")
        else:
            from corpus.parse import parse
            sandbox = self.ctx.get("sandbox")
            if sandbox is None or not getattr(sandbox, "url", ""):
                entry.update(outcome="failed")
                return "Not read: a page from the network is read only in Stevin's sandbox, and no sandbox is configured."
            pages, _, why = await parse(sandbox, fmt, body)
            if pages is None:
                entry.update(outcome="failed")
                return f"Not read: {why}. This says nothing about what the page holds."
            text = page_text(pages)
        entry.update(outcome="read", chars=len(text))
        head = f"{r.get('url') or url} ({len(text)} characters" + (", cut here" if len(text) > PAGE_CHARS else "") + "):\n"
        return head + (text[:PAGE_CHARS] or "(the page holds no text)")

    async def t_paper(self, a: dict) -> str:
        m = ARXIV_IN.search("arxiv:" + a["id"].strip().removeprefix("arXiv:").removeprefix("arxiv:"))
        if not m:
            return "Refused: get_paper takes an arXiv identifier, such as 2401.12345 or math/0601001."
        pid = m.group(1)
        kept = [f for f in self.fetches if f.get("paper")]
        if len(kept) >= 3:
            return "Refused: the task keeps at most 3 papers; name the others in the report, and Stevin checks them there."
        from corpus import fetch
        from corpus.index import available
        if pid in set(available()):
            self.fetches.append({"url": f"arXiv:{pid}", "paper": pid, "outcome": "on the shelf"})
            return f"arXiv:{pid} is on Stevin's shelf already."
        await self.progress(f"fetching arXiv:{pid}")
        added = {"by": "librarian", "board": self.bus.board, "page": self.bus.page, "claimId": self.claim["id"],
                 "query": f"research {self.request_id}"[:200], "service": "arxiv"}
        idx, why = await asyncio.to_thread(lambda: fetch.add(pid, egress=self.online.egress, sandbox=self.online.sandbox_url,
                                                             log=self.log, added=added))
        self.fetches.append({"url": f"arXiv:{pid}", "paper": pid, "outcome": "fetched" if idx else "failed"})
        return f"arXiv:{pid} is kept on Stevin's shelf." if idx else f"arXiv:{pid} was not kept: {why}."

    async def t_genius(self, a: dict) -> str:
        from agents.prompts import RESEARCH_GENIUS
        await self.progress("asking the Genius")
        r = await self.ctx["llm_for"]("genius").chat([{"role": "system", "content": RESEARCH_GENIUS},
                                                      {"role": "user", "content": f"The row: {self.question}\n\nThe question: {a['question']}"}],
                                                     tag="research.genius", cache=False)
        return (r.get("content") or "").strip() or f"The Genius did not answer: {r.get('error') or 'an empty reply'}."

    async def t_compare(self, a: dict) -> str:
        from agents import formaliser
        await self.progress("comparing a found statement with the row's")
        got = await formaliser.compare(self.ctx["llm_for"]("formaliser"), a["found"], self.claim.get("prose") or self.question,
                                       lean=self.lean, readback_text=self.readback)
        return (f"The Formaliser's reading (a model's, not the kernel's): {got['verdict']}. {got['why']}"
                + ("".join(f"\n- {d}" for d in got["differences"])))

    async def t_program(self, a: dict) -> str:
        sandbox = self.ctx.get("sandbox")
        if sandbox is None:
            return "Refused: no sandbox is configured here."
        await self.progress("running a program in the sandbox")
        rep = await sandbox.run(a["program"], language="python", wall_s=60)
        if rep.get("exit") is None:
            return f"Refused: the program did not run: {rep.get('error') or 'the sandbox refused it'}."
        killed = {"timeout": ", killed at 60 s", "oom": ", killed at the memory cap", "disk": ", killed: it wrote too much"}.get(rep.get("killed"), "")
        out = (rep.get("stdout") or "") + (f"\n--- stderr ---\n{rep['stderr']}" if (rep.get("stderr") or "").strip() else "")
        return f"exit {rep.get('exit')}{killed}\n" + (out[:10_000] or "(it printed nothing)")

    # ---- the socket: the relay and the MCP endpoint -----------------------------------------------------------------

    def app(self, token: str) -> web.Application:
        app = web.Application(client_max_size=32 * 2**20)

        def allowed(request: web.Request) -> bool:
            return secrets.compare_digest(request.headers.get("Authorization", ""), f"Bearer {token}")

        async def relay(request: web.Request) -> web.Response:
            if not allowed(request):
                return web.json_response({"error": {"message": "unauthorised"}}, status=401)
            body = await request.json()
            msgs = body.get("messages")
            if not isinstance(msgs, list) or not all(isinstance(m, dict) for m in msgs):
                return web.json_response({"error": {"message": "messages"}}, status=400)
            msgs = [flat(m) for m in msgs]
            r = await self.llm.chat(msgs, tools=body.get("tools") or None, tag="research.loop", usd_left=None)
            calls = r.get("tool_calls") or []
            if r.get("content") is None and not calls:
                return web.json_response({"error": {"message": f"the model call failed: {r.get('error')}"[:500]}}, status=502)
            message = {"role": "assistant", "content": r.get("content") or ""}
            if calls:
                message["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                                         for c in calls]
            usage = r.get("usage") or {}
            return web.json_response({"id": new_id("rc"), "object": "chat.completion", "created": int(time.time()),
                                      "model": r.get("model") or "stevin", "choices": [{"index": 0, "message": message,
                                                                                        "finish_reason": "tool_calls" if calls else "stop"}],
                                      "usage": {"prompt_tokens": int(usage.get("prompt_tokens") or 0),
                                                "completion_tokens": int(usage.get("completion_tokens") or 0),
                                                "total_tokens": int(usage.get("total_tokens") or 0)}})

        async def mcp(request: web.Request) -> web.Response:
            if request.method != "POST":
                return web.Response(status=405)
            if not allowed(request):
                return web.json_response({"error": "unauthorised"}, status=401)
            try:
                msg = await request.json()
            except ValueError:
                return web.json_response({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}}, status=400)
            method, mid = msg.get("method"), msg.get("id")
            if "id" not in msg:                     # a notification: taken
                return web.Response(status=202)
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

            def result(res: dict) -> web.Response:
                return web.json_response({"jsonrpc": "2.0", "id": mid, "result": res})
            if method == "initialize":
                asked = params.get("protocolVersion")
                return result({"protocolVersion": asked if asked in MCP_VERSIONS else MCP_VERSIONS[0], "capabilities": {"tools": {}},
                               "serverInfo": {"name": "stevin-research", "version": "1"}})
            if method == "ping":
                return result({})
            if method == "tools/list":
                return result({"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"]}
                                         for n, t in self.tools().items()]})
            if method == "tools/call":
                text = await self.call(str(params.get("name")), params.get("arguments") if isinstance(params.get("arguments"), dict) else {})
                return result({"content": [{"type": "text", "text": text}], "isError": False})
            return web.json_response({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})

        app.router.add_post("/v1/chat/completions", relay)
        app.router.add_route("*", "/mcp", mcp)
        return app


async def clarify(task: Task) -> tuple[str, dict]:
    """§5.2: the Genius, the row's Lean, the Experimenter's small cases, the Librarian's plan. (plan, parts)."""
    from agents.prompts import RESEARCH_CLARIFY, RESEARCH_PLAN
    ctx = task.ctx
    await task.progress("clarifying the question with the Genius", force=True)
    r = await ctx["llm_for"]("genius").chat([{"role": "system", "content": RESEARCH_CLARIFY},
                                             {"role": "user", "content": task.question}], tag="research.clarify", cache=False)
    said = (r.get("content") or "").strip()
    parts: dict = {"genius": said[:3000]}
    m = re.search(r"SMALL CASES:\s*(.+)", said)
    small = (m.group(1).strip() if m else "none")
    if small.lower().rstrip(".") not in ("none", "") and ctx.get("sandbox") is not None and consent.load().get("experiments"):
        from agents import experimenter
        await task.progress("computing small cases", force=True)
        exp = (ctx.get("budgets") or {}).get("experimenter", {})
        got = await experimenter.experiment(ctx["llm_for"]("experimenter"), ctx["sandbox"], f"Compute: {small}\n\nFor the question: {task.question}",
                                            purpose="research", turns=2, wall_s=float(exp.get("wall_s", 60)), log=task.log)
        parts["small"] = f"{got.get('text') or ''}\n{(got.get('stdout') or '')[-1500:]}".strip()[:2000]
    if task.lean:
        parts["lean"] = task.lean[:3000]
    await task.progress("writing the plan", force=True)
    given = "\n\n".join(f"{head}:\n{parts[k]}" for k, head in (("genius", "The Genius"), ("lean", "The row's Lean statement"),
                                                                   ("small", "Small cases, computed in the sandbox")) if parts.get(k))
    r = await ctx["llm_for"]("librarian").chat([{"role": "system", "content": RESEARCH_PLAN},
                                                {"role": "user", "content": f"The question:\n{task.question}\n\n{given}"}],
                                               tag="research.plan", cache=False)
    plan = (r.get("content") or "").strip()[:PLAN_CHARS]
    return plan, parts


async def loop(task: Task, plan: str, argv: list[str]) -> dict:
    """The loop, confined, until it writes its report or is stopped. Its stdout's last line is its result."""
    workdir = Path(tempfile.mkdtemp(prefix="stevin-research-"))
    sock, token = str(workdir / "driver.sock"), secrets.token_urlsafe(24)
    runner = web.AppRunner(task.app(token), access_log=None)
    await runner.setup()
    await web.UnixSite(runner, sock).start()
    os.chmod(sock, 0o600)
    proc = None
    try:
        payload = {"question": task.question, "plan": plan, "socket": sock, "token": token, "date": time.strftime("%Y-%m-%d"),
                   "max_chars": task.adapter.limit, "sub_agents": 3, "rounds": 3, "recursion_limit": 200}
        proc = await asyncio.create_subprocess_exec(*argv, str(PYTHON), "-I", str(LOOP), stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd=str(workdir),
                                                    env={"PATH": "/usr/bin:/bin", "HOME": str(workdir), "LANG": "C.UTF-8"},
                                                    start_new_session=True)
        proc.stdin.write(json.dumps(payload).encode())
        await proc.stdin.drain()
        proc.stdin.close()

        async def errors() -> list[str]:
            kept: list[str] = []
            async for line in proc.stderr:
                s = line.decode("utf-8", "replace").rstrip()
                if s and not s.startswith("{"):
                    kept = (kept + [s])[-20:]
            return kept
        tail = asyncio.create_task(errors())
        out = await proc.stdout.read()
        await proc.wait()
        lines = [x for x in out.decode("utf-8", "replace").splitlines() if x.strip()]
        try:
            got = json.loads(lines[-1]) if lines else {}
        except ValueError:
            got = {}
        if not got:
            said = await tail
            got = {"report": "", "error": f"the loop ended with exit {proc.returncode} and no result" + (f": {said[-1][:300]}" if said else "")}
        else:
            tail.cancel()
        return got
    finally:
        if proc is not None and proc.returncode is None:        # stopped: the loop and whatever it started end with it
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)
        await runner.cleanup()
        shutil.rmtree(workdir, ignore_errors=True)


SUMMARY_CHARS = 2500
_HEAD = re.compile(r"^(#{2,3})\s+(.*)$", re.M)


def _sections(report: str) -> tuple[str, list[tuple[str, str]]]:
    """The report's text before its first heading, and its sections as (heading line, whole section) in order."""
    heads = list(_HEAD.finditer(report))
    if not heads:
        return report, []
    return report[:heads[0].start()], [(m.group(0), report[m.start():(heads[i + 1].start() if i + 1 < len(heads) else len(report))])
                                      for i, m in enumerate(heads)]


def bottom_line_first(report: str) -> str:
    """The report with its bottom-line section right after the verdict line: the loop is asked for that order, and
    this keeps it where the loop put the answer last (a long report read from the top hides it)."""
    lead, secs = _sections(report)
    i = next((k for k, (h, _) in enumerate(secs) if "bottom line" in h.lower()), None)
    if not i:                               # none, or already first
        return report
    sec = secs.pop(i)[1]
    return lead + (sec if sec.endswith("\n") else sec + "\n\n") + "".join(x for _, x in secs)


def summary_of(report: str) -> str:
    """What the row says of a research report where the whole is not read (the Chair's view of the row): the
    bottom-line section, or the first section where there is none, and the list of sources, within SUMMARY_CHARS."""
    _, secs = _sections(report)
    listing = lambda h: h.lstrip("#").strip().lower().rstrip(":") in ("sources", "references")   # noqa: E731  (not "primary-source quotations")
    body = [x for h, x in secs if not listing(h)]
    bottom = next((x for h, x in secs if "bottom line" in h.lower()), body[0] if body else "")
    sources = next((x for h, x in secs if listing(h)), "")
    out = bottom.strip()
    if sources:
        room = SUMMARY_CHARS - len(out) - 2
        out += "\n\n" + (sources.strip() if len(sources.strip()) <= room else sources.strip()[:max(room - 1, 0)] + "…")
    return out[:SUMMARY_CHARS]


def cited_arxiv(report: str) -> list[str]:
    """The arXiv identifiers a report names, in its order, once each."""
    return list(dict.fromkeys(m.group(1) for m in ARXIV_IN.finditer(report or "")))


def verdict_of(report: str) -> str | None:
    m = VERDICT.search(report or "")
    return m.group(1).lower() if m else None


WHERE = {"theorems": "theorems", "arxiv": "arxiv", "zbmath": "zbmath", "crossref": "crossref", "s2": "s2", "web": "web"}


def searched_summary(record: list[dict], fetches: list[dict]) -> list[dict]:
    """The `searched` of the task's `literature` event: one line per service, and one for the pages read."""
    out: dict[str, dict] = {}
    for e in record:
        w = WHERE.get(e["service"], "web")
        s = out.setdefault(w, {"where": w, "query": str(e.get("query") or "")[:200], "hits": 0})
        s["hits"] += int(e.get("found") or 0)
    if fetches:
        out["fetch"] = {"where": "fetch", "query": str(fetches[0].get("url") or "")[:200], "hits": sum(1 for f in fetches if f.get("outcome") == "read")}
    return list(out.values())[:12]


def query_lines(record: list[dict]) -> list[dict]:
    keep = ("service", "outcome", "found", "reason", "limit", "length", "sent", "error")
    return [{"query": str(e.get("query") or "")[:200], **{k: (str(e[k])[:200] if isinstance(e.get(k), str) else e[k]) for k in keep if e.get(k) is not None}}
            for e in record][:QUERIES_MAX]


async def gate(ctx: dict, claim: dict) -> str | None:
    """Why the task cannot start, said in the Chair's conversation; None when it can."""
    from agents import notices
    bus = ctx["bus"]
    if not consent.load().get("web_research"):
        await notices.write(bus, "web_research", "A research task was not started.")
        return "not started: web research is off"
    if not installed():
        await bus.append({"id": f"notice-install-research" + (f"-{bus.branch}" if getattr(bus, "branch", None) else ""),
                          "type": "chair", "author": "chair", "role": "notice", "install": "research",
                          "text": f"A research task was not started: the research loop is not installed on this computer. It is an "
                                  f"optional part of Stevin; `{INSTALL}` adds it (a download of about 170 MB), and then Research works."})
        return "not started: the research loop is not installed"
    argv, why = confinement()
    if argv is None:
        return f"not started: the research loop runs only with no network of its own, and {why}"
    return None


def question_of(claim: dict, request: dict | None) -> str:
    """The question: what the Chair's proposal said, else the row's words and symbols."""
    said = str((request or {}).get("question") or "").strip()
    if said:
        return said
    sym = "; ".join(f"{k}: {v}" for k, v in (claim.get("symbols") or {}).items())
    kind = claim.get("kind") or "claim"
    return (f"Is this {kind} in the literature? " if kind != "question" else "") + claim["prose"] + (f"\n(symbols: {sym})" if sym else "")


async def work(ctx: dict, claim: dict, *, request_id: str, told, request: dict | None = None) -> str:
    """The job of a Research tap. Whatever happens, it ends in one `literature` event of kind `research` (R-65)."""
    bus, log = ctx["bus"], ctx.get("log", print)
    t0 = time.monotonic()
    question = question_of(claim, request)
    task: Task | None = None
    plan, report, note, found, checked, got = "", "", None, [], [], {}
    try:
        stopped = await gate(ctx, claim)
        if stopped:
            note = stopped
        else:
            task = Task(ctx, claim, request_id, told, question)
            st = await bus.state()
            task.remember_notes(st.get("claims") or [])
            plan, _ = await clarify(task)
            await task.progress("researching" + (f": {plan.splitlines()[0][:150]}" if plan else ""), force=True)
            got = await loop(task, plan, confinement()[0])
            report = bottom_line_first(str(got.get("report") or ""))[:REPORT_CHARS]
            if got.get("error"):
                note = f"the loop stopped: {got['error']}"[:200]
            ids = cited_arxiv(report)
            if ids:
                await task.progress(f"checking {len(ids)} cited work{'s' if len(ids) != 1 else ''} for a verbatim passage", force=True)
                from agents import librarian
                exp = (ctx.get("budgets") or {}).get("experimenter", {})
                ev, _, checked = await librarian.check_works(
                    bus, ctx["llm_for"]("librarian"), ctx["llm_for"]("verifier"), claim, ids, task.online, request_id=request_id, log=log,
                    tools={"experimenter_llm": ctx["llm_for"]("experimenter"), "sandbox": ctx.get("sandbox"),
                           "experiment_kw": dict(wall_s=float(exp.get("wall_s", 60)))})
                if ev is not None:
                    found.append(ev["id"])
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        note = f"the task stopped: {type(e).__name__}: {e}"[:200]
        log(f"research: {claim.get('short')}: {note}")
    record = task.adapter.record if task else []
    fetches = task.fetches if task else []
    usd, minutes = budget_of(ctx.get("budgets") or {})
    refused = sum(1 for e in record if e["outcome"] == "refused") + sum(1 for f in fetches if f.get("outcome") == "refused")
    await bus.append({"type": "literature", "id": new_id("lt"), "claimId": claim["id"], "author": "librarian", "requestId": request_id,
                      "kind": "research", "searched": searched_summary(record, fetches), "found": found, "note": note,
                      "verdict": verdict_of(report), "question": question[:2000], "plan": plan, "report": report,
                      **({"summary": summary_of(report)} if report else {}),
                      "queries": query_lines(record), "fetches": fetches[:FETCHES_MAX], "checked": checked[:20],
                      "counts": {"queries": len(record), "refused": refused, "fetches": len(fetches), "calls": task.calls if task else 0},
                      "budget": {"usd": usd, "minutes": minutes},
                      "seconds": round(time.monotonic() - t0, 1)})
    if note and not report:
        return note
    return f"{len(found)} found" if found else (verdict_of(report) or "ended")
