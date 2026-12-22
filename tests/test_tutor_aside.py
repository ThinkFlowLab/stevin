"""The Chair beside a tutor page's lesson (R-284): a message, a reply and a stop say which of the page's two
conversations they are in; the lesson is the tutor's and the other the Chair's own, without the skill; each has a turn
of its own in the driver, so that neither stops nor waits for the other."""

import asyncio
import time

import pytest

from agents import chair
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.prompts import CHAIR_REGISTER
from server import tutor
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver
from test_chair_task import LoopBus, until
from test_tutor import Bus, tutor_page


def say(i, text, **kw):
    return {"type": "say", "id": f"sy-{i}", "author": "w", "text": text, "source": "keyboard", "seq": 10 + i, "ts": 10 + i, **kw}


def reply(i, text, says, **kw):
    return {"type": "chair", "id": f"ch-{i}", "author": "chair", "role": "reply", "text": text, "sayIds": says, "seq": 10 + i, "ts": 10 + i, **kw}


LESSON = tutor_page(reply(1, "**Definition.** A presheaf is a functor.", ["say-2-0"]),
                    say(2, "What is a functor, again?", aside=True),
                    reply(3, "A map of categories.", ["sy-2"], aside=True),
                    say(4, "Check that with the Critic.", critic="ch-3"),
                    {"type": "chair", "id": "ch-5", "author": "critic", "role": "critic", "replyTo": "ch-3", "verdict": "agrees",
                     "sayIds": ["sy-4"], "text": "It is.", "seq": 15, "ts": 15},
                    say(6, "Go on"))


# ---- the record ----

def test_an_aside_is_true_or_absent_and_the_fold_keeps_it():
    for ev in (say(1, "?", aside=True), reply(1, "x", [], aside=True), {"type": "stop", "id": "st", "sayIds": ["sy-1"], "aside": True}):
        assert validate(ev) is None
        assert "aside is true" in validate({**ev, "aside": "chair"})
    thread = fold(LESSON)["thread"]
    assert [e["id"] for e in thread if e.get("aside")] == ["sy-2", "ch-3"]


def test_a_thread_is_a_lesson_and_the_conversation_beside_it():
    """The Critic's reading of an aside, and the message that asked for it, are in the aside's conversation."""
    thread = fold(LESSON)["thread"]
    assert [e["id"] for e in tutor.asides(thread)] == ["sy-2", "ch-3", "sy-4", "ch-5"]
    assert [e["id"] for e in tutor.lesson(thread)] == ["say-2-0", "ch-1", "sy-6"]
    old = fold(tutor_page(reply(1, "x", ["say-2-0"]), say(2, "Go on")))["thread"]       # a page recorded before asides
    assert tutor.lesson(old) == old and tutor.asides(old) == []


def test_a_notice_of_the_workspace_on_a_tutor_page_stands_beside_the_lesson():
    """A notice (R-107) is about the installation, not the lesson: it is in the Chair's panel, and the tutor does not
    read it as its own."""
    notice = {"type": "chair", "id": "ch-9", "author": "chair", "role": "notice", "text": "Web research is off.",
              "component": "research", "seq": 19, "ts": 19}
    thread = fold(tutor_page(reply(1, "x", ["say-2-0"]), notice))["thread"]
    assert [e["id"] for e in tutor.asides(thread)] == ["ch-9"]
    assert "ch-9" not in [e["id"] for e in tutor.lesson(thread)]


def test_an_aside_answers_no_intake_question():
    events = tutor_page(say(1, "Just start"), say(2, "what is this page?", aside=True))
    assert tutor.just_started(events)
    assert not tutor.just_started(tutor_page(say(1, "Just start"), say(2, "I know schemes")))


@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path)


