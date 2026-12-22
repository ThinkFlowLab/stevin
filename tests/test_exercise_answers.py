"""One verdict on an exercise's answer (R-285, R-286): the tutor never judges an answer typed in the conversation and
offers a tap that puts the learner's own words down as a note on the exercise and starts Check answer; the Critic judges
against what the exercise asks, so on an exercise that asks for an object a justification it did not ask for is a
remark, which withholds nothing, by a fixed rule in code."""

import asyncio
import json

import pytest

from agents import chair, exercise, formaliser, search
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import tutor
from server.app import make_app
from server.store import fold, validate
from test_exercise import STATEMENT, base, cert, comparison, ctx, reading, w, Bus

SAY = {"type": "say", "id": "sy-ans", "author": "w", "text": "Omega = {1, 2, 3, 4, 5, 6}", "source": "keyboard", "seq": 40, "ts": 40}

REPLY = """Check answer checks it against the exercise.

```actions
[{"propose": "answer", "row": "w1"}, {"propose": "answer", "row": "y1"}]
```"""

REMARK = [{"label": "remark", "where": "", "text": "Say why each outcome is one roll of the die.", "improve": "Name the experiment."}]


def obj(events):
    """The page's exercise asking for an object, as the tutor writes it (`asks`)."""
    return [dict(e, asks="object") if e.get("id") == "c-w" else e for e in events]


# ---- part 1: the conversation never judges; the tap puts the learner's words down ----

def test_the_answer_proposal_names_an_exercise_and_nothing_else():
    st = fold(base())
    text, _, props, dropped = chair.actions(REPLY, st["claims"])
    assert text == "Check answer checks it against the exercise."
    assert props == [{"kind": "answer", "row": "w1", "id": "p1"}]           # y1 is the syllabus, not an exercise
    assert dropped == ["offer to check that as the answer for y1 (it is not something I may do)"]
    assert chair.proposal_label(props[0]) == "Check this as my answer to w1"


def test_a_tutor_turn_offers_the_tap_with_the_learners_own_message():
    class TurnBus(Bus):
        async def state_of(self, p):
            return fold(self.log)

        async def pages(self):
            return ["2"]
    bus = TurnBus(base() + [SAY])
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": REPLY}], Ledger())
    asyncio.run(chair.turn(bus, llm, [SAY], log=lambda *a: None))
    reply = next(e for e in bus.log if e["type"] == "chair")
    answer = [p for p in reply["proposals"] if p["kind"] == "answer"]
    assert answer == [{"kind": "answer", "row": "w1", "sayId": "sy-ans", "id": answer[0]["id"]}]     # the message by code, not by the model
    assert not any(e["type"] in ("request", "claim") and e.get("id") not in {x["id"] for x in base()} for e in bus.log)    # nothing done until the tap


def test_no_message_of_theirs_no_tap():
    """A follow-up of the Chair's own answers no message of the learner's: there is nothing to put down."""
    class TurnBus(Bus):
        async def state_of(self, p):
            return fold(self.log)

        async def pages(self):
            return ["2"]
    bus = TurnBus(base())
    follow = {"id": "fu-1", "seq": 10 ** 12, "followup": True, "text": "the job ended"}
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": REPLY}], Ledger())
    asyncio.run(chair.turn(bus, llm, [follow], log=lambda *a: None, followup="fu"))
    reply = next(e for e in bus.log if e["type"] == "chair")
    assert not any(p["kind"] == "answer" for p in reply.get("proposals") or [])


REPLY_EVENT = {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": ["sy-ans"], "text": "x",
               "proposals": [{"id": "p1", "kind": "answer", "row": "w1", "sayId": "sy-ans"}], "seq": 41, "ts": 41}


