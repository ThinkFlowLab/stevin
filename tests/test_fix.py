"""Fix on a tutor page (R-265): the problems the fold finds, the bar's state, the server's refusals of the tap, the
forgets the server writes for a round of the Chair, the driver's next step, the round's goal, and the Chair's verify."""
import asyncio

import pytest

from agents import chair, fix as fix_round
from server import fix as page_fix
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver
from test_tutor_results import READ, SEARCH_STOPPED, ST, derived_page, tools, Bus

REFUSED = {**READ, "agree": False, "why": "the domain is U, not ℝⁿ"}


def tutor(*extra):
    return derived_page(*extra)          # a tutor page: its `page` event first


def research(*extra):
    return [e for e in derived_page(*extra) if e["type"] != "page"]


def ref_of(evs):
    return fold(evs)["claims"][-1]["ref"]


# ---- the fold ----

def test_a_research_page_has_no_fix():
    assert "fix" not in fold(research(ST, REFUSED))


@pytest.mark.parametrize("extra, problem", [
    ([ST, REFUSED], True),                         # the Critic refused its statement
    ([ST, READ, SEARCH_STOPPED], True),            # its proof did not close
    ([ST, READ], False),                           # agreed, to be proved: nothing wrong yet
])
def test_a_row_with_the_warning_sign_is_a_problem(extra, problem):
    f = fold(tutor(*extra))["fix"]
    assert bool(f["problems"]["rows"]) is problem and f["active"] is None and f["rounds"] == 0 and f["maxRounds"] == page_fix.ROUNDS
    if problem:
        assert f["problems"]["rows"][0]["ref"] == ref_of(tutor(*extra))


def test_the_models_changed_since_the_problem():
    evs = tutor(ST, REFUSED)
    assert fold(evs)["fix"]["modelsChanged"] is False
    setting = {"type": "setting", "id": "set-1", "author": "w", "key": "model", "value": "anthropic/claude-opus-5.5", "seq": 200}
    assert fold([*evs, setting])["fix"]["modelsChanged"] is True


def test_a_fix_runs_from_its_start_to_its_end_and_counts_its_rounds():
    evs = tutor(ST, REFUSED)
    start = {"type": "fix", "id": "fx-1", "author": "w", "action": "start", "seq": 200}
    reply = {"type": "chair", "id": "ch-f1", "author": "chair", "role": "reply", "text": "…", "fix": "fx-1", "round": 1, "seq": 201}
    f = fold([*evs, start, reply])["fix"]
    assert f["active"]["id"] == "fx-1" and f["rounds"] == 1
    end = {"type": "fix", "id": "fx-2", "author": "driver", "action": "end", "fixId": "fx-1", "reason": "rounds", "summary": "…", "seq": 202}
    f = fold([*evs, start, reply, end])["fix"]
    assert f["active"] is None and f["last"]["reason"] == "rounds" and f["rounds"] == 0


@pytest.mark.parametrize("ev, why", [
    ({"type": "fix", "id": "x", "action": "begin"}, "action is one of"),
    ({"type": "fix", "id": "x", "action": "end", "reason": "tired"}, "says why"),
])
def test_the_fix_event_is_checked(ev, why):
    got = validate(ev)
    assert got and why in got, got


def test_the_tap_is_refused_with_nothing_to_fix_or_while_a_fix_runs():
    tap = {"type": "fix", "action": "start"}
    assert "tutor page" in page_fix.start_refusal(fold(research(ST, REFUSED)), tap)
    assert "nothing to fix" in page_fix.start_refusal(fold(tutor(ST, READ)), tap)
    assert page_fix.start_refusal(fold(tutor(ST, REFUSED)), tap) is None
    running = [*tutor(ST, REFUSED), {"type": "fix", "id": "fx-1", "author": "w", "action": "start", "seq": 200}]
    assert "already running" in page_fix.start_refusal(fold(running), tap)


