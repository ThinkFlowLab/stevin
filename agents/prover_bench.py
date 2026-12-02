"""The prover bench: a cheaper prover (DeepSeek V4.1 Flash) on the hidden steps of a recorded tree, alone and
with a cheat sheet and a toolkit, outside the workspace. The sheet and toolkit prompts are designed
here first, with Claude subagents of a Claude Code session in the capable model's place, so that developing them costs
no API tokens of the capable model; only the prover's turns are paid, through the proxy, under one ceiling.

    uv run python -m agents.prover_bench extract --board <board> --page <page> --claim <claimId> [--dir D]
    uv run python -m agents.prover_bench brief [<case>…] [--attempt]  a step's sheet.prompt.md; none: toolkit.prompt.md
    uv run python -m agents.prover_bench accept sheet|toolkit <reply file> [--case <case>]
    uv run python -m agents.prover_bench try <file.lean>                one compile, as lean.try
    uv run python -m agents.prover_bench run <case>… --arm bare|sheet|toolkit|both [--seeds 2] [--turns 10] [--at-once 6]
    uv run python -m agents.prover_bench report

D (default DIR) holds plan.json and the plan's toolkit (toolkit.prompt.md, the reply,
toolkit.json), cases/<theorem>/ (case.json, the sheet's prompt, reply and what code made of it, runs/), solutions/<theorem>.lean (a closed node's proof: never in a case's directory, which is all a
subagent writing a sheet is shown) and spent.json (the prover's dollars, against --budget, $5 by default).

Arms: bare; sheet, toolkit and both (handed up front); ask (the prover may ask the planner, ASKS times, `ASK PLANNER:`)
and nudge (code asks for it after search.ASK_AT turns without progress). An ask writes cases/<step>/asks/<arm>-<seed>-<k>
.prompt.md, the planner's call as the API would get it (sheet.ask_request), and the run waits for the .reply.json beside
it, which a subagent writes; the answer is checked as a sheet is (sheet.ask_accept).

A run is the driver's node search (driver.tree_callbacks.run_search) without the workspace: the same `search.search`
call, `certify=False`, `own_names=True`, the tree's turns, the notes (TREE_NOTE and the toolkit's listing), the toolkit
above the file as a stub, fitted to the step (toolkit.fit), the sheet in the fresh context. Left out, for want of the
page: the route (the plan's step text and the Critic's objections on it) and the page tools of the briefing turn.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "logs" / "benches" / "sheet-bench"         # a run's files; --dir names a recorded one
PROVER = "deepseek/deepseek-v4.1-flash"
PLANNER = "anthropic/claude-opus-5.5"
ARMS = ("bare", "sheet", "toolkit", "both", "ask", "nudge")
ASKS = 2                     # the planner's answers a search may have (arms ask and nudge)
ASK_WAIT_S = 1800            # how long a run waits for a subagent's answer before going on without one


def stamp(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---- extract -------------------------------------------------------------------------------------------------------

def nodes_of(events: list[dict], claim_id: str) -> dict[str, dict]:
    """The newest state of every node of the claim's tree, each event's fields laid over the ones before."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "subgoal" and e.get("claimId") == claim_id and e.get("node"):
            out.setdefault(e["node"], {}).update({k: v for k, v in e.items() if v is not None})
    return out


def _notions(nodes: list[dict]) -> str:
    """The plan's notions as the driver takes them (`plan_notions`), from the outlines this installation has read; a
    bench case extracted where they were never read has none, and says so in its plan."""
    from agents import lean_read
    from agents.driver import plan_notions
    try:
        return plan_notions(nodes)
    except lean_read.Unread:
        return "-- the plan's notions: their statements were never read by Lean here"


