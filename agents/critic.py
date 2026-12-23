"""The Critic: the readable breakdown behind every proved mark (R-8). Minimal in this cut: a short
prose summary of the accepted proof. It grants nothing; without its breakdown the mark shows as
incomplete."""

from __future__ import annotations

import json

from corpus import reference
from agents.views import marked
from agents.bus import PageBus, new_id
from agents.prompts import CRITIC, CRITIC_COMPUTED, page_tools_block
from agents.tools import run_with_tools
from server.marks import axioms_said


async def _chat_with_page(llm, system: str, user: str, *, tools, page_calls: int, tag: str) -> dict:
    """One reading that may first pull rows from the page. Without `tools` it is one call. The result has the
    shape of `llm.chat`'s, so the caller's accounting and parsing do not change; an unreadable reply has content None."""
    if not tools:
        return await llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}], temperature=0.2, tag=tag, cache=False)
    messages = [{"role": "system", "content": system + "\n\n" + page_tools_block(page_calls)}, {"role": "user", "content": user}]
    r, why = await run_with_tools(llm, messages, tools, tag=tag, page_calls=page_calls, retries=0, temperature=0.2)
    return r if r is not None else {"content": None, "error": why, "usage": {}, "cost": 0.0, "seconds": 0.0, "model": None}


def by_parts(certificate: dict, subgoals: list[dict] = ()) -> tuple[str, list[str]] | None:
    """The accepted proof put together from parts (R-252: one file, a namespace per part), given as the file the
    certificate check accepted, once, after the steps of the tree it proves as the page states them (`subgoals`, the
    page's events: each step's item, title and read-back, by its theorem). Never each part's own text: a plan's toolkit
    is recorded at every extension, each copy holding the one before, so the parts of a long plan come to many times
    the file. Its helpers are the declarations the parts hold besides their theorems, each declaration once by its
    text (`Decl.key`, as the file takes it), so two steps' own `aux` are two helpers and a toolkit's copies are one.
    None for a certificate that records no parts."""
    from agents import leanfile
    parts = [leanfile.Part.from_dict(d) for d in certificate.get("parts") or []]
    if not parts:
        return None
    theorems = list(dict.fromkeys(p.theorem for p in parts if p.theorem))
    helpers: dict[str, str] = {}
    for p in parts:
        for d in p.decls:
            if d.name and d.name != p.theorem and d.name not in theorems:
                helpers.setdefault(d.key(), d.name)
    nodes: dict[str, dict] = {}
    for e in subgoals:
        if e.get("type") == "subgoal" and e.get("claimId") == certificate.get("claimId") and e.get("node"):
            nodes.setdefault(e["node"], {}).update({k: v for k, v in e.items() if v is not None})
    of: dict[str, dict] = {}                # a theorem's step: the closed one where a dropped step had its name too
    for n in nodes.values():
        if n.get("theorem") in theorems and (n.get("state") == "closed" or n["theorem"] not in of):
            of[n["theorem"]] = n

    def label(n: dict) -> str:
        return " ".join(x for x in (n.get("item"), n.get("title")) if x) or n["theorem"]
    steps = []
    for t in theorems:
        if (n := of.get(t)) is not None:
            up = nodes.get(n.get("parentNode") or "")
            steps.append(f"- {label(n)} (`{t}`" + (f", a step of {label(up)}" if up else "") + f"): "
                         + (n.get("readback") or n.get("title") or ""))
    lines = ["The proof is one file put together from the steps of its plan, each in a namespace of its own; a step "
             "uses the theorems of the steps before it."]
    if steps:
        lines += ["", "Its steps, in the order the file proves them, as the page states them:", *steps]
    lines += ["", f"The accepted proof file:\n```lean\n{(certificate.get('solution') or '').strip()}\n```"]
    return "\n".join(lines), list(helpers.values())


def helpers_of(solution: str, theorem: str) -> list[str]:
    """The helper declarations of a proof certified as one file, from the Part kept beside it (what Lean's parser read
    of it, `leanfile.known`); none when Lean has not read it."""
    from agents import leanfile
    p = leanfile.known(solution)
    return [d.name for d in p.decls if d.name and d.name != theorem] if p else []


