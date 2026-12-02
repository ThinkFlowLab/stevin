"""The Critic's attack on a tap: a scripted Critic, a scripted second program and the fake sandbox (fast)."""

import json

import pytest
from aiohttp.test_utils import TestServer

from agents import critic
from agents.driver import request_done
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import parse_attack
from sandbox.client import SandboxClient
from server.marks import active_notes, lane_of, mark_of, worked
from server.store import fold, validate, withdrawn
from tests.fake_agents import fake_sandbox_app, program
from tests.test_figures import stroke

CLAIM = {"id": "c1", "short": "primes", "kind": "claim", "prose": "$n^2 + n + 41$ is prime for every natural $n$.", "symbols": {}}


def attack(**kw) -> str:
    base = {"restated": "For every natural n, n^2 + n + 41 is prime.", "outcome": "counterexample", "short": "It fails at $n = 40$.",
            "witness": "n = 40", "steps": [{"kind": "example", "label": "derived", "text": "For example $40^2 + 40 + 41 = 41^2$.", "hypotheses": []}],
            "further": [{"kind": "claim", "text": "$n^2 + n + 41$ is prime for $0 \\le n \\le 39$."}]}
    return json.dumps({**base, **kw})


def confirm(v, why="evaluated"):
    return program({"verdict": v, "why": why})


class Bus:
    page = "1"

    def __init__(self):
        self.events = []

    async def state(self):
        return {"claims": [CLAIM]}

    async def state_of(self, page):
        return {"claims": [CLAIM]}

    async def pages(self):
        return ["1"]

    async def append(self, ev):
        ev = {"board": "t", "page": "1", "t0": 1, "seq": len(self.events) + 1, **ev}
        assert validate(ev) is None, validate(ev)
        self.events.append(ev)
        return ev

    def of(self, t):
        return [e for e in self.events if e["type"] == t]


async def tools(*confirms):
    srv = TestServer(fake_sandbox_app())
    await srv.start_server()
    ledger = Ledger()
    exp = FakeLLM([{"tag": "experimenter.confirm", "match": "", "once": True, "reply": c} for c in confirms], ledger)
    return srv, {"sandbox": SandboxClient(f"http://127.0.0.1:{srv.port}"), "experimenter_llm": exp, "experiment_kw": {"turns": 1, "wall_s": 5}}, ledger


async def test_a_confirmed_counterexample_stands_on_the_reply_and_the_row_stays_open():
    srv, tl, ledger = await tools(confirm("confirmed", "40^2+40+41 = 1681 = 41^2"))
    try:
        bus = Bus()
        c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack()}], ledger)
        reply = await critic.attack(bus, c, tl, CLAIM, [CLAIM], request_id="rq1", budget={"tool_calls": 2})
        assert reply["mode"] == "attack" and reply["author"] == "critic" and reply["outcome"] == "counterexample" and reply["requestId"] == "rq1"
        assert reply["witness"]["verdict"] == "confirmed" and reply["further"][0]["kind"] == "claim"
        [ev] = bus.of("evidence")
        assert ev["status"] == "counterexample" and ev["replyId"] == reply["id"] and ev["rechecks"][0]["verdict"] == "confirmed"
        by_type = {"claim": [CLAIM], "reply": [reply], "evidence": bus.of("evidence")}
        assert mark_of(CLAIM, by_type).marks == ["open"]          # invariant 1: no program and no model makes it refuted
    finally:
        await srv.close()


async def test_an_unconfirmed_counterexample_goes_back_once_and_is_never_called_one():
    srv, tl, ledger = await tools(confirm("not confirmed", "41^2 + 41 + 41 is 1763 = 41*43, but n = 41 was not the witness"),
                                  confirm("not confirmed", "still prime there"))
    try:
        bus = Bus()
        c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack(witness="n = 39")},
                     {"tag": "critic.attack.revise", "match": "", "reply": attack(witness="n = 38")}], ledger)
        reply = await critic.attack(bus, c, tl, CLAIM, [CLAIM])
        assert [x["tag"] for x in c.calls] == ["critic.attack", "critic.attack.revise"]
        assert reply["outcome"] == "unanswered" and "not confirmed" in reply["note"] and reply["witness"]["text"] == "n = 38"
        assert [e["status"] for e in bus.of("evidence")] == ["inconclusive", "inconclusive"]
        assert all(e.get("counterexample") is None for e in bus.of("evidence"))
    finally:
        await srv.close()


