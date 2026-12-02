"""A call that a provider fails is asked once more of another (fast; a local aiohttp server stands in for OpenRouter).

OpenRouter routes one model to many providers, and some serve it badly for one kind of call: no answer to a call that
carries an image, a stream ended in the middle of the reasoning, a reply with nothing in it. The client names the
provider that failed the call and asks again with that provider left out, once.
"""

import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import llm as L
from agents.ledger import Ledger
from agents.llm import LLM

USAGE = {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}


async def router(hosts: dict[str, str], *, named_late: bool = True):
    """OpenRouter with `hosts`, {provider: how it serves}, routing each call to the first one not ignored:
    "good" answers; "silent" sends keep-alives only and its stream never names it; "starts" names itself in one piece of
    reasoning and then goes silent; "breaks" names itself and closes the stream mid-line; "empty" ends as if finished
    with no content, HTTP 200; "nothing" ends its stream without a line;
    "cut" reasons and then ends as if finished, with no answer.
    Every reply carries its generation's id, and `/generation` names the provider of one (`named_late`: as OpenRouter's
    record does, also for a call that got no data)."""
    bodies, served, asked = [], {}, []

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        ignored = {str(x).lower() for x in (body.get("provider") or {}).get("ignore") or []}
        left = [h for h in hosts if h.lower() not in ignored]
        if not left:
            return web.json_response({"error": {"message": "All providers have been ignored.", "code": 404}}, status=404)
        host, how = left[0], hosts[left[0]]
        gen = f"gen-{len(bodies)}"
        served[gen] = host
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "X-Generation-Id": gen})
        await resp.prepare(req)

        async def say(chunk):
            await resp.write(f"data: {json.dumps({'model': 'm', 'provider': host, **chunk})}\n\n".encode())
        try:
            if how == "good":
                await say({"choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]})
                await say({"choices": [], "usage": USAGE})
            elif how in ("silent", "starts"):
                if how == "starts":
                    await say({"choices": [{"delta": {"reasoning": "Let me see. "}}]})
                for _ in range(100):
                    await resp.write(b": OPENROUTER PROCESSING\n\n")
                    await asyncio.sleep(0.1)
            elif how == "breaks":
                await say({"choices": [{"delta": {"reasoning": "Let me see. "}}]})
                req.transport.close()
                return resp
            elif how == "empty":
                await say({"choices": [{"delta": {"content": None}, "finish_reason": "stop"}]})
                await say({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 0, "cost": 0.0}})
            elif how == "cut":
                await say({"choices": [{"delta": {"reasoning": "First I transcribe the left side of the inequality. " * 3}, "finish_reason": "stop"}]})
                await say({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 40, "cost": 0.001,
                                                    "completion_tokens_details": {"reasoning_tokens": 40}}})
            await resp.write(b"data: [DONE]\n\n")
        except (ConnectionResetError, RuntimeError):
            pass
        return resp

    async def generation(req):
        asked.append(req.query.get("id"))
        if not named_late:
            return web.json_response({"error": {"message": "not found"}}, status=404)
        return web.json_response({"data": {"id": req.query.get("id"), "provider_name": served.get(req.query.get("id"))}})

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    app.router.add_get("/generation", generation)
    srv = TestServer(app)
    await srv.start_server()
    return srv, bodies, asked


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(L, "WHO_SERVED_WAITS", (0.01, 0.01))


def client(srv, logs=None, **cfg):
    ledger = Ledger()
    return LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "idle_s": 0.4, **cfg}, {}, ledger, name="reader",
               log=(logs.append if logs is not None else lambda _l: None)), ledger


def ignores(bodies):
    return [(b.get("provider") or {}).get("ignore") for b in bodies]


ASK = [{"role": "user", "content": "Transcribe page 1."}]


async def test_a_silent_provider_is_named_by_the_generation_record_and_the_call_asked_of_another():
    """An image sent to a provider that never answers it: the stream names nobody, the record of the generation does,
    and the second asking leaves that provider out."""
    srv, bodies, asked = await router({"DigitalOcean": "silent", "Alibaba": "good"})
    try:
        logs = []
        llm, ledger = client(srv, logs)
        r = await llm.chat(ASK, image_png=b"\x89PNG", tag="reader")
        assert r["content"] == "the answer" and r["provider"] == "Alibaba", r
        assert ignores(bodies) == [None, ["DigitalOcean"]] and asked == ["gen-1"]
        assert r["seconds"] >= 0.4, "the wait on the silent provider is the call's too"
        assert any("no answer for 0.4 s · m via DigitalOcean" in l and "asked again without DigitalOcean" in l for l in logs), logs
        assert ledger.summary()["by_provider"] == {"m": {"DigitalOcean": {"calls": 1, "errors": 1}, "Alibaba": {"calls": 1, "errors": 0}}}
    finally:
        await srv.close()


async def test_the_second_asking_says_on_its_row_why_it_is_one():
    srv, _bodies, _asked = await router({"DigitalOcean": "silent", "Alibaba": "good"})
    try:
        ticks = []

        async def on_tokens(c):
            ticks.append(c)
        llm, _ = client(srv)
        await llm.chat(ASK, tag="reader", on_tokens=on_tokens)
        assert ticks[-1]["final"] and ticks[-1]["note"] == "no answer for 0.4 s from DigitalOcean; asked elsewhere", ticks
    finally:
        await srv.close()


async def test_a_provider_that_began_and_went_silent_is_named_by_its_own_stream():
    srv, bodies, asked = await router({"Baidu": "starts", "Novita": "good"})
    try:
        llm, _ = client(srv)
        r = await llm.chat(ASK, tag="genius")
        assert r["content"] == "the answer" and ignores(bodies) == [None, ["Baidu"]] and asked == [], (r, asked)
    finally:
        await srv.close()


