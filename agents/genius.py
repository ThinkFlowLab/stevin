"""Genius: answers a question on the page in natural language (doc/spec/5-agents/genius.md, R-53…R-62). It may set no
mark.

Two stages: a question a colleague would answer on the spot should not cost ten minutes. First the
Genius is asked, without reasoning, whether it knows the answer at once, and may say that it does not; the Critic gives
that answer one quick reading; only an outright "agree" shows it, as a quick answer with a "Try harder" tap beside it.
Anything else (not known, unsure, disagree), and that tap, lead to the thorough stage below.

The loop is the one working systems use: generate, then the Critic verifies the written
answer in a fresh context, first trying to refute it (the Experimenter's program where it can be tested), then step by
step; the Genius revises; at most `rounds` times. Each draft, the first and every revision, is on the page as a `draft`
event the moment it is written, marked unchecked (R-233); the reply names it and replaces it when the checks end.
Objections still open go on the reply in the Critic's name. The reply
says what was done (its provenance is computed by the server's fold, not written here). Ceilings of its own in money and
wall-clock time: reaching one ends in a reply that says so, never in an exception, since nothing on the page may wait
for ever (R-49) and a budget error would stop the whole driver.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field

from agents import critic, experimenter, figure, librarian, work
from agents.views import marked
from agents.bus import PageBus, new_id
from agents.context import page_context
from agents.prompts import GENIUS, GENIUS_IDEAS, GENIUS_QUICK, GENIUS_REVISE, page_tools_block
from agents.schemas import parse_genius, parse_quick
from agents.lean_tools import config as lean_config, lean_tools
from agents.tools import params, Tool, one_arg, page_tools, run_with_tools
from corpus import names
from corpus.index import load, search
from server.marks import cite_label


async def _nop(_agent: str, _text: str, done: bool = False) -> None:
    return None


@dataclass
class Spent:
    """What a job spent, for its record: dollars, tokens, seconds. No ceiling of its own (R-50, R-108): the
    daily limit and the hold are the proxy's."""
    usd: float = 0.0
    tokens: int = 0
    t0: float = field(default_factory=time.monotonic)

    def add(self, r: dict) -> None:
        self.usd += r.get("cost") or 0.0
        u = r.get("usage") or {}
        self.tokens += int(u.get("prompt_tokens", 0) or 0) + int(u.get("completion_tokens", 0) or 0)

    @property
    def seconds(self) -> float:
        return time.monotonic() - self.t0



def _local(query: str, k: int = 4) -> str:
    hits = search(query, k=k)
    if not hits:
        return "No paragraph of the local papers matches."
    return "\n\n".join(f"[{(load(h['paperId']) or {}).get('authors')} {(load(h['paperId']) or {}).get('year')}, arXiv:{h['paperId']}, p. {h['page']}] "
                       f"{' '.join(h['text'].split())}" for h in hits)        # whole: a cut lookup would return the same cut again


async def _generate(llm, messages: list[dict], registry: list[Tool], spent: Spent, *, tag: str, tool_calls: int, page_calls: int,
                    used: list[dict], log, parse=parse_genius) -> tuple[dict | None, str | None]:
    """Model turns until a final answer: tool calls are answered in code and counted (agents/tools.run_with_tools); a
    reply that does not parse is asked for once more. Returns (answer, None) or (None, why). `parse`: the Critic's attack
    reads its reply with its own (schemas.parse_attack)."""
    bad = 0
    while True:
        r, why = await run_with_tools(llm, messages, registry, tag=tag, tool_calls=tool_calls, page_calls=page_calls,
                                      lean_calls=int(lean_config()["calls"]), spent=spent, used=used, log=log, temperature=0.4)
        if r is None:
            return None, why
        try:
            d = parse(r["content"])
        except ValueError as e:
            bad += 1
            if bad > 1:
                return None, f"the reply could not be read: {e}"
            messages += [{"role": "assistant", "content": r["content"]},      # its own reply, whole
                         {"role": "user", "content": f"That could not be read: {e}. Reply with ONLY the JSON object, every backslash doubled."}]
            continue
        d["model"] = r.get("model")
        return d, None


def no_answer(why: str | None) -> str:
    """Why no answer was written, in words for the page: "the model reasoned through 48000 tokens twice without writing
    one" rather than "the model did not answer: None"."""
    why = str(why or "no reason was given").removeprefix("the model did not answer: ")
    if why.startswith("all reasoning"):
        n = re.findall(r"\d+", why)
        return (f"the model reasoned through its whole budget {'twice ' if 'twice' in why else ''}"
                f"({' and '.join(dict.fromkeys(n[:-1] if 'twice' in why else n[:1]))} tokens) without writing one")
    return why


