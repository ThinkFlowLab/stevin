"""Lemma retriever: Mathlib declarations for a claim, and a claim that already is in Mathlib closed through the kernel.

The Lemma retriever: a search over the pinned Mathlib index that returns only lemmas that exist (marks: none). It
runs only inside a job the mathematician started (formalise, prove, a signature): nothing unasked. Three uses:

1. Before formalising, `candidates` go into the Formaliser's prompt, so that a notion is named as Mathlib names it and
   not from memory, and onto the page as a `lemmas` event ("In Mathlib: …" on the read-back). This sets no mark.
2. After the signature, `close` tries the signed statement against the candidates and `exact?` in ONE compile turn. Only
   Lean's own "Try this: exact …" counts as closed; the explicit `exact …` file is then compiled and sent to the certificate
   check exactly as the proof search does. The mark comes from the certificate, never from here (invariant 1).
3. Otherwise the candidates go to the proof search as lemmas that exist.

What the statement is called is asked of the Librarian's model once ("Mean Value Theorem"): a claim in symbols shares no
word with `exists_deriv_eq_slope`, and Mathlib's own lists map the everyday name to the declaration. The model only names;
every candidate is a row of the index of the pinned Mathlib (kernel/mathlib_index.py), so it exists at this revision.
"""

from __future__ import annotations

import hashlib
import re
import time

from agents.views import marked
from agents.bus import PageBus, new_id
from agents.faults import fault
from agents.schemas import forbidden_tokens
from agents import lean_read, tentative
from agents.search import PERMITTED, is_compiled, proved_by, theorem_parts
from corpus import names
from kernel import mathlib_index as mi
from search import client as services

MAX_CANDIDATES = 12
CLOSE_WITH = 5                      # how many candidates the closing turn tries by name before `exact?`
CLOSE_TIMEOUT_S = 120               # a cold start is 70 s; `exact?` on a goal it cannot close takes about 30 s
# The deciding attempt: tactics that settle a statement by computation or arithmetic, without a lemma to credit. Each is
# `(t; done)`, so that one that only makes progress does not count; in this order, the cheap and the readable first.
DECIDING = ("decide", "decide +kernel", "omega", "norm_num")
DECIDE_TIMEOUT_S = 90
_TRY = re.compile(r"Try this:\s*(?:\[[a-z]+\]\s*)?(.+)", re.S)


async def _nop(_agent: str, _text: str, done: bool = False) -> None:
    return None


def _candidate(d: dict, source: str) -> dict:
    return {"decl": d["name"], "statement": d.get("statement") or "", "doc": d.get("doc") or "", "module": d.get("module"), "source": source}


# English filler and words every declaration has: "Prove that $T$ is unique." searched by `prove`, `that`, `unique`
# gives Polynomial.existsUnique_…, and LaTeX commands are not words (`\vec`: BitVec).
STOP = set("""a an and are as at be by can for from given has have if in into is it its let of on or prove proves show shows
that the then there this to we what when where which with without find compute determine suppose assume every all any each
some such unique uniquely exists exist holds hold true false function functions theorem lemma claim statement number numbers
set sets value values""".split())


class Found(list):
    """The candidates, and the notions they were searched by (`prompt_block` names them when none was found)."""
    notions: list[str] = []


def plain_words(text: str) -> str:
    """The words of a claim fit for a word search: LaTeX commands, braces, scripts and dollars taken out, filler dropped."""
    t = re.sub(r"\\[A-Za-z]+", " ", text or "")
    t = re.sub(r"[{}$^_\\]", " ", t)
    return " ".join(w for w in re.findall(r"[^\W\d_]{3,}", t, re.UNICODE) if w.lower() not in STOP)


def _keys(phrases: list[str]) -> set[str]:
    return {w.lower()[:7] for p in phrases for w in re.findall(r"[^\W\d_]{4,}", p, re.UNICODE) if w.lower() not in STOP}


def relevant(c: dict, keys: set[str]) -> bool:
    """Whether a candidate matches a notion or a name: one of their words (its first seven letters) in the declaration's
    name, statement or docstring."""
    text = " ".join((mi.name_words(c["decl"]), c.get("statement") or "", c.get("doc") or "")).lower()
    return any(k in text for k in keys)