def extract(events: list[dict], claim_id: str, d: Path, *, with_row: bool = False) -> list[str]:
    """One case per node with a statement: case.json (the statement as the search gets it, the node's words), the closed
    node's proof under solutions/; and plan.json, what the toolkit is written from: the row's signed statement, the
    plan's steps (level 1) and its own notions, as the driver gives them (`make_toolkit`), and the toolkit recorded on
    the page. Returns the cases written."""
    from agents.driver import node_statement, plan_notions
    nodes = nodes_of(events, claim_id)
    tk = next((e for e in reversed(events) if e.get("type") == "toolkit" and e.get("claimId") == claim_id), None)
    sid = next((n.get("statementId") for n in nodes.values() if n.get("statementId")), None)
    row = next((e for e in reversed(events) if e.get("type") == "statement" and e.get("id") == sid), None)
    level1 = [n for n in nodes.values() if n.get("level") == 1 and n.get("lean") and n.get("state") not in ("superseded", "unused")]
    d.mkdir(parents=True, exist_ok=True)
    (d / "plan.json").write_text(json.dumps({
        "claim": {"id": claim_id, "theorem": row["theorem"], "lean": row["lean"]} if row else None,
        "steps": [{"theorem": n["theorem"], "lean": n["lean"]} for n in level1], "defs": _notions(level1),
        "recorded": {"entries": tk["entries"], "file": tk["file"]} if tk else None}, indent=1, ensure_ascii=False))
    made = []
    for n in nodes.values():
        if not n.get("lean") or n.get("state") in ("superseded",):
            continue
        name = n["theorem"]
        c = d / "cases" / name
        c.mkdir(parents=True, exist_ok=True)
        case = {"theorem": name, "node": n["node"], "level": n.get("level"), "title": n.get("title"), "state": n.get("state"),
                "statement": node_statement(n), "text": n.get("title") or ""}
        (c / "case.json").write_text(json.dumps(case, indent=1, ensure_ascii=False))
        if n.get("solution"):
            (d / "solutions").mkdir(parents=True, exist_ok=True)
            (d / "solutions" / f"{name}.lean").write_text(n["solution"])
        made.append(name)
    if with_row and row:
        # the row's own direct search: its signed statement as a case, named after its theorem
        c = d / "cases" / row["theorem"]
        c.mkdir(parents=True, exist_ok=True)
        (c / "case.json").write_text(json.dumps({"theorem": row["theorem"], "node": f"row-{claim_id}", "level": 0, "title": "the row",
                                                  "state": "row", "statement": {"id": row["id"], "theorem": row["theorem"],
                                                                                 "lean": row["lean"], "name": None}, "text": ""},
                                                 indent=1, ensure_ascii=False))
        made.append(row["theorem"])
    return made


# ---- brief and accept ---------------------------------------------------------------------------------------------

def as_markdown(messages: list[dict]) -> str:
    return "\n\n".join(f"## {m['role']}\n\n{m['content']}" for m in messages)


def last_failed(c: Path, arm: str = "bare") -> dict | None:
    """The newest failed run's last file and message, as the driver gives a sheet after a failure (`last_attempt`): of the
    solo runs by default (the policy: a sheet after the prover's solo run failed), or of another arm's (a second sheet
    after a run with the first failed)."""
    runs = sorted((c / "runs").glob("*.json"), key=lambda p: p.stat().st_mtime) if (c / "runs").exists() else []
    # a subagent's runs (`<arm>-opus-<seed>`) are another prover's: `bare` never means them, `bare-opus` does
    runs = [p for p in runs if p.name.startswith(arm + "-") and ("-opus-" in p.name) == ("opus" in arm)] or runs
    for p in reversed(runs):
        r = json.loads(p.read_text())
        if not r.get("closed") and r.get("last_file"):
            return {"file": r["last_file"], "message": r.get("last_message") or ""}
    return None


def brief(d: Path, c: Path | None, attempt: bool = False, from_arm: str = "bare", meta: bool = False, tag: str = "") -> None:
    """The prompts as the API would get them: the step's sheet (case/sheet.prompt.md, told the toolkit standing), or with
    no case the plan's toolkit (toolkit.prompt.md beside plan.json)."""
    from agents import sheet, toolkit
    if c is None:
        plan = json.loads((d / "plan.json").read_text())
        (d / ("toolkit-meta.prompt.md" if meta else "toolkit.prompt.md")).write_text(
            as_markdown(toolkit.request(plan["claim"], plan["steps"], defs=plan["defs"], meta=meta)))
        return
    case = json.loads((c / "case.json").read_text())
    tk = toolkit_for(d, "meta" if meta else "accepted") or {}
    att = last_failed(c, from_arm) if attempt else None
    (c / f"sheet{tag}.prompt.md").write_text(as_markdown(sheet.request(case["statement"], step_text=case.get("text") or "", attempt=att,
                                                                 toolkit=toolkit.listing(tk.get("entries") or []))))


