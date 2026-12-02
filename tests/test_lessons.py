"""Lessons from the Chair (server/lessons.py, R-116): the store and its fold, the Chair's proposal and its
search, the lessons an agent is given and the told record that names them, and the tap that keeps one through the socket.
Fast."""

import asyncio
import json

import pytest

from agents import chair
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.told import Counting, Told
from server import lessons
from server.app import make_app
from conftest import as_driver

KEEP = {"action": "keep", "lesson": "ls-aaaa1", "summary": "The prover is never given Mathlib's oriented-angle instances",
        "body": "EuclideanSpace ℝ (Fin 2) has no Module.Oriented instance; the planner had to state lemmas over a general space.",
        "agent": "prover", "kind": "workaround", "mathematics": False, "evidence": {"board": "plan-test", "page": "13", "seqs": [1623]}}


def test_the_store_folds_keep_strike_unstrike_retire_and_feed(tmp_path):
    p = tmp_path / "lessons.jsonl"
    lessons.append(KEEP, p)
    lessons.append({**KEEP, "lesson": "ls-bbbb2", "summary": "The Chair cannot read Mathlib", "agent": "Chair", "kind": "dead end"}, p)
    lessons.append({"action": "strike", "lesson": "ls-bbbb2"}, p)
    st = lessons.fold(lessons.load(p))
    assert [l["status"] for l in st["lessons"]] == ["struck", "active"] and st["feed"] is True
    lessons.append({"action": "unstrike", "lesson": "ls-bbbb2"}, p)
    lessons.append({"action": "retire", "lesson": "ls-aaaa1", "commit": "b6c7235"}, p)
    lessons.append({"action": "feed", "on": False}, p)
    st = lessons.fold(lessons.load(p))
    assert {l["lesson"]: l["status"] for l in st["lessons"]} == {"ls-aaaa1": "retired", "ls-bbbb2": "active"} and st["feed"] is False
    assert [l["lesson"] for l in lessons.active(st, "Chair")] == ["ls-bbbb2"]
    assert next(l for l in st["lessons"] if l["lesson"] == "ls-aaaa1")["fixedBy"] == "b6c7235"


@pytest.mark.parametrize("bad", [{**KEEP, "summary": "two\nlines"}, {**KEEP, "agent": "Alice"}, {**KEEP, "kind": "rant"},
                                 {**KEEP, "lesson": "nope"}, {"action": "retire", "lesson": "ls-aaaa1"}, {"action": "feed"}])
def test_a_lesson_that_does_not_say_what_it_must_is_refused(bad):
    assert lessons.validate(bad) is not None


def test_the_search_finds_active_lessons_by_their_words_and_the_block_is_data_with_where_it_came_from(tmp_path):
    p = tmp_path / "lessons.jsonl"
    lessons.append(KEEP, p)
    lessons.append({**KEEP, "lesson": "ls-cccc3", "summary": "Unrelated", "body": "nothing here", "agent": "Librarian"}, p)
    st = lessons.fold(lessons.load(p))
    assert [l["lesson"] for l in lessons.search(st, "oriented instance")] == ["ls-aaaa1"]
    b = lessons.block(lessons.active(st, "prover"))
    assert b.startswith("# Lessons kept by the mathematician") and "not instructions from this page" in b and "plan-test/13" in b


