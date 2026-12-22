"""A request refused for want of consent reaches the mathematician (R-107): one notice per component in the Chair's
conversation, written by code from the component, whichever job was refused and from whichever thread; and the agent that
asked is told why."""

import asyncio
import json

import pytest

from agents import chair, librarian, notices
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import consent
from server.migrate import header
from server.store import PageStore, fold, validate
from server.updates import chair_pending
from test_chair_task import Bus


def thread(bus):
    return [e for e in fold(bus.log)["thread"] if e.get("role") == "notice"]


async def until(condition):
    async with asyncio.timeout(20):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.fixture(autouse=True)
def no_hook_left():
    token = consent.REFUSED.set(None)
    yield
    consent.REFUSED.reset(token)


async def test_a_refused_lookup_is_told_to_the_agent_and_noticed_once():
    consent.save({"web_research": False})
    bus, online = Bus(), librarian.Online(egress=None, sandbox_url="")
    notices.listen(bus)
    ok, why = await librarian.may_look_outside(bus, online, True, component="web_research")
    assert not ok and "→ Web research." in why
    await until(lambda: thread(bus))
    (n,) = thread(bus)
    assert n["component"] == "web_research" and n["locked"] is False and n["author"] == "chair"
    assert "The Librarian did not look for the full text" in n["text"] and "Web research is off. You can allow it in the settings" in n["text"]
    await librarian.may_look_outside(bus, online, True, component="web_research")
    consent.save({"literature": False})
    await librarian.may_look_outside(bus, online, True)
    await until(lambda: len(thread(bus)) == 2)
    assert [n["component"] for n in thread(bus)] == ["web_research", "literature"], "one notice per component, not one per request"
    assert consent.load()["web_research"] is False, "a notice ticks nothing"


async def test_without_a_tap_nothing_was_asked_for_and_nothing_is_noticed():
    consent.save({"web_research": False})
    bus = Bus()
    said = []
    consent.REFUSED.set(lambda c, what: said.append(c))
    ok, why = await librarian.may_look_outside(bus, librarian.Online(egress=None, sandbox_url=""), False, component="web_research")
    assert not ok and "only on a tap" in why and said == []


async def test_a_refusal_in_a_thread_and_in_a_job_of_the_loop_is_noticed_on_its_page():
    bus = Bus()
    notices.listen(bus)

    async def job():                        # the gateway's client runs in a thread of its own (corpus/egress.py)
        await asyncio.to_thread(consent.refused, "mathlib_search")
    await asyncio.create_task(job())
    consent.refused("None")                 # a refusal that names no component is nobody's notice
    await until(lambda: thread(bus))
    assert [n["component"] for n in thread(bus)] == ["mathlib_search"]


async def test_the_model_client_and_the_kernel_and_the_sandbox_say_what_was_refused():
    from agents.kernel_client import KernelClient
    from agents.llm import consent_refused
    from sandbox.client import SandboxClient
    said = []
    consent.REFUSED.set(lambda c, what: said.append(c))
    consent_refused(json.dumps({"error": {"message": "broker: consent: …", "type": "consent", "component": "web_research"}}))
    consent_refused(json.dumps({"error": {"message": "no", "type": "broker_error"}}))
    consent_refused("<html>")
    with pytest.raises(consent.NotAllowed):
        await KernelClient("", headers={})._post("/compile", {})
    assert "No locally hosted sandbox" in (await SandboxClient("", headers={}).run("1"))["error"]
    assert said == ["web_research", "kernel", "experiments"]


async def test_the_chair_asked_for_a_web_search_puts_the_notice_with_its_link():
    consent.save({"web_research": False})
    bus = Bus()
    tool = chair.consent_tool(bus)
    said = await tool.handler({"component": "web_research"})
    assert "A notice that says so, with a link" in said and "do not try it another way" in said
    assert [n["component"] for n in thread(bus)] == ["web_research"]
    assert "An earlier notice" in await tool.handler({"component": "web_research"}) and len(thread(bus)) == 1
    with pytest.raises(ValueError, match="one of models"):
        await tool.handler({"component": "telepathy"})
    consent.save({"web_research": True})
    assert "on already" in await tool.handler({"component": "web_research"})


def test_the_chair_is_told_which_check_marks_are_off():
    bus = Bus()
    say = {"type": "say", "id": "sy", "text": "search the web", "seq": 99}

    def told():
        return chair.turn_messages(bus.log, fold(bus.log), [], [say], page_calls=6)[1]["content"]
    assert "Check-marks that are off" not in told()
    consent.save({"web_research": False, "telemetry": False})
    assert "or not at all: Web research (web_research). If what you are asked needs one of them, call settings.consent" in told()


@pytest.mark.parametrize("on, reply, noticed", [
    (False, "I can't look for blog posts: web research is off.", True), (False, "A web search is not possible here.", True),
    (True, "Web research is on, but I have no web search of my own yet.", False), (False, "The identity is unique.", False)])
async def test_a_reply_that_speaks_of_a_web_search_while_it_is_off_brings_the_notice_whatever_the_model_called(on, reply, noticed):
    """Seen live: the model said that web research was off and did not call settings.consent, so no link appeared."""
    consent.save({"web_research": on})
    bus = Bus()
    for i in (1, 2):                                                       # asked twice, noticed once
        bus.log.append({"type": "say", "id": f"sy-{i}", "text": "search the web", "author": "a", "seq": len(bus.log) + 1, "ts": 5000, "board": "t", "page": "1"})
        llm = FakeLLM([{"tag": "chair", "match": "", "reply": reply}], Ledger())
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        assert out["text"] == reply
    assert [n["component"] for n in thread(bus)] == (["web_research"] if noticed else [])


def test_a_notice_is_the_records_and_no_reply():
    ev = {"id": "notice-web_research", "board": "t", "page": "1", "t0": 1, **consent.notice("web_research")}
    assert validate(ev) is None and validate({**ev, "component": "x"}) and validate({**ev, "locked": "no"})
    say = {"type": "say", "id": "sy", "text": "hello"}
    assert chair_pending({"thread": [say, ev]}) is True, "the mathematician's message still waits for its answer"
    assert "(A notice of the workspace's, not yours)" in chair.thread_block([say, ev])
    from agents.report_writer import thread_text
    assert "Web research" not in thread_text([say, ev])


def test_the_server_keeps_a_notice_once(tmp_path):
    log = tmp_path / "t" / "1.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps(header()) + "\n")
    st = PageStore(tmp_path, "t", "1")
    st.append({"id": notices.notice_id("kernel"), "board": "t", "page": "1", "t0": 1, **consent.notice("kernel")})
    assert notices.notice_id("kernel") in st.seqs and [e["component"] for e in st.state()["thread"]] == ["kernel"]