def structured(certificate: dict) -> tuple[str, list[str]] | None:
    """The accepted proof as its structure, when it was certified as modules: the plan's parts in order, each with what it proves, the parts it uses (Lean's own `uses`, as the imports)
    and its module's text, the row's own proof last. Its helpers are the declarations the parts list besides their
    theorems, as Lean's parser read them. None for a proof certified as one file."""
    plan, mods = certificate.get("structure"), certificate.get("modules")
    if not plan or not isinstance(mods, dict):
        return None
    name_of = {e["module"]: (e.get("label") or e["module"]) for e in plan}
    lines, helpers = [f"The proof is put together from {len(plan)} parts, each a Lean module; a part may use only the parts it imports."], []
    for n, e in enumerate(plan, 1):
        src = certificate.get("solutionModule", "") if e["module"].startswith("Solutions.") else mods.get(e["module"], "")
        uses = ", ".join(name_of.get(i, i) for i in e.get("imports") or []) or "no other part"
        what = f"proves `{e['theorem']}`" if e.get("theorem") else "a toolkit (tactics and lemmas for the others)"
        helpers += [d for d in e.get("declares") or [] if d != e.get("theorem")]
        lines += ["", f"Part {n}: {e.get('label') or e['module']} — {what}; uses {uses}.", f"```lean\n{src.strip()}\n```"]
    return "\n".join(lines), helpers


async def breakdown(bus: PageBus, llm, claim: dict, statement: dict, certificate: dict, *, log=print) -> dict | None:
    subgoals: list[dict] = []
    if certificate.get("parts"):            # the tree's steps, for what each part proves in the page's words
        try:
            subgoals = [e for e in await bus.events() if e.get("type") == "subgoal"]
        except Exception as e:  # noqa: BLE001  (the breakdown is still written, from the file alone)
            log(f"critic: the page's steps not read ({e!r}); the breakdown reads the file alone"[:200])
    if (whole := by_parts(certificate, subgoals)) is not None:
        body, helpers = whole
        user = (f"Claim: {claim['prose']}\n\n{body}\n\n"
                f"Helper lemmas: {', '.join(helpers) or 'none'}. Axioms: {axioms_said(certificate)}.\n"
                "Explain the proof in the order of its steps: what each step proves and which steps it rests on.")
    elif (whole := structured(certificate)) is not None:
        body, helpers = whole
        user = (f"Claim: {claim['prose']}\n\nAccepted proof, part by part:\n{body}\n\n"
                f"Helper lemmas: {', '.join(helpers) or 'none'}. Axioms: {axioms_said(certificate)}.\n"
                "Explain the proof in the order of its parts: what each step proves and which steps it rests on.")
    else:
        helpers = helpers_of(certificate.get("solution", ""), statement["theorem"])
        user = (f"Claim: {claim['prose']}\n\nAccepted proof file:\n```lean\n{certificate.get('solution', '')}```\n\n"
                f"Helper lemmas: {', '.join(helpers) or 'none'}. Axioms: {axioms_said(certificate)}.")
    if certificate.get("retriever"):        # no search found this: the signed statement is a theorem of Mathlib, and the breakdown says so
        from kernel import mathlib_index
        d = mathlib_index.get(certificate.get("decl") or "") or {}
        user += (f"\n\nThis proof was not searched for: the Lemma retriever found that the signed statement already is a theorem of the pinned Mathlib, "
                 f"`{certificate.get('decl')}`" + (f": {d.get('statement')}" if d.get("statement") else "") + (f" ({d.get('doc')})" if d.get("doc") else "")
                 + ". Say that first, name the declaration, and then say in a sentence or two how Mathlib's theorem gives the claim as signed.")
    if certificate.get("decided"):         # no search found this either: a tactic decided the statement as signed
        user += (f"\n\nThis proof was not searched for: Lean's `{certificate['decided']}` decided the signed statement as it stands, "
                 "by computation or arithmetic. Say that first, and then why the claim is a finite or arithmetic check.")
    if certificate.get("trivial"):         # a trivial claim's (R-293): the trivial step's tactics closed it on Sign
        user += ("\n\nThis proof was not searched for: the claim was stated as trivial, and Lean closed it by the first of `rfl`, "
                 "`trivial`, `assumption`, `decide` and `norm_num` that closes it. Say which computation that is.")
    computed = bool(certificate.get("decided") or certificate.get("trivial"))
    # no token limit of our own (R-109): read part by part; a breakdown cut at a fixed cap stops mid-sentence
    r = await llm.chat([{"role": "system", "content": CRITIC_COMPUTED if computed else CRITIC}, {"role": "user", "content": user}],
                       tag="critic", cache=False)
    text = (r.get("content") or "").strip()
    if not text:
        log(f"critic: no breakdown ({r.get('error')})")
        return None
    return await bus.append({"type": "breakdown", "id": new_id("b"), "claimId": claim["id"], "certificateId": certificate["id"],
                             "author": "critic", "text": text, "helpers": helpers, "model": r.get("model"), "seconds": r["seconds"]})