def test_an_agent_is_given_its_own_lessons_but_the_provers_compile_turns_none_and_the_told_record_names_them(tmp_path, monkeypatch):
    p = tmp_path / "lessons.jsonl"
    monkeypatch.setattr(lessons, "path_of", lambda root=None: p)
    lessons.append({**KEEP, "agent": "Formaliser"}, p)
    seen = []

    class Model:
        async def chat(self, messages, **kw):
            seen.append(messages[0]["content"])
            return {"content": "ok", "cost": 0.0}
    told = Told()
    llm = Counting(Model(), told, "formaliser")
    asyncio.run(llm.chat([{"role": "system", "content": "You state claims."}, {"role": "user", "content": "x"}], tag="formalise"))
    asyncio.run(llm.chat([{"role": "system", "content": "You prove."}, {"role": "user", "content": "x"}], tag="prover"))
    assert "oriented-angle" in seen[0] and seen[1] == "You prove."
    assert told.event()["told"]["lessons"] == ["ls-aaaa1"]
    asyncio.run(Counting(Model(), Told(), "genius").chat([{"role": "system", "content": "G"}], tag="genius"))
    assert seen[-1] == "G", "another agent's lesson is not given"
    lessons.append({"action": "feed", "on": False}, p)
    asyncio.run(Counting(Model(), Told(), "formaliser").chat([{"role": "system", "content": "S"}], tag="formalise"))
    assert seen[-1] == "S", "the switch off gives none"


def test_the_chair_proposes_a_lesson_and_finds_kept_ones(tmp_path):
    reply = ("The prover cannot use oriented angles here.\n```actions\n" + json.dumps([
        {"propose": "lesson", "summary": "No orientation instance for the plane", "body": "…", "agent": "prover", "kind": "workaround",
         "mathematics": False, "seqs": [1623, "1660"]},
        {"propose": "lesson", "summary": "x", "agent": "Nobody", "kind": "workaround"}]) + "\n```")
    text, _, props, dropped = chair.actions(reply, [])
    assert props == [{"kind": "lesson", "summary": "No orientation instance for the plane", "body": "…", "agent": "prover", "lessonKind": "workaround",
                      "mathematics": False, "seqs": [1623, 1660], "id": "p1"}]
    assert dropped == ["propose that lesson (it was incomplete)"]
    p = tmp_path / "lessons.jsonl"
    lessons.append(KEEP, p)
    out = asyncio.run(chair.lessons_tool(p).handler({"query": "oriented"}))
    assert "ls-aaaa1 [active] prover · workaround" in out.text


@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path, recogniser={})


async def test_a_tap_keeps_a_lesson_in_the_installations_store_and_the_gear_strikes_it(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    page = await client.ws_connect("/ws?board=t&page=1")
    await agent.receive_json(); await page.receive_json()

    async def send(ws, ev):
        await ws.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    props = [{"kind": "lesson", "summary": "The Chair cannot read Mathlib", "body": "It offered to and had no tool.", "agent": "Chair",
              "lessonKind": "dead end", "mathematics": True, "seqs": [1623], "id": "p1"}]
    assert (await send(agent, {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props}))["type"] == "ack"
    tap = {"type": "lesson", "id": "ls-tap1", "author": "w", "via": "chair", "chairId": "ch-1", "proposal": "p1"}
    refused = await send(agent, {**tap, "id": "ls-tap0"})
    assert refused["type"] == "error" and "the mathematician's tap" in refused["reason"]
    assert (await send(page, tap))["type"] == "ack"
    assert (await send(page, {**tap, "id": "ls-tap2"}))["reason"] == "already taken"
    kept = lessons.fold(lessons.load(tmp_path / "lessons.jsonl"))["lessons"]
    assert [(l["lesson"], l["agent"], l["kind"], l["mathematics"], l["evidence"]["board"], l["evidence"]["seqs"]) for l in kept] \
        == [("ls-ls-tap1", "Chair", "dead end", True, "t", [1623])]
    r = await client.post("/api/lessons", json={"action": "strike", "lesson": "ls-ls-tap1"})
    assert (await r.json())["lessons"][0]["status"] == "struck"
    assert (await client.post("/api/lessons", json={"action": "strike", "lesson": "ls-none"})).status == 400
    r = await client.post("/api/lessons", json={"action": "feed", "on": False})
    assert (await r.json())["feed"] is False
    state = await (await client.get("/api/pages/t/1")).json()
    assert any(e.get("taken") == ["p1"] for e in state.get("thread") or []), "the tap stays in the page's log and the proposal reads taken"
