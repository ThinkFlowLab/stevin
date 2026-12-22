"""What a job was told, and what it pulled: the accumulator behind the `told` event the driver writes at the end of every
job. The record is the evidence: every event carries the server's clock, the ledger keeps seconds per call,
and this keeps the one input that was not on the record, the context a job ran with. `Counting` wraps a job's model
clients so that every call of the job is counted, the Critic's and the Experimenter's inside a Genius job included."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

PROMPTS_MORE = 3                # the first prompt of each later kind of call kept besides the job's first


@dataclass
class Told:
    job: str | None = None                                  # this job's id, on everything it writes
    statement: str | None = None                            # the row's statement when the job began
    index: list[str] = field(default_factory=list)          # the refs of the rows the index listed
    definitions: list[str] = field(default_factory=list)    # the refs of the definitions given in full
    notes: list[str] = field(default_factory=list)          # the refs of the mathematician's notes that applied
    chars: int = 0                                          # of the first prompt
    prompt: str | None = None                               # the first system and user text of the job, once
    prompts: dict = field(default_factory=dict)             # tag -> the first prompt of each later kind of call
    first_tag: str = ""                                     # the tag of the job's first call
    pulled: list[dict] = field(default_factory=list)        # {tool, args (a string), chars}: what the job fetched by a tool
    calls: int = 0
    cost: float = 0.0
    stopped: int = 0                                        # calls cut by a stop or a cancel, charged at an estimate
    models: str | None = None                               # what the job ran on: the page's models and effort at its start
    # invariant 6: where the job's calls went, and the consent in force when it began (server/consent.stamp)
    where: dict = field(default_factory=dict)               # destination -> {component, controlled, calls}
    consent: str | None = None
    lessons: list[str] = field(default_factory=list)        # the kept lessons the job was given (server/lessons.py)
    papers: list[str] = field(default_factory=list)         # the refs of the page's papers it was told of
    sources: list[str] = field(default_factory=list)        # the refs of the page's sources it was told of (R-289)
    reasoning: list[str] = field(default_factory=list)      # the files a long or failed call's reasoning was kept in
    runaway: dict = field(default_factory=dict)             # role -> the note a call that only reasoned left for the rest of the job
    pipeline: str | None = None                             # the statement stage the job ran under: standard or sage
    by_tag: dict = field(default_factory=dict)              # the call's tag -> {calls, cost}: where the money went
    search_token: object = field(default=None, repr=False)  # the search client's hook as it was before this job (not written)
    repl: object = field(default=None, repr=False)          # the job's kernel, whose REPL is given back at its end (not written)
    forecast: dict | None = None                            # a Prove's plan and its first forecast, for the one at its end (not written)
    # ... and, per tag, the tokens (fresh input, cache read, cache write, output), the seconds, the models and the effort
    # each call ran at: a stage's token profile for the Prove forecast

    def went(self, component: str, to: str | None, controlled: bool) -> None:
        if not to:
            return
        w = self.where.setdefault(str(to)[:120], {"component": component, "controlled": bool(controlled), "calls": 0})
        w["calls"] += 1

    def first(self, messages: list[dict], tag: str = "") -> None:
        """The first call's messages are the job's prompt; later turns are on the ledger as calls and cost. The first
        call of each other kind (its tag) is kept too, up to PROMPTS_MORE of them (else a hidden step's record keeps its
        coverage lookup and not the prover's prompt)."""
        if self.prompt is not None:
            if tag and tag != self.first_tag and tag not in self.prompts and len(self.prompts) < PROMPTS_MORE:
                self.prompts[tag] = _text(messages)
            return
        self.first_tag = tag
        self.prompt = _text(messages)
        self.chars = len(self.prompt)

    def charge(self, r: dict, charged: float | None = None, tag: str = "", tokens: dict | None = None,
               seconds: float | None = None, model: str | None = None, effort: str | None = None) -> None:
        """One call that came back. `charged`: what the ledger was charged inside the call (agents/ledger.CHARGE_TO), a
        slow reply's cut-offs included; a client without a ledger leaves it 0 and the reply's own cost counts."""
        self.spend(charged if charged else float(r.get("cost") or 0.0), tag, tokens, seconds, model, effort)

    def spend(self, cost: float, tag: str = "", tokens: dict | None = None, seconds: float | None = None,
              model: str | None = None, effort: str | None = None) -> None:
        """One call's money, counted in the total and under its tag, so that where the money went on a row's steps (the
        planner's sheets and toolkits, or the prover) can be told. With `tokens`, the
        ledger's charges inside the call summed ({in, cached, cacheWrite, out, reasoning}); `in` includes `cached`."""
        self.calls += 1
        self.cost += cost
        t = self.by_tag.setdefault(tag or "untagged", {"calls": 0, "cost": 0.0})
        t["calls"] += 1
        t["cost"] += cost
        for k, v in (tokens or {}).items():
            if v:
                t[k] = t.get(k, 0) + int(v)
        if seconds:
            t["seconds"] = round(t.get("seconds", 0.0) + float(seconds), 2)
        if model:
            m = t.setdefault("models", {})
            m[model] = m.get(model, 0) + 1
        if effort:
            t["effort"] = effort

    def pull(self, tool: str, args, out: str, *, read: int | None = None, handle: str | None = None, kind: str | None = None,
             text: str | None = None) -> None:
        """A tool call, with its arguments as one string: an event may carry no mark key at any depth, and a model may put
        any key into `args`. Also what the model read of the reply (`read` < `chars` is a cut), the handle
        of the reply kept whole in the page's log, its kind, and a short reply's text itself (agents/tools.deliver)."""
        self.pulled.append({"tool": tool, "args": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False), "chars": len(out or ""),
                            **({"read": read} if read is not None else {}), **({"handle": handle} if handle else {}),
                            **({"kind": kind} if kind else {}), **({"text": text} if text is not None else {})})

    def event(self) -> dict:
        """The fields of the `told` event; the driver adds the claim, lane, verb, request, agent, status and seconds."""
        out = {"told": {"index": list(self.index), "definitions": list(self.definitions), "notes": list(self.notes), "chars": self.chars},
               "pulled": list(self.pulled), "calls": self.calls, "cost": round(self.cost, 5), "prompt": self.prompt or ""}
        if self.prompts:
            out["prompts"] = [{"tag": k[:60], "prompt": v} for k, v in self.prompts.items()]
        if self.stopped:
            out["stopped"] = self.stopped
        if self.models:
            out["models"] = self.models[:300]
        if self.where:
            out["where"] = [{"to": k, **v} for k, v in list(self.where.items())[:16]]
        if self.consent:
            out["consent"] = self.consent[:40]
        if self.lessons:
            out["told"]["lessons"] = list(dict.fromkeys(self.lessons))[:40]
        if self.papers:
            out["told"]["papers"] = list(dict.fromkeys(self.papers))[:40]
        if self.sources:
            out["told"]["sources"] = list(dict.fromkeys(self.sources))[:40]
        if self.reasoning:
            out["reasoning"] = list(dict.fromkeys(self.reasoning))[:16]
        if self.pipeline:
            out["pipeline"] = self.pipeline
        if self.by_tag:
            top = sorted(self.by_tag.items(), key=lambda kv: -kv[1]["cost"])[:16]
            out["byPurpose"] = {k: {**{f: x for f, x in v.items() if f not in ("calls", "cost")},
                                    "calls": v["calls"], "cost": round(v["cost"], 5)} for k, v in top}
        if self.runaway:
            out["runaway"] = [{"role": k, "note": v[:1200]} for k, v in list(self.runaway.items())[:8]]
        return out

    def line(self) -> str:
        """One log line: told d1, d2 · index of 7 · notes n2 · pulled c4, p1/c2 · 3 calls · $0.01."""
        pulled = ", ".join(p["args"][:24] for p in self.pulled)
        return " · ".join(x for x in (f"told {', '.join(self.definitions) or 'no definitions'}", f"index of {len(self.index)}",
                                      f"notes {', '.join(self.notes)}" if self.notes else None, f"pulled {pulled}" if pulled else None,
                                      f"{self.calls} call{'s' if self.calls != 1 else ''}", f"${self.cost:.4f}") if x)


