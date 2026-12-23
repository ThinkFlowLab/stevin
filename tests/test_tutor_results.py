"""The tutor's stated results (R-151 to R-153): every Theorem, Proposition, Lemma or Corollary the
tutor states is a claim row labelled derived, remembered or assumed and named in its heading, checked in code; a
remembered one is looked up by the Librarian before the reply is shown and the Critic is told what was found; a derived
one is proved by the workspace from the tutor's proof, the Critic's reading of its Lean in place of a signature."""

import asyncio
import json
import time
from pathlib import Path

import pytest

from agents import chair, critic, exercise, formaliser, librarian, search
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import marks, typed
from server.app import asked_row
from server.store import fold, validate

REF = {"authors": ["K. Ireland", "M. Rosen"], "title": "A Classical Introduction to Modern Number Theory", "year": 1990}
REPLY_PROOF = ("**Lemma 2.4** (c2). Let $m, n \\ge 1$ be coprime. If $m \\mid t$ and $n \\mid t$ then $mn \\mid t$.\n\n"
               "*Proof.* By Lemma 2.3 choose $r, s$ with $rm + sn = 1$; then $t = m(rt) + n(st)$ and $mn$ divides both terms. $\\blacksquare$\n\n"
               "*Example 2.6.* $m = 3$, $n = 5$.")


def page():
    return [{"type": "page", "id": "pg-2", "author": "server", "kind": "tutor", "subject": "the Chinese remainder theorem",
             "origin": {"page": "1"}},
            {"type": "say", "id": "say-2-0", "author": "w", "text": "Teach me the CRT.", "source": "button", "opens": "tutor"},
            {"type": "say", "id": "sy-1", "author": "w", "text": "go on", "source": "keyboard"}]


class Bus:
    """A tutor page as the server keeps it: the Chair's typed rows written as the server writes them (asked_row)."""
    page, board = "2", "t"

    def __init__(self, events=None, tutoring=True):
        evs = events if events is not None else page()
        if not tutoring:
            evs = [e for e in evs if e["type"] != "page"]
        self.log = [dict(e, seq=i + 1, ts=1000 + i, board="t", page="2") for i, e in enumerate(evs)]

    async def events(self): return list(self.log)
    async def state(self): return fold(self.log)
    async def state_of(self, p): return fold(self.log)
    async def pages(self): return ["1", "2"]
    async def notify(self, ev): pass

    def _put(self, ev):
        ev = dict(ev, seq=len(self.log) + 1, ts=int(time.time() * 1000), board="t", page="2")
        assert validate(ev) is None, (validate(ev), ev)
        self.log.append(ev)
        return ev

    async def append(self, ev):
        if ev["type"] == "text" and ev.get("via") == "chair-ask":
            ev = typed.materialise({**ev, "board": "t", "page": "2", "x": 10, "y": 300 + 60 * len(self.log), "size": 22, "colour": "graphite"})
            out = self._put(ev)
            self._put(asked_row(out, fold(self.log)))
            return out
        return self._put(ev)

    def of(self, t, **kw):
        return [e for e in self.log if e["type"] == t and all(e.get(k) == v for k, v in kw.items())]


def call(tool, **args):
    return {"tag": "chair", "match": "", "once": True, "reply": json.dumps({"tool": tool, "args": args})}


def answer(text):
    return {"tag": "chair", "match": "", "once": True, "reply": text}


def tools(bus, tutoring=True):
    return {t.name: t for t in chair.task_tools(bus, chair.Task(), "ch-x", chair.Ticker(Bus(), []), tutoring=tutoring)}


# ---- the row ----

def test_a_result_row_needs_its_label_and_a_remembered_one_its_reference():
    bus = Bus()
    write = tools(bus)["page.write"].handler
    assert "needs label" in asyncio.run(write({"kind": "claim", "text": "Bézout"}))
    assert "needs where it is found" in asyncio.run(write({"kind": "claim", "text": "Bézout", "label": "remembered"}))
    got = asyncio.run(write({"kind": "claim", "text": "For $m, n$ not both $0$ there are $r, s$ with $rm + sn = \\gcd(m, n)$.",
                             "label": "remembered", "source": "Ireland–Rosen, Ch. 1, Prop. 1.2.1", "ref": {**REF, "pages": 7}}))
    assert got.startswith("c1 written") and "Librarian" in got
    row = fold(bus.log)["claims"][-1]
    assert (row["label"], row["source"], row["publication"]["title"], row["publication"]["pages"]) == ("remembered", "Ireland–Rosen, Ch. 1, Prop. 1.2.1", REF["title"], "7")
    assert row["record"]["proposed"]["label"] == "remembered"
    assert row["smallPrint"] == "remembered by the tutor · not looked up"