def query_text(claim: dict, statement: dict | None = None, record: dict | None = None) -> str:
    """What the row is searched by: its prose; for a helper claim, which has none, its read-back, else its
    Lean. Empty prose sent to LeanSearch is refused, and the refusal would read as the search services being down."""
    if (claim.get("prose") or "").strip():
        return claim["prose"]
    st = statement or (record or claim.get("record") or {}).get("statement") or {}
    return (st.get("readback") or "").strip() or (st.get("lean") or claim.get("lean") or "").strip()


async def candidates(bus: PageBus, llm, claim: dict, *, statement: dict | None = None, record: dict | None = None, log=print) -> list[dict]:
    """Declarations of the pinned Mathlib that may state the claim or help to prove it, best first, recorded as a `lemmas`
    event. Empty, and nothing recorded, where the index was never built."""
    if not mi.available():
        log("retriever: no Mathlib index on this machine (./stevinctl retriever build)")
        return []
    words = query_text(claim, statement, record)
    if not words:
        log("retriever: the row has no words, no read-back and no Lean to search by")
        return []
    claim = {**claim, "prose": words}
    found: dict[str, dict] = {}

    def add(rows: list[dict], source: str) -> None:
        for d in rows:
            if d["name"] not in found and len(found) < MAX_CANDIDATES:
                found[d["name"]] = _candidate(d, source)
    # 1. a row from the literature brings what Mathlib's lists say its entry is called in Lean
    for c in (record or {}).get("citations") or []:
        entry = names.load_entry(c["paperId"]) if str(c.get("paperId", "")).startswith(names.PREFIXES) else None
        add([d for n in (entry or {}).get("mathlib", []) if (d := mi.get(n))], "named")
    # 2. what the statement is called and the notions it involves, asked once with the page's definitions;
    #    Mathlib's own lists, then the index by that name
    from agents import librarian
    definitions = await page_definitions(bus)
    called, notions = await librarian.names_and_notions(llm, claim, definitions=definitions, log=log) if llm is not None else ([], [])
    for n in called:
        add(mi.by_title(n), "named")
    # 3. LeanSearch, by the claim's own English: the lemma nobody names and whose docstring says it otherwise.
    #    Every name it returns is checked against the index of the pinned Mathlib; an answer about another revision is refused.
    #    First by what the statement is called, where the service lifts a declaration whose English title is the query (live: by
    #    the statement alone the mean value theorem came eighth, behind Darboux's theorem in four variants; by its name, first).
    #    What it answers to a name is kept as it ranked it, without the word filter below: Mathlib's names often share no
    #    word with the everyday one (Pascal's identity is `Nat.choose_succ_succ`). To a notion or the prose it answers
    #    with lemmas about something else as well, so those stay filtered. The public service is sent words only, never
    #    formulas: a query with none is refused before it leaves, which is not the service being down.
    unavailable, by_name = None, set()
    for query, keep, named in ([(n, 2, True) for n in called[:2]] + [(n, 2, False) for n in notions[:4]]
                               + [(plain_words(claim["prose"]) or claim["prose"], 6, False)]):
        ans = await services.leansearch(query, expect_rev=mi.status().get("rev"), k=8)
        if ans.get("hits") is None:
            if ans.get("asked") == "":                # nothing in it may leave: this query only, the service is not down
                continue
            if "configured" not in str(ans.get("error")):
                unavailable = ans.get("error")
            break                                   # down or not configured: not asked again within this job
        hits = [d for h in ans["hits"] if (d := mi.get(str(h.get("name") or ""))) and d["kind"] in ("theorem", "lemma")][:keep]
        if named:
            by_name.update(d["name"] for d in hits)
        add(hits, "leansearch")
    for n in called + notions:
        add(mi.search(n, k=4), "index")
    # 4. the notions the Formaliser's audit names, where a statement exists; 5. the claim's own words
    for a in (statement or {}).get("audit") or []:
        d = mi.get(str(a.get("notion") or "")) if isinstance(a, dict) else None
        add([d] if d and d["kind"] in ("theorem", "lemma") else [], "audit")
    add(mi.search(plain_words(claim["prose"]), k=6), "index")
    # 6. Loogle, where a statement exists: the lemmas that mention every Mathlib notion of its audit. A full pattern
    #    may go there, it is ours; an answer about another revision is refused, and every name is checked against the index.
    audited = [a.get("notion") for a in (statement or {}).get("audit") or [] if isinstance(a, dict) and mi.exists(str(a.get("notion") or ""))]
    if audited and len(found) < MAX_CANDIDATES:
        ans = await services.loogle(", ".join(audited[:4]), expect_rev=mi.status().get("rev"))
        if ans.get("hits") is None and "configured" not in str(ans.get("error")):
            unavailable = unavailable or ans.get("error")
        add([d for h in ans.get("hits") or [] if (d := mi.get(str(h.get("name") or ""))) and d["kind"] in ("theorem", "lemma")][:6], "loogle")
    if unavailable:
        log(f"retriever: {unavailable}; working from this machine alone")
        fault("Lemma retriever (search services)", str(unavailable), kind="degraded")
    # a word search's or LeanSearch's candidate must match a notion or a name to be shown: the rest is noise. LeanSearch's
    # answer to a name is the exception (above)
    keys = _keys(called + notions)
    cands = Found(c for c in found.values() if c["source"] not in ("index", "leansearch") or c["decl"] in by_name
                  or not keys or relevant(c, keys))
    cands.notions = notions
    if cands:
        await bus.append({"type": "lemmas", "id": new_id("lm"), "claimId": claim["id"], "author": "retriever", "statementId": (statement or {}).get("id"),
                          "query": ("; ".join(called + notions) or claim["prose"])[:200], "candidates": cands,
                          **({"notions": notions} if notions else {}), **({"note": unavailable[:200]} if unavailable else {})})
    log(f"retriever: {claim['short']}: {', '.join(c['decl'] for c in cands[:5]) or 'nothing'}" + (f" (+{len(cands) - 5})" if len(cands) > 5 else ""))
    return cands


