"""The Chair (agents/chair.py): what a turn is given, that it always ends in a reply and a `told`, the Critic's
reading on request, the events' rules, and the text on how the workspace works, which must name everything the code has."""

import asyncio
import gzip
import json
import re
from pathlib import Path
from server.store import parse_log

import pytest

from agents import chair
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import KINDS_OF_INK
from client_names import TOOLS
from server import consent
from server.app import make_app
from server.store import REQUEST_VERBS, fold, validate
from conftest import as_driver

PAGE = Path(__file__).parent / "fixtures" / "pages" / "sum-free-18.jsonl.gz"


@pytest.fixture(scope="module")
def page18():
    evs = parse_log(gzip.open(PAGE, "rt", encoding="utf-8").read())     # its events, without its format line
    return [e for e in evs if e["seq"] <= 3600]


# ---- the text on the workspace keeps up with the code ----

# every verb, kind of ink, tool and mark, and every component of consent by its label in the gear (R-105)
@pytest.mark.parametrize("name", sorted(set(REQUEST_VERBS) | set(KINDS_OF_INK) | set(TOOLS) | {"open", "proved", "refuted", "known", "paper", "preprint"}
                                        | {c["label"] for c in consent.COMPONENTS.values()}))
def test_the_workspace_text_names_it(name):
    assert re.search(rf"\*\*{re.escape(name)}\*\*", chair.WORKSPACE, re.I), f"agents/workspace.md does not explain {name!r}"


# ---- what a turn is given ----

def test_a_turn_is_given_the_workspace_the_history_the_rows_and_the_conversation(page18):
    state = fold(page18)
    say = {"type": "say", "id": "sy-1", "text": chair.CHAIR_STUCK if hasattr(chair, "CHAIR_STUCK") else "?", "seq": 9999}
    msgs = chair.turn_messages(page18, state, [], [say], page_calls=6)
    system, user = msgs[0]["content"], msgs[1]["content"]
    assert "You are the Chair" in system and "# How this workspace works" in system
    assert "n6 written, note" in user and "given notes n6" in user                    # the history
    assert re.search(r"^c17 \[open\] claim: ", user, re.M)                           # the rows as they stand
    assert re.search(r"^n6 \[open\] note: .* applies to c16", user, re.M)
    assert user.rstrip().endswith(say["text"])
    # the prompt measures about 84 000 characters; the bound sits just above it and grows only with what the Chair is
    # told (its prompt, the text on how the workspace works), each new paragraph raising it by what it adds (the
    # research task's: about 2 550; the dashed proved, R-272: about 550;
    # fetching a source: about 900; a Lean source's review, its
    # sentence and its tool: about 420; the computed proof beside the search, R-271: about 620)
    assert len(system) + len(user) < 84_060


def test_free_prose_is_asked_for_as_markdown_with_latex_between_dollars():
    """The Chair is asked for Markdown in its replies and the Critic in the breakdown, each with LaTeX between dollars
    (R-43); other free prose is read as Markdown without its writer being asked for it."""
    from agents import prompts
    assert "in Markdown with mathematics in LaTeX between dollars (single dollars in a line, double dollars for a displayed formula)" in prompts.CHAIR
    assert "your answer in words (Markdown, not JSON)" in prompts.CHAIR
    assert "Markdown prose, mathematics in LaTeX between dollars" in prompts.CRITIC


def test_every_turn_is_whole():
    """The Chair has no tool that reads an older turn, so none is cut (R-111)."""
    thread = [{"type": "say" if i % 2 == 0 else "chair", "id": f"e{i}", "text": f"message {i} " + "x" * 400} for i in range(10)]
    block = chair.thread_block(thread).splitlines()
    assert len(block) == 10 and all(line.endswith(f"message {i} " + "x" * 400) for i, line in enumerate(block))
    assert "…" not in "".join(block)


# ---- a turn, on a fake bus ----

class Bus:
    page = "1"

    def __init__(self, events):
        self.log = list(events)

    async def events(self):
        return list(self.log)

    async def state(self):
        return fold(self.log)

    async def state_of(self, page):
        return fold(self.log)

    async def pages(self):
        return ["1"]

    async def append(self, ev):
        ev = dict(ev, seq=len(self.log) + 1, ts=10_000 + len(self.log))
        assert validate(ev) is None, validate(ev)
        self.log.append(ev)
        return ev


def say(i, text="Where am I?", **kw):
    return {"type": "say", "id": f"sy-{i}", "author": "author1", "text": text, "source": "keyboard", **kw}