def effort_of(reasoning) -> str | None:
    """The effort a call asked for, as one word: an effort, or "off" when reasoning was turned off."""
    if not isinstance(reasoning, dict):
        return None
    if reasoning.get("effort"):
        return str(reasoning["effort"])
    if reasoning.get("enabled") is False or reasoning.get("exclude") is True and reasoning.get("max_tokens") == 0:
        return "off"
    return None


class Counting:
    """A model client that counts its calls into a `Told` and keeps the first call's messages as the job's prompt. With
    `role`, it gives the agent of that role its kept lessons (server/lessons.py): appended to the system
    message of every call but the prover's compile turns and the read-back, and named in the told record."""

    def __init__(self, inner, told: Told, role: str | None = None, tick=None):
        self.inner, self.told, self.role, self.tick = inner, told, role, tick

    def _lessons(self, messages: list[dict], tag: str) -> list[dict]:
        from server import lessons
        agent = lessons.ROLE_AGENT.get(self.role or "")
        if not agent or tag in lessons.NO_LESSONS_TAGS or not messages or messages[0].get("role") != "system" \
                or not isinstance(messages[0].get("content"), str):
            return messages
        kept = lessons.fold(lessons.load())
        mine = lessons.active(kept, agent) if kept["feed"] else []
        if not mine:
            return messages
        self.told.lessons += [l["lesson"] for l in mine]
        return [{**messages[0], "content": messages[0]["content"] + "\n\n" + lessons.block(mine)}, *messages[1:]]

    async def chat(self, messages, **kw):
        tag = kw.get("tag") or ""
        messages = self._lessons(messages, tag)
        note = self.told.runaway.get(self.role or "")
        if note:                    # a call of this agent ran away earlier in the job: its later calls are told too;
                                    # the note is abstract, so no word of the loop travels with it
            from agents.reasoning import with_note
            messages = with_note(messages, note)
        self.told.first(messages, tag)
        self.told.went("models", getattr(self.inner, "machine", None), getattr(self.inner, "controlled", False))
        if self.tick is not None and kw.get("on_tokens") is None:
            # every call of the job is visible on its row while it streams: tokens, rate, money, seconds
            import time
            start, tick, role = time.monotonic(), self.tick, self.role

            async def on_tokens(c):
                await tick(role, tag, c, start)
            kw["on_tokens"] = on_tokens
        from agents.ledger import CHARGE_TO
        charged, outer, toks, secs = [0.0], CHARGE_TO.get(), {}, [0.0]

        def hook(cost: float, tokens: dict | None = None, seconds: float | None = None) -> None:
            # a job's client inside another job's (a tree's node): both count it
            charged[0] += cost
            for k, v in (tokens or {}).items():
                toks[k] = toks.get(k, 0) + int(v or 0)
            secs[0] += float(seconds or 0.0)
            if outer is not None:
                outer(cost, tokens, seconds)
        token = CHARGE_TO.set(hook)
        model = getattr(self.inner, "model", None)
        model = model if isinstance(model, str) else None
        effort = effort_of(kw.get("reasoning"))
        try:
            r = await self.inner.chat(messages, **kw)
        except BaseException as e:
            # a call stopped or failed after the ledger was charged for it: its money is the job's all the same
            if charged[0]:
                self.told.spend(charged[0], tag, toks, secs[0], model, effort)
                if isinstance(e, asyncio.CancelledError):
                    self.told.stopped += 1
            raise
        finally:
            CHARGE_TO.reset(token)
        self.told.charge(r, charged[0], tag, toks, secs[0] or r.get("seconds"), model, effort)
        self.told.reasoning += [f for f in r.get("reasoning_files") or [] if f]
        if r.get("runaway_note"):
            self.told.runaway[self.role or ""] = r["runaway_note"]
        return r

    def __getattr__(self, name):
        return getattr(self.inner, name)