async def page_definitions(bus) -> str:
    """The page's definitions, each whole, for the name call: what a claim's symbols stand for. The call has no page
    tools, so nothing is cut (R-111)."""
    try:
        claims = (await bus.state()).get("claims") or []
    except Exception:  # noqa: BLE001  (no page to read: the call goes without)
        return ""
    return "\n".join(f"{c.get('ref') or ''} {c.get('prose') or ''}".strip() for c in claims if c.get("kind") == "definition")


def prompt_block(cands: list[dict], *, purpose: str) -> str:
    """The candidates as the Formaliser or the prover reads them."""
    if not cands:
        notions = getattr(cands, "notions", None)
        return (f"No Mathlib candidates were found for: {', '.join(notions)}. That is not evidence that Mathlib lacks them: "
                "search for them yourself before saying so." if notions and purpose == "formalise" else "")
    head = {"formalise": "Declarations of the pinned Mathlib that may state this claim or a notion of it (they exist; their hypotheses may stand in a "
                         "`variable` line and are then not shown). Use them to name notions as Mathlib names them. Do NOT bend the claim to fit one: "
                         "state what the page says.",
            "prove": "Lemmas of the pinned Mathlib that may help (they exist at this revision; check their hypotheses with the compiler):"}[purpose]
    # whole: the prover reads these in compile turns without tools
    return head + "\n" + "\n".join(f"- `{c['decl']}`: {c['statement']}" + (f"   -- {c['doc']}" if c.get("doc") else "") for c in cands[:8])


# ---- the signed statement's goal as a Loogle pattern ----
GOAL_FIRST = 8                      # so few lemmas conclude exactly this that they go to the front of the closing turn; more are only appended
_PP = "set_option pp.fieldNotation false\nset_option pp.numericTypes true\n"      # not pp.coercions false: it prints 2 as `OfNat.ofNat (nat_lit 2)`; Loogle reads `↑?n`


def goal_source(statement: dict) -> str | None:
    """The file of the goal turn: the frozen statement, its hypotheses introduced, and Lean printing what is left to prove.
    Printed so that it reads as a term again once names are holes: `Finset.card s` and not `s.card`, `(2 : ℝ)` and not `2`."""
    try:
        before, header, _ = theorem_parts(statement["lean"], statement["theorem"])
    except ValueError:
        return None
    return f"{before}{_PP}{header}\n  intros\n  trace_state\n  sorry\n"