def test_a_turn_ends_in_a_reply_and_a_told(page18):
    bus = Bus(page18 + [dict(say(1), seq=4000, ts=9000)])
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "You are stuck on d28: c16 and c17 state the same thing."}], Ledger())
    s = next(e for e in bus.log if e.get("id") == "sy-1")
    asyncio.run(chair.turn(bus, llm, [s], log=lambda *a: None))
    reply, told = bus.log[-2], bus.log[-1]
    assert reply["type"] == "chair" and reply["role"] == "reply" and reply["sayIds"] == ["sy-1"] and "d28" in reply["text"]
    assert told["type"] == "told" and told["lane"] == "chair" and told["agent"] == "Chair" and "n6" in told["told"]["notes"]
    assert [e["type"] for e in fold(bus.log)["thread"]][-2:] == ["say", "chair"]


def test_a_page_lookup_goes_on_the_told(page18):
    bus = Bus(page18 + [dict(say(1), seq=4000, ts=9000)])
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": '{"tool": "page.get", "args": {"ref": "d28"}}', "once": True},
                   {"tag": "chair", "match": "", "reply": "d28 is too weak."}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    assert bus.log[-2]["text"] == "d28 is too weak." and bus.log[-1]["pulled"][0]["tool"] == "page.get"


def test_a_failed_model_still_ends_in_a_reply(page18):
    bus = Bus(page18 + [dict(say(1), seq=4000, ts=9000)])
    class Down:
        model = "down"

        async def chat(self, *a, **kw):
            return {"content": None, "error": "502 from the provider"}
    llm = Down()
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    assert bus.log[-2]["type"] == "chair" and bus.log[-2].get("error") and bus.log[-1]["status"].startswith("failed")


def test_the_critic_reads_a_reply_when_asked(page18):
    reply = {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": ["sy-1"], "text": "c16 and c17 state the same thing."}
    bus = Bus(page18 + [dict(say(1), seq=4000, ts=9000), dict(reply, seq=4001, ts=9001), dict(say(2, "Check that with the Critic", critic="ch-1"), seq=4002, ts=9002)])
    llm = FakeLLM([{"tag": "chair.critic", "match": "", "reply": '{"verdict": "agrees", "text": "Both say one entry above 1 remains."}'}], Ledger())
    asyncio.run(chair.critic(bus, llm, bus.log[-1], log=lambda *a: None))
    c = bus.log[-2]
    assert c["role"] == "critic" and c["replyTo"] == "ch-1" and c["verdict"] == "agrees" and "one entry" in c["text"]


# ---- the events ----

@pytest.mark.parametrize("bad, why", [
    ({"type": "say", "id": "s", "text": ""}, "say needs a text"),
    ({"type": "say", "id": "s", "text": "x", "source": "telepathy"}, "source"),
    ({"type": "chair", "id": "c", "text": "x", "role": "boss"}, "role"),
    ({"type": "chair", "id": "c", "text": "x", "role": "critic"}, "verdict"),
    ({"type": "chair", "id": "c", "text": "x", "marks": ["proved"]}, "mark"),
])
def test_malformed_conversation_events_are_refused(bad, why):
    assert why in (validate(bad) or "")


@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path, recogniser={})