def test_a_research_page_keeps_no_label_and_asks_for_none():
    bus = Bus(tutoring=False)
    assert asyncio.run(tools(bus, tutoring=False)["page.write"].handler({"kind": "claim", "text": "$1 + 1 = 2$"})) == "c1 written"
    text = next(e for e in bus.log if e["type"] == "text")
    assert "label" not in asked_row({**text, "label": "derived"}, fold(bus.log))     # copied on a tutor page only


@pytest.mark.parametrize("extra, why", [({"label": "recalled"}, "labelled one of"),
                                        ({"label": "remembered", "cites": "x" * 201}, "at most 200"),
                                        ({"label": "remembered", "publication": {"title": "X", "colour": "red"}}, "publication's parts")])
def test_the_result_fields_are_checked(extra, why):
    ev = {"type": "text", "id": "t-1", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "source": "x", "rowKind": "claim", **extra}
    assert why in (validate(ev) or "")


# ---- the heading names the row ----

def rows_state(*labels):
    bus = Bus()
    for i, lab in enumerate(labels):
        asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": f"result {i}", "label": lab,
                                                  **({"ref": REF} if lab == "remembered" else {})}))
    return fold(bus.log)


def test_each_heading_names_its_row():
    st = rows_state("derived", "remembered")
    text = ("**Proposition 2.2** (c1). Units are coprime residues.\n\n*Proof.* …\n\n**Lemma 2.3 (Bézout)** (c2). …\n\n"
            "**Theorem 2.5 (CRT).** The map is an isomorphism.\n\nBy Lemma 2.3 we are done.")
    named, unbound = chair.bound_results(text, st)
    assert [c["ref"] for c in named] == ["c1", "c2"] and unbound == ["Theorem 2.5 (CRT)"]
    assert chair.bound_results("A Theorem in prose is no heading.", st) == ([], [])


def test_a_result_in_parts_names_a_row_for_each_and_each_is_verified():
    """One simple result per row: a proposition in three parts is three rows, all named in its heading and each proved on
    its own, with the whole section under the heading as its proof."""
    bus = Bus()
    for i in range(3):
        asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": f"part {i}", "label": "derived"}))
    st = fold(bus.log)
    text = ("**Proposition 2.3** (c1, c2, c3). Let $f$ be differentiable at $a$. (a) (c1) Each partial derivative exists. "
            "(b) (c2) They are the columns of $Df(a)$. (c) (c3) The converse fails.\n\n*Proof.* (a) and (b) … (c) Take $xy/(x^2+y^2)$.\n\n"
            "**Example 2.4.** …")
    named, unbound = chair.bound_results(text, st)
    assert [c["ref"] for c in named] == ["c1", "c2", "c3"] and unbound == []
    for c in named:
        assert "Take $xy/(x^2+y^2)$" in chair.result_section(text, c["ref"])
    chair_id = st["claims"][0].get("chairId")
    assert asyncio.run(chair.verify_derived(bus, text, chair_id)) == ["c1", "c2", "c3"]


def test_the_tutor_is_told_one_simple_result_per_row():
    register = (Path(__file__).resolve().parent.parent / "agents" / "skills" / "tutor.md").read_text()
    assert "Each row holds one simple result" in register and "**Proposition 2.3** (c4, c5, c6)" in register


def test_the_proof_is_what_the_reply_says_under_the_heading():
    sec = chair.result_section(REPLY_PROOF, "c2")
    assert sec.startswith("**Lemma 2.4** (c2)") and "rm + sn = 1" in sec and "Example 2.6" not in sec
    assert chair.result_section(REPLY_PROOF, "c9") == ""


# ---- a turn ----

