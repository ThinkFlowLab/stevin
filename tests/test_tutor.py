"""The tutor (R-144 to R-149): a tutor page made only by the mathematician's
tap, its links both ways, the Chair's skill on it and only on it, the Critic's reading of a reply that states a result
before it is shown, the syllabus told to no job, and the rules of the new events."""

import asyncio
import json

import pytest

from agents import chair
from agents.context import page_context
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.prompts import CHAIR_REGISTER
from server import tutor
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver


def stroke(i, page="1"):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": page, "author": "a", "t0": 1000 + i, "seq": i,
            "points": [[1.0 * i, 2.0, 0.5, 0, 0, 0], [3.0 * i, 4.0, 0.6, 0, 0, 16]]}


def row(cid, kind, prose, n, **kw):
    return {"type": "claim", "id": cid, "board": "t", "page": "1", "author": "server", "t0": 2000 + n, "seq": 100 + n,
            "strokeIds": [f"s-{n}"], "short": f"{kind}-{n}", "prose": prose, "kind": kind, **kw}


def tutor_page(*more):
    return [{"type": "page", "id": "pg-2", "author": "server", "kind": "tutor", "subject": "étale cohomology",
             "origin": {"page": "1"}, "seq": 1, "ts": 1},
            {"type": "say", "id": "say-2-0", "author": "w", "text": "Teach me étale cohomology.", "source": "button", "opens": "tutor",
             "seq": 2, "ts": 2},
            *more]


# ---- the page's kind and its links ----

def test_a_page_is_a_research_page_unless_the_server_wrote_its_kind():
    assert fold([])["page"] == {"kind": "research", "subject": None, "origin": None, "tutorPages": []}
    st = fold(tutor_page())
    assert st["page"]["kind"] == "tutor" and st["page"]["subject"] == "étale cohomology" and st["page"]["origin"] == {"page": "1"}
    back = {"type": "page", "id": "pg-1-to-2", "author": "server", "tutorPage": {"page": "2", "subject": "étale cohomology"}}
    assert fold([back, dict(back, id="again")])["page"]["tutorPages"] == [{"page": "2", "subject": "étale cohomology"}]


@pytest.mark.parametrize("ev, why", [
    ({"type": "page", "id": "x", "author": "chair", "kind": "tutor", "subject": "x"}, "server's to write"),
    ({"type": "page", "id": "x", "author": "server", "kind": "seminar", "subject": "x"}, "kind is one of"),
    ({"type": "page", "id": "x", "author": "server", "kind": "tutor", "subject": ""}, "needs its subject"),
    ({"type": "page", "id": "x", "author": "server"}, "back-pointer"),
    ({"type": "check", "id": "x", "claimId": "w", "stage": "statement", "statementId": "st", "agree": "yes", "why": ""}, "agree"),
    ({"type": "check", "id": "x", "claimId": "w", "stage": "comparison", "certificateId": "ce", "items": [{"label": "flaw", "text": "x"}]}, "label"),
    ({"type": "check", "id": "x", "claimId": "w", "stage": "comparison", "certificateId": "ce",
      "items": [{"label": "gap", "text": "x", "mark": "answered"}]}, "carry a mark"),
    ({"type": "hint", "id": "x", "claimId": "w", "text": "", "n": 1}, "needs its text"),
    ({"type": "say", "id": "x", "text": "teach", "syllabus": {"claimId": "c", "section": 0, "ask": "solve"}}, "syllabus"),
    ({"type": "chair", "id": "x", "text": "t", "proposals": [{"id": "p1", "kind": "tutor"}]}, "names its subject"),
])
def test_the_tutor_events_are_checked(ev, why):
    got = validate(ev)
    assert got and why in got, got


@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path)