def test_a_round_s_forget_proposals_are_the_server_s_to_write_and_only_in_the_running_fix():
    evs = [*tutor(ST, REFUSED), {"type": "fix", "id": "fx-1", "author": "w", "action": "start", "seq": 200}]
    ref = ref_of(evs)
    reply = {"type": "chair", "id": "ch-f1", "fix": "fx-1", "proposals": [{"id": "p1", "kind": "forget", "row": ref},
                                                                       {"id": "p2", "kind": "forget", "row": "c99"},
                                                                       {"id": "p3", "kind": "task", "text": "…"}]}
    got = page_fix.applied_forgets(fold(evs), reply)
    assert [(g["claimId"], g["proposal"], g["fix"]) for g in got] == [(fold(evs)["claims"][-1]["id"], "p1", "fx-1")]
    assert page_fix.applied_forgets(fold(evs), {**reply, "fix": "fx-0"}) == []          # not this Fix's round
    assert page_fix.applied_forgets(fold(tutor(ST, REFUSED)), reply) == []              # no Fix runs


def test_the_summary_says_what_changed_and_what_is_left():
    evs = [*tutor(ST, REFUSED), {"type": "fix", "id": "fx-1", "author": "w", "action": "start", "seq": 200}]
    ref, cid = ref_of(evs), fold(evs)["claims"][-1]["id"]
    reply = {"type": "chair", "id": "ch-f1", "fix": "fx-1", "seq": 201, "proposals": [{"id": "p1", "kind": "forget", "row": ref}]}
    gone = {"type": "forget", "id": "f-1", "author": "server", "claimId": cid, "via": "chair", "chairId": "ch-f1", "proposal": "p1", "seq": 202}
    after = [*evs, reply, gone]
    assert page_fix.summary(after, evs[-1], fold(after)) == f"Forgotten: {ref}. No problem is left."
    assert "Still wrong:" in page_fix.summary(evs, evs[-1], fold(evs)) and f"{ref} still carries a warning" in page_fix.summary(evs, evs[-1], fold(evs))


# ---- the driver's next step and the round's goal ----

def running(*more):
    return [*tutor(ST, REFUSED), {"type": "fix", "id": "fx-1", "author": "w", "action": "start", "seq": 200}, *more]


def chair_round(n, seq, **kw):
    return {"type": "chair", "id": f"ch-f{n}", "author": "chair", "role": "reply", "text": "…", "fix": "fx-1", "round": n, "seq": seq, **kw}


@pytest.mark.parametrize("more, step", [
    ([], ("round", None)),
    ([chair_round(1, 201, started=[{"claimId": "x"}])], ("round", None)),
    ([chair_round(1, 201)], ("end", "idle")),                                  # changed nothing: another round would too
    ([chair_round(n, 200 + n, started=[{"claimId": "x"}]) for n in (1, 2, 3)], ("end", "rounds")),
    ([{"type": "stop", "id": "sp-1", "author": "w", "seq": 210}], ("end", "stopped")),
])
def test_the_next_step_of_a_running_fix(more, step):
    evs = running(*more)
    assert fix_round.next_step(fold(evs), evs) == step


def test_a_fix_with_nothing_left_ends_done():
    evs = [*tutor(ST, READ), {"type": "fix", "id": "fx-1", "author": "w", "action": "start", "seq": 200}]
    assert fix_round.next_step(fold(evs), evs) == ("end", "done")


def test_the_round_s_goal_names_the_problems_and_is_not_the_mathematician_s():
    evs = running()
    f = fold(evs)["fix"]
    say = fix_round.goal(f, 1)
    assert say["followup"] is True and say["id"] == "fx-1-r1"
    assert (f"- {ref_of(evs)}: Critic rejects self-signed tutor claim. The Critic: the domain is U, not ℝⁿ" in say["text"]
            and "round 1 of at most 3" in say["text"])


def test_the_end_is_written_with_its_summary():
    class EndBus:
        def __init__(self, evs):
            self.log = list(evs)

        async def state(self):
            return fold(self.log)

        async def events(self):
            return self.log

        async def append(self, ev):
            self.log.append({**ev, "seq": len(self.log) + 300})
            return ev
    bus = EndBus(running())
    asyncio.run(fix_round.end(bus, "rounds", new_id=lambda p: f"{p}-x"))
    end, said = bus.log[-2:]
    assert end["type"] == "fix" and end["action"] == "end" and end["fixId"] == "fx-1" and validate(end) is None
    assert said["type"] == "chair" and said["text"].startswith("Fix stopped after its last round.") and "fix" not in said
    assert fold(bus.log)["fix"]["active"] is None