# ---- verifying an answer of the Genius before it is shown (R-56) ----

def written(answer: dict, found: dict | None = None) -> str:
    """The answer as the Critic reads it: what will be on the page and nothing of how it was produced. `found` (step number
    -> the Librarian's verified citation, or None when it looked and found nothing) is what the literature says of the
    remembered steps: the Critic then reads a step against the quoted statement and not against its own memory."""
    lines = [f"Question as the answer read it: {answer.get('restated')}", f"Outcome: {answer.get('outcome')}", f"Short answer: {answer.get('short')}", "", "Steps:"]
    for n, s in enumerate(answer.get("steps") or [], 1):
        hyp = f" [hypotheses: {'; '.join(s['hypotheses'])}]" if s.get("hypotheses") else ""
        src = f" [source as remembered: {s['source']}]" if s.get("source") else ""
        lit = ""
        if found is not None and n in found:
            c = found[n]
            # a passage whose sense a second reading disputed vouches for nothing: say that it was found and that it is
            # disputed, never quote it as if it settled the step (R-6 checks the words, not their sense)
            disputed = bool(c) and (c.get("sense") or {}).get("agreed") is False
            m = (c or {}).get("mathlib")                  # a Mathlib declaration, looked up in the pinned Mathlib
            lit = ((f" [a Mathlib name, {m['name']}, not checked: the pinned Mathlib's index is not on this machine]" if m.get("unchecked") else
                    f" [no declaration {m['name']} in the pinned Mathlib]" if m.get("missing") else
                    f" [in the pinned Mathlib: {m['name']} : {m.get('statement')}]") if m else
                   " [the Librarian looked for it and did not find it]" if not c else
                   f" [the Librarian found the publication: {reference.describe(c['reference']['given'], c['reference']['record'], c['reference']['elements'])}; "
                   "but no passage of it was read, so what it says is not known here]" if c.get("reference") else
                   f" [the Librarian found the entry filed under that name, {c.get('label')}, but a second reading takes it to say something else: "
                   f"{(c.get('sense') or {}).get('why') or 'no reason given'} — it vouches for nothing]" if disputed else
                   f" [the Librarian found it, verbatim, in {c.get('label')}: “{' '.join(str(c.get('passage') or '').split())}”]")      # whole
        kind = f"{s['kind']}, " if s.get("kind", "claim") != "claim" else ""
        # the hard steps: where the answer says the difficulty lies, read first
        hard = ", hard" + (f" ({s['hardBy']})" if s.get("hardBy") else "") if s.get("hard") else ""
        uses = f" [uses: {', '.join(s['uses'])}]" if s.get("uses") else ""
        lines.append(f"{n}. ({kind}{s['label']}{hard}) {s['text']}{hyp}{uses}{src}{lit}")
    if answer.get("claimFrom"):
        lines.append(f"The answer follows from: {', '.join(answer['claimFrom'])}")
    return "\n".join(lines)


async def refute_plan(llm, question: str, context: str, answer: dict, *, tools=None, page_calls: int = 8) -> tuple[dict, dict]:
    """The Critic's first move: can the answer be tested, and how. Returns (plan, the model call). With `tools` (the page
    tools) it may first pull the rows the answer leans on."""
    from agents.prompts import VERIFIER_REFUTE
    from agents.schemas import parse_refute
    user = f"The mathematician's question, as written on the page:\n{question}\n\n{context}\n\nThe written answer:\n{written(answer)}"
    r = await _chat_with_page(llm, VERIFIER_REFUTE, user, tools=tools, page_calls=page_calls, tag="verifier.refute")
    return parse_refute(r.get("content") or ""), r