async def accept(d: Path, c: Path | None, what: str, reply: str, *, revised: bool = False, attempt: bool = False,
                 meta: bool = False, from_arm: str = "bare", tag: str = "") -> dict:
    """What code makes of a reply, exactly as live: a step's sheet with its names checked against the pinned Mathlib,
    the step's own and the toolkit's; the plan's toolkit gated, bounded and compiled on the plan's notions, then fitted to
    every step."""
    from agents import sheet, toolkit
    from agents.kernel_client import KernelClient
    from agents.search import PERMITTED
    if what == "sheet":
        from kernel import mathlib_index
        st = json.loads((c / "case.json").read_text())["statement"]
        tk = toolkit_for(d, "meta" if meta else "accepted")
        own = toolkit.statements((tk or {}).get("entries") or [])
        kernel = KernelClient("http://127.0.0.1:8600", timeout_s=900)
        stubs = [toolkit.stub(t)] if tk and (t := (await toolkit.fit(kernel, tk, st["lean"]))[0]) else None
        from agents import lean_read
        await lean_read.outlines(kernel, [st["lean"]])
        got = sheet.accept(reply, st, own=own, get=mathlib_index.get, near=mathlib_index.near, log=stamp)
        got = await sheet.rescue(kernel, got, st, own=own, get=mathlib_index.get, near=mathlib_index.near) if got else got
        problems = await sheet.compile_check(kernel, st, got, stubs=stubs) if got else ["nothing usable in the reply"]
        if problems and not revised:
            # sent back once, as live (sheet.write): the revision's prompt for a subagent
            first = sheet.request(st, step_text=json.loads((c / "case.json").read_text()).get("text") or "",
                                  attempt=last_failed(c, from_arm) if attempt else None, toolkit=toolkit.listing((tk or {}).get("entries") or []))
            (c / f"sheet{tag}.revise.prompt.md").write_text(as_markdown(sheet.revise_request(first, reply, problems)))
        elif problems and revised and await sheet.compile_check(kernel, st, got, stubs=stubs, names=False):
            got = sheet.without_lemmas(got, st, own=own, get=mathlib_index.get, near=mathlib_index.near)
        got = {**got, "problems": problems, "revised": revised}
        (c / f"sheet{tag}.txt").write_text(got.get("text") or "")
        (c / f"sheet{tag}.accepted.json").write_text(json.dumps(got, indent=1, ensure_ascii=False))
        return got
    plan = json.loads((d / "plan.json").read_text())
    kernel = KernelClient("http://127.0.0.1:8600", timeout_s=900)
    got = await toolkit.accept(reply, kernel, plan["claim"], sections=[], defs=plan["defs"], permitted=frozenset(PERMITTED), log=stamp,
                               meta=meta)
    if got:
        fits = {}
        for p in sorted((d / "cases").glob("*/case.json")):
            st = json.loads(p.read_text())["statement"]
            fit, out = await toolkit.fit(kernel, got, st["lean"])
            fits[st["theorem"]] = {"kept": len((fit or {}).get("entries") or []), "unfit": out}
        got = {**got, "fits": fits}
    (d / ("toolkit-meta.json" if meta else "toolkit.json")).write_text(json.dumps(got, indent=1, ensure_ascii=False))
    return got


# ---- run ----------------------------------------------------------------------------------------------------------

class Bus:
    def __init__(self):
        self.events: list[dict] = []

    async def append(self, ev: dict) -> dict:
        ev = {**ev, "seq": len(self.events) + 1, "ts": int(time.time() * 1000)}
        self.events.append(ev)
        return ev


class Stopped(Exception):
    """The measurement's cap was reached (a file STOP beside the calls): a waiting call ends its run."""