async def test_a_second_look_that_finds_a_hole_instead_is_kept_as_a_hole():
    srv, tl, ledger = await tools(confirm("not an instance", "n must be natural"))
    try:
        bus = Bus()
        c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack(witness="n = -1")},
                     {"tag": "critic.attack.revise", "match": "", "reply": attack(outcome="hole", witness=None, short="Only for $n \\le 39$.")}], ledger)
        reply = await critic.attack(bus, c, tl, CLAIM, [CLAIM])
        assert reply["outcome"] == "hole" and reply["witness"]["verdict"] == "not an instance"
    finally:
        await srv.close()


async def test_nothing_found_and_nothing_written_both_end_in_a_reply():
    bus, ledger = Bus(), Ledger()
    c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack(outcome="stands", witness=None, short="Nothing up to n = 30.")}], ledger)
    reply = await critic.attack(bus, c, {"sandbox": None}, CLAIM, [CLAIM])
    assert reply["outcome"] == "stands" and "witness" not in reply and not bus.of("evidence")
    silent = FakeLLM([{"tag": "critic.attack", "match": "", "reply": "I think it is fine."}], ledger)
    reply = await critic.attack(bus, silent, {"sandbox": None}, CLAIM, [CLAIM])
    assert reply["outcome"] == "unanswered" and reply["note"]


async def test_a_counterexample_without_a_sandbox_is_not_called_one():
    bus, ledger = Bus(), Ledger()
    c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack()}], ledger)
    reply = await critic.attack(bus, c, {"sandbox": None}, CLAIM, [CLAIM])
    assert reply["outcome"] == "unanswered" and reply["witness"]["verdict"] == "not re-checked"


async def test_the_signed_lean_statement_is_attacked_too():
    bus, ledger = Bus(), Ledger()
    signed = {**CLAIM, "statementId": "st1", "signedStatementId": "st1",
              "record": {"statement": {"theorem": "t", "lean": "import Mathlib\n\ntheorem t (n : ℕ) : Nat.Prime (n^2 + n + 41) := by sorry",
                                         "readback": "For all n, ..."}}}       # the name in `theorem`, the file in `lean`, as on the page
    c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack(outcome="stands", witness=None)}], ledger)
    await critic.attack(bus, c, {"sandbox": None}, signed, [signed])
    assert "Nat.Prime (n^2 + n + 41)" in c.calls[0]["last"] and "signed by the mathematician" in c.calls[0]["last"]


def test_the_parser_wants_a_witness_for_a_counterexample():
    with pytest.raises(ValueError, match="witness"):
        parse_attack(attack(witness=None))
    with pytest.raises(ValueError, match="outcome"):
        parse_attack(attack(outcome="answered"))
    assert parse_attack(attack(outcome="stands", witness=None))["witness"] is None


def test_attack_is_worked_on_its_own_lane_and_only_on_what_asserts_something():
    assert lane_of("attack") == "critic" and worked(CLAIM, "attack") and worked({**CLAIM, "kind": "example"}, "attack")
    assert not worked({**CLAIM, "kind": "question"}, "attack") and not worked({**CLAIM, "kind": "definition"}, "attack")
    req = {"id": "rq1", "verb": "attack", "t0": 1}
    assert not request_done(req, {}) and request_done(req, {"replies": {"attack": {"requestId": "rq1"}}})


def reply_ev(rid, mode, t0):
    return {"type": "reply", "id": rid, "claimId": "c1", "author": "critic" if mode == "attack" else "genius", "mode": mode, "t0": t0,
            "outcome": "stands" if mode == "attack" else "answered", "restated": "r", "short": "s", "steps": [], "further": [], "objections": [], "rounds": 1}