# ---- the Chair's verify ----

def test_the_chair_may_verify_a_derived_result_only_in_a_fix():
    bus = Bus()
    asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": "If $f$ is differentiable at $a$ it is continuous at $a$.",
                                                  "label": "derived"}))
    ref = fold(bus.log)["claims"][-1]["ref"]
    got = asyncio.run(tools(bus)["page.do"].handler({"verb": "verify", "row": ref}))
    assert got.startswith("refused: verb must be one of")
    fixing = {t.name: t for t in chair.task_tools(bus, chair.Task(), "ch-x", chair.Ticker(Bus(), []), tutoring=True, fixing=True)}
    got = asyncio.run(fixing["page.do"].handler({"verb": "verify", "row": ref}))
    req = bus.log[-1]
    assert not got.startswith("refused"), got
    assert req["type"] == "request" and req["verb"] == "verify" and req["fresh"] is True


# ---- the socket ----

@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path)


async def test_the_server_writes_a_round_s_forgets_at_once(aiohttp_client, app):
    client = await aiohttp_client(app)
    await client.post("/api/boards/t/pages")
    await client.post("/api/boards/t/pages", json={"kind": "tutor", "subject": "calculus", "origin": {"page": "1"}})
    page = await client.ws_connect("/ws?board=t&page=2")
    agent = await client.ws_connect("/ws?board=t&page=2&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()

    async def reply_to(ws, ev):
        ev = {"board": "t", "page": "2", "t0": 1, **ev}
        await ws.send_json(ev)
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    got = await reply_to(page, {"type": "fix", "id": "fx-0", "action": "start", "author": "w"})
    assert got["type"] == "error" and "nothing to fix" in got["reason"], got
    assert (await reply_to(agent, {"type": "text", "id": "t-d", "via": "chair-ask", "chairId": "ch-1", "author": "chair",
                                   "source": "If $f$ is differentiable at $a$ it is continuous at $a$.", "rowKind": "claim",
                                   "label": "derived"}))["type"] == "ack"
    for ev in ({"type": "statement", "id": "st-1", "claimId": "c-t-d", "author": "formaliser", "name": "R", "theorem": "r",
                "lean": "theorem r : True := by sorry", "readback": "…", "preambleDecls": 0},
               {"type": "check", "id": "ck-1", "claimId": "c-t-d", "author": "critic", "stage": "statement", "statementId": "st-1",
                "agree": False, "why": "the domain is U"}):
        assert (await reply_to(agent, ev))["type"] == "ack"
    got = await reply_to(agent, {"type": "fix", "id": "fx-a", "action": "start", "author": "driver"})
    assert got["type"] == "error" and "only end" in got["reason"], got
    assert (await reply_to(page, {"type": "fix", "id": "fx-1", "action": "start", "author": "w"}))["type"] == "ack"
    ref = next(c["ref"] for c in (await (await client.get("/api/pages/t/2")).json())["claims"] if c["id"] == "c-t-d")
    got = await reply_to(agent, {"type": "chair", "id": "ch-f1", "author": "chair", "role": "reply", "text": "Forgotten: it was false.",
                                 "fix": "fx-1", "round": 1, "proposals": [{"id": "p1", "kind": "forget", "row": ref}]})
    assert got["type"] == "ack", got
    st = await (await client.get("/api/pages/t/2")).json()
    assert not any(c["id"] == "c-t-d" for c in st["claims"]) and st["fix"]["active"]["id"] == "fx-1" and st["fix"]["rounds"] == 1
    await page.close(); await agent.close()


# ---- what a changed definition does to a tutor's rows ----

def test_a_derived_result_proved_on_a_definition_since_forgotten_is_outdated_and_a_problem():
    from test_definition_rows import R_DECL, dstate, drow
    from test_tutor_results import BREAK, CERT
    base = derived_page()
    cid = fold(base)["claims"][-1]["id"]
    d = [{**drow("cd1", "radius", "$r$", 50), "board": "t", "page": "2"},
         {**dstate("cd1", "sd1", R_DECL, 51), "board": "t", "page": "2"},
         {"type": "check", "id": "ck-d", "claimId": "cd1", "author": "critic", "stage": "definition", "statementId": "sd1",
          "agree": True, "why": "", "seq": 52, "board": "t", "page": "2"}]
    used = {**ST, "defs": [{"claimId": "cd1", "statementId": "sd1"}]}
    proved = [*base, *d, *({**e, "claimId": cid, "board": "t", "page": "2", "seq": 100 + i} for i, e in enumerate([used, READ, CERT, BREAK]))]
    row = fold(proved)["claims"][-1]
    assert row["marks"] == ["proved"] and not fold(proved)["fix"]["problems"]["rows"]
    gone = [*proved, {"type": "forget", "id": "f-d", "author": "w", "claimId": "cd1", "seq": 200, "board": "t", "page": "2"}]
    row = next(c for c in fold(gone)["claims"] if c["id"] == cid)
    assert row["marks"] == ["open"] and row["smallPrint"].endswith("Fix checks it again"), row["smallPrint"]
    assert [r["claimId"] for r in fold(gone)["fix"]["problems"]["rows"]] == [cid]


def test_a_fresh_verify_states_the_row_again(monkeypatch):
    from agents import exercise, formaliser
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    bus = Bus()
    asyncio.run(tools(bus)["page.write"].handler({"kind": "claim", "text": "If $f$ is differentiable at $a$ it is continuous at $a$.",
                                                  "label": "derived"}))
    row = fold(bus.log)["claims"][-1]
    bus._put({**ST, "claimId": row["id"]})
    bus._put({**READ, "claimId": row["id"]})
    tap = bus._put({"type": "request", "id": "rq-f", "claimId": row["id"], "verb": "verify", "author": "chair", "by": "chair", "fresh": True})
    stated_again = []

    async def fake_formalise(bus_, llm, kernel, claim, claims, **kw):
        stated_again.append(kw.get("rejected"))
        return await bus_.append({**ST, "id": "st-2", "claimId": claim["id"]})

    async def no_outlines(kernel, texts):
        return None
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr("agents.lean_read.outlines", no_outlines)
    monkeypatch.setattr(formaliser, "scopes", lambda lean, theorem: None)          # the gates read Lean's outline; not here
    monkeypatch.setattr(formaliser, "empty_hypothesis", lambda lean, theorem: None)
    verifier = FakeLLM([{"tag": "critic.result-statement", "match": "", "reply": '{"agree": true, "why": "the same"}'}], Ledger())
    ctx = {"bus": bus, "llm_for": lambda role: verifier if role == "verifier" else FakeLLM([], Ledger()), "kernel": None,
           "log": lambda *a: None, "budgets": {}}

    async def progress(*a):
        return None
    got = asyncio.run(exercise.stated(ctx, row, what="result", request_id=tap["id"], progress=progress))
    assert stated_again == [[]] and got["id"] == "st-2"           # the agreed one before the tap is neither reused nor refused
    got = asyncio.run(exercise.stated(ctx, row, what="result", request_id=None, progress=progress))
    assert got["id"] == "st-2"                                     # without `fresh`: the newest agreed one, reused


def test_a_round_of_fix_does_not_offer_to_forget_the_rows_it_wrote():
    """A forget in a Fix round is carried out at once: the rows the round wrote, which the revision of R-151 would offer to
    forget when no heading names them, are its corrections and stay."""
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    from test_tutor_results import answer, call
    bus = Bus()
    llm = FakeLLM([call("page.write", kind="claim", text="Every unit is a square.", label="derived"),
                   answer("**Proposition 2.2** (c1). Every unit is a square."),
                   call("page.write", kind="claim", text="Every square of a unit is a unit.", label="derived"),
                   answer("**Proposition 2.2** (c2). Every square of a unit is a unit.")], Ledger())
    critic_llm = FakeLLM([{"tag": "tutor.critic", "match": "Every unit is a square", "reply":
                           '{"verdict": "objects", "objections": [{"text": "false in Z/8Z", "severity": "fatal"}]}'},
                          {"tag": "tutor.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[2]], log=lambda *a: None, critic_llm=critic_llm, fix={"id": "fx-1", "round": 1}))
    reply = bus.of("chair")[-1]
    assert reply["fix"] == "fx-1" and reply["round"] == 1
    assert not any(p["kind"] == "forget" for p in reply.get("proposals") or [])