def opposite(kind: str, why: str | None) -> str:
    """What a second attempt is asked when the first wrote no answer: the opposite of what was asked, briefly, so that it
    learns something the first could not — a counterexample, or the small cases that hold."""
    head = f"Your first attempt at this wrote no answer ({no_answer(why)}). Try the opposite of what was asked, briefly."
    if kind in ("claim", "example"):
        return (f"{head} Suppose the claim is false as written and look for a counterexample, starting from the smallest cases; "
                "experimenter.run can search them by program. If you find one, give it as a derived step, set the outcome to "
                "\"ill-posed\", and say which hypothesis, added to the claim, would exclude it. If every small case you checked "
                "holds, set the outcome to \"unanswered\" and say in the steps which cases you checked and what they suggest. "
                "Do not attempt a full proof. Reply with the same JSON object.")
    return (f"{head} Do not answer in full: work out the smallest instances, by hand or with experimenter.run, and reply with "
            "what they show — a pattern, a counterexample to the natural guess, or that the question is ill-posed and why. "
            "Reply with the same JSON object.")


def registry_for(tools: dict, *, reply_id: str, claim_id: str, bus: PageBus, progress, log, page: list[Tool], llm=None) -> list[Tool]:
    """The Genius's five tools (counted against `tool_calls`), the Lean tools when `tools["kernel"]` is given (their own
    `lean_calls`, agents/lean_tools.py) and the page tools (counted against `page_calls`). `llm` is the
    Genius's own model, which writes the program of a diagram."""
    async def lookup(args: dict) -> str:
        arg = one_arg(args, "query")
        ok, why = await librarian.may_look_outside(bus, tools.get("online"), bool(tools.get("asked")))
        if not ok:                                  # no note on the page that says "outside" when nothing goes outside
            return f"The Librarian did not look outside: {why}. From the papers on this machine: " + _local(arg)
        await progress("Librarian", "looking it up outside for the Genius")
        new = await librarian.lookup(bus, claim_id, arg, tools["online"], asked=bool(tools.get("asked")), reply_id=reply_id, log=log)
        return (f"Fetched into the local index: {', '.join(new)}.\n" if new else "Nothing new was fetched.\n") + _local(arg)

    async def run(args: dict) -> str:
        arg = one_arg(args, "task")
        if tools.get("sandbox") is None:
            return "No sandbox is configured."

        async def note(text: str) -> None:
            await progress("Experimenter", text)
        res = await experimenter.experiment(tools["experimenter_llm"], tools["sandbox"], f"{tools.get('context') or ''}\n\nYour task: {arg}".strip(), purpose="value",
                                            log=log, progress=note, tools=page, **tools.get("experiment_kw", {}))
        ev = await experimenter.append_evidence(bus, claim_id, res, reply_id=reply_id)
        out = {k: res.get(k) for k in ("status", "text", "bound", "checked", "counterexample", "value", "notes")}
        if res.get("figure"):
            ref, _ = await figure.put_on_page(bus, claim_id, {**res["figure"], **{k: res.get(k) for k in ("sandbox", "turns", "model", "seconds", "cost")}},
                                              author="experimenter", log=log, reply_id=reply_id, evidence_id=ev["id"])
            if ref:
                out["figure"] = f"drawn on the page as {ref}"
        return json.dumps(out, ensure_ascii=False)

    def drawing(kind: str, author: str, agent: str, model):
        async def tool(args: dict) -> str:
            arg = one_arg(args, "task")
            if tools.get("sandbox") is None:
                return "No sandbox is configured."
            if model is None:
                return "No model is configured to draw."

            async def note(text: str) -> None:
                await progress(agent, text)
            kw = tools.get("figure_kw", {})
            res = await figure.make_figure(model, tools["sandbox"], f"{tools.get('context') or ''}\n\nThe figure to draw: {arg}".strip(), kind=kind,
                                           log=log, progress=note, **kw)
            if res["figure"] is None:
                return f"No figure: {res['problem']}"
            ref, why = await figure.put_on_page(bus, claim_id, res, author=author, log=log, reply_id=reply_id, task=arg)
            if ref is None:
                return f"The page refused the figure: {why}"
            return f"Drawn on the page as {ref}: “{res['figure']['caption']}”. The mathematician sees it as ink beside the question."
        return tool

    # no search of a local library: the papers the mathematician wants read are attached to the page,
    # and paper.search and paper.get read them (agents/tools.paper_tools)
    return [Tool("librarian.lookup", lookup, description="Look a result up outside (arXiv, zbMATH) and fetch it into the local index.",
                 parameters=params(("query",), query="The result, its name or its statement.")),
            Tool("experimenter.run", run, description="A program in a sandbox: evidence, not proof.",
                 parameters=params(("task",), task="What to compute, search or test, precisely: the statement, the range, what to print.")),
            Tool("experimenter.plot", drawing("plot", "experimenter", "Experimenter", tools.get("experimenter_llm")),
                 description="A plot drawn on the page as ink.", parameters=params(("task",), task="What to plot, precisely.")),
            Tool("draw", drawing("diagram", "genius", "Genius", llm), description="A diagram drawn on the page as ink.",
                 parameters=params(("task",), task="What the diagram shows, precisely.")),
            *(lean_tools(tools["kernel"], search=tools.get("search"), log=log, keep=getattr(bus, "append", None), claim_id=claim_id) if tools.get("kernel") is not None else []), *page]