class CostBus:
    """A job's bus: every progress note it writes carries what the job has spent so far, so the row shows it live
    (R-50: no ceiling per job, but its cost in sight)."""

    def __init__(self, inner, told: Told):
        self.inner, self.told = inner, told

    async def append(self, ev: dict):
        if isinstance(ev, dict) and ev.get("type") == "progress" and not ev.get("done") and self.told.cost:
            ev = {**ev, "cost": round(self.told.cost, 4)}
        if isinstance(ev, dict) and self.told.job:      # whose work this is, for an undo
            ev = {**ev, "job": self.told.job}
            if ev.get("type") in ("reply", "evidence") and self.told.statement and not ev.get("statementId"):
                ev["statementId"] = self.told.statement         # what it is about
        return await self.inner.append(ev)

    def __getattr__(self, name):
        return getattr(self.inner, name)


class Via:
    """A kernel, sandbox or gateway client that names its destination in a `Told` at every call (invariant 6)."""

    def __init__(self, inner, told: Told, component: str, to: str | None, controlled: bool):
        self.inner, self.told, self.component, self.to, self.controlled = inner, told, component, to, controlled

    def __getattr__(self, name):
        import inspect
        a = getattr(self.inner, name)
        if name.startswith("_") or not callable(a) or name in ("info",):
            return a
        if inspect.iscoroutinefunction(a):
            async def counted(*args, **kw):
                self.told.went(self.component, self.to, self.controlled)
                return await a(*args, **kw)
            return counted

        def counted_sync(*args, **kw):
            self.told.went(self.component, self.to, self.controlled)
            return a(*args, **kw)
        return counted_sync


def _text(messages: list[dict]) -> str:
    """A call's messages as one text, `[role]` before each, whole (R-80: the record holds the first prompt in full)."""
    parts = []
    for m in messages:
        c = m.get("content")
        if not isinstance(c, str):            # an image part: the ink, not text
            c = "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text") if isinstance(c, list) else str(c)
        parts.append(f"[{m.get('role')}]\n{c}")
    return "\n\n".join(parts)
