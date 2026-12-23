"""The Genius's answer job, stage by stage (R-294): each stage it already announces is a `work` event of the Genius's, with
the reply it is writing; the record keeps the newest job's stages, a round's reading and revision each a line, and a Stop
of the Genius's lane makes the running ones "stopped"."""
import json

from agents import genius, work
from agents.llm import FakeLLM
from server.store import genius_work_of, validate, work_of
from tests.test_genius import AGREE, CLAIM, DEFN, QUICK, Bus, final, tools


def by_type(events):
    out = {}
    for e in events:
        out.setdefault(e["type"], []).append(e)
    return out


async def test_a_thorough_job_notes_each_stage_with_what_came_of_it():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final()},
                     {"tag": "genius.revise", "match": "", "reply": final(steps=json.loads(final())["steps"][:1] + [
                         {"label": "derived", "text": "Each covariance is AT MOST gcd(a,b)^2/(3ab) in absolute value.", "hypotheses": []},
                         json.loads(final())["steps"][2]], responses=[{"objection": "o1-1", "action": "fixed", "text": "now a bound"}])}], ledger)
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": True, "experiment": "sample Var|B_θ|/n", "suspect": []})},
                     {"tag": "verifier.steps", "match": "", "once": True, "reply": json.dumps({"verdict": "objections", "objections": [
                         {"step": 2, "severity": "fatal", "text": "Step 2 claims equality; only an upper bound holds."},
                         {"step": 3, "severity": "gap", "text": "Step 3 is a recollection I cannot vouch for."}], "resolved": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "objections": [], "resolved": ["o1-1"]})}], ledger)
        bound = work.bind(bus, CLAIM["id"], author="genius")
        try:
            reply = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM, DEFN], budget={"rounds": 3})
        finally:
            work.unbind(bound)
        notes = bus.of("work")
        assert notes and all(n["author"] == "genius" and n["reply"] == reply["id"] for n in notes)
        got = genius_work_of(CLAIM["id"], by_type(bus.events))
        assert got["reply"] == reply["id"]
        lines = {(t["task"], t.get("round")): t for t in got["tasks"]}
        assert list(lines)[:2] == [("quick", None), ("draft", 1)] and all(t["state"] == "done" for t in got["tasks"])
        assert lines[("quick", None)]["outcome"] == "not known at once: thought through below"
        assert set(lines) == {("quick", None), ("draft", 1), ("lookup", 1), ("refute", None), ("test", None), ("reading", 1), ("revision", 2), ("reading", 2)}
        assert lines[("draft", 1)]["outcome"] == "answered · 3 steps: 2 derived, 1 remembered"
        assert lines[("lookup", 1)]["outcome"] == "1 looked up in the literature: 0 found, 1 not"
        assert lines[("refute", None)]["outcome"] == "a test proposed"
        assert lines[("test", None)]["outcome"].startswith("no counterexample")
        assert lines[("reading", 1)]["outcome"] == "2 objections" and lines[("reading", 1)]["rounds"] == 3
        assert lines[("revision", 2)]["outcome"] == "answered · 3 steps: 2 derived, 1 remembered"
        assert lines[("reading", 2)]["outcome"] == "no objection, 1 met"
        assert all(isinstance(t["seconds"], float) for t in got["tasks"])
        assert work_of(CLAIM["id"], by_type(bus.events)) is None          # the Formaliser's overview is not the Genius's
    finally:
        await srv.close()


async def test_a_quick_answer_notes_the_quick_answer_and_the_critics_quick_reading():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        bound = work.bind(bus, CLAIM["id"], author="genius")
        try:
            await genius.answer(bus, FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}], ledger), FakeLLM([AGREE], ledger), tl, CLAIM, [CLAIM])
        finally:
            work.unbind(bound)
        got = genius_work_of(CLAIM["id"], by_type(bus.events))
        assert [(t["task"], t["state"]) for t in got["tasks"]] == [("quick", "done"), ("quick-check", "done")]
        assert got["tasks"][0]["outcome"] == "from memory: Yes: x + y lies in (2/3, 4/3)."
        assert got["tasks"][1]["outcome"] == "agrees: the sum of two points of the arc leaves it"
    finally:
        await srv.close()


def _ev(task, state, t0, reply="rp-1", **kw):
    return {"type": "work", "id": f"wk-{task}-{state}-{t0}", "claimId": "c1", "author": "genius", "task": task, "state": state,
            "reply": reply, "t0": t0, **kw}


def test_a_stop_of_the_genius_lane_makes_the_running_stage_stopped_and_keeps_the_rest():
    events = [_ev("draft", "running", 1, round=1), _ev("draft", "done", 2, round=1, outcome="answered · 2 steps: 2 derived", seconds=40.0),
              _ev("reading", "running", 3, round=1, rounds=3),
              {"type": "cancel", "id": "cn", "claimId": "c1", "lane": "genius", "t0": 4},
              {"type": "cancel", "id": "cn-f", "claimId": "c1", "lane": "formal", "t0": 4}]
    got = genius_work_of("c1", by_type(events))
    assert [(t["task"], t["state"]) for t in got["tasks"]] == [("draft", "done"), ("reading", "stopped")]
    assert got["tasks"][1]["reason"] == "stopped by the row's Stop"
    # a Stop of the formal lane alone stops nothing of the Genius's
    assert genius_work_of("c1", by_type(events[:3] + events[4:]))["tasks"][1]["state"] == "running"


def test_a_new_job_replaces_the_last_ones_stages_and_an_old_stop_does_not_reach_it():
    events = [_ev("draft", "running", 1, round=1), {"type": "cancel", "id": "cn", "claimId": "c1", "lane": "genius", "t0": 2},
              _ev("draft", "running", 5, reply="rp-2", round=1)]
    got = genius_work_of("c1", by_type(events))
    assert got["reply"] == "rp-2" and [(t["task"], t["state"]) for t in got["tasks"]] == [("draft", "running")]


def test_the_record_takes_the_genius_stages_and_refuses_one_it_does_not_know():
    assert validate({**_ev("reading", "running", 1), "board": "t", "page": "1"}) is None
    assert "unknown task" in validate({**_ev("proof", "running", 1), "board": "t", "page": "1"})          # a Formaliser's task, written as the Genius's
    assert "unknown task" in validate({**_ev("reading", "running", 1), "author": "formaliser", "board": "t", "page": "1"})


async def test_a_note_of_a_stage_the_bound_author_has_not_is_not_written():
    bus = Bus()
    bound = work.bind(bus, "c1", author="genius")
    try:
        assert await work.note("proof", "running") is None and await work.note("draft", "running", round=1) is not None
    finally:
        work.unbind(bound)


async def test_a_quick_answer_the_critic_rejects_says_it_disagrees_once():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        no = {"tag": "verifier.quick", "match": "", "reply": json.dumps({"verdict": "disagree", "why": "the arc is not closed"})}
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}, {"tag": "genius", "match": "", "reply": final()}], ledger)
        v = FakeLLM([no, {"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": False, "suspect": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "objections": [], "resolved": []})}], ledger)
        bound = work.bind(bus, CLAIM["id"], author="genius")
        try:
            await genius.answer(bus, g, v, tl, CLAIM, [CLAIM], budget={"rounds": 1})
        finally:
            work.unbind(bound)
        qc = next(t for t in genius_work_of(CLAIM["id"], by_type(bus.events))["tasks"] if t["task"] == "quick-check")
        assert qc["outcome"] == "disagrees: the arc is not closed; thought through below"
    finally:
        await srv.close()