async def _begin(task: str, **fields) -> float:
    """A stage of the job begins, on the row's overview of the Genius's work (R-294); its start, for its seconds."""
    await work.note(task, "running", **fields)
    return time.monotonic()


async def _end(task: str, t0: float, outcome: str, state: str = "done", **fields) -> None:
    """A stage ends: what came of it, in a line written by code, and how long it took."""
    await work.note(task, state, outcome=" ".join(str(outcome).split())[:200], seconds=round(time.monotonic() - t0, 1), **fields)


def draft_words(d: dict) -> str:
    """A draft in a few words: its outcome and its steps by label ("answered · 7 steps: 1 defined, 6 derived")."""
    steps = d.get("steps") or []
    counts: dict[str, int] = {}
    for st in steps:
        counts[st.get("label") or "lemma"] = counts.get(st.get("label") or "lemma", 0) + 1
    out = {"answered": "answered", "ill-posed": "the question is ill-posed", "unanswered": "not answered"}.get(d.get("outcome"), d.get("outcome") or "")
    return out + (f" · {len(steps)} step{'s' if len(steps) != 1 else ''}: " + ", ".join(f"{v} {k}" for k, v in counts.items()) if steps else "")


async def _quick(llm, verifier, question: str, context: str, spent: Spent, budget: dict, *, progress, log) -> tuple[dict | None, dict | None, str | None]:
    """The first stage. (answer, the Critic's verdict, None) when the Genius knew at once and the Critic agreed; otherwise
    (None, None, a hint for the thorough stage or None)."""
    await progress("Genius", "do I know this at once?")
    t0 = await _begin("quick")
    with work.doing("quick"):
        r = await llm.chat([{"role": "system", "content": GENIUS_QUICK}, {"role": "user", "content": f"The question, as written on the page:\n{question}\n\n{context}"}],
                           reasoning={"enabled": False}, temperature=0.2, tag="genius.quick", cache=False)
    spent.add(r)
    draft = parse_quick(r.get("content") or "")
    if draft is None:
        log("genius: not from memory; to the thorough stage")
        await _end("quick", t0, "not known at once: thought through below")
        return None, None, None
    draft["model"] = r.get("model")
    await _end("quick", t0, f"from memory: {draft.get('short') or ''}")
    await progress("Critic", "a quick reading of the quick answer")
    t1 = await _begin("quick-check")
    with work.doing("quick-check"):
        verdict, rc = await critic.quick_check(verifier, question, context, draft)
    spent.add(rc)
    verdict["model"] = rc.get("model")
    if verdict["verdict"] == "agree":
        await _end("quick-check", t1, f"agrees{': ' + verdict['why'] if verdict.get('why') else ''}")
        return draft, verdict, None
    said = {"disagree": "disagrees", "unsure": "unsure"}.get(verdict["verdict"], verdict["verdict"])
    await _end("quick-check", t1, f"{said}{': ' + verdict['why'] if verdict.get('why') else ''}; thought through below")
    log(f"genius: quick answer not agreed ({verdict['verdict']}: {verdict['why']}); to the thorough stage")
    return None, None, (f"A quick answer from memory was given before you were asked to think it through: “{draft['short']}” A reader's "
                        f"quick verdict on it was “{verdict['verdict']}”: {verdict['why']} Treat both as hints, not as facts.")