def goal_pattern(messages: list[dict]) -> str | None:
    """Lean's printed goal as a Loogle query: `⊢ conclusion`, every local name a hole (`?a`). Loogle knows no `a`
    ("Unknown identifier"); with holes, `∃ c ∈ Set.Ioo ?a ?b, deriv ?f c = (?f ?b - ?f ?a) / (?b - ?a)` found the mean
    value theorem and nothing else. The same name is the same hole, which is what makes the pattern say something."""
    text = next((m.get("text") or "" for m in messages if m.get("severity") in ("information", "info") and "⊢" in (m.get("text") or "")), "")
    if not text or text.count("\n⊢") + text.startswith("⊢") != 1:          # no goal, or several: nothing to ask
        return None
    hyps, goal = text.split("⊢", 1)
    names: list[str] = []
    for line in hyps.splitlines():
        if line and not line[0].isspace() and " : " in line:              # `a b : ℝ`; a continuation line of a long type is indented
            names += line.split(" : ", 1)[0].split()
    goal = " ".join(goal.split())
    holes: dict[str, str] = {}
    for n in sorted(set(names), key=len, reverse=True):
        hole = "?" + (re.sub(r"[^A-Za-z0-9_]", "", n.replace("✝", "")) or "h")
        while hole in holes.values():
            hole += "'"
        holes[n] = hole
    for n, hole in holes.items():
        goal = re.sub(rf"(?<![\w.'?✝]){re.escape(n)}(?![\w'✝])", hole, goal)
    return f"⊢ {goal}"[:1500] if re.search(r"(?<![?\w.'])[^\W\d_]\w*", goal) else None      # nothing but holes and symbols says nothing


async def by_goal(bus: PageBus, kernel, claim: dict, statement: dict, cands: list[dict], *, progress=_nop, log=print) -> list[dict]:
    """After the signature: the lemmas of Mathlib whose conclusion is the signed statement's, asked of Loogle with
    the goal as Lean prints it (one short compile turn, about six seconds). The candidates with those merged in: in front
    when they are few, since nothing says more about a lemma than that it concludes exactly this. Nothing here sets a mark;
    the closing turn and the certificate check decide. Box down, no goal, a pattern Loogle cannot read: the candidates as given.
    What it can find: Loogle returns lemmas that are instances of the pattern, so a signed statement that is a theorem in its
    textbook form is found at once (live: the mean value theorem, one hit), while a goal that is an instance of a more general
    lemma (`(n + 1)^2 = …` under `add_sq`) is not; that direction is `exact?`'s, which stays in the closing turn."""
    if not services.config("loogle").get("url"):
        return cands
    await lean_read.outlines(kernel, [statement["lean"]])
    if (source := goal_source(statement)) is None:
        return cands
    await progress("Lemma retriever", "reading the goal of the signed statement · one short compile turn")
    c = await kernel.compile(source, [statement["theorem"]])
    pattern = goal_pattern(c.get("messages") or [])
    if not pattern:
        log(f"retriever: {claim['short']}: no goal to ask Loogle about")
        return cands
    ans = await services.loogle(pattern, expect_rev=mi.status().get("rev"))
    hits = [_candidate(d, "goal") for h in ans.get("hits") or [] if (d := mi.get(str(h.get("name") or ""))) and d["kind"] in ("theorem", "lemma")]
    count = int(ans.get("count") or len(hits))
    log(f"retriever: {claim['short']}: Loogle on {pattern[:120]}: " + (str(ans.get("error"))[:120] if ans.get("hits") is None else f"{count} lemma{'' if count == 1 else 's'} conclude{'s' if count == 1 else ''} this"))
    if not hits:
        return cands
    new = [h for h in hits if h["decl"] not in {k["decl"] for k in cands}]
    front = count <= GOAL_FIRST
    merged = ([*hits[:GOAL_FIRST], *[k for k in cands if k["decl"] not in {h["decl"] for h in hits[:GOAL_FIRST]}]] if front else [*cands, *new[:4]])[:MAX_CANDIDATES]
    await bus.append({"type": "lemmas", "id": new_id("lm"), "claimId": claim["id"], "author": "retriever", "statementId": statement["id"],
                      "query": pattern[:200], "candidates": merged, "note": f"{count} lemma{'s' if count != 1 else ''} of Mathlib conclude{'' if count != 1 else 's'} what the signed statement concludes"})
    return merged