async def test_an_aside_is_a_tutor_page_s_and_a_tapped_offer_stays_in_its_conversation(aiohttp_client, app):
    client = await aiohttp_client(app)
    await client.post("/api/boards/t/pages")
    r = await client.post("/api/boards/t/pages", json={"kind": "tutor", "subject": "sheaves", "origin": {"page": "1"}})
    page = (await r.json())["page"]
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json({"board": "t", "page": "1", "type": "say", "id": "sy-r", "text": "?", "aside": True})
    got = await ws.receive_json()
    assert got["type"] == "error" and "tutor page" in got["reason"], got
    await ws.close()

    me = await client.ws_connect(f"/ws?board=t&page={page}")
    await me.receive_json()
    agent = await client.ws_connect(f"/ws?board=t&page={page}&author=agents", headers=as_driver(client))
    await agent.receive_json()

    async def sent(ws, ev):
        await ws.send_json({"board": "t", "page": page, **ev})
        while True:
            m = await ws.receive_json()
            if m.get("type") == "error" or (m.get("type") == "ack" and m.get("id") == ev["id"]):
                return m
    assert (await sent(me, {"type": "say", "id": "sy-a", "text": "What is a stalk?", "aside": True}))["type"] == "ack"
    offer = [{"id": "p1", "kind": "task", "text": "Compute the stalk of the constant sheaf"}]
    for rid, mark in (("ch-a", {"aside": True}), ("ch-l", {})):
        assert (await sent(agent, {"type": "chair", "id": rid, "author": "chair", "role": "reply", "text": "Shall I?", "sayIds": [],
                                   "proposals": offer, **mark}))["type"] == "ack"
    # a tap on the Chair's offer is a message beside the lesson; on the tutor's, a message of the lesson, whatever it says
    assert (await sent(me, {"type": "say", "id": "sy-t1", "text": "x", "via": "chair", "chairId": "ch-a", "proposal": "p1"}))["type"] == "ack"
    assert (await sent(me, {"type": "say", "id": "sy-t2", "text": "x", "via": "chair", "chairId": "ch-l", "proposal": "p1", "aside": True}))["type"] == "ack"
    r = await client.get(f"/api/pages/t/{page}")
    thread = {e["id"]: e for e in (await r.json())["thread"]}
    assert thread["sy-t1"].get("aside") is True and "aside" not in thread["sy-t2"]
    assert thread["sy-t1"]["text"] == offer[0]["text"]
    await me.close()
    await agent.close()


# ---- what each turn is told ----

def test_the_chair_beside_the_lesson_speaks_as_the_chair_and_reads_the_lesson_as_the_tutor_s():
    state = fold(LESSON)
    sk = chair.skill()
    ask = say(7, "Where does the lesson use that?", aside=True)
    system, user = (m["content"] for m in chair.turn_messages(LESSON, state, tutor.asides(state["thread"]), [ask], page_calls=6, aside=True))
    assert CHAIR_REGISTER in system and sk["register"][:80] not in system
    assert "This is a tutor page on étale cohomology" in system and "Never give the solution of an exercise row" in system
    assert "Tutor: **Definition.** A presheaf is a functor." in user and "Mathematician: Go on" in user
    assert "Chair: A map of categories." in user and user.rstrip().endswith("Where does the lesson use that?")
    # on a research page there is no lesson: the turn is the Chair's own, as ever
    research = chair.turn_messages([], fold([]), [], [ask], page_calls=6, aside=True)
    assert "This is a tutor page" not in research[0]["content"] and "The conversation so far" in research[1]["content"]


def test_the_tutor_reads_the_lesson_and_not_what_was_said_beside_it():
    bus = Bus(LESSON)
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "Next: sheaves."}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    told = bus.log[-1]["prompt"]
    assert "A presheaf is a functor" in told.split("The conversation so far:")[1]
    assert "A map of categories" not in told.split("The conversation so far:")[1]
    assert "aside" not in bus.log[-2]