async def test_a_stream_that_breaks_is_asked_of_another_provider():
    srv, bodies, _asked = await router({"Phala": "breaks", "Novita": "good"})
    try:
        llm, _ = client(srv)
        r = await llm.chat(ASK, tag="genius")
        assert r["content"] == "the answer" and ignores(bodies) == [None, ["Phala"]], r
    finally:
        await srv.close()


async def test_silent_twice_is_a_failure_that_names_both_and_there_is_no_third_asking():
    srv, bodies, _asked = await router({"DigitalOcean": "silent", "Baidu": "silent", "Alibaba": "good"})
    try:
        llm, ledger = client(srv)
        r = await llm.chat(ASK, tag="reader")
        assert r["content"] is None and len(bodies) == 2, r
        assert r["error"] == ("TimeoutError: nothing came for 0.4 s from Baidu; asked twice, the first time no answer for 0.4 s "
                              "from DigitalOcean"), r["error"]
        assert r["provider"] == "Baidu" and ledger.errors == 2
    finally:
        await srv.close()


async def test_a_silence_nothing_names_is_still_asked_again():
    """Without the record the provider is not known: the call is asked again all the same, wherever it is routed."""
    srv, bodies, asked = await router({"DigitalOcean": "silent"}, named_late=False)
    try:
        logs = []
        llm, ledger = client(srv, logs)
        r = await llm.chat(ASK, tag="reader")
        assert r["content"] is None and ignores(bodies) == [None, None] and len(asked) == 4, (r, asked)
        assert any("nothing named the provider" in l for l in logs), logs
        assert ledger.summary()["by_provider"] == {"m": {"not named": {"calls": 2, "errors": 2}}}
    finally:
        await srv.close()


async def test_the_last_allowed_host_is_never_left_out():
    srv, bodies, _asked = await router({"DigitalOcean": "silent"})
    try:
        logs = []
        llm, _ = client(srv, logs, provider={"only": ["digitalocean"]})
        await llm.chat(ASK, tag="reader")
        assert ignores(bodies) == [None, None] and bodies[1]["provider"] == {"only": ["digitalocean"]}
        assert any("every allowed host of m has failed this call" in l for l in logs), logs
    finally:
        await srv.close()


async def test_an_empty_reply_is_asked_elsewhere_and_told_nothing():
    """HTTP 200 with nothing in it is the provider's failure: the second asking is the first one again, with no note
    about an attempt that reasoned and went nowhere."""
    srv, bodies, _asked = await router({"StreamLake": "empty", "Alibaba": "good"})
    try:
        llm, ledger = client(srv)
        r = await llm.chat([{"role": "system", "content": "You read."}, *ASK], tag="reader")
        assert r["content"] == "the answer" and "runaway_note" not in r, r
        assert ignores(bodies) == [None, ["StreamLake"]]
        assert bodies[1]["messages"] == bodies[0]["messages"] and bodies[1]["max_tokens"] == bodies[0]["max_tokens"]
        assert ledger.summary()["by_provider"]["m"]["StreamLake"] == {"calls": 1, "errors": 1}
    finally:
        await srv.close()


async def test_a_reply_without_a_line_is_empty_and_named_by_the_generation_record():
    srv, bodies, asked = await router({"StreamLake": "nothing", "Alibaba": "good"})
    try:
        llm, _ = client(srv)
        r = await llm.chat(ASK, tag="reader")
        assert r["content"] == "the answer" and ignores(bodies) == [None, ["StreamLake"]] and asked == ["gen-1"], (r, asked)
    finally:
        await srv.close()


async def test_empty_twice_is_said_as_empty():
    srv, bodies, _asked = await router({"StreamLake": "empty", "Baidu": "empty"})
    try:
        llm, _ = client(srv)
        r = await llm.chat(ASK, tag="reader")
        assert r["content"] is None and len(bodies) == 2
        assert r["error"] == "an empty reply from Baidu; asked twice, the first time an empty reply from StreamLake", r["error"]
    finally:
        await srv.close()


async def test_a_reply_ended_mid_thought_is_asked_elsewhere_as_it_was_asked():
    srv, bodies, _asked = await router({"Chutes": "cut", "Alibaba": "good"})
    try:
        llm, _ = client(srv, reasoning={"effort": "low"})
        r = await llm.chat(ASK, tag="genius")
        assert r["content"] == "the answer" and "runaway_note" not in r, r
        assert ignores(bodies) == [None, ["Chutes"]] and bodies[1]["reasoning"] == bodies[0]["reasoning"]
        assert r["cost"] == pytest.approx(0.002), "the cut reply was paid for too"
    finally:
        await srv.close()


async def test_a_server_of_one_s_own_is_not_asked_twice():
    """There is no other provider to route the call to: the silence is the failure, as it is said."""
    srv, bodies, asked = await router({"local": "silent"})
    try:
        llm, _ = client(srv, controlled=True)
        r = await llm.chat(ASK, tag="reader")
        assert r["content"] is None and len(bodies) == 1 and asked == []
        assert r["error"] == "TimeoutError: nothing came for 0.4 s", r["error"]
    finally:
        await srv.close()


async def test_every_asking_after_the_first_keeps_the_call_s_plugins():
    """A web search asked again without its plugin would be answered from the model's memory."""
    srv, bodies, _asked = await router({"DigitalOcean": "silent", "Alibaba": "good"})
    try:
        llm, _ = client(srv)
        await llm.chat(ASK, tag="librarian.web", plugins=[{"id": "web", "max_results": 5}])
        assert [b.get("plugins") for b in bodies] == [[{"id": "web", "max_results": 5}]] * 2
    finally:
        await srv.close()