async def test_the_tutor_button_opens_a_tutor_page_linked_both_ways(aiohttp_client, app):
    client = await aiohttp_client(app)
    await client.post("/api/boards/t/pages")                                           # page 1, a research page
    r = await client.post("/api/boards/t/pages", json={"kind": "tutor", "subject": "  étale   cohomology ", "origin": {"page": "1"}})
    d = await r.json()
    assert r.status == 201 and d == {"board": "t", "page": "2", "kind": "tutor"}
    two = await (await client.get("/api/pages/t/2")).json()
    assert two["page"]["kind"] == "tutor" and two["page"]["subject"] == "étale cohomology" and two["page"]["origin"] == {"page": "1"}
    assert [(m["type"], m.get("opens")) for m in two["thread"]] == [("say", "tutor")] and two["thread"][0]["text"] == "Teach me étale cohomology."
    one = await (await client.get("/api/pages/t/1")).json()
    assert one["page"]["tutorPages"] == [{"page": "2", "subject": "étale cohomology"}]
    pages = (await (await client.get("/api/boards/t")).json())["pages"]
    assert [(p["page"], p["kind"]) for p in pages] == [("1", "research"), ("2", "tutor")] and pages[1]["subject"] == "étale cohomology"
    # no tutor page opened from a tutor page, nor from a page that does not exist, nor without a subject
    for body in ({"kind": "tutor", "subject": "x", "origin": {"page": "2"}}, {"kind": "tutor", "subject": "x", "origin": {"page": "9"}},
                 {"kind": "tutor", "subject": " "}, {"kind": "seminar"}):
        assert (await client.post("/api/boards/t/pages", json=body)).status == 400
    # a Chair's offer is taken once, and only one that is in the reply
    r = await client.post("/api/boards/t/pages", json={"kind": "tutor", "subject": "x", "origin": {"page": "1"},
                                                       "via": {"chairId": "ch-none", "proposal": "p1"}})
    assert r.status == 400 and "no tutor proposal" in (await r.json())["error"]


async def test_the_socket_refuses_what_only_the_server_or_an_agent_writes(aiohttp_client, app):
    client = await aiohttp_client(app)
    await client.post("/api/boards/t/pages")
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    for ev, why in (({"type": "page", "id": "pg", "author": "server", "kind": "tutor", "subject": "x"}, "server's"),
                    ({"type": "hint", "id": "h", "claimId": "w", "text": "x", "n": 1}, "agent's record"),
                    ({"type": "say", "id": "s", "text": "Teach me x.", "opens": "tutor"}, "first message")):
        await ws.send_json({"board": "t", "page": "1", **ev})
        got = await ws.receive_json()
        assert got["type"] == "error" and why in got["reason"], got
    await ws.close()


async def test_a_tutor_s_derived_result_is_not_the_mathematician_s_to_sign_or_prove(aiohttp_client, app):
    """The learner cannot judge a formalisation of what they are learning (R-153): a derived row offers no Formalise or
    Prove, and the server refuses their signature and those taps; the Critic's reading stands in place of a signature."""
    client = await aiohttp_client(app)
    await client.post("/api/boards/t/pages")
    await client.post("/api/boards/t/pages", json={"kind": "tutor", "subject": "rings", "origin": {"page": "1"}})
    page = await client.ws_connect("/ws?board=t&page=2")
    agent = await client.ws_connect("/ws?board=t&page=2&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()

    async def reply_to(ws, ev):
        ev = {"board": "t", "page": "2", "t0": 1, **ev}
        await ws.send_json(ev)
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    for tid, label, more in (("t-d", "derived", {}), ("t-r", "remembered", {"cites": "Atiyah–Macdonald, Prop. 1.9"})):
        got = await reply_to(agent, {"type": "text", "id": tid, "via": "chair-ask", "chairId": "ch-1", "author": "chair",
                                     "source": "If $x$ is nilpotent then $1 + x$ is a unit.", "rowKind": "claim", "label": label, **more})
        assert got["type"] == "ack", got
    for cid in ("c-t-d", "c-t-r"):
        got = await reply_to(agent, {"type": "statement", "id": f"st-{cid}", "claimId": cid, "author": "formaliser", "name": "R",
                                     "theorem": "r", "lean": "theorem r : True := by sorry", "readback": "…", "preambleDecls": 0})
        assert got["type"] == "ack", got
    rows = {c["id"]: c for c in (await (await client.get("/api/pages/t/2")).json())["claims"]}
    assert not {"formalise", "prove"} & set(rows["c-t-d"]["buttons"]) and "prove" in rows["c-t-r"]["buttons"]
    for ev in ({"type": "signature", "id": "sg-1", "claimId": "c-t-d", "statementId": "st-c-t-d", "signer": "w"},
               {"type": "request", "id": "rq-1", "claimId": "c-t-d", "verb": "prove"},
               {"type": "request", "id": "rq-2", "claimId": "c-t-d", "verb": "reformalise"}):
        got = await reply_to(page, ev)
        assert got["type"] == "error" and "nothing here is yours to sign" in got["reason"], got
    # the workspace's own job on the derived one goes on
    assert (await reply_to(agent, {"type": "request", "id": "rq-3", "claimId": "c-t-d", "verb": "verify", "author": "chair", "by": "chair"}))["type"] == "ack"
    await page.close(); await agent.close()


# ---- the Chair on a tutor page ----

class Bus:
    page = "2"

    def __init__(self, events):
        self.log = list(events)

    async def events(self):
        return list(self.log)

    async def state(self):
        return fold(self.log)

    async def state_of(self, page):
        return fold(self.log)

    async def pages(self):
        return ["1", "2"]

    async def append(self, ev):
        ev = dict(ev, seq=len(self.log) + 1, ts=10_000 + len(self.log))
        assert validate(ev) is None, validate(ev)
        self.log.append(ev)
        return ev


def test_the_skill_replaces_the_register_and_the_scope_on_a_tutor_page_only():
    sk = chair.skill()
    assert sk["name"] == "tutor" and len(sk["sha"]) == 12 and "textbook" in sk["register"] and "page.syllabus" in sk["scope"]
    say = {"type": "say", "id": "sy", "text": "go on", "seq": 9}
    research = chair.turn_messages([], fold([]), [], [say], page_calls=6)[0]["content"]
    tutoring = chair.turn_messages(tutor_page(), fold(tutor_page()), [], [say], page_calls=6)[0]["content"]
    assert CHAIR_REGISTER in research and sk["register"][:80] not in research
    assert CHAIR_REGISTER not in tutoring and sk["register"][:80] in tutoring and "subject: étale cohomology" in tutoring


def test_a_tutor_turn_names_its_skill_and_offers_no_tutor_page():
    bus = Bus(tutor_page())
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "What do you know of schemes?\n```actions\n"
                    '[{"propose": "task", "text": "I know schemes"}, {"propose": "tutor", "subject": "schemes"}]\n```'}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[1]], log=lambda *a: None))
    reply, told = bus.log[-2], bus.log[-1]
    assert [p["kind"] for p in reply["proposals"]] == ["task"]
    assert told["skill"] == {"name": "tutor", "sha": chair.skill()["sha"]}