def found(verified=True, agreed=True, exists=True):
    async def remembered(bus, claim, step, *, tools, asked, reply_id=None, log=print):
        found.asked.append(asked)
        cite = {"type": "citation", "id": f"ci-{claim['id']}", "claimId": claim["id"], "author": "librarian", "paperId": "ir1990",
                "passage": "If a and b are integers, not both zero, there are integers r and s with ra + sb = (a, b).",
                "locator": {"page": 7}, "polarity": "states", "verified": verified, "authors": "Ireland, Rosen", "year": 1990,
                "sense": {"agreed": agreed}} if verified is not None else None
        ref = {"type": "reference", "id": f"rf-{claim['id']}", "claimId": claim["id"], "author": "librarian", "given": step["ref"],
               "record": {"service": "zbmath", "id": "Zbl 0712.11001", **REF} if exists else None, "exists": exists, "elements": {},
               "queries": [{"where": "zbmath mirror", "query": "x"}]}
        return cite, ref
    found.asked = []
    return remembered


def test_a_remembered_result_is_looked_up_before_the_critic_reads_and_is_known(monkeypatch):
    monkeypatch.setattr(librarian, "remembered", found())
    bus = Bus()
    llm = FakeLLM([call("page.write", kind="claim", text="Bézout's identity", label="remembered", source="Ireland–Rosen, Prop. 1.2.1", ref=REF),
                   answer("**Lemma 2.3 (Bézout)** (c1). For $m, n$ not both $0$ …")], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm, librarian_llm=FakeLLM([], Ledger())))
    seen = critic_llm.calls[0]["last"]
    assert "c1 (remembered; source given: Ireland–Rosen, Prop. 1.2.1)" in seen and "a verbatim passage, Ireland, Rosen 1990" in seen
    order = [e["type"] for e in bus.log]
    assert order.index("citation") < order.index("chair") and found.asked == [True]       # the message is the tap (R-150)
    row = fold(bus.log)["claims"][-1]
    assert row["marks"] == ["known"] and row["smallPrint"].startswith("remembered by the tutor, confirmed · Ireland, Rosen 1990")
    assert not bus.of("request")                                                         # nothing to prove


@pytest.mark.parametrize("verified, agreed, exists, says", [
    (None, None, True, "the reference exists (zbMATH Zbl 0712.11001), passage not checked"),
    (None, None, False, "the reference was not found"),
    (True, False, True, "the Critic reads its sense differently")])
def test_what_the_librarian_found_short_of_a_passage_is_said(monkeypatch, verified, agreed, exists, says):
    monkeypatch.setattr(librarian, "remembered", found(verified, agreed, exists))
    bus = Bus()
    llm = FakeLLM([call("page.write", kind="claim", text="Bézout's identity", label="remembered", ref=REF),
                   answer("**Lemma 2.3** (c1). …")], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm, librarian_llm=FakeLLM([], Ledger())))
    row = fold(bus.log)["claims"][-1]
    assert row["marks"] == ["open"] and says in row["smallPrint"], row["smallPrint"]


def test_an_unbound_heading_is_sent_back_once_then_said(monkeypatch):
    monkeypatch.setattr(librarian, "remembered", found())
    bus = Bus()
    llm = FakeLLM([answer("**Proposition 2.2.** Units are coprime residues."),
                   answer("**Proposition 2.2.** Units are coprime residues, still without a row.")], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm))
    assert "every result you state is a row: Proposition 2.2 names no row" in llm.calls[1]["last"]
    assert "Proposition 2.2: its heading names no row" in critic_llm.calls[0]["last"]
    reply = bus.of("chair")[-1]
    assert reply["text"].endswith("(Proposition 2.2 is not on the page: nothing checks it.)")


def test_a_derived_result_is_given_to_the_prover_after_the_reply(monkeypatch):
    bus = Bus()
    llm = FakeLLM([call("page.write", kind="claim", text="If coprime $m, n$ divide $t$ then $mn \\mid t$.", label="derived"),
                   answer(REPLY_PROOF.replace("(c2)", "(c1)"))], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm))
    (req,) = bus.of("request")
    order = [e["id"] for e in bus.log]
    assert req["verb"] == "verify" and req["by"] == "chair" and order.index(req["id"]) > order.index(bus.of("chair")[-1]["id"])
    row = fold(bus.log)["claims"][-1]
    assert row["smallPrint"] == "the tutor's result · to be proved · waiting for the agents"
    assert "after the reply is shown" in critic_llm.calls[0]["last"]
    assert not any(s.get("verb") == "verify" for s in bus.of("chair")[-1].get("started") or [])     # the Chair started nothing (R-104)