def test_an_undo_on_one_lane_takes_back_neither_the_other_lanes_reply_nor_its_note():
    events = [reply_ev("rp-a", "attack", 10), reply_ev("rp-g", "ideas", 11),
              {"type": "cancel", "id": "cx", "claimId": "c1", "lane": "genius", "since": 5, "t0": 20, "requestIds": []}]
    assert withdrawn(events) == {"rp-g"}
    notes = [{"type": "progress", "id": "p1", "claimId": "c1", "lane": "critic", "agent": "Critic", "text": "attacking", "t0": 1, "seq": 1},
             {"type": "progress", "id": "p2", "claimId": "c1", "lane": "genius", "agent": "Genius", "text": "thinking", "t0": 2, "seq": 2}]
    ideas = {**reply_ev("rp-g", "ideas", 3), "seq": 3}
    assert [n["lane"] for n in active_notes("c1", {"progress": notes, "reply": [ideas]})] == ["critic"]


def test_the_fold_shows_an_attack_beside_an_answer_with_its_own_provenance():
    base = {"board": "t", "page": "1"}
    claim = {**base, "type": "claim", "id": "c1", "t0": 1, "short": "primes", "prose": CLAIM["prose"], "kind": "claim", "symbols": {}, "dependsOn": [],
             "strokeIds": ["s-1"], "buttons": ["attack"]}
    rep = {**base, **reply_ev("rp-a", "attack", 2), "outcome": "counterexample", "witness": {"text": "n = 40", "verdict": "confirmed", "why": ""}}
    assert validate(rep) is None and validate({**rep, "outcome": "answered"}) is not None
    state = fold([stroke(1, 0, 0, 10, 10), claim, rep])
    [c] = state["claims"]
    view = c["record"]["replies"]["attack"]
    assert c["marks"] == ["open"] and view["witness"]["text"] == "n = 40"
    assert view["provenance"].startswith("Critic: a counterexample, confirmed by a second program") and "not kernel-checked" in view["provenance"]


async def test_the_re_check_of_a_counterexample_reads_a_long_page_whole():
    """The re-check has no page tools, so it is given the page's index whole, never one cut at its limit (R-111)."""
    srv, tl, ledger = await tools(confirm("confirmed", "40^2+40+41 = 1681 = 41^2"))
    try:
        rows = [{"id": f"cl{i}", "ref": f"c{i + 10}", "kind": "claim", "prose": f"long row {i}: " + "w " * 200, "marks": ["open"], "place": i}
                for i in range(60)]
        c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack()}], ledger)
        await critic.attack(Bus(), c, tl, CLAIM, [CLAIM, *rows], budget={"tool_calls": 2})
        exp = tl["experimenter_llm"]
        assert [s["tag"] for s in exp.sent] == ["experimenter.confirm"] and exp.unreadable == []
        assert "long row 59: " + " ".join(["w"] * 200) in json.dumps(exp.sent[0]["messages"], ensure_ascii=False)
    finally:
        await srv.close()


async def test_a_prover_s_argument_is_a_lead_for_the_attack_and_never_its_verdict():
    """After a hidden step's decline the attack is told the prover's words as a lead; a counterexample still stands only
    when a second program confirms it (no sandbox here: not re-checked, no verdict)."""
    bus, ledger = Bus(), Ledger()
    words = "At n = 0 the sum is empty and the claim fails."
    c = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack()}], ledger)
    reply = await critic.attack(bus, c, {"sandbox": None}, CLAIM, [CLAIM], lead=words)
    assert ("A proof search on it ended with its prover's argument that it is false, in words; a lead to test, not a "
            "finding:\n" + words) in c.calls[0]["last"]
    assert reply["witness"]["verdict"] == "not re-checked" and reply["outcome"] == "unanswered"
    plain = FakeLLM([{"tag": "critic.attack", "match": "", "reply": attack()}], ledger)
    await critic.attack(bus, plain, {"sandbox": None}, CLAIM, [CLAIM])
    assert "a lead to test" not in plain.calls[0]["last"]