def test_a_research_page_may_offer_a_tutor_page():
    _, _, props, _ = chair.actions('Shall we?\n```actions\n[{"propose": "tutor", "subject": "étale cohomology"}]\n```', [])
    assert props == [{"kind": "tutor", "subject": "étale cohomology", "id": "p1"}]


def test_a_tutor_reply_that_states_a_result_is_read_by_the_critic_and_revised_once():
    bus = Bus(tutor_page())
    llm = FakeLLM([{"tag": "chair", "match": "objects", "reply": "**Theorem.** Every étale morphism is flat and unramified (derived)."},
                   {"tag": "chair", "match": "", "reply": "**Theorem.** Every étale morphism is flat (remembered)."}], Ledger())
    critic = FakeLLM([{"tag": "tutor.critic", "match": "unramified", "reply": '{"verdict": "agrees", "objections": []}'},
                      {"tag": "tutor.critic", "match": "", "reply": '{"verdict": "objects", "objections": [{"text": "it is also unramified", "severity": "gap"}]}'}],
                     Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[1]], log=lambda *a: None, critic_llm=critic))
    reply = bus.log[-2]
    assert "unramified" in reply["text"] and reply["checked"]["verdict"] == "agrees" and reply["checked"]["revised"] is True
    assert len(critic.calls) == 2 and fold(bus.log)["thread"][-1]["checked"]["objections"] == []


def test_a_tutor_reply_without_a_stated_result_is_not_read_first():
    bus = Bus(tutor_page())
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "What do you already know of schemes?"}], Ledger())
    critic = FakeLLM([], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[1]], log=lambda *a: None, critic_llm=critic))
    assert not critic.calls and "checked" not in bus.log[-2]


def test_a_research_reply_is_never_read_first():
    bus = Bus([{"type": "say", "id": "sy-1", "author": "w", "text": "?", "source": "keyboard", "seq": 1, "ts": 1}])
    bus.page = "1"
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "By the Theorem of Bézout, yes."}], Ledger())
    critic = FakeLLM([], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[0]], log=lambda *a: None, critic_llm=critic))
    assert not critic.calls and "checked" not in bus.log[-2]


# ---- the syllabus ----

def syllabus_page():
    secs = ["Sites and sheaves", "Étale morphisms", "Cohomology"]
    return tutor_page(stroke(1), stroke(2),
                      row("c-y", "syllabus", "Syllabus\n1. Sites and sheaves", 1, sections=secs),
                      row("c-e", "example", "The étale site of a point.", 2),
                      {"type": "say", "id": "sy-t", "author": "w", "text": "Teach me section 2", "source": "keyboard", "seq": 200, "ts": 200,
                       "syllabus": {"claimId": "c-y", "section": 1, "ask": "teach"}},
                      {"type": "say", "id": "sy-x", "author": "w", "text": "An exercise on section 3", "source": "keyboard", "seq": 201, "ts": 201,
                       "syllabus": {"claimId": "c-y", "section": 2, "ask": "exercise"}},
                      {"type": "chair", "id": "ch-1", "author": "chair", "text": "Section 2 …", "sayIds": ["sy-t", "sy-x"], "seq": 202, "ts": 202})