class FileLLM:
    """A Claude Code subagent in a model's place, so that a measurement makes no API calls of the capable model. Every
    call is written as <calls>/<n>.prompt.md (the messages by role, the tools offered, then how to answer, which is not
    part of the call) and <n>.request.json; a fresh subagent reads the prompt and writes <n>.reply.json, {"content": …}
    or {"tool_calls": [{"name", "arguments"}]}, which is returned as the API's reply would be. The call's price comes
    later from the subagent's own usage on disk."""
    native_tools = True

    def __init__(self, calls: Path, ledger, *, stop: Path | None = None, wait_s: float = 7200, poll_s: float = 2.0):
        self.calls, self.ledger, self.stop, self.wait_s, self.poll_s = calls, ledger, stop, wait_s, poll_s
        self.n = 0
        self.log: list[dict] = []
        self.stopped = ""                                # why a call was ended unanswered: the run is not a result

    @staticmethod
    def render(messages: list[dict], tools: list[dict] | None) -> str:
        parts = []
        for m in messages:
            body = m.get("content")
            body = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False) if body is not None else ""
            if m.get("tool_calls"):
                body += "".join(f"\n\n[tool call {c.get('id')}] {c['function']['name']}({c['function']['arguments']})"
                                for c in m["tool_calls"])
            head = f"## {m['role']}" + (f" (result of tool call {m['tool_call_id']})" if m.get("tool_call_id") else "")
            parts.append(f"{head}\n\n{body.strip()}")
        if tools:
            parts.append("## tools offered\n\n```json\n" + json.dumps(tools, indent=1, ensure_ascii=False) + "\n```")
        parts.append("## How to answer (not part of the call)\n\nAnswer as the model this call is sent to, and nothing else. "
                     "Reply with one JSON object: {\"content\": \"<your reply>\"}"
                     + (", or, to call tools instead, {\"tool_calls\": [{\"name\": \"<a tool's name>\", \"arguments\": {…}}]}"
                        if tools else "") + ".")
        return "\n\n".join(parts)

    async def chat(self, messages, *, reasoning=None, temperature=0.2, image_png=None, tag="", usd_left=None,
                   on_tokens=None, tools=None, image_mime="image/png", plugins=None, cache=True):
        from agents.prompts import tool_form
        messages = [{**m, "content": tool_form(m["content"], bool(tools))} if isinstance(m.get("content"), str) else m for m in messages]
        self.n += 1
        self.calls.mkdir(parents=True, exist_ok=True)
        base = self.calls / f"{self.n:03d}"
        prompt = self.render(messages, tools)
        Path(f"{base}.request.json").write_text(json.dumps({"tag": tag, "messages": messages, "tools": tools}, ensure_ascii=False))
        Path(f"{base}.prompt.md").write_text(prompt)
        reply, t0 = Path(f"{base}.reply.json"), time.monotonic()
        while not (reply.exists() and reply.stat().st_size):
            if self.stop and self.stop.exists():
                self.stopped = f"{self.stop} at call {self.n}"
            elif time.monotonic() - t0 > self.wait_s:
                self.stopped = f"no reply to {base}.prompt.md in {self.wait_s:.0f} s"
            if self.stopped:
                raise Stopped(self.stopped)
            await asyncio.sleep(self.poll_s)
        await asyncio.sleep(0.2)                         # a reply still being written
        from agents.schemas import extract_json
        raw = reply.read_text()
        try:
            got = json.loads(raw)
        except ValueError:
            got = extract_json(raw) or {"content": raw}
        got = got if isinstance(got, dict) else {"content": raw}
        usage = {"prompt_tokens": len(prompt) // 4, "completion_tokens": len(raw) // 4, "cost": 0.0}
        self.ledger.charge(usage, tag, time.monotonic() - t0)
        self.log.append({"n": self.n, "tag": tag, "prompt_chars": len(prompt), "reply_chars": len(raw),
                         "seconds": round(time.monotonic() - t0, 1)})
        out = {"content": got.get("content"), "usage": usage, "cost": 0.0, "seconds": time.monotonic() - t0, "model": "opus (subagent)"}
        calls = got.get("tool_calls") if tools else None
        if calls:
            calls = [{"id": f"call_{self.n}_{i}", "name": c.get("name", ""),
                      "arguments": c.get("arguments") if isinstance(c.get("arguments"), str)
                      else json.dumps(c.get("arguments") or {}, ensure_ascii=False)} for i, c in enumerate(calls)]
            out.update(content=got.get("content") or None, tool_calls=calls, message={"role": "assistant", "content": got.get("content") or None,
                       "tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                                      for c in calls]})
        elif out["content"] is None:
            out["content"] = ""
        return out


def spent(d: Path) -> float:
    p = d / "spent.json"
    return float(json.loads(p.read_text()).get("usd", 0.0)) if p.exists() else 0.0


def charge(d: Path, usd: float) -> None:
    (d / "spent.json").write_text(json.dumps({"usd": round(spent(d) + usd, 6), "at": time.strftime("%Y-%m-%d %H:%M:%S")}))


def toolkit_for(d: Path, source: str) -> dict | None:
    """The plan's toolkit for an arm: the subagent's, accepted (toolkit.json), or the one recorded on the page."""
    if source in ("accepted", "meta"):
        f = d / ("toolkit-meta.json" if source == "meta" else "toolkit.json")
        got = json.loads(f.read_text()) if f.exists() else {}
    else:
        got = (json.loads((d / "plan.json").read_text()).get("recorded") or {}) if (d / "plan.json").exists() else {}
    return {"entries": got["entries"], "file": got["file"]} if got.get("entries") else None


async def run_one(c: Path, arm: str, seed: int, turns: int, *, toolkit_source: str, llm_factory, kernel, tag: str = "",
                  edits: bool = False, whole_after_refusal: bool = False) -> dict:
    from agents import search, toolkit
    from agents.driver import TREE_NOTE
    from agents.ledger import Ledger
    from agents.lean_tools import lean_tools
    from search import client as services
    case = json.loads((c / "case.json").read_text())
    st = case["statement"]
    tk = toolkit_for(c.parent.parent, toolkit_source) if arm in ("toolkit", "both") else None
    unfit = []
    if tk:
        tk, unfit = await toolkit.fit(kernel, tk, st["lean"])
        tk = tk or None
    # tag: another planner's sheet beside the recorded one, sheet-opus.txt for the expensive prover's own
    sh = (c / f"sheet{tag}.txt").read_text() if arm in ("sheet", "both") and (c / f"sheet{tag}.txt").exists() else ""
    if arm in ("sheet", "both") and not sh:
        return {"skipped": "no accepted sheet"}
    if arm in ("toolkit", "both") and not tk:
        return {"skipped": "no toolkit that fits the step"}
    told_tk = ("The plan's toolkit, compiled above your file: use these by name, never declare them again.\n"
               + toolkit.listing(tk["entries"])) if tk else ""
    asked: list[dict] = []

    async def ask(question: str, file: str, message: str, who: str) -> str:
        """A question for the planner, as a file a subagent answers (agents/prover_bench.py's docstring): the run waits."""
        from agents import sheet as sheet_
        from kernel import mathlib_index
        k = len(asked) + 1
        base = c / "asks" / f"{arm}-{seed}-{k}"
        base.parent.mkdir(parents=True, exist_ok=True)
        msgs = sheet_.ask_request(st, question, file=file, message=message, toolkit=toolkit.listing(tk["entries"]) if tk else "",
                                  earlier=[a["text"] for a in asked if a.get("text")])
        base.with_suffix(".prompt.md").write_text(as_markdown(msgs))
        reply = base.with_suffix(".reply.json")
        for _ in range(int(ASK_WAIT_S / 3)):
            if reply.exists() and reply.stat().st_size:
                break
            await asyncio.sleep(3)
        from agents import lean_read
        await lean_read.outlines(kernel, [st["lean"]])
        got = sheet_.ask_accept(reply.read_text(), st, what="the prover's question" if who == "the prover" else "the prover being stuck",
                                get=mathlib_index.get, near=mathlib_index.near, log=lambda *_: None) if reply.exists() else {}
        asked.append({"who": who, "question": question, "prompt_chars": sum(len(m["content"]) for m in msgs),
                      "reply_chars": len(reply.read_text()) if reply.exists() else 0, "text": got.get("text", ""),
                      "dropped": [d["name"] for d in got.get("dropped") or []]})
        return got.get("text", "")
    ledger = Ledger(max_turns_per_claim=10_000)
    llm = llm_factory(ledger)
    bus = Bus()
    tools = [t for t in lean_tools(kernel, search=services, log=lambda *_: None) if t.name in ("mathlib.search", "mathlib.get")]
    claim = {"id": f"bench-{case['node']}", "short": st["theorem"][-30:], "kind": "claim", "prose": case.get("text") or "",
             "ref": case.get("title") or st["theorem"]}
    t0 = time.monotonic()
    got = await search.search(bus, llm, kernel, ledger, claim, st, max_turns=turns, log=lambda *_: None, own_names=True,
                              certify=False, decline_ends=True, notes="\n\n".join(x for x in (TREE_NOTE, told_tk) if x),
                              stubs=[toolkit.stub(tk)] if tk else None, turn_key=f"bench#{st['theorem']}#{arm}#{seed}",
                              briefing={"tools": tools, "calls": 6}, sheet=sh,
                              ask=ask if arm in ("ask", "nudge") else None, asks=ASKS, prover_asks=arm == "ask", edits=edits,
                              whole_after_refusal=whole_after_refusal)
    searches = [e for e in bus.events if e.get("type") == "search"]
    files = [e for e in bus.events if e.get("type") == "output" and str(e.get("tool", "")).startswith("prover turn")
             and "asked the planner" not in str(e.get("tool"))]
    last = searches[-1] if searches else {}
    closed = bool(got) and got.get("status") == "closed"
    # the edit turns: how many turns were edits, how many were refused
    edit_turns = sum(1 for e in files if "edits)" in str(e.get("tool")))
    refused = sum(1 for e in searches if "edit not applied" in str(e.get("note") or ""))
    return {"case": st["theorem"], "arm": arm, "seed": seed, "toolkit": toolkit_source if tk else None, "closed": closed,
            "edits": edits, "whole_after_refusal": whole_after_refusal, "edit_turns": edit_turns, "edits_refused": refused, "model": getattr(llm, "model", None),
            "turns": len(files), "seconds": round(time.monotonic() - t0, 1), "usd": round(ledger.cost_usd, 6),
            "tokens_in": ledger.tokens_in, "tokens_out": ledger.tokens_out, "note": last.get("note"),
            "last_message": str(last.get("lastMessage") or "")[:2000], "stub_errors": "in the stubs" in str(last.get("lastMessage") or ""),
            "last_file": files[-1]["text"] if files else "", "unfit": unfit, "sheet_chars": len(sh), "asked": asked,
            **({"solution": got.get("solution")} if closed else {})}


async def run(d: Path, cases: list[str], arms: list[str], seeds: int, turns: int, at_once: int, budget: float,
              toolkit_source: str, model: str, calls_dir: Path | None = None, sheet_tag: str = "", edits: bool = False,
              whole_after_refusal: bool = False) -> list[dict]:
    """`model` "subagent:<name>": every call of the prover a file a subagent answers (FileLLM), under
    calls_dir/<case>/<arm>-<seed>/, the run `<arm>-<name>-<seed>.json`, no money spent and none counted against the
    budget; a file STOP in calls_dir ends the waiting runs, recorded as stopped. `sheet_tag` ("-low"): the
    sheet<tag>.txt beside the others, the run `<arm>-<source><tag>-<seed>.json`, so that sheets of one step compare."""
    from agents.kernel_client import KernelClient
    from agents.llm import LLM
    from server import consent
    from server.config import load_config, role_config
    sub = model.split(":", 1)[1] if model.startswith("subagent:") else None
    if sub:
        calls_dir = calls_dir or d / "calls"
    else:
        cfg = load_config()
        table = consent.model_table(role_config(cfg["agents"], "prover", {"model": PLANNER, "prover_model": model}))

    def factory(name: str, arm: str, seed: int):
        if sub:
            return lambda ledger: FileLLM(calls_dir / name / f"{arm}-{seed}", ledger, stop=calls_dir / "STOP")
        return lambda ledger: LLM(table, cfg["proxy"], ledger, name="prover", log=lambda *_: None)
    kernel = KernelClient("http://127.0.0.1:8600", timeout_s=900)
    gate = asyncio.Semaphore(at_once)
    results = []

    async def one(name: str, arm: str, seed: int):
        c = d / "cases" / name
        # another prover than the bench's own, and the edit arm, name their runs
        who = "" if sub or model == PROVER else "-" + model.split("/")[-1]
        out = c / "runs" / f"{arm}-{sub or toolkit_source}{sheet_tag}{who}{'-edits' if edits else ''}{'-war' if whole_after_refusal else ''}-{seed}.json"
        if out.exists():
            return
        async with gate:
            if not sub and spent(d) >= budget:
                stamp(f"{name} {arm} {seed}: not run, ${spent(d):.2f} of ${budget:.2f} spent")
                return
            if sub and (calls_dir / "STOP").exists():
                stamp(f"{name} {arm} {seed}: not run, {calls_dir / 'STOP'}")
                return
            llm_factory = factory(name, arm, seed)
            made = []
            try:
                r = await run_one(c, arm, seed, turns, toolkit_source=toolkit_source, tag=sheet_tag or (f"-{sub}" if sub else ""),
                                  llm_factory=lambda ledger: made.append(llm_factory(ledger)) or made[-1], kernel=kernel, edits=edits,
                                  whole_after_refusal=whole_after_refusal)
            except Stopped as e:
                r = {"case": name, "arm": arm, "seed": seed, "closed": False, "stopped": str(e), "turns": 0, "usd": 0.0}
            if r.get("skipped"):
                stamp(f"{name} {arm}: skipped, {r['skipped']}")
                return
            if not sub and not r.get("turns") and not r.get("usd"):
                # no call answered (a key's limit: 403s would be recorded as open runs): not a result
                stamp(f"{name} {arm} {seed}: no result, no call was answered")
                return
            if sub and made and made[0].stopped and not r.get("stopped"):
                r = {**r, "stopped": made[0].stopped}     # the search went on past the unanswered call: not a result
            if r.get("stopped"):
                out.with_suffix(".stopped").write_text(json.dumps(r, indent=1, ensure_ascii=False, default=str))
                stamp(f"{name} {arm} {seed}: stopped, {r['stopped']}")
                return
            r = {**r, "sheet_tag": sheet_tag} if sheet_tag else r
            if sub:
                r = {**r, "model": f"{sub} (subagent)", "toolkit_source": toolkit_source, "calls": str(calls_dir / name / f"{arm}-{seed}"),
                     "call_log": made[0].log if made else []}
            else:
                charge(d, r["usd"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(r, indent=1, ensure_ascii=False))
            results.append(r)
            stamp(f"{name} {arm} {seed}: {'CLOSED' if r['closed'] else 'open'} in {r['turns']} turns, ${r['usd']:.4f}"
                  f" · spent ${spent(d):.2f}")
    await asyncio.gather(*(one(n, a, s) for n in cases for a in arms for s in range(1, seeds + 1)))
    return results


# ---- report -------------------------------------------------------------------------------------------------------

def report(d: Path) -> str:
    rows: dict[tuple[str, str], list[dict]] = {}
    for p in sorted((d / "cases").glob("*/runs/*.json")):
        r = json.loads(p.read_text())
        who = ("/" + str(r["model"]).split("/")[-1]) if r.get("model") and r.get("model") != PROVER and "subagent" not in str(r.get("model")) else ""
        rows.setdefault((r["case"], r["arm"] + ("/" + r["toolkit"] if r.get("toolkit") else "") + r.get("sheet_tag", "") + who
                         + ("+edits" if r.get("edits") else "")), []).append(r)
    lines = [f"{'case':52} {'arm':40} {'closed':>7} {'turns':>6} {'$':>8}"]
    for (case, arm), rs in sorted(rows.items()):
        lines.append(f"{case[-52:]:52} {arm:40} {sum(r['closed'] for r in rs):>3}/{len(rs):<3} "
                     f"{sum(r['turns'] for r in rs) / len(rs):6.1f} {sum(r['usd'] for r in rs):8.4f}")
    lines.append(f"spent ${spent(d):.4f}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agents.prover_bench", description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", default=str(DIR))
    sub = ap.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("extract")
    x.add_argument("--board", required=True)
    x.add_argument("--page", required=True)
    x.add_argument("--claim", required=True)
    x.add_argument("--log", help="a page's log elsewhere (a colleague's copy), in place of server/pages/<board>/<page>.jsonl")
    x.add_argument("--with-row", action="store_true", help="also a case for the row's own signed statement (its direct search)")
    b = sub.add_parser("brief")
    b.add_argument("cases", nargs="*", help="the steps whose sheets; none: the plan's toolkit")
    b.add_argument("--attempt", action="store_true")
    b.add_argument("--from-arm", default="bare", help="the arm whose failed run the sheet is written after")
    b.add_argument("--meta", action="store_true", help="the metaprogramming toolkit's prompt, or a sheet told that toolkit")
    b.add_argument("--tag", default="", help="written as sheet<tag>.prompt.md (-opus: the expensive prover's own sheet)")
    a = sub.add_parser("accept")
    a.add_argument("what", choices=("sheet", "toolkit"))
    a.add_argument("reply")
    a.add_argument("--case", help="the step, for a sheet")
    a.add_argument("--revised", action="store_true", help="the reply to sheet.revise.prompt.md: no second revision")
    a.add_argument("--attempt", action="store_true", help="the sheet was written after the solo run's failure")
    a.add_argument("--meta", action="store_true", help="the metaprogramming toolkit (gate_meta), or a sheet told it")
    a.add_argument("--tag", default="", help="sheet<tag>.txt and the rest, as brief --tag")
    a.add_argument("--from-arm", default="bare", help="with --attempt: the arm whose failed run the sheet was written after")
    t = sub.add_parser("try")
    t.add_argument("file")
    r = sub.add_parser("run")
    r.add_argument("cases", nargs="+")
    r.add_argument("--arm", action="append", choices=ARMS)
    r.add_argument("--seeds", type=int, default=2)
    r.add_argument("--turns", type=int, default=10)
    r.add_argument("--at-once", type=int, default=6)
    r.add_argument("--budget", type=float, default=5.0)
    r.add_argument("--toolkit", choices=("recorded", "accepted", "meta"), default="accepted")
    r.add_argument("--model", default=PROVER, help="an OpenRouter model, or subagent:<name> (FileLLM)")
    r.add_argument("--calls-dir", help="with subagent:…, where the calls are written (default <dir>/calls)")
    r.add_argument("--sheet-tag", default="", help="the sheet<tag>.txt of the run, as brief --tag; the run's file carries it")
    r.add_argument("--edits", action="store_true", help="the prover's compile turns may send edits (the default since 2026-11-03)")
    r.add_argument("--whole", action="store_true", help="the prover's compile turns write whole files only (edits=False)")
    r.add_argument("--whole-after-refusal", action="store_true",
                   help="with edits: after a refused edit the next turn is asked for the whole file (2026-11-05, fix 5)")
    sub.add_parser("report")
    args = ap.parse_args(argv)
    d = Path(args.dir)
    if args.cmd == "extract":
        events = [json.loads(l) for l in open(Path(args.log) if args.log else ROOT / "server/pages" / args.board / f"{args.page}.jsonl")]
        made = extract(events, args.claim, d, with_row=args.with_row)
        print(f"{len(made)} cases in {d / 'cases'}")
    elif args.cmd == "brief":
        for n in args.cases or [None]:
            brief(d, d / "cases" / n if n else None, args.attempt, args.from_arm, args.meta, args.tag)
    elif args.cmd == "accept":
        got = asyncio.run(accept(d, d / "cases" / args.case if args.case else None, args.what, Path(args.reply).read_text(),
                                 revised=args.revised, attempt=args.attempt, meta=args.meta, from_arm=args.from_arm, tag=args.tag))
        print(json.dumps({k: v for k, v in got.items() if k not in ("text", "file")}, indent=1, ensure_ascii=False)[:4000])
    elif args.cmd == "try":
        from agents.kernel_client import KernelClient
        c = asyncio.run(KernelClient("http://127.0.0.1:8600", timeout_s=900).compile(Path(args.file).read_text(), []))
        for m in c.get("messages") or []:
            print(f"{m.get('severity')} line {m.get('line')}: {str(m.get('text'))[:1500]}")
        print("ok" if not [m for m in c.get("messages") or [] if m.get("severity") == "error"] else "errors")
    elif args.cmd == "run":
        cases = [p.name for p in sorted((d / "cases").iterdir())] if args.cases == ["all"] else args.cases
        asyncio.run(run(d, cases, args.arm or ["bare"], args.seeds, args.turns, args.at_once, args.budget, args.toolkit, args.model,
                        Path(args.calls_dir) if args.calls_dir else None, args.sheet_tag, edits=not args.whole,
                        whole_after_refusal=args.whole_after_refusal))
        print(report(d))
    elif args.cmd == "report":
        print(report(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