def test_an_aside_s_reply_is_the_chair_s_own_unread_by_the_critic_and_without_the_skill():
    bus = Bus(LESSON)
    ask = say(7, "Is every étale morphism flat?", aside=True)
    bus.log.append(ask)
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "**Theorem.** Every étale morphism is flat.\n```actions\n"
                    '[{"propose": "tutor", "subject": "flatness"}, {"propose": "task", "text": "Check it in Lean"}]\n```'}], Ledger())
    critic = FakeLLM([], Ledger())
    asyncio.run(chair.turn(bus, llm, [ask], log=lambda *a: None, critic_llm=critic, aside=True))
    out, told = bus.log[-2], bus.log[-1]
    assert out["aside"] is True and out["sayIds"] == ["sy-7"] and "checked" not in out and not critic.calls
    assert [p["kind"] for p in out["proposals"]] == ["task"]              # a tutor page offers no tutor page, beside the lesson too
    assert "skill" not in told and "is not on the page" not in out["text"]
    assert "Chair: A map of categories." in told["prompt"]


# ---- in the driver's loop: a turn each ----

async def beside(script, then):
    """The driver's loop on a tutor page whose first message has just come: the lesson's turn starts on it."""
    from agents import driver
    llm = FakeLLM(script, Ledger())
    bus = LoopBus()
    now = int(time.time() * 1000)
    bus.log = [dict(e, seq=i + 1, ts=now, board="t", page="1") for i, e in enumerate(tutor_page())]
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: llm}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await then(bus, llm)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    return [e for e in bus.log if e["type"] == "chair"], llm


def scripted(lesson_s, aside_s):
    return [{"tag": "chair", "match": "What is a sheaf", "reply": "A presheaf that glues.", "delay": aside_s},
            {"tag": "chair", "match": "", "reply": "What do you know of schemes?", "delay": lesson_s}]


ASIDE = {"type": "say", "id": "sy-a", "author": "w", "text": "What is a sheaf?", "source": "keyboard", "aside": True}


async def test_a_question_to_the_chair_neither_stops_the_lesson_s_step_nor_waits_for_it():
    held = asyncio.Event()                  # the lesson's step goes on only once the Chair has answered beside it

    async def then(bus, llm):
        await until(lambda: len(llm.calls) >= 1, "the lesson's turn at work")
        bus._put(ASIDE)
        await until(lambda: any(e["type"] == "chair" and e.get("aside") for e in bus.log), "the Chair's reply while the step is held")
        held.set()
        await until(lambda: sum(1 for e in bus.log if e["type"] == "chair") == 2, "both replies")
    script = scripted(0, 0.0)
    script[1]["wait"] = held
    replies, llm = await beside(script, then)
    first = next(e for e in replies if e.get("aside"))           # compared by conversation, never by the order they ended in
    second = next(e for e in replies if not e.get("aside"))
    assert first.get("aside") is True and first["sayIds"] == ["sy-a"] and first["text"] == "A presheaf that glues."
    assert "aside" not in second and second["sayIds"] == ["say-2-0"]
    assert len(llm.calls) == 2                                            # the lesson's turn was not begun again


async def test_stop_ends_the_turn_of_the_conversation_it_was_tapped_in():
    async def stop_the_chair(bus, llm):
        await until(lambda: len(llm.calls) >= 1, "the lesson's turn at work")
        bus._put(ASIDE)
        await until(lambda: len(llm.calls) >= 2, "the Chair's turn at work")
        bus._put({"type": "stop", "id": "stop-a", "author": "w", "sayIds": ["sy-a"], "aside": True})
        await until(lambda: any(e["type"] == "chair" for e in bus.log), "the lesson's reply")
    replies, _ = await beside(scripted(0.6, 30), stop_the_chair)
    assert len(replies) == 1 and "aside" not in replies[0]

    async def stop_the_tutor(bus, llm):
        await until(lambda: len(llm.calls) >= 1, "the lesson's turn at work")
        bus._put(ASIDE)
        await until(lambda: len(llm.calls) >= 2, "the Chair's turn at work")
        bus._put({"type": "stop", "id": "stop-l", "author": "w", "sayIds": ["say-2-0"]})
        await until(lambda: any(e["type"] == "chair" for e in bus.log), "the Chair's reply")
    replies, _ = await beside(scripted(30, 0.5), stop_the_tutor)
    assert len(replies) == 1 and replies[0].get("aside") is True