async def verify(llm, question: str, context: str, answer: dict, *, test: dict | None = None, earlier: list[dict] | None = None,
                 found: dict | None = None, tools=None, page_calls: int = 8, plan: bool = False) -> tuple[dict | None, dict]:
    """One reading, in a fresh context. Returns (verdict or None when the reply cannot be read, the model call). A verdict
    grants nothing: the answer stays open whatever it says (R-55); objections are what it is for."""
    from agents.prompts import VERIFIER_PLAN, VERIFIER_STEPS
    from agents.schemas import parse_verdict
    user = f"The mathematician's question, as written on the page:\n{question}\n\n{context}\n\nThe written answer:\n{written(answer, found)}"
    if test:
        user += f"\n\nA program tested it: {test.get('text')}" + (f" ({test.get('notes')})" if test.get("notes") else "")
    if earlier:
        user += "\n\nObjections still open from earlier readings (list under `resolved` the ids of those the answer as it stands meets):\n" + \
                "\n".join(f"- {o['id']}" + (f" (step {o['step']})" if o.get("step") else "") + f": {o['text']}" for o in earlier)
    # `plan`: a proof plan of a claim, read as a plan
    r = await _chat_with_page(llm, VERIFIER_STEPS + ("\n\n" + VERIFIER_PLAN if plan else ""), user, tools=tools, page_calls=page_calls,
                              tag="verifier.steps")
    return parse_verdict(r.get("content") or ""), r


async def quick_check(llm, question: str, context: str, answer: dict) -> tuple[dict, dict]:
    """One quick reading of an answer given from memory, without reasoning. Only "agree" lets it be shown at once; anything else
    sends the question to the thorough stage. Returns (verdict, the model call)."""
    from agents.prompts import VERIFIER_QUICK
    from agents.schemas import parse_quick_verdict
    user = f"The mathematician's question, as written on the page:\n{question}\n\n{context}\n\nThe written answer:\n{written(answer)}"
    r = await llm.chat([{"role": "system", "content": VERIFIER_QUICK}, {"role": "user", "content": user}], reasoning={"enabled": False},
                       temperature=0.0, tag="verifier.quick", cache=False)
    return parse_quick_verdict(r.get("content") or ""), r


async def sense_check(llm, statement: str, passage: str, *, question: bool = False, restatement: bool = False,
                      named: bool = False, checked: dict | None = None) -> tuple[dict, dict]:
    """A second reading of what a verbatim passage says about a statement ("the sense of a passage"). R-6 guarantees
    the words are in the paper, not that they say what the claim says: a sentence about n/3 + c log log n can be read
    as answering a question about n/3 + c n. Returns ({"sense", "why"}, the model call); unreadable is "neither".

    `named`: the passage is the entry the index of named theorems files under the very name the statement gives itself,
    so the question is whether that theorem covers what is written, a specialisation and an algebraic rearrangement
    included (SENSE_CHECK_NAMED). It is the one reading that thinks: the plain one is told "when in doubt, neither",
    which is right for a paragraph of a paper and wrong for the canonical statement of the result being quoted.
    `checked`: what the Experimenter's program made of the two forms. It is evidence for this reading, never a verdict
    of its own: no program may grant a mark (invariant 1), and `known` still needs the Critic to agree here."""
    import re as _re

    from agents.prompts import SENSE_CHECK, SENSE_CHECK_NAMED
    from agents.schemas import extract_json_tex
    head = "The statement (a step of an answer with the name it gives its source, or a row)" if named else ("The question" if question else "The statement")
    user = f"{head} on the page:\n{statement}\n\nThe passage, verbatim from the paper:\n“{' '.join(passage.split())}”"
    if restatement:     # the statement is the Librarian's typeset version of this very passage, to stand under `known`
        user += ("\n\nThe statement is meant as a faithful restatement of the passage, typeset. Answer \"states\" only if it says exactly what the "
                 "passage says: the same objects, hypotheses, quantifiers, constants and bounds, nothing added and nothing dropped. A notation "
                 "defined elsewhere in the paper and left unexplained in the statement is \"neither\".")
    if checked and checked.get("verdict"):
        user += (f"\n\nThe Experimenter put both forms in the same variables and compared them by computer algebra. Its verdict: "
                 f"“{checked['verdict']}” — {checked.get('why') or 'no reason given'}. Weigh it as you would a colleague's "
                 f"calculation, and say what you conclude; the judgement is yours.")
    r = await llm.chat([{"role": "system", "content": SENSE_CHECK_NAMED if named else SENSE_CHECK}, {"role": "user", "content": user}],
                       reasoning=None if named else {"enabled": False},     # the named reading must do algebra; the plain one is a fast reading
                       # and room to do it in: at 500 tokens the whole cap went to thinking and the reply came back empty,
                       # which the client retries with reasoning off — the very reading we were trying not to make
                       temperature=0.0, tag="verifier.sense", cache=False)
    text = r.get("content") or ""
    d = extract_json_tex(text)
    if isinstance(d, dict) and d.get("sense") in ("states", "negates", "neither"):
        return {"sense": d["sense"], "why": str(d.get("why") or "")}, r
    m = _re.search(r'"sense"\s*:\s*"(states|negates|neither)"', text)
    return {"sense": m.group(1) if m else "neither", "why": "" if m else "the second reading could not be read"}, r