async def test_only_the_mathematician_says_and_only_the_agents_chair(aiohttp_client, app):
    client = await aiohttp_client(app)
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()

    async def reply_to(ws, ev):
        await ws.send_json(ev)
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    assert (await reply_to(page, {**say(1), "board": "t", "page": "1", "t0": 1}))["type"] == "ack"
    assert (await reply_to(page, {"type": "chair", "id": "ch-x", "board": "t", "page": "1", "author": "chair", "text": "hi"}))["type"] == "error"
    assert (await reply_to(agent, {**say(2), "board": "t", "page": "1", "t0": 1}))["type"] == "error"
    assert (await reply_to(agent, {"type": "chair", "id": "ch-1", "board": "t", "page": "1", "author": "chair", "role": "reply", "sayIds": ["sy-1"], "text": "hi"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    assert [e["id"] for e in state["thread"]] == ["sy-1", "ch-1"]
    await page.close(); await agent.close()


def test_the_critic_is_shown_the_reply_s_buttons_and_the_rows_as_they_stood(page18, monkeypatch):
    """The Critic must not object that a reply "shows no replacement text" when the replacement is a button under it, or
    that the Chair "invented" rows forgotten after the reply."""
    state = fold(page18)
    row = next(c for c in state["claims"] if c.get("ref") == "c16")
    reply = {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": ["sy-1"], "text": "Here it is, replacing c16:",
             "proposals": [{"kind": "row", "rowKind": "claim", "text": "One entry above 1 remains.", "beside": "c16", "replaces": "c16", "id": "p1"}]}
    bus = Bus(page18 + [dict(say(1), seq=4000, ts=9000), dict(reply, seq=4001, ts=9001),
                        {"type": "forget", "id": "f-1", "author": "author1", "claimId": row["id"], "seq": 4002, "ts": 9002, "board": "t", "page": "1"},
                        dict(say(2, "Check that with the Critic", critic="ch-1"), seq=4003, ts=9003)])
    seen = []
    real = chair.run_with_tools

    async def spy(llm, messages, *a, **kw):
        seen.append(messages[-1]["content"])
        return await real(llm, messages, *a, **kw)
    monkeypatch.setattr(chair, "run_with_tools", spy)
    llm = FakeLLM([{"tag": "chair.critic", "match": "", "reply": '{"verdict": "agrees", "text": "Complete."}'}], Ledger())
    asyncio.run(chair.critic(bus, llm, bus.log[-1], log=lambda *a: None))
    got = seen[0]
    assert "Under the reply, as buttons the mathematician may tap:\n- Replace c16 by a claim: One entry above 1 remains." in got
    then, now = got.split("The rows now (changed since):")
    assert "\nc16 [" in then.split("The mathematician asked:")[0] and "\nc16 [" not in now.split("The mathematician asked:")[0]
    assert "a row forgotten since was there then" in chair.CHAIR_CRITIC


def test_the_chair_explains_a_change_of_row_and_points_to_where_a_thing_can_be_done(page18):
    """A mathematician asking to rewrite rows is told that a row is replaced, never edited; one giving an arXiv id is
    pointed to the Papers panel, not told "I have no network". Both rules are in what every turn is given."""
    system = chair.turn_messages(page18, fold(page18), [], [say(1)], page_calls=6)[0]["content"]
    assert "a row is never edited, it is replaced, and the old row is forgotten with the replacement" in system
    assert "say where in the workspace it can be done" in system and "Papers panel" in system
    assert "Never wait for the work you started" in system and "page.wait" not in system


def test_a_question_the_chair_wrote_is_cut_only_where_page_get_reads_it_whole():
    from agents.views import unreadable_cuts
    text = chair.started_text("Is it true that " + "x " * 400, "q3")
    msgs = [{"role": "user", "content": text}]
    assert "page.get q3 reads it whole" in text and unreadable_cuts(msgs, frozenset({"page.get", "page.search"})) == []
    assert chair.started_text("short", "q3") == "short"


def test_the_chair_is_told_the_task_s_counts_as_the_tools_hold_it_to_them():
    """The task's tools refuse a seventh row written or job started (`TASK_WRITES`, `TASK_JOBS`) as well as the steps
    past `TASK_STEPS`: the prompt says all three, with the budget's numbers, and nothing in a reviewed change."""
    from agents import chair
    from agents.prompts import tool_form
    say_ = {"id": "sy-1", "type": "say", "text": "Write it down.", "seq": 2}
    system = chair.turn_messages([], {"claims": []}, [], [say_], page_calls=6, task_steps=12, task_writes=4, task_jobs=3)[0]["content"]
    text, native = tool_form(system, False), tool_form(system, True)
    assert "(one call per reply; at most 12 in all, of them at most 4 rows written and 3 jobs started)" in text
    assert "(page_write, page_ask, page_hint, page_section, page_do, page_fetch, page_review), at most 12 calls in all, of them at most 4 rows written and 3 jobs started;" in native
    plain = chair.turn_messages([], {"claims": []}, [], [say_], page_calls=6)[0]["content"]
    assert (f"at most {chair.TASK_STEPS} in all, of them at most {chair.TASK_WRITES} rows written and {chair.TASK_JOBS} "
            "jobs started") in plain
    review = chair.turn_messages([], {"claims": []}, [], [say_], page_calls=6, task_steps=chair.REVIEW_UNBOUNDED,
                                 reviewing=True)[0]["content"]
    assert "(one call per reply):" in tool_form(review, False) and str(chair.REVIEW_UNBOUNDED) not in review
    assert "(page_write, page_ask, page_hint, page_section, page_do, page_fetch, page_review); you follow up" in tool_form(review, True)


def test_a_remembered_result_the_librarian_did_not_look_up_is_said_so_not_as_nothing_found(monkeypatch):
    """`look_up` looks up at most `cap` rows a turn; the Critic is told of the ninth that nobody looked it up."""
    from agents import chair

    class Tick:
        async def step(self, text):
            pass

    class Bus:
        async def append(self, ev):
            return ev
    rows = [{"id": f"c-{i}", "ref": f"c{i}", "prose": f"result {i}", "kind": "claim", "proposedBy": "chair", "label": "remembered"}
            for i in range(1, 10)]

    async def remembered(bus, c, said, **kw):
        return None, None
    monkeypatch.setattr("agents.librarian.remembered", remembered)
    found: dict = {}
    asyncio.run(chair.look_up(Bus(), rows, found, tools={"librarian_llm": object()}, asked=True, tick=Tick(), cap=8))
    assert len(found) == 8 and "c-9" not in found
    told = chair.results_block(rows, [], found)
    lines = told.split("\n- ")
    assert "the Librarian looked it up: nothing found" in lines[1]
    assert "c9 (remembered): result 9\n  the Librarian did not look it up: judge the reference from your own knowledge" in told
    assert told.count("did not look it up") == 1