_DECL = re.compile(r"(?<![A-Za-z0-9_.])(?:[A-Z][A-Za-z0-9_']*\.)+[A-Za-z_][A-Za-z0-9_'!?]*(?:\.[A-Za-z_][A-Za-z0-9_'!?]*)*")


def mathlib_named(st: dict) -> dict | None:
    """A remembered step that names a declaration of the pinned Mathlib, or says Mathlib: {"name", "statement"} when the
    local index has it, {"name", "missing": True} when it does not; None for a step about the literature."""
    from kernel import mathlib_index
    text = f"{st.get('source') or ''} {st.get('text') or ''}"
    names = list(dict.fromkeys(_DECL.findall(text)))
    if mathlib_index.available():
        for n in names:
            got = mathlib_index.get(n)
            if got:
                return {"name": n, "statement": str(got.get("statement") or got.get("type") or "")}
    if names and not mathlib_index.available():
        return {"name": names[0], "unchecked": True}
    if "mathlib" in text.lower():
        return {"name": names[0] if names else "", "missing": True}
    return None


def not_in_mathlib(st: dict, hit: dict | None) -> bool:
    """A remembered result (not a notion) that the Mathlib check did not find by the name the step gives: hard by code.
    A check that could not run (no index here) says nothing."""
    if st.get("label") != "remembered" or st.get("kind") == "definition":
        return False
    if hit and hit.get("unchecked"):
        return False
    return not (hit and hit.get("name") and not hit.get("missing"))