@pytest.fixture
def app(tmp_path):
    """A tutor page as it stands on disk (its kind is written by the server, never sent): the exercise, the learner's
    answer typed in the conversation and the tutor's reply offering the tap."""
    (tmp_path / "t").mkdir()
    events = [{"type": "format", "id": "format", "version": 3}] + [dict(e, board="t", page="2") for e in base() + [SAY, REPLY_EVENT]]
    (tmp_path / "t" / "2.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    return make_app(pages_root=tmp_path, recogniser={})


async def tutor_page_with_reply(client):
    page = await client.ws_connect("/ws?board=t&page=2")
    await page.receive_json()

    async def send(ws, ev):
        await ws.send_json({"board": "t", "page": "2", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    return page, send


SQUARE = "M0 0H1000V1000H0Z"


def answer(tid, source=SAY["text"], **kw):
    """The tap as the page sends it: the learner's message typeset as the text tool does it (client/typeset.js), in
    their name, its place left to the server."""
    return {"type": "typeset", "id": tid, "author": "w", "via": "chair", "chairId": "ch-1", "proposal": "p1", "x": 0, "y": 0,
            "size": 20, "colour": "graphite", "source": source, "engine": "mathjax-test",
            "outline": {"w": 300.0, "h": 24.0, "paths": [[SQUARE, 0.02, 0, 0, 0.02, 0, 0]]}, **kw}


async def test_the_tap_puts_the_learners_words_down_as_a_note_and_starts_check_answer(aiohttp_client, app):
    client = await aiohttp_client(app)
    page, send = await tutor_page_with_reply(client)
    m = await send(page, answer("ty-1"))
    assert m["type"] == "ack", m
    ev = m["event"]                                       # its place is the server's, so the page draws it from the ack
    assert (ev["type"], ev["source"], ev["answers"], ev["author"]) == ("typeset", SAY["text"], "c-w", "w")
    assert ev["box"]["x1"] - ev["box"]["x0"] == 300.0 and (ev["x"], ev["y"]) != (0, 0)
    st = await (await client.get("/api/pages/t/2")).json()
    assert next(s for s in st["strokes"] if s["id"] == "ty-1")["typeset"]
    note = next(c for c in st["claims"] if c["id"] == "c-ty-1")
    assert note["kind"] == "note" and note["prose"] == SAY["text"] and note["about"] == ["w1"] and note["strokeIds"] == ["ty-1"]   # word for word
    ex = next(c for c in st["claims"] if c["id"] == "c-w")
    assert [n["prose"] for n in ex["record"]["brief"]][-1] == SAY["text"]
    assert [(r["verb"], r.get("by")) for r in ex["record"]["requests"]] == [("check", None)]          # the learner's own tap
    assert ex["marks"] == ["open"] and "waiting" in ex["smallPrint"]                                    # the wait on the row (invariant 8)
    again = await send(page, answer("ty-2"))
    assert again["type"] == "error" and "already taken" in again["reason"]
    await page.close()


async def test_the_tap_takes_no_text_but_the_message_the_proposal_names(aiohttp_client, app):
    client = await aiohttp_client(app)
    page, send = await tutor_page_with_reply(client)
    m = await send(page, answer("ty-1", source="something else entirely"))
    assert m["type"] == "error" and "words of your message" in m["reason"]
    m = await send(page, {"type": "text", "id": "t-1", "author": "w", "via": "chair", "chairId": "ch-1", "proposal": "p1"})
    assert m["type"] == "error" and "R-104" in m["reason"]          # the older glyph strokes are no way in
    m = await send(page, dict(answer("ty-3"), via=None, answers="c-w"))    # a typeset object of the learner's answers nothing
    assert m["type"] == "ack" and "event" not in m
    st = await (await client.get("/api/pages/t/2")).json()
    assert not {"c-ty-1", "c-t-1", "c-ty-3"} & {c["id"] for c in st["claims"]}
    await page.close()


async def test_an_agent_puts_no_answer_on_the_sheet(aiohttp_client, app):
    from conftest import as_driver
    client = await aiohttp_client(app)
    ag = await client.ws_connect("/ws?board=t&page=2&author=agents", headers=as_driver(client))
    await ag.receive_json()
    await ag.send_json({"board": "t", "page": "2", "t0": 1, **answer("ty-1", author="chair")})
    while (m := await ag.receive_json())["type"] not in ("ack", "error"):
        pass
    assert m["type"] == "error" and "R-104" in m["reason"]
    await ag.close()


# ---- part 2: judged against what the exercise asks ----

@pytest.mark.parametrize("asks, items, mark, says", [
    ("object", REMARK, ["answered"], "For a fuller answer"),            # (b) the object proved, a remark withholds nothing
    ("object", REMARK + [{"label": "gap", "text": "the set misses 6"}], ["open"], "the set misses 6"),   # a wrong object is a gap
    ("argument", REMARK, ["open"], "Say why each outcome"),              # (c) on an argument exercise a remark is a gap
    ("argument", [{"label": "gap", "text": "1 ≤ m + 1 is not argued"}], ["open"], "a gap in your answer"),
    (None, REMARK, ["open"], "Say why each outcome"),                    # (d) a row without the field asks for an argument
    (None, [], ["answered"], "your answer holds"),
])
def test_what_withholds_answered_is_a_fixed_rule_on_what_the_exercise_asks(asks, items, mark, says):
    events = [dict(e, asks=asks) if e.get("id") == "c-w" and asks else e for e in base()]
    c = w(events + [STATEMENT, reading(), cert(), comparison(items)])
    assert c["marks"] == mark, c["smallPrint"]
    assert says in c["smallPrint"]


def test_a_remark_is_offered_to_the_critic_only_on_an_object_exercise():
    notes = [("n1", "Omega = {1, 2, 3, 4, 5, 6}")]
    assert exercise.comparison_item(REMARK[0], notes, asks_object=True)["label"] == "remark"
    assert exercise.comparison_item(REMARK[0], notes, asks_object=False)["label"] == "gap"     # recorded as the gap it is there
    with_object = exercise.compare_prompt("E", "A", {"lean": "L"}, {"solution": "S"}, asks_object=True)
    without = exercise.compare_prompt("E", "A", {"lean": "L"}, {"solution": "S"})
    assert '"remark"' in with_object and "asks for an object or a value" in with_object
    assert '"remark"' not in without and "asks for an object" not in without
    assert tutor.validate_check({"stage": "comparison", "certificateId": "ce", "items": REMARK}) is None


def test_check_answer_on_an_object_exercise_tells_the_critic_and_answers(monkeypatch):
    seen: dict = {}
    verifier = FakeLLM([{"tag": "critic.exercise-statement", "match": "", "reply": '{"agree": true, "why": "the same"}'},
                        {"tag": "critic.exercise-compare", "match": "asks for an object",
                         "reply": '{"items": [{"label": "remark", "text": "Say why each outcome is one roll.", "improve": "Name it."}]}'}],
                       Ledger())
    bus = Bus(obj(base()))
    c, fake_formalise, fake_search = ctx(bus, verifier, seen)
    monkeypatch.setattr(formaliser, "formalise", fake_formalise)
    monkeypatch.setattr(search, "search", fake_search)
    assert asyncio.run(exercise.check(c, {"id": "c-w"})) == "answered"
    row = w(bus.log)
    assert row["marks"] == ["answered"] and [i["label"] for i in row["record"]["checks"][-1]["items"]] == ["remark"]


def test_the_tutor_says_what_an_exercise_asks_and_the_row_keeps_it():
    ev = {"type": "text", "id": "t-x", "board": "t", "page": "2", "via": "chair-ask", "rowKind": "exercise", "source": "Give a sample space.",
          "asks": "object", "strokes": [{}]}
    from server.app import asked_row
    row = asked_row(ev, fold(base()))
    assert row["asks"] == "object" and validate(dict(row, seq=99)) is None
    assert "asks" not in asked_row(dict(ev, asks="anything"), fold(base()))