def closing_source(statement: dict, cands: list[dict]) -> str | None:
    """The one file of the closing turn: the frozen header, then each candidate by name, then `exact?`. No `simpa`: live,
    `simpa using <wrong lemma>` closed a goal by simp alone, and the row would have credited a lemma that was not used."""
    try:
        before, header, _ = theorem_parts(statement["lean"], statement["theorem"])
    except ValueError:
        return None
    named = [c["decl"] for c in cands[:CLOSE_WITH] if mi.DECL_NAME.match(c["decl"]) and mi.exists(c["decl"])]
    # `exact D` alone cannot fill a lemma's explicit hypotheses (live: `intermediate_value_Icc` wants `hab hf`, and it was `exact?`
    # that found them, 31 s later); `apply D <;> assumption` takes them from the context and can only succeed through D.
    tries = " | ".join([t for d in named for t in (f"exact {d}", f"(apply {d} <;> assumption)")] + ["exact?"])
    return f"{before}{header}\n  show_term (first | {tries})\n"


def suggestion(messages: list[dict]) -> str | None:
    """Lean's own "Try this: exact …" out of a compile's messages: the only thing that counts as closed."""
    for m in messages:
        if m.get("severity") in ("information", "info") and "Try this:" in (m.get("text") or ""):
            got = _TRY.search(m["text"])
            tactic = " ".join(got.group(1).split()) if got else ""
            if tactic.startswith("exact ") and not forbidden_tokens(tactic):
                return tactic
    return None


def closed_by(tactic: str) -> str | None:
    """The Mathlib declaration an `exact …` rests on: the first name in it that the index knows."""
    for word in re.findall(r"[A-Za-z_][\w.'!?]*", tactic[len("exact "):]):
        if mi.exists(word):
            return word
    return None


async def close(bus: PageBus, kernel, claim: dict, statement: dict, cands: list[dict], *, progress=_nop, log=print,
                later=None) -> dict | None:
    """The signed statement against Mathlib, once per statement: the accepted certificate, or None. Every attempt is recorded
    on a `lemmas` event (`closing`), so a later tap does not try again. `later` (the driver's `certify_later`): the
    file Mathlib's term closes is proved, dashed, at once, and this is its compiled event; its certificate comes in
    the background (R-272)."""
    await lean_read.outlines(kernel, [statement["lean"]], log=log)
    source = closing_source(statement, cands)
    if source is None or forbidden_tokens(source):
        return None
    t0 = time.monotonic()
    await progress("Lemma retriever", "is this already in Mathlib? · one compile turn, up to two minutes")
    c = await kernel.compile(source, [statement["theorem"]], timeout_s=CLOSE_TIMEOUT_S)
    tactic = suggestion(c.get("messages") or []) if c.get("ok") else None
    cert, decl, note = None, None, "not closed by a Mathlib declaration"
    if tactic:
        decl = closed_by(tactic)
        before, header, _ = theorem_parts(statement["lean"], statement["theorem"])
        proof = f"{before}{header}\n  {tactic}\n"         # the explicit term: readable, and no search in the certified file
        again = await kernel.compile(proof, [statement["theorem"]])
        axioms = set((again.get("axioms") or {}).get(statement["theorem"], []))
        if again.get("ok") and axioms <= PERMITTED and not forbidden_tokens(proof):
            await progress("Lemma retriever", f"Mathlib has it: {decl or tactic[:60]} · certificate check"
                           + (" in the background" if later is not None else " (about a minute)"))
            cert = await tentative.certified(
                later, bus, claim, statement, solution=proof, axioms=axioms,
                inline=lambda: kernel.certify(statement["name"], proof, [statement["theorem"]], challenge=statement.get("lean")),
                check=lambda background: kernel.certify(statement["name"], proof, [statement["theorem"]],
                                                        challenge=statement.get("lean"), background=background),
                extra={"retriever": True, "decl": decl}, note=f"closed by {decl or 'a term of Mathlib'}", log=log)
            note = (f"closed by {decl or 'a term of Mathlib'}" + (", certificate pending" if is_compiled(cert) else "")
                    if proved_by(cert) else "Mathlib's term compiled, but the certificate check refused it")
        else:
            note = "Lean's suggestion did not compile by itself"
    closed = proved_by(cert)
    await bus.append({"type": "lemmas", "id": new_id("lm"), "claimId": claim["id"], "author": "retriever", "statementId": statement["id"],
                      "query": "closing attempt", "candidates": cands[:MAX_CANDIDATES],
                      "closing": {"closed": closed, "decl": decl if closed else None, "seconds": round(time.monotonic() - t0, 1), "note": note}})
    log(f"retriever: {claim['short']}: {note} ({time.monotonic() - t0:.0f} s)")
    return cert if closed else None