def test_the_syllabus_has_its_ref_its_sections_and_what_was_taught():
    st = fold(syllabus_page())
    y = next(c for c in st["claims"] if c["kind"] == "syllabus")
    assert y["ref"] == "y1" and y["sections"][1] == "Étale morphisms" and y["taught"] == [1]      # an exercise tap teaches nothing


def test_the_syllabus_is_told_to_no_job():
    st = fold(syllabus_page())
    e = next(c for c in st["claims"] if c["kind"] == "example")
    assert "Sites and sheaves" not in page_context(e, st["claims"]) and "y1" not in page_context(e, st["claims"])
    assert "sections: 1. Sites and sheaves" in chair.rows_block(st)                   # the tutor itself reads it


def test_the_named_theorems_say_so_when_the_index_is_not_here(tmp_path):
    search, get = chair.named_tools(db=tmp_path / "none.sqlite")
    assert "not on this machine" in asyncio.run(search.handler({"query": "Hilbert"}))


def test_the_named_theorems_carry_the_licence(monkeypatch):
    from corpus import names
    e = {"id": "pw1", "title": "Bézout's Identity", "kind": "theorem", "text": "Let a, b …", "url": "https://proofwiki.org/wiki/Bézout's_Identity",
         "licence": names.LICENCE["pw"]}
    monkeypatch.setattr(names, "available", lambda db=None: True)
    monkeypatch.setattr(names, "find", lambda title, db=None: [e])
    _, get = chair.named_tools()
    out = asyncio.run(get.handler({"title": "Bézout's Identity"}))
    assert "CC BY-SA" in str(out) and "proofwiki.org" in str(out)


def test_a_tutor_write_takes_an_exercise_with_its_section_and_level():
    tools = {t.name: t for t in chair.task_tools(Bus(tutor_page()), chair.Task(), "ch-x", chair.Ticker(Bus([]), []), tutoring=True)}
    assert "page.syllabus" in tools and "exercise" in json.dumps(tools["page.write"].parameters)
    research = {t.name for t in chair.task_tools(Bus([]), chair.Task(), "ch-x", chair.Ticker(Bus([]), []))}
    assert "page.syllabus" not in research


def test_taught_needs_a_reply_that_answered_the_tap():
    thread = [{"type": "say", "id": "a", "syllabus": {"claimId": "y", "section": 0, "ask": "teach"}},
              {"type": "chair", "id": "r", "sayIds": ["a"], "error": "502"}]
    assert tutor.taught(thread, "y") == []
    assert tutor.taught(thread + [{"type": "chair", "id": "r2", "sayIds": ["a"]}], "y") == [0]


def test_the_chairs_typed_row_is_a_region_that_moves_with_its_ink():
    """The ink the Chair writes must be movable, so its typed ink is a region of its own, read already (its row is the
    one the server wrote on it), and a move takes the region and the ink."""
    from server import typed
    from server.app import asked_row
    text = typed.materialise({"type": "text", "id": "t-1", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "board": "t", "page": "2",
                              "source": "Show that $1 \\le n$.", "rowKind": "exercise", "x": 100, "y": 200, "size": 22, "colour": "graphite"})
    evs = [dict(text, seq=1)]
    evs.append(dict(asked_row(evs[0], fold(evs)), seq=2))
    st = fold(evs)
    reg = next(r for r in st["regions"] if r["lassoId"] == "t-1")
    assert reg["state"] == "done" and reg["claimIds"] == ["c-t-1"] and len(reg["strokeIds"]) == len(text["strokes"])
    moved = fold(evs + [{"type": "move", "id": "m", "lassoId": "t-1", "strokeIds": reg["strokeIds"], "dx": 0, "dy": 50, "seq": 3}])
    reg2 = next(r for r in moved["regions"] if r["lassoId"] == "t-1")
    assert reg2["polygon"][0][1] == reg["polygon"][0][1] + 50
    gone = fold(evs + [{"type": "forget", "id": "f", "claimId": "c-t-1", "seq": 3}])
    assert not any(r["lassoId"] == "t-1" for r in gone["regions"]) and len(gone["strokes"]) == len(text["strokes"])     # the ink stays