async def answer(bus: PageBus, llm, verifier, tools: dict, claim: dict, claims: list[dict], *, mode: str = "answer", request_id: str | None = None,
                 budget: dict | None = None, image_png: bytes | None = None, thorough: bool = False, prior: str | None = None,
                 asked: bool = False, log=print, progress=_nop) -> dict:
    """One reply under `claim`, always: answered, unanswered with the reason, or ill-posed. Returns the appended event.
    `thorough` skips the quick stage (the "Try harder" tap); `prior` is what an earlier quick answer said, as a hint."""
    budget = budget or {}
    spent = Spent()
    # Ideas on a claim is its proof plan: read by the Critic as a plan, revised as an answer is
    plan = mode == "ideas" and (claim.get("kind") or "claim") == "claim"
    rounds_max = int(budget.get("rounds", 3)) if mode == "answer" else int(budget.get("rounds_plan", 3)) if plan else int(budget.get("rounds_ideas", 1))
    suggestions: list[dict] = []
    tool_calls = int(budget.get("tool_calls", 6))
    page_calls = int(budget.get("page_calls", 8))
    reply_id = new_id("rp")
    work.tag(reply=reply_id)                  # the overview of this job's stages is this reply's (R-294)
    page = page_tools(bus, page=getattr(bus, "page", None))       # what any stage may pull from the page, this page and the board's others
    context = page_context(claim, claims, tools=True)
    # whole, for every call below that has no page tools to read past a cut: the quick stage and its reading, a
    # program's fix turns, a figure, a counterexample's re-check (R-111)
    whole = page_context(claim, claims)
    question = claim["prose"] + (f"\n(symbols on the page: {'; '.join(f'{k}: {v}' for k, v in claim['symbols'].items())})" if claim.get("symbols") else "")
    system = GENIUS.format(tool_calls=tool_calls, page_tools=page_tools_block(page_calls)) + ("\n\n" + GENIUS_IDEAS if mode == "ideas" else "")
    head = "The item the mathematician tapped" if mode == "ideas" else "The mathematician's question, as written on the page"
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": f"{head} ({claim.get('kind') or 'claim'}):\n{question}\n\n{context}"}]
    # `asked`: did a tap start this job? The page's lookups setting lets an unasked job go outside only when it says "auto".
    tools = {**tools, "asked": asked, "context": f"{whole}\n\nThe item on the page: {question}"}      # what a program's author must know
    if mode == "answer" and not thorough and budget.get("quick", True):
        quick, verdict, hint = await _quick(llm, verifier, question, whole, spent, budget, progress=progress, log=log)
        if quick is not None:
            for st in quick["steps"]:          # hard by code, as a full answer's
                if not st.get("hard") and not_in_mathlib(st, mathlib_named(st)):
                    st["hard"], st["hardBy"] = True, "not found in Mathlib"
            ev = {"type": "reply", "id": reply_id, "claimId": claim["id"], "author": "genius", "mode": mode, "stage": "quick", "restated": quick["restated"],
                  "outcome": "answered", "short": quick["short"], "steps": quick["steps"], "further": quick["further"], "objections": [], "rounds": 0,
                  "critic": {"verdict": verdict["verdict"], "why": verdict["why"]}, "model": quick.get("model"), "criticModel": verdict.get("model"),
                  "seconds": round(spent.seconds, 1), "cost": round(spent.usd, 5),
                  "spent": {"usd": round(spent.usd, 5), "seconds": round(spent.seconds, 1), "tokens": spent.tokens}}
            if request_id:
                ev["requestId"] = request_id
            reply = await bus.append(ev)
            log(f"genius: {claim['short']}: a quick answer, the Critic agrees, ${spent.usd:.4f}, {spent.seconds:.0f} s")
            # what a quick answer names is looked up by that name in the index of named theorems, and the book or paper it
            # names in the zbMATH mirror (a classic book can be missing from the local index and held by the mirror);
            # nothing outside: it stays quick
            async def look(n: int, st: dict) -> None:
                try:
                    if st.get("ref"):
                        ref = await librarian.check_reference(bus, claim["id"], st["ref"], reply_id=reply_id, mirror_only=True,
                                                             llm=tools.get("librarian_llm"), second=tools.get("verifier_llm"), log=log)
                        await bus.append({**ref, "replyId": reply_id, "step": n})
                    c = await librarian.confirm_step(bus, tools["librarian_llm"], claim, reply_id, st, online=None, second=tools.get("verifier_llm"),
                                                     names_only=True, tools=tools, log=log)
                    if c:
                        await bus.append({**c, "replyId": reply_id, "step": n})
                except Exception as e:  # noqa: BLE001
                    log(f"librarian: step {n}: {type(e).__name__}: {e}")
            await asyncio.gather(*(look(n, st) for n, st in enumerate(quick["steps"], 1) if st["label"] == "remembered"))
            return reply
        prior = prior or hint
    if prior:
        messages[-1]["content"] += f"\n\n{prior}"
    used: list[dict] = []
    objections: list[dict] = []
    rounds, note, critic_model, test = 0, None, None, None
    registry = registry_for(tools, reply_id=reply_id, claim_id=claim["id"], bus=bus, progress=progress, log=log, page=page, llm=llm)
    gen = dict(tool_calls=tool_calls, page_calls=page_calls, used=used, log=log)

    # What the answer remembers is looked up BEFORE the Critic reads it: a named result, by what the step
    # calls it -> the Librarian's citation, or None when it looked and found nothing. Kept here and recorded after the final
    # draft, because a revision renumbers the steps and a citation carries its step's number.
    confirmed: dict[str, dict | None] = {}
    references: dict[str, dict] = {}          # the publication a step's `ref` names, checked part by part
    max_confirmed = int(budget.get("remembered_lookups", 50))

    def skey(st: dict) -> str:
        # by the name the step gives, without its hedges: "Schur's inequality, classical" and "Schur's inequality; exact
        # year not recalled" are one recollection and must not be looked up twice (librarian.source_name)
        return names.normalise_title(librarian.source_name(st.get("source") or "")) or " ".join(st["text"].split())[:160]

    in_mathlib: dict[str, dict] = {}

    async def confirm(steps: list[dict], rnd: int = 1) -> None:
        # a remembered Mathlib declaration is looked up in the pinned Mathlib, not the literature: an arXiv search for a
        # Mathlib name finds nothing and costs a large share of the job
        for st in steps:
            if st["label"] == "remembered" and skey(st) not in in_mathlib and (hit := mathlib_named(st)) is not None:
                in_mathlib[skey(st)] = hit
        todo = [st for st in steps if st["label"] == "remembered" and skey(st) not in confirmed and skey(st) not in in_mathlib
                ][:max(0, max_confirmed - len(confirmed))]
        known = sum(1 for st in steps if st["label"] == "remembered" and skey(st) in in_mathlib)
        if not todo:
            if known and rnd == 1:            # after a revision, a line only when it remembers something new
                await work.note("lookup", "done", round=rnd, seconds=0, outcome=f"{known} in Mathlib, by name")
            return
        t0 = await _begin("lookup", round=rnd)
        n_refs = sum(1 for st in todo if st.get("ref"))
        await progress("Librarian", f"looking up what the answer remembers · {len(todo)} result{'s' if len(todo) != 1 else ''}"
                       + (f", {n_refs} reference{'s' if n_refs != 1 else ''} checked part by part" if n_refs else ""))

        results = await asyncio.gather(*(librarian.remembered(bus, claim, st, tools=tools, asked=asked, reply_id=reply_id, log=log)
                                         for st in todo), return_exceptions=True)
        for st, res in zip(todo, results):
            if isinstance(res, BaseException):
                log(f"librarian: {st.get('source') or st['text'][:40]}: {type(res).__name__}: {res}")
                res = (None, None)
            c, ref = res
            confirmed[skey(st)] = {**c, "_text": st["text"]} if c else None
            if ref:
                references[skey(st)] = ref
        found = sum(1 for st in todo if confirmed.get(skey(st)))
        await _end("lookup", t0, f"{len(todo)} looked up in the literature: {found} found, {len(todo) - found} not"
                   + (f"; {known} in Mathlib, by name" if known else ""), round=rnd)

    def mark_hard(steps: list[dict]) -> None:
        # hard by code too: a remembered step the Mathlib check did not find under the name it gives,
        # so a misnamed Mathlib fact, and a result the literature has and Mathlib not (such as Wolstenholme's)
        for st in steps:
            if not st.get("hard") and not_in_mathlib(st, in_mathlib.get(skey(st))):
                st["hard"], st["hardBy"] = True, "not found in Mathlib"

    def found_in(steps: list[dict]) -> dict:
        """step number -> the citation with its label, or None: what the Critic is told of the remembered steps that were looked up"""
        return {**{n: ({**confirmed[skey(st)], "label": cite_label(confirmed[skey(st)])} if confirmed[skey(st)] else
                       {"reference": references[skey(st)]} if (references.get(skey(st)) or {}).get("exists") else None)
                   for n, st in enumerate(steps, 1) if st["label"] == "remembered" and skey(st) in confirmed},
                **{n: {"mathlib": in_mathlib[skey(st)]} for n, st in enumerate(steps, 1) if st["label"] == "remembered" and skey(st) in in_mathlib}}

    async def show(draft: dict, rnd: int) -> None:
        # the draft is on the row the moment it is written, marked unchecked, and the reply below replaces it (R-233, R-56):
        # the checks decide what it may claim, never when it is seen; a draft is never adopted, so it leads to no mark
        ev = {"type": "draft", "id": new_id("df"), "replyId": reply_id, "claimId": claim["id"], "author": "genius", "mode": mode,
              "round": rnd, **{k: draft[k] for k in ("restated", "outcome", "short", "steps", "further")},
              "seconds": round(spent.seconds, 1)}
        if request_id:
            ev["requestId"] = request_id
        await bus.append(ev)

    await progress("Genius", "thinking")
    t_draft = await _begin("draft", round=1)
    with work.doing("draft"):
        draft, why = await _generate(llm, messages, registry, spent, tag="genius" if mode == "answer" else "genius.ideas", **gen)
    if draft is None:
        # No answer came: try the opposite of what was asked, on a smaller budget, so that the second attempt learns
        # something the first could not — a counterexample, or the small cases that hold: a model can reason through
        # tens of thousands of tokens twice about a claim that is false as stated.
        await progress("Genius", "no answer came; looking for a counterexample instead")
        await work.note("draft", "running", round=1, stage="no answer came; a second try looks for a counterexample")
        first = why
        messages.append({"role": "user", "content": opposite(claim.get("kind") or "claim", why)})
        with work.doing("draft"):
            draft, why = await _generate(llm, messages, registry, spent, tag=("genius" if mode == "answer" else "genius.ideas") + ".opposite", **gen)
        if draft is not None:
            note = f"The first attempt wrote no answer ({no_answer(first)}); this reply is from a second attempt that looked for a counterexample."
        else:
            why = f"{no_answer(first)}; a second attempt that looked for a counterexample wrote none either ({no_answer(why)})"
    await _end("draft", t_draft, draft_words(draft) + (" · from the second try" if note else "") if draft is not None else f"no answer: {no_answer(why)}",
               state="done" if draft is not None else "failed", round=1)
    if draft is None:
        draft = {"restated": claim["prose"], "outcome": "unanswered", "short": f"No answer was written: {no_answer(why)}.",
                 "steps": [], "further": [], "testable": None}
        note = why
    elif draft["steps"] or draft["outcome"] == "answered":
        await show(draft, 1)
        looking = asyncio.create_task(confirm(draft["steps"]))       # beside the refutation and its test, not before them
        # the Critic's first move: refute. A program where the answer can be tested; its result goes to the step-by-step reading.
        if mode == "answer" and tools.get("sandbox") is not None:
            await progress("Critic", "trying to refute the answer")
            t_ref = await _begin("refute")
            with work.doing("refute"):
                plan, r = await critic.refute_plan(verifier, question, context, draft, tools=page, page_calls=page_calls)
            spent.add(r)
            critic_model = r.get("model")
            if not plan["faithful"]:
                objections.append({"id": "o0-1", "step": None, "severity": "gap", "round": 0, "status": "open",
                                   "text": "The answer restates the question as something other than what was asked."})
            testing = plan["experiment"] or draft.get("testable")
            await _end("refute", t_ref, ("a test proposed" if testing and (plan["testable"] or draft.get("testable")) else "nothing to test by a program")
                       + ("" if plan["faithful"] else "; the answer restates the question as something else"))
            task = plan["experiment"] or (draft.get("testable") and f"Test this statement and search for a counterexample: {draft['testable']['statement']} "
                                                                     f"Range over: {draft['testable']['domain']}")
            if task and (plan["testable"] or draft.get("testable")):
                async def note_exp(text: str) -> None:
                    await progress("Experimenter", f"testing the Genius's answer · {text}")
                # the programmer must see what the symbols mean: without the page it tests a statement of its own making
                from agents.figure import programs_told
                events = getattr(bus, "events", None)       # a page's bus has them; a bus that keeps none tells no program
                drawn = programs_told(await events() if callable(events) else [], claim["id"])
                task = (f"{whole}\n\nThe question on the page: {question}\nThe answer under test: {draft['short']}"
                        + (f"\n\n{drawn}" if drawn else "") + f"\n\nYour task: {task}")
                t_test = await _begin("test")
                with work.doing("test"):
                    test = await experimenter.experiment(tools["experimenter_llm"], tools["sandbox"], task, purpose="refute", log=log, progress=note_exp,
                                                         tools=page, **tools.get("experiment_kw", {}))
                await _end("test", t_test, test.get("text") or test.get("status") or "ended",
                           state="failed" if test.get("status") == "failed" else "done")
                spent.usd += test.get("cost") or 0.0
                await experimenter.append_evidence(bus, claim["id"], test, reply_id=reply_id)
        await looking
        mark_hard(draft["steps"])
        for rnd in range(1, rounds_max + 1):
            await progress("Critic", f"reading the answer step by step · round {rnd} of {rounds_max}")
            t_read = await _begin("reading", round=rnd, rounds=rounds_max)
            with work.doing("reading"):
                verdict, r = await critic.verify(verifier, question, context, draft, test=test, earlier=[o for o in objections if o["status"] == "open"],
                                             found=found_in(draft["steps"]), tools=page, page_calls=page_calls, plan=plan)
            spent.add(r)
            critic_model = r.get("model") or critic_model
            if verdict is None:
                note = "the Critic's reading could not be read; not verified"
                await _end("reading", t_read, "its reading could not be read", state="failed", round=rnd, rounds=rounds_max)
                break
            rounds = rnd
            for o in objections:
                if o["id"] in verdict["resolved"]:
                    o["status"] = "resolved"
            for i, o in enumerate(verdict["objections"], 1):
                objections.append({"id": f"o{rnd}-{i}", "round": rnd, "status": "open", **o})
            told = verdict.get("suggestions") or []
            suggestions = [{**s, "round": rnd} for s in told]
            n_obj, n_res = len(verdict["objections"]), len(verdict["resolved"])
            await _end("reading", t_read, ", ".join(x for x in (f"{n_obj} objection{'s' if n_obj != 1 else ''}" if n_obj else "no objection",
                                                                  f"{n_res} met" if n_res else "",
                                                                  f"{len(told)} easier route{'s' if len(told) != 1 else ''}" if told else "") if x),
                       round=rnd, rounds=rounds_max)       # the newest reading's: advice, never an objection
            open_now = [o for o in objections if o["status"] == "open" and o["severity"] != "minor"]
            # "I cannot vouch for this recollection" is not met by rewriting: it stays open and the Librarian looks the step up
            fixable = [o for o in open_now if not (o["severity"] == "gap" and o.get("step") and 0 < o["step"] <= len(draft["steps"])
                                                   and draft["steps"][o["step"] - 1]["label"] == "remembered")]
            # an easier route the Critic sees is worth one revision too, taken or left
            if not (fixable or (told and rnd == 1)) or rnd == rounds_max:
                break
            await progress("Genius", f"revising · round {rnd + 1} of {rounds_max}")
            t_rev = await _begin("revision", round=rnd + 1, rounds=rounds_max)
            listed = "\n".join(f"- {o['id']}" + (f" (step {o['step']})" if o.get("step") else "") + f" [{o['severity']}]: {o['text']}" for o in fixable)
            if told:
                listed += ("\n\nThe Critic also suggests (advice, not objections: take one if it makes the plan easier to prove in Lean, "
                           "otherwise keep your route; an easier or weaker statement may go in `further`):\n"
                           + "\n".join(f"- " + (f"(step {s['step']}) " if s.get("step") else "") + s["text"] for s in told))
            messages += [{"role": "assistant", "content": json.dumps({**{k: draft[k] for k in ("restated", "outcome", "short", "steps", "further")},
                                                                      **({"claim_from": draft["claimFrom"]} if draft.get("claimFrom") else {})}, ensure_ascii=False)},
                         {"role": "user", "content": GENIUS_REVISE.format(objections=listed)}]
            with work.doing("revision"):
                revised, why = await _generate(llm, messages, registry, spent, tag="genius.revise", **gen)
            if revised is None:
                note = f"the revision failed ({why}); this is the version the Critic objected to"
                await _end("revision", t_rev, f"failed: {why}", state="failed", round=rnd + 1, rounds=rounds_max)
                break
            draft = revised
            await _end("revision", t_rev, draft_words(draft), round=rnd + 1, rounds=rounds_max)
            await show(draft, rnd + 1)
            await confirm(draft["steps"], rnd + 1)            # a revision may remember something new
            mark_hard(draft["steps"])
    ev = {"type": "reply", "id": reply_id, "claimId": claim["id"], "author": "genius", "mode": mode, "stage": "full", "restated": draft["restated"],
          "outcome": draft["outcome"], "short": draft["short"], "steps": draft["steps"], "further": draft["further"],
          "objections": [{k: o.get(k) for k in ("id", "step", "severity", "text", "status", "round")} for o in objections],
          "rounds": rounds, "testable": draft.get("testable"), "tools": used, "model": draft.get("model"), "criticModel": critic_model,
          **({"blames": draft["blames"]} if draft.get("blames") else {}),
          **({"claimFrom": draft["claimFrom"]} if draft.get("claimFrom") else {}),      # the plan's graph
          **({"suggestions": suggestions} if suggestions else {}),                      # the Critic's easier routes
          "seconds": round(spent.seconds, 1), "cost": round(spent.usd, 5),
          "ceilings": {"rounds": rounds_max, "toolCalls": tool_calls},
          "spent": {"usd": round(spent.usd, 5), "seconds": round(spent.seconds, 1), "tokens": spent.tokens}}
    if note:
        ev["note"] = note[:200]
    if request_id:
        ev["requestId"] = request_id
    reply = await bus.append(ev)
    log(f"genius: {claim['short']}: {draft['outcome']}, {rounds} rounds, {sum(1 for o in objections if o['status'] == 'open')} objections open, "
        f"${spent.usd:.4f}, {spent.seconds:.0f} s")
    # A recollection is not a citation (R-59). What the Librarian found goes on the record now, with the final draft's step
    # numbers; a step whose words changed since it was looked up is read against the passage once more.
    for n, st in enumerate(draft["steps"], 1):
        ref = references.get(skey(st)) if st["label"] == "remembered" else None
        if ref:
            await bus.append({**ref, "replyId": reply_id, "step": n})
        c = confirmed.get(skey(st)) if st["label"] == "remembered" else None
        if not c:
            continue
        if c["_text"] != st["text"] and tools.get("verifier_llm") is not None:
            # The step was rewritten since it was looked up, so it is read against the passage once more — the way it was
            # read the first time: an entry of the named index asks whether that theorem covers the step, not whether a
            # paragraph asserts it. What the reading now disputes is kept as found, not dropped: it gives no
            # mark either way, and the page must say what was found under the name the step gave.
            verdict, _ = await critic.sense_check(tools["verifier_llm"], st["text"], c["passage"], named=c.get("sourceKind") == "reference")
            c = {**c, "sense": {**(c.get("sense") or {}), "first": c.get("polarity"), "second": verdict["sense"],
                                "agreed": verdict["sense"] == c.get("polarity"), "why": verdict["why"]}}
            if verdict["sense"] != "states":
                log(f"genius: step {n} was rewritten and no longer says what {c.get('paperId')} says; recorded as found, not as a confirmation")
        await bus.append({**{k: v for k, v in c.items() if k != "_text"}, "replyId": reply_id, "step": n})
    return reply