def test_a_result_the_revision_drops_is_offered_to_be_forgotten(monkeypatch):
    bus = Bus()
    llm = FakeLLM([call("page.write", kind="claim", text="Every unit is a square.", label="derived"),
                   answer("**Proposition 2.2** (c1). Every unit is a square."),
                   call("page.write", kind="claim", text="Every square of a unit is a unit.", label="derived"),
                   answer("**Proposition 2.2** (c2). Every square of a unit is a unit.")], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "Every unit is a square", "reply":
                           '{"verdict": "objects", "objections": [{"text": "false in Z/8Z", "severity": "fatal"}]}'},
                          {"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm))
    reply = bus.of("chair")[-1]
    assert reply["checked"]["revised"] is True and {"kind": "forget", "row": "c1", "id": "p1"} in reply["proposals"]
    assert [r["claimId"] for r in bus.of("request", verb="verify")] == [fold(bus.log)["claims"][-1]["id"]]


# ---- the mark of a derived result ----

def derived_page(*extra):
    bus = Bus()
    asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": "If coprime $m, n$ divide $t$ then $mn \\mid t$.", "label": "derived"}))
    cid = fold(bus.log)["claims"][-1]["id"]
    return [*bus.log, *({**e, "claimId": cid, "board": "t", "page": "2", "seq": 100 + i} for i, e in enumerate(extra))]


ST = {"type": "statement", "id": "st-1", "author": "formaliser", "name": "R", "theorem": "r", "lean": "theorem r : True := by sorry",
      "readback": "If …", "preambleDecls": 0}
READ = {"type": "check", "id": "ck-1", "author": "critic", "stage": "statement", "statementId": "st-1", "agree": True, "why": "the same"}
CERT = {"type": "certificate", "id": "ce-1", "statementId": "st-1", "author": "kernel", "accepted": True, "steps": [{"name": "comparator", "ok": True}],
        "axioms": ["propext"], "seconds": {"comparator": 3.0}, "env": {"toolchain": "leanprover/lean4:v4.34.1", "mathlib": "abc"}, "solution": "…"}
BREAK = {"type": "breakdown", "id": "b-1", "author": "critic", "certificateId": "ce-1", "text": "Bézout, then two divisibilities."}


SEARCH_STOPPED = {"type": "search", "id": "se-1", "author": "driver", "statementId": "st-1", "status": "stopped", "turn": 17,
                  "maxTurns": 40, "note": "forbidden axioms: ['sorryAx']"}


@pytest.mark.parametrize("extra, mark, says, suspect", [
    ([ST, READ, CERT, BREAK], ["proved"], "Critic agrees with self-signed tutor claim", False),
    ([ST, READ, CERT], ["proved"], "breakdown pending", False),
    ([ST, CERT, BREAK], ["open"], "the Critic reads it", False),                                  # no reading, no signature in its place
    ([ST, {**READ, "agree": False, "why": "it drops coprimality"}, CERT, BREAK], ["open"], "Critic rejects self-signed tutor claim.", True),
    ([ST, READ], ["open"], "Critic agrees with self-signed tutor claim · to be proved", False),
    ([ST, READ, SEARCH_STOPPED], ["open"], "Critic agrees with self-signed tutor claim · search stopped after 17 turns", True),
    ([ST, READ, {**SEARCH_STOPPED, "status": "running"}], ["open"], "proof search: turn 17 of 40", False),
])
def test_a_derived_result_is_proved_with_the_reading_in_place_of_a_signature(extra, mark, says, suspect):
    row = fold(derived_page(*extra))["claims"][-1]
    assert row["marks"] == mark and says in row["smallPrint"], row["smallPrint"]
    assert row.get("suspect", False) == suspect


def test_a_verify_that_ended_without_a_statement_carries_the_warning_sign():
    tap = {"type": "request", "id": "rq-v", "author": "server", "verb": "verify"}
    end = {"type": "progress", "id": "pg-v", "author": "driver", "agent": "Formaliser", "lane": "exercise",
           "text": "no Lean statement of the result compiled", "reason": "no Lean statement of the result compiled", "done": True}
    row = fold(derived_page(tap, end))["claims"][-1]
    assert row["smallPrint"] == "the tutor's result · no Lean statement of the result compiled" and row["suspect"]
    assert "suspect" not in fold(derived_page(tap))["claims"][-1]          # still at work: no warning yet


def test_only_a_tutor_s_derived_result_goes_without_a_signature():
    evs = derived_page(ST, READ, CERT, BREAK)
    for e in evs:
        if e["type"] == "claim" and e.get("label"):
            e["label"] = "assumed"
    assert fold(evs)["claims"][-1]["marks"] == ["open"]
    genius = {"proposedBy": "genius", "kind": "claim", "label": "derived"}
    assert marks.read_in_place(genius, {}) is None and not marks.worked(genius, "verify")
    assert marks.worked({"proposedBy": "chair", "kind": "claim", "label": "derived"}, "verify") and marks.lane_of("verify") == "exercise"


# ---- verify ----

def derived_with_reply():
    bus = Bus()
    asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": "If coprime $m, n$ divide $t$ then $mn \\mid t$.", "label": "derived"}))
    row = fold(bus.log)["claims"][-1]
    bus._put({"type": "chair", "id": "ch-x", "author": "chair", "role": "reply", "sayIds": ["sy-1"], "text": REPLY_PROOF.replace("(c2)", "(c1)")})
    return bus, row


def test_verify_states_reads_and_proves_along_the_path_of_prove_from_the_tutor_s_proof(monkeypatch):
    """After the Critic's reading, the result goes the way of any Prove (agents/driver.work_claim): the reading in place of
    the signature, the tutor's proof as the row's notes."""
    from agents import driver
    bus, row = derived_with_reply()
    seen = {}

    async def fake_formalise(bus_, llm, kernel, claim, claims, **kw):
        return await bus_.append({**ST, "claimId": claim["id"]})

    async def fake_work_claim(ctx, claim, *, verb, accepted=None, **kw):
        seen.update(verb=verb, accepted=accepted, claim=claim["id"], notes=driver.row_notes(ctx, claim, []))
        return "proved"
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr(driver, "work_claim", fake_work_claim)
    verifier = FakeLLM([{"tag": "critic.result-statement", "match": "", "reply": '{"agree": true, "why": "the same"}'}], Ledger())
    ctx = {"bus": bus, "llm_for": lambda role: verifier if role == "verifier" else FakeLLM([], Ledger()), "kernel": None,
           "log": lambda *a: None, "budgets": {}, "ledger": type("L", (), {"max_turns_per_claim": 4})()}
    assert asyncio.run(exercise.verify(ctx, row, request_id="rq-1")) == "proved"
    assert (seen["verb"], seen["accepted"], seen["claim"]) == ("prove", "st-1", row["id"])
    assert "The tutor's proof of this result" in seen["notes"] and "rm + sn = 1" in seen["notes"] and "Example 2.6" not in seen["notes"]
    assert verifier.calls[0]["tag"] == "critic.result-statement" and "the page will show the result `proved`" in verifier.calls[0]["last"]
    assert "tutor_proof" not in ctx, "the job's own context carries the proof, not the driver's"


def test_prove_takes_the_critic_s_reading_in_place_of_a_signature(monkeypatch):
    """work_claim with `accepted`: no signature is waited for; the retriever, the search with the tutor's proof in its notes,
    the refutation beside it and the breakdown run as for any Prove, and the row is `proved`. Without it, the unsigned
    statement waits for a signature."""
    from agents import driver, retriever
    bus, row = derived_with_reply()
    bus._put({**ST, "claimId": row["id"]})
    bus._put({**READ, "claimId": row["id"]})
    seen = {}

    async def none(*a, **kw):
        return None

    async def no_cands(*a, **kw):
        return []

    async def fake_search(bus_, llm, kernel, ledger, claim, statement, **kw):
        seen.update(notes=kw.get("notes"), statement=statement["id"])
        return await bus_.append({**CERT, "claimId": claim["id"]})

    async def refute_beside(ctx, claim, statement, run):
        seen["refutation"] = True
        return await run(None)

    async def fake_breakdown(bus_, llm, claim, statement, cert, **kw):
        return await bus_.append({**BREAK, "claimId": claim["id"]})

    async def usable(ctx, claims):
        return claims

    async def no_sheet(*a, **kw):
        return {}
    for mod, name, fn in ((retriever, "candidates", no_cands), (retriever, "by_goal", no_cands), (retriever, "close", none), (retriever, "close_by_deciding", none),
                          (search, "close_from_page", none), (driver.cas_route, "tried", lambda *a: True), (search, "search", fake_search), (critic, "breakdown", fake_breakdown),
                          (driver, "close_from_trees", none), (driver, "prove_or_refute", refute_beside),
                          (driver.portable, "usable", usable), (driver, "sheet_for", no_sheet),
                          (driver, "prover_briefing", lambda *a: None)):
        monkeypatch.setattr(mod, name, fn)

    class Ledger_:
        max_turns_per_claim = 40
    ctx = {"bus": bus, "kernel": None, "log": lambda *a: None, "llm_for": lambda role: None, "ledger": Ledger_(), "oracles": {},
           "budgets": {"formal": {}}}
    cur = fold(bus.log)["claims"][-1]
    assert asyncio.run(driver.work_claim(ctx, cur, verb="prove")) == "awaiting signature"
    proof = exercise.proof_block(exercise.tutor_proof(fold(bus.log), cur))
    job = {**ctx, "tutor_proof": {cur["id"]: proof}}
    assert asyncio.run(driver.work_claim(job, cur, verb="prove", accepted="st-1")) == "proved"
    assert seen["statement"] == "st-1" and seen["refutation"] and "rm + sn = 1" in seen["notes"]
    assert not any(e["type"] == "signature" for e in bus.log), "nothing is signed"
    assert fold(bus.log)["claims"][-1]["marks"] == ["proved"]


def test_verify_stops_at_a_refused_reading(monkeypatch):
    bus = Bus()
    asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": "If $m, n$ divide $t$ then $mn \\mid t$.", "label": "derived"}))
    row = fold(bus.log)["claims"][-1]

    async def fake_formalise(bus_, llm, kernel, claim, claims, **kw):
        return await bus_.append({**ST, "claimId": claim["id"]})

    async def no_search(*a, **kw):
        raise AssertionError("no proof search after a refused reading")
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr(search, "search", no_search)
    verifier = FakeLLM([{"tag": "critic.result-statement", "match": "", "reply": '{"agree": false, "why": "coprimality dropped"}'}], Ledger())
    ctx = {"bus": bus, "llm_for": lambda role: verifier if role == "verifier" else FakeLLM([], Ledger()), "kernel": None,
           "log": lambda *a: None, "budgets": {}, "ledger": type("L", (), {"max_turns_per_claim": 4})()}
    assert asyncio.run(exercise.verify(ctx, row)) == "statement refused"
    bus._put({"type": "progress", "id": "pg-end", "claimId": row["id"], "author": "driver", "agent": "Formaliser", "lane": "exercise",
              "text": "statement refused", "done": True})          # the driver ends the lane's note with the job
    row = fold(bus.log)["claims"][-1]
    assert row["smallPrint"] == "Critic rejects self-signed tutor claim." and row["suspect"]
    assert [k["why"] for k in row["record"]["checks"]] == ["coprimality dropped"]      # the reason, in the row's detail


# ---- a reply written again on the Critic's objection writes its corrected results, whatever the first attempt used ----

PARTS = ["$G$ is cyclic.", "$g^4 = e$ for every $g \\in G$.", "$G$ is abelian."]
PARTS_REPLY = ("**Proposition 2.2** (c{a}, c{b}, c{c}). Let $G$ be a group of order $4$. (a) (c{a}) $G$ is cyclic. "
               "(b) (c{b}) $g^4 = e$. (c) (c{c}) $G$ is abelian.\n\n*Proof.* By Lagrange …")


def corrected_turn(before: list[dict]):
    """A reply at pace "step" (the default plan) that writes the rows `before` (notes), then a result in three parts;
    the Critic objects fatally to part (a) and the reply written again writes it corrected, as row c4."""
    bus = Bus()
    llm = FakeLLM(before + [call("page.write", kind="claim", text=t, label="derived") for t in PARTS]
                  + [answer(PARTS_REPLY.format(a=1, b=2, c=3)),
                     call("page.write", kind="claim", text="$G$ is cyclic or the Klein four-group.", label="derived"),
                     answer(PARTS_REPLY.format(a=4, b=2, c=3).replace("$G$ is cyclic.", "$G$ is cyclic or Klein."))],
                  Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "(a) (c1) $G$ is cyclic.", "reply":
                           '{"verdict": "objects", "objections": [{"text": "the Klein four-group is not cyclic", "severity": "fatal"}]}'},
                          {"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm, budget={"task_writes": 6}))
    return bus, llm


def test_a_result_in_three_parts_is_corrected_at_pace_step():
    bus, llm = corrected_turn([])
    claims = [c for c in fold(bus.log)["claims"] if c.get("kind") == "claim"]
    assert [c["prose"] for c in claims][-1] == "$G$ is cyclic or the Klein four-group.", [c["prose"] for c in claims]
    assert len(claims) == 4
    assert not any("refused" in str(c.get("last")) for c in llm.calls)
    reply = bus.of("chair")[-1]
    assert reply["checked"]["revised"] is True and {"kind": "forget", "row": "c1", "id": "p1"} in reply["proposals"]


def test_a_result_is_corrected_when_the_reply_wrote_its_six_rows():
    notes = [call("page.write", kind="note", text=f"note {i}") for i in range(3)]
    bus, llm = corrected_turn(notes)
    assert [c["ref"] for c in fold(bus.log)["claims"] if c.get("kind") == "note"] == ["n1", "n2", "n3"]
    claims = [c for c in fold(bus.log)["claims"] if c.get("kind") == "claim"]
    assert len(claims) == 4 and claims[-1]["prose"] == "$G$ is cyclic or the Klein four-group.", [c["prose"] for c in claims]


def test_at_pace_step_no_more_corrected_results_than_a_reply_may_write():
    task = chair.Task()
    tl = {t.name: t for t in chair.task_tools(Bus(), task, "ch-x", chair.Ticker(Bus(), []), tutoring=True,
                                              step_limits=chair.STEP_LIMITS)}
    write = lambda i: asyncio.run(tl["page.write"].handler({"kind": "claim", "text": f"r{i}", "label": "derived"}))  # noqa: E731
    assert all(write(i).startswith(f"c{i + 1} written") for i in range(3))
    assert write(3).startswith("refused: one step per reply")
    task.correcting = True                  # written again on the Critic's objection: its own count, as many as a reply's
    assert all(write(i).startswith(f"c{i} written") for i in range(4, 7))
    assert write(7).startswith("refused: this reply has written 3 corrected results")


def five_wrong_then_right(**turn_kw):
    """A reply that states five results, to all of which the Critic objects fatally, written again with all five
    corrected; the corrected rows on the page and the refusals the model was given."""
    bus = Bus()
    if turn_kw.pop("section", False):       # a syllabus whose plan is a section a reply, then the learner's next message
        first = FakeLLM([call("page.syllabus", sections=["Units", "Squares"], plan={"pace": "section"}), answer("The syllabus.")], Ledger())
        asyncio.run(chair.turn(bus, first, [bus.log[2]], log=lambda *a: None))
        bus._put({"type": "say", "id": "sy-2", "author": "w", "text": "go on", "source": "keyboard"})
    n = range(1, 6)
    llm = FakeLLM([call("page.write", kind="claim", text=f"Wrong result {i}.", label="derived", section=1) for i in n]
                  + [answer(" ".join(f"**Lemma {i}** (c{i}). Wrong result {i}." for i in n))]
                  + [call("page.write", kind="claim", text=f"Right result {i}.", label="derived", section=1) for i in n]
                  + [answer(" ".join(f"**Lemma {i}** (c{5 + i}). Right result {i}." for i in n))], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "Wrong result", "reply":
                           '{"verdict": "objects", "objections": [{"text": "all five are false", "severity": "fatal"}]}'},
                          {"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None, critic_llm=critic_llm, **turn_kw))
    right = [c["prose"] for c in fold(bus.log)["claims"] if "Right" in (c.get("prose") or "")]
    return right, [c for c in llm.calls if "refused" in str(c.get("last"))]


def test_a_round_of_fix_corrects_every_result_the_critic_objects_to():
    """A Fix has no count of rows (R-265), and a reply of it written again on the Critic's objection has none either."""
    right, refused = five_wrong_then_right(fix={"id": "fx-1", "round": 1})
    assert len(right) == 5 and not refused


def test_at_pace_section_the_corrected_results_count_among_the_sections_rows():
    right, refused = five_wrong_then_right(section=True, budget={"task_writes": 6, "section_task_writes": 20})
    assert len(right) == 5 and not refused