# ---- attacking a row on a tap ----

def _statement_block(claim: dict) -> str:
    """What the kernel would be asked about, when the row has a Lean statement: an attack on the formal statement finds what
    an attack on the prose cannot (natural-number subtraction, a hypothesis the read-back drops)."""
    st = ((claim.get("record") or {}).get("statement") or {})
    if not st.get("lean"):
        return ""
    signed = claim.get("signedStatementId") and claim.get("signedStatementId") == claim.get("statementId")
    return (f"\n\nIts Lean statement ({'signed by the mathematician' if signed else 'not signed'}):\n```lean\n{st['lean'].strip()}\n```"
            + (f"\nRead back: {st['readback']}" if st.get("readback") else "")
            + "\nAttack the prose and this statement both; say in the steps which one a finding is about.")


async def attack(bus: PageBus, llm, tools: dict, claim: dict, claims: list[dict], *, request_id: str | None = None,
                 budget: dict | None = None, log=print, progress=None, lead: str = "") -> dict:
    """A tap on "attack": the Critic tries to break the row as written and writes one `reply` of mode "attack" under it,
    always (R-49). It grants nothing and takes nothing away (invariant 1): a counterexample stands on the page only when a
    second program, in a fresh context, evaluated the statement at the witness and confirmed it (experimenter.recheck), and
    even then the row stays open until the kernel says otherwise; its witness, adopted and formalised, is how it gets there.
    `llm` is the Critic's model, of another family than the rest's (the page's `critic_model`). `lead`: a prover's
    argument that a hidden step is false (its reply in words), shown to the attacker as a lead and nothing more: the
    verdict is still a counterexample a second program confirms."""
    from agents import experimenter, genius
    from agents.context import page_context
    from agents.prompts import ATTACK, ATTACK_WITHDRAWN
    from agents.schemas import parse_attack
    from agents.tools import page_tools

    async def nop(_agent: str, _text: str, done: bool = False) -> None:
        return None
    progress = progress or nop
    budget = budget or {}
    spent = genius.Spent()
    tool_calls, page_calls = int(budget.get("tool_calls", 4)), int(budget.get("page_calls", 8))
    reply_id = new_id("rp")
    page = page_tools(bus, page=getattr(bus, "page", None))
    context = page_context(claim, claims, tools=True)
    whole = page_context(claim, claims)          # for the calls below without page tools to read past a cut (R-111)
    # a helper claim has no words: a lemma of a stuck search's plan, its Lean below is all there is
    item = (claim["prose"] or "(a helper lemma of a proof plan, with no words of its own: attack its Lean statement below)") + (f"\n(symbols on the page: {'; '.join(f'{k}: {v}' for k, v in claim['symbols'].items())})" if claim.get("symbols") else "")
    tools = {**tools, "asked": True, "context": f"{whole}\n\nThe item on the page: {item}"}
    registry = [t for t in genius.registry_for(tools, reply_id=reply_id, claim_id=claim["id"], bus=bus, progress=progress, log=log, page=page)
                if t.name == "experimenter.run" or not t.counted]
    messages = [{"role": "system", "content": ATTACK.format(tool_calls=tool_calls, page_tools=page_tools_block(page_calls))},
                {"role": "user", "content": f"The item under attack ({claim.get('kind') or 'claim'}):\n{item}{_statement_block(claim)}\n\n{context}"
                 + (f"\n\nA proof search on it ended with its prover's argument that it is false, in words; a lead to test, "
                    f"not a finding:\n{lead.strip()}" if lead.strip() else "")}]
    used: list[dict] = []
    gen = dict(tool_calls=tool_calls, page_calls=page_calls, used=used, log=log, parse=parse_attack)
    note, witness = None, None
    await progress("Critic", "attacking")
    draft, why = await genius._generate(llm, messages, registry, spent, tag="critic.attack", **gen)
    for turn in range(2):               # a counterexample is checked by a second program; one that fails goes back once
        if draft is None or draft["outcome"] != "counterexample":
            break
        if tools.get("sandbox") is None or tools.get("experimenter_llm") is None:
            witness = {"text": draft["witness"], "verdict": "not re-checked", "why": "no sandbox is configured"}
            break
        await progress("Experimenter", "a second program checks the Critic's counterexample")
        task = f"{whole}\n\nThe statement on the page: {item}{_statement_block(claim)}"
        kw = tools.get("experiment_kw", {})
        check_spent = {"usd": 0.0, "model": None}
        check = await experimenter.recheck(tools["experimenter_llm"], tools["sandbox"], task, draft["witness"], wall_s=float(kw.get("wall_s", 60)),
                                           spent=check_spent, log=log)
        spent.usd += check_spent["usd"]
        witness = {"text": draft["witness"], "verdict": check["verdict"], "why": check["why"]}
        await bus.append(experimenter.evidence_event(claim["id"], {
            "purpose": "refute", "status": "counterexample" if check["verdict"] == "confirmed" else "inconclusive",
            # the server's limit for an evidence text is 160 (a longer one is refused, and the attack fails): the witness
            # itself is kept whole in `counterexample` and the reply
            "text": (f"the Critic's counterexample {marked(draft['witness'], 70)}: {check['verdict']} by a second program")[:160],
            "counterexample": draft["witness"] if check["verdict"] == "confirmed" else None,
            "withdrawn": None if check["verdict"] == "confirmed" else draft["witness"],
            "rechecks": [{"counterexample": draft["witness"], **check}], "code": check.get("code"), "stdout": check.get("stdout"),
            "turns": check.get("turns"), "model": check_spent.get("model"), "cost": round(check_spent["usd"], 6)}, reply_id=reply_id))
        log(f"critic: attack on {claim['short']}: counterexample {draft['witness'][:80]!r}: {check['verdict']}")
        if check["verdict"] == "confirmed" or turn == 1 or check["verdict"] == "not re-checked":
            break
        messages += [{"role": "assistant", "content": json.dumps({k: draft[k] for k in ("restated", "outcome", "short", "witness", "steps", "further")}, ensure_ascii=False)},
                     {"role": "user", "content": ATTACK_WITHDRAWN.format(witness=marked(draft["witness"], 300), verdict=check["verdict"], why=check["why"] or "no reason given")}]
        await progress("Critic", "the counterexample was not confirmed · looking again")
        revised, why2 = await genius._generate(llm, messages, registry, spent, tag="critic.attack.revise", **gen)
        if revised is None:
            note = f"the second look failed ({why2})"
            break
        draft = revised
        if draft["outcome"] != "counterexample":
            break
    if draft is None:
        draft = {"restated": claim["prose"], "outcome": "unanswered", "short": f"No attack was written: {genius.no_answer(why)}.", "steps": [], "further": []}
        note = genius.no_answer(why)
    outcome = draft["outcome"]
    if outcome == "counterexample" and (witness or {}).get("verdict") != "confirmed":
        # the page never calls an unconfirmed witness a counterexample (as the Experimenter's): the steps stay to be read
        outcome = "unanswered"
        note = (f"the counterexample {draft['witness'][:120]} was {(witness or {}).get('verdict') or 'not re-checked'} by a second program"
                + (f": {(witness or {}).get('why')}" if (witness or {}).get("why") else ""))
    ev = {"type": "reply", "id": reply_id, "claimId": claim["id"], "author": "critic", "mode": "attack", "stage": "full",
          "restated": draft["restated"], "outcome": outcome, "short": draft["short"], "steps": draft["steps"], "further": draft["further"],
          "objections": [], "rounds": 1, "tools": used, "model": draft.get("model"), "criticModel": None,
          "seconds": round(spent.seconds, 1), "cost": round(spent.usd, 5),
          "ceilings": {"toolCalls": tool_calls},
          "spent": {"usd": round(spent.usd, 5), "seconds": round(spent.seconds, 1), "tokens": spent.tokens}}
    if witness:
        ev["witness"] = witness
    if note:
        ev["note"] = note[:200]
    if request_id:
        ev["requestId"] = request_id
    reply = await bus.append(ev)
    log(f"critic: attack on {claim['short']}: {outcome}, ${spent.usd:.4f}, {spent.seconds:.0f} s")
    return reply