def deciding_source(lean: str, theorem: str, tactics: tuple[str, ...] = DECIDING) -> str | None:
    """The frozen statement proved by the first of `tactics` that closes it; None when its theorem cannot be found."""
    try:
        before, header, after = theorem_parts(lean, theorem)
    except ValueError:
        return None
    tac = tactics[0] if len(tactics) == 1 else "first | " + " | ".join(f"({t}; done)" for t in tactics)
    return f"{before}{header}\n  {tac}\n{after.lstrip(chr(10))}"     # what follows it (a namespace's `end`) kept


async def decides(kernel, lean: str, theorem: str, *, log=print) -> tuple[str, str, list[str]] | None:
    """(the tactic, the file it proves the statement in, the axioms it rests on) when a deciding tactic closes the frozen statement as stated, by
    the compiler's word: no error, the theorem declared, only the permitted axioms; else None. One compile under
    DECIDE_TIMEOUT_S with every tactic in one `first`; only when that closes it, one compile a tactic, in order, to
    name the one that does (a file that says `decide` is read, a `first | …` is not)."""
    await lean_read.outlines(kernel, [lean], log=log)
    source = deciding_source(lean, theorem)
    if source is None or forbidden_tokens(source):
        return None

    def proved(c: dict) -> list[str] | None:
        errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
        axioms = (c.get("axioms") or {}).get(theorem)
        return sorted(axioms) if c.get("ok") and not errors and axioms is not None and set(axioms) <= PERMITTED else None

    together = proved(await kernel.compile(source, [theorem], timeout_s=DECIDE_TIMEOUT_S))
    if together is None:
        return None
    for t in DECIDING:
        one = deciding_source(lean, theorem, (t,))
        if (axioms := proved(await kernel.compile(one, [theorem], timeout_s=DECIDE_TIMEOUT_S))) is not None:
            return t, one, axioms
    return "first", source, together        # only together (a tactic's time limit): the file that compiled


async def close_by_deciding(bus: PageBus, kernel, claim: dict, statement: dict, cands: list[dict] = (), *, progress=_nop, log=print) -> dict | None:
    """The signed statement decided as stated (`DECIDING`), once per statement after the closing attempt: the accepted
    certificate, or None. The attempt is recorded on a `lemmas` event (`closing`) beside the closing attempt's, with the
    same candidates (the page shows the newest event's)."""
    t0 = time.monotonic()
    await progress("Lemma retriever", "does it decide by computation? · one compile turn, up to a minute and a half")
    got = await decides(kernel, statement["lean"], statement["theorem"], log=log)
    cert, note = None, "not decided by " + ", ".join(f"`{t}`" for t in DECIDING)
    tactic = got[0] if got else None
    if got:
        _, proof, axioms = got
        await progress("Lemma retriever", f"decided by `{tactic}` · certificate check (about a minute)")
        res = await kernel.certify(statement["name"], proof, [statement["theorem"]], challenge=statement.get("lean"))
        cert = await bus.append({"type": "certificate", "id": new_id("ce"), "claimId": claim["id"], "statementId": statement["id"], "author": "kernel",
                                 "accepted": bool(res.get("accepted")), "steps": res.get("steps", []), "seconds": res.get("seconds", {}),
                                 "axioms": axioms, "sandbox": res.get("sandbox"), "solution": proof,
                                 "solutionSha": hashlib.sha256(proof.encode()).hexdigest()[:16], "turns": 0, "decided": tactic,
                                 "machine": res.get("machine"), "env": res.get("env"), "log": (res.get("log") or "")[-3000:]})
        note = f"decided by `{tactic}`" if cert["accepted"] else f"`{tactic}` compiled, but the certificate check refused it"
    closed = bool(cert and cert.get("accepted"))
    await bus.append({"type": "lemmas", "id": new_id("lm"), "claimId": claim["id"], "author": "retriever", "statementId": statement["id"],
                      "query": "deciding attempt", "candidates": list(cands)[:MAX_CANDIDATES],
                      "closing": {"closed": closed, "decided": tactic if closed else None, "seconds": round(time.monotonic() - t0, 1), "note": note}})
    log(f"retriever: {claim['short']}: {note} ({time.monotonic() - t0:.0f} s)")
    return cert if closed else None


def tried(record: dict | None, statement_id: str) -> bool:
    return any(c.get("statementId") == statement_id for c in ((record or {}).get("lemmas") or {}).get("closings") or [])
