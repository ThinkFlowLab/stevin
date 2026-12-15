"""A reply that is nothing but thinking (fast; a local aiohttp server stands in for the model).

DeepSeek reasons whatever the endpoint asks, so a turn configured `reasoning = { enabled = false }` can still spend its
whole room on thinking and come back empty. The retry is not skipped in exactly that case by a guard asking whether
reasoning was requested, or the Critic's breakdown of a proved claim is lost. No call has a token limit of its own
(R-109): both attempts have the room the money's limit gives, here the model's own most.
"""

import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from agents.ledger import Ledger
from agents.llm import LLM, UNKNOWN_MAX_OUT as MOST

ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent


def _reply(content, *, completion, reasoning):
    return {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": completion,
                      "completion_tokens_details": {"reasoning_tokens": reasoning}}}


async def model(script):
    """Serves `script` in order; records the body of every call."""
    calls = []

    async def completions(req):
        calls.append(await req.json())
        return web.json_response(script[min(len(calls) - 1, len(script) - 1)])

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, calls


async def llm_for(srv, cfg=None, **kw):
    return LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", **(cfg or {})}, {}, Ledger(**kw), name="t")


async def test_a_turn_with_reasoning_off_is_asked_again():
    """The model thought and returned nothing although reasoning was off: asked once more, at the same room."""
    srv, calls = await model([_reply("", completion=600, reasoning=600), _reply("the breakdown", completion=200, reasoning=0)])
    try:
        llm = await llm_for(srv, {"reasoning": {"enabled": False}})
        r = await llm.chat([{"role": "user", "content": "x"}], tag="critic")
        assert r["content"] == "the breakdown"
        assert [c["max_tokens"] for c in calls] == [MOST, MOST]
        assert all(c["reasoning"] == {"enabled": False} for c in calls)
    finally:
        await srv.close()


async def test_a_turn_that_asked_for_reasoning_is_asked_again_for_less():
    """The Genius's endpoint names an effort; there the retry asks for less thinking, at the same cap, as before."""
    srv, calls = await model([_reply("", completion=900, reasoning=900), _reply("an answer", completion=300, reasoning=10)])
    try:
        llm = await llm_for(srv, {"reasoning": {"effort": "medium"}, "retry_reasoning": {"effort": "low"}})
        r = await llm.chat([{"role": "user", "content": "x"}], tag="genius")
        assert r["content"] == "an answer"
        assert [c["reasoning"] for c in calls] == [{"effort": "medium"}, {"effort": "low"}]
        assert [c["max_tokens"] for c in calls] == [MOST, MOST]
    finally:
        await srv.close()


async def test_the_retry_happens_once_and_the_cap_is_never_exceeded():
    srv, calls = await model([_reply("", completion=600, reasoning=600)])
    try:
        llm = await llm_for(srv, {"reasoning": {"enabled": False}})
        r = await llm.chat([{"role": "user", "content": "x"}], tag="critic")
        assert r["content"] is None and len(calls) == 2          # asked twice, never three times
        assert [c["max_tokens"] for c in calls] == [MOST, MOST]
        # and it says why, rather than an empty reply read as "no answer", and what bound it
        assert r["error"] == f"all reasoning, twice: 600 and then 600 of {MOST} tokens (the catalogue did not say; a default), no answer written"
    finally:
        await srv.close()


async def test_a_reply_that_merely_used_its_tokens_is_not_retried():
    srv, calls = await model([_reply("a short answer", completion=600, reasoning=600)])
    try:
        llm = await llm_for(srv, {"reasoning": {"enabled": False}})
        r = await llm.chat([{"role": "user", "content": "x"}], tag="critic")
        assert r["content"] == "a short answer" and len(calls) == 1
    finally:
        await srv.close()


async def test_a_timeout_says_which_wall_it_hit():
    """`str(asyncio.TimeoutError())` is empty: the page must not read "model error: TimeoutError:"."""
    async def slow(_req):
        import asyncio
        await asyncio.sleep(5)
        return web.json_response({})

    app = web.Application()
    app.router.add_post("/chat/completions", slow)
    srv = TestServer(app)
    await srv.start_server()
    try:
        llm = await llm_for(srv, {"timeout_s": 0.2})
        r = await llm.chat([{"role": "user", "content": "x"}], tag="prover")
        assert r["content"] is None and "TimeoutError: nothing came for 0.2 s" in r["error"]
    finally:
        await srv.close()


async def test_a_reply_that_keeps_coming_is_never_cut_however_long():
    """Every call streams and is cut only when it goes silent: a reply trickling in for longer than the
    idle limit, a chunk at a time, is read to its end."""
    import asyncio
    import json as _json

    async def trickle(req):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        for word in ["slow ", "but ", "steady ", "wins"]:
            await asyncio.sleep(0.15)
            await resp.write(f"data: {_json.dumps({'choices': [{'delta': {'content': word}}]})}\n\n".encode())
        await resp.write(f"data: {_json.dumps({'choices': [], 'usage': {'prompt_tokens': 3, 'completion_tokens': 4, 'cost': 0.0001}})}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", trickle)
    srv = TestServer(app)
    await srv.start_server()
    try:
        llm = await llm_for(srv, {"idle_s": 0.4})              # 0.6 s in all, never 0.4 s silent
        r = await llm.chat([{"role": "user", "content": "x"}], tag="t")
        assert r["content"] == "slow but steady wins" and r["cost"] == 0.0001
    finally:
        await srv.close()



# ---- what a call may write, and the effort it asks for ----

def test_a_call_writes_what_the_money_left_buys_up_to_the_models_own_most():
    from agents import llm as m
    m._LIMITS["test/cheap"] = {"max_out": 943718, "out_price": 0.000001}
    m._LIMITS["test/dear"] = {"max_out": 128000, "out_price": 0.00006}
    assert m.out_limit("test/cheap", 0.30) == (300000, "the $0.30 left buys 300000 tokens")
    assert m.out_limit("test/dear", 30.0) == (128000, "the model's own most")
    assert m.out_limit("test/dear", 0.0)[0] == m.MIN_OUT                  # never nothing: the ceiling itself stops the job
    assert m.out_limit("test/unknown", 1.0) == (m.UNKNOWN_MAX_OUT, "the catalogue did not say; a default")


def test_an_effort_the_model_does_not_offer_becomes_the_nearest_it_does():
    from agents.llm import reasoning_for
    deepseek = {"mandatory": False, "supported_efforts": ["max", "high", "low"], "default_effort": "high"}
    assert reasoning_for({"effort": "medium"}, deepseek) == {"effort": "low"}        # between low and high: the lower
    assert reasoning_for({"effort": "xhigh"}, deepseek) == {"effort": "high"}
    assert reasoning_for({"effort": "low"}, deepseek) == {"effort": "low"}
    assert reasoning_for({"enabled": False}, deepseek) == {"enabled": False}
    assert reasoning_for({"effort": "medium"}, {"supported_efforts": ["low", "high"]}) == {"effort": "low"}   # no default: the lower


async def test_a_runaway_is_kept_and_its_retry_told_the_shape_of_the_loop_never_its_words(tmp_path, monkeypatch):
    """A planner call that writes hundreds of thousands of tokens of reasoning and no answer is not asked the same thing
    again. The reasoning is kept with its repeats counted, and the retry is told. The note gives the loop's shape, not its words, and
    no call reads the failed reasoning: a quoted loop primes the retry to repeat it."""
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")
    loop = "We need HasDerivAt.prod for the product of the two components here.\n" * 40
    runaway = {"choices": [{"message": {"content": "", "reasoning": "Let me plan the skeleton.\n" + loop}}],
               "usage": {"prompt_tokens": 20, "completion_tokens": 60000, "completion_tokens_details": {"reasoning_tokens": 60000}}}
    srv, calls = await model([runaway, _reply("{\"lemmas\": []}", completion=50, reasoning=10)])
    try:
        llm = await llm_for(srv, {"reasoning": {"effort": "low"}, "retry_reasoning": {"effort": "low"}})
        r = await llm.chat([{"role": "system", "content": "You plan."}, {"role": "user", "content": "plan it"}], tag="planner")
        assert r["content"] == "{\"lemmas\": []}"
        assert len(calls) == 2, "no call reads the tail of the failed reasoning"
        told = calls[1]["messages"][0]["content"]
        assert told.startswith("You plan.") and "reasoned for 60000 tokens without writing an answer" in told
        assert "one passage 40 times" in told and "HasDerivAt.prod" not in json.dumps(calls[1]["messages"])
        assert r["runaway_note"] == told[len("You plan.\n\n"):]
        (kept,) = r["reasoning_files"]
        text = (tmp_path / "reasoning").rglob("*.txt").__next__().read_text()
        assert kept.endswith(".txt") and "60000 reasoning tokens · no answer written" in text and "repeats: 40×" in text
    finally:
        await srv.close()


async def test_a_long_answered_call_is_kept_too_and_a_short_one_is_not(tmp_path, monkeypatch):
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")
    long = {"choices": [{"message": {"content": "answer", "reasoning": "thinking " * 100}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 51000, "completion_tokens_details": {"reasoning_tokens": 50500}}}
    srv, calls = await model([long, _reply("short", completion=10, reasoning=5)])
    try:
        llm = await llm_for(srv, {"reasoning": {"effort": "low"}})
        assert (await llm.chat([{"role": "user", "content": "x"}], tag="genius"))["reasoning_files"]
        assert "reasoning_files" not in await llm.chat([{"role": "user", "content": "x"}], tag="genius")
    finally:
        await srv.close()


async def _streamed(pieces: list[dict], usage: dict):
    """A model that streams `pieces` (each a chunk without its envelope), then `usage`."""
    async def completions(req):
        await req.json()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        for chunk in [*pieces, {"choices": [], "usage": usage}]:
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv


async def test_every_call_says_which_model_answered_and_who_served_it():
    """The model as the reply names it and its provider end the call's line,
    after the counts, which parse as before."""
    import re
    srv = await _streamed([{"model": "deepseek/v4", "provider": "Parasail", "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}],
                          {"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.0001})
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m"}, {}, Ledger(), name="t", log=logs.append)
        await llm.chat([{"role": "user", "content": "x"}], tag="planner")
        (line,) = [l for l in logs if " out (" in l]
        assert line.endswith(" s · deepseek/v4 via Parasail"), line
        assert re.search(r"(\w[\w.-]*) ([\w.:-]+): (\d+) in, (\d+) out \((\d+) reasoning\), \$([\d.]+), ([\d.]+) s", line)
    finally:
        await srv.close()


@pytest.mark.parametrize("tokens, kept", [(10_001, True), (9_999, False)])
async def test_an_answered_call_of_ten_thousand_reasoning_tokens_is_kept_with_how_it_was_asked(tmp_path, monkeypatch, tokens, kept):
    """Healthy long reasoning is kept from 10 000 tokens, to calibrate the loop detector against; the head
    names who served it and how it was asked."""
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")
    srv = await _streamed([{"model": "deepseek/v4", "provider": "Parasail", "choices": [{"delta": {"reasoning": "thinking "}}]},
                           {"model": "deepseek/v4", "choices": [{"delta": {"content": "answer"}, "finish_reason": "stop"}]}],
                          {"prompt_tokens": 5, "completion_tokens": tokens + 2, "cost": 0.01,
                           "completion_tokens_details": {"reasoning_tokens": tokens}})
    try:
        llm = await llm_for(srv, {"reasoning": {"effort": "low"}})
        r = await llm.chat([{"role": "user", "content": "x"}], temperature=0.4, tag="genius")
        assert r["content"] == "answer" and bool(r.get("reasoning_files")) is kept
        if kept:
            head = next((tmp_path / "reasoning").rglob("*.txt")).read_text().split("-" * 80)[0]
            assert f"deepseek/v4 · {tokens} reasoning tokens · answered" in head
            assert 'served by Parasail · reasoning {"effort": "low"} · temperature 0.4 · finish stop' in head
    finally:
        await srv.close()


@pytest.mark.parametrize("provider", [None, {"only": ["crawl", "fast"], "sort": "throughput"}])
async def test_a_reply_slower_than_the_fifth_percentile_is_cut_and_asked_again_elsewhere(provider):
    """A reply can come at 8.4 tokens a second for 36 minutes where the 5th percentile of calls is about 100. A stream
    that stays under the floor over the window is cut and asked again, without its provider; a model's allowed hosts
    (`[hosts]`) stay with the retry beside the one it avoids."""
    import asyncio as aio
    bodies = []

    async def completions(req):
        bodies.append(await req.json())
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        slow = len(bodies) == 1
        pieces = ["thinking " * 2] * (40 if slow else 3)
        for p in pieces:
            chunk = {"model": "m", "provider": "Crawl" if slow else "Fast", "choices": [{"delta": {"reasoning": p}}]}
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await aio.sleep(0.1 if slow else 0.0)
        for chunk in ({"model": "m", "provider": "Fast", "choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]},
                      {"model": "m", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}}):
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "slow_tokens_per_s": 100, "slow_window_s": 1.0,
                   **({"provider": provider} if provider else {})}, {}, Ledger(), name="t", log=logs.append)
        # a tool call's turn before, its reasoning encrypted by the provider that wrote it: asked
        # without that provider, OpenRouter refuses the whole call with HTTP 400; the retry keeps only the summary
        summary = {"type": "reasoning.summary", "summary": "looked for the lemma"}
        turn = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}],
                "reasoning_details": [{"type": "reasoning.encrypted", "data": "gAAAA"}, summary]}
        msgs = [{"role": "user", "content": "x"}, turn, {"role": "tool", "tool_call_id": "c1", "content": "found"}]
        r = await llm.chat(msgs, tag="sage.rater")
        assert r["content"] == "the answer" and len(bodies) == 2
        assert bodies[0]["messages"][1]["reasoning_details"] == turn["reasoning_details"], "the first ask hands the reasoning back whole"
        assert bodies[1]["messages"][1]["reasoning_details"] == [summary], "asked elsewhere: no encrypted reasoning"
        assert len(turn["reasoning_details"]) == 2, "the caller's messages are left as they were"
        assert bodies[0].get("provider") == provider
        assert bodies[1]["provider"] == {**(provider or {}), "ignore": ["Crawl"]}, "asked again without the provider that crawled"
        assert any("tokens a second for 1 s (under 100)" in l and "without Crawl" in l for l in logs), logs
    finally:
        await srv.close()


async def _keepalive_model(first_chunks: int, keepalive_s: float = 30.0, line: bytes = b": OPENROUTER PROCESSING\n\n"):
    """A model that writes `first_chunks` pieces of reasoning, then only `line` again and again: OpenRouter's keep-alive
    comment, or a data line with nothing in it (megabytes of them, for many minutes)."""
    import asyncio as aio
    calls = []

    async def completions(req):
        calls.append(await req.json())
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        for _ in range(first_chunks):
            await resp.write(f"data: {json.dumps({'model': 'm', 'choices': [{'delta': {'reasoning': 'thinking ' * 50}}]})}\n\n".encode())
        t = 0.0
        try:
            while t < keepalive_s:
                await resp.write(line)
                await aio.sleep(0.1)
                t += 0.1
        except (ConnectionResetError, RuntimeError):
            pass
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, calls


async def test_a_reply_that_goes_on_keepalives_is_cut_by_the_slow_check():
    """A model may write some thousands of tokens, then sit for minutes on keep-alive comments, which reset aiohttp's
    sock_read and would never reach a slow check run on data lines only. Keep-alives count as nothing."""
    import time
    srv, calls = await _keepalive_model(5)
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "slow_tokens_per_s": 100, "slow_window_s": 0.5, "idle_s": 60},
                  {}, Ledger(), name="t", log=lambda _l: None)
        t0 = time.monotonic()
        r = await llm.chat([{"role": "user", "content": "x"}], tag="sage.rater")
        assert r["content"] is None and r["error"].startswith("too slow"), r
        assert time.monotonic() - t0 < 10, "cut within the window each time, not after the keep-alives end"
        assert len(calls) == 3, "asked again, as a slow reply is"
    finally:
        await srv.close()


async def test_keepalives_alone_are_silence():
    """No line of the reply at all, only keep-alives: cut at idle_s, as a silent stream is."""
    import time
    srv, calls = await _keepalive_model(0)
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "idle_s": 1.0}, {}, Ledger(), name="t", log=lambda _l: None)
        t0 = time.monotonic()
        r = await llm.chat([{"role": "user", "content": "x"}], tag="sage.rater")
        assert r["content"] is None and "1 s" in r["error"], r
        assert time.monotonic() - t0 < 5
    finally:
        await srv.close()


EMPTY = b'data: {"model": "m", "choices": [{"delta": {"content": ""}}]}\n\n'


async def test_empty_data_lines_after_a_start_are_cut_by_the_slow_check():
    import time
    srv, calls = await _keepalive_model(5, line=EMPTY)
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "slow_tokens_per_s": 100, "slow_window_s": 0.5, "idle_s": 60},
                  {}, Ledger(), name="t", log=lambda _l: None)
        t0 = time.monotonic()
        r = await llm.chat([{"role": "user", "content": "x"}], tag="sage.rater")
        assert r["content"] is None and r["error"].startswith("too slow") and time.monotonic() - t0 < 10, r
    finally:
        await srv.close()


async def test_empty_data_lines_alone_are_silence():
    import time
    srv, calls = await _keepalive_model(0, line=EMPTY)
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "idle_s": 1.0}, {}, Ledger(), name="t", log=lambda _l: None)
        t0 = time.monotonic()
        r = await llm.chat([{"role": "user", "content": "x"}], tag="sage.rater")
        assert r["content"] is None and "1 s" in r["error"] and time.monotonic() - t0 < 5, r
    finally:
        await srv.close()


async def _long_and_short():
    """A model that answers "short" at once (served by Quick) and keeps reasoning on "long" until it is closed (Steady)."""
    import asyncio as aio

    async def completions(req):
        body = await req.json()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        if body["messages"][-1]["content"] == "short":
            for chunk in ({"model": "m", "provider": "Quick", "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]},
                          {"model": "m", "choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.0001}}):
                await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await resp.write(b"data: [DONE]\n\n")
            return resp
        try:
            k = 0
            while True:
                # a long reasoning that says one thing again now and then, far less often than a loop does (a loop is cut)
                k += 1
                text = "".join(f"Case {k}.{j}: the bound holds for this residue class too.\n" for j in range(29)) \
                    + ("Let me write the statement again.\n" if k % 3 == 0 else "")
                chunk = {"model": "m", "provider": "Steady", "choices": [{"delta": {"reasoning": text}}]}
                await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
                await aio.sleep(0.01)
        except (ConnectionResetError, RuntimeError):
            pass
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv


async def test_a_stopped_call_reports_its_own_size_and_provider_not_the_last_one_begun(tmp_path, monkeypatch):
    """A stopped call is not logged with the size and provider of another call begun after it on the same client (every
    role's client is shared by its jobs). The record is the call's own."""
    import asyncio as aio
    import re
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")
    srv = await _long_and_short()
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m"}, {}, Ledger(), name="sage", log=logs.append)
        long = aio.create_task(llm.chat([{"role": "user", "content": "long"}], tag="sage.corrector"))
        await aio.sleep(0.5)
        assert (await llm.chat([{"role": "user", "content": "short"}], tag="sage.rater"))["content"] == "ok"
        await aio.sleep(0.3)
        long.cancel()
        with pytest.raises(aio.CancelledError):
            await long
        (line,) = [l for l in logs if "stopped after" in l]
        assert line.startswith("sage sage.corrector:") and line.endswith("via Steady"), line
        assert int(re.search(r"about (\d+) tokens out", line).group(1)) > 1000, "the long call's own count, not the short one's 0"
    finally:
        await srv.close()


@pytest.mark.parametrize("seconds, kept", [(0.6, True), (0.0, False)])
async def test_a_stopped_call_keeps_its_reasoning_from_two_thousand_tokens(tmp_path, monkeypatch, seconds, kept):
    """A stop keeps the call's reasoning, so whether it had run away can be read afterwards."""
    import asyncio as aio
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")
    srv = await _long_and_short()
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "reasoning": {"effort": "low"}}, {}, Ledger(),
                  name="sage", log=logs.append)
        long = aio.create_task(llm.chat([{"role": "user", "content": "long"}], temperature=0.2, tag="sage.corrector"))
        await aio.sleep(seconds)
        long.cancel()
        with pytest.raises(aio.CancelledError):
            await long
        files = list((tmp_path / "reasoning").rglob("*.txt"))
        assert bool(files) is kept
        if kept:
            text = files[0].read_text()
            head = text.split("-" * 80)[0]
            assert "sage.corrector" in head and "no answer written" in head and "served by Steady" in head and "finish stopped" in head
            assert "repeats:" in head and "Let me write the statement again." in text
            assert any("the stopped call's reasoning kept in" in l for l in logs)
    finally:
        await srv.close()


async def _hidden_model(comments_s: float, *, encrypted: bool = False, first: str = ""):
    """A model that hides its reasoning, as GPT-6 Astra does: keep-alives only for `comments_s`, then a summary
    (with an encrypted piece if asked), the answer and the usage. `first`: "summary" sends a burst of summary before the
    keep-alives (it came mid-think, 23.5 s before the next text), "answer" a piece of the answer."""
    import asyncio as aio

    async def completions(req):
        await req.json()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        summary = {"model": "astra", "choices": [{"delta": {"reasoning": "**Weighing the cases**"}}]}
        try:
            if first == "summary":
                await resp.write(f"data: {json.dumps(summary)}\n\n".encode())
            elif first == "answer":
                await resp.write(f"data: {json.dumps({'model': 'astra', 'choices': [{'delta': {'content': 'the '}}]})}\n\n".encode())
            t = 0.0
            while t < comments_s:
                await resp.write(b": OPENROUTER PROCESSING\n\n")
                await aio.sleep(0.1)
                t += 0.1
            pieces = [summary, {"model": "astra", "choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]},
                      {"model": "astra", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3000, "cost": 0.01,
                                                                 "completion_tokens_details": {"reasoning_tokens": 2990}}}]
            if encrypted:
                pieces.insert(0, {"model": "astra", "choices": [{"delta": {"reasoning_details": [
                    {"type": "reasoning.encrypted", "data": "gAAAA", "index": 0}]}}]})
            for chunk in pieces:
                await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await resp.write(b"data: [DONE]\n\n")
        except (ConnectionResetError, RuntimeError):
            pass
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv


@pytest.fixture(autouse=True)
def hidden(monkeypatch):
    from agents import llm as llm_mod
    monkeypatch.setattr(llm_mod, "_HIDDEN", {})
    return llm_mod


async def test_a_hidden_model_thinking_on_keepalives_is_not_cut(hidden):
    """GPT-6 Astra: tens of seconds of keep-alives while it thinks, then a summary. Named in [models]
    hidden_reasoning, its keep-alives before the first text are the reply going on (R-50)."""
    hidden.seed_hidden(["astra"])
    srv = await _hidden_model(3.0)
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "astra", "idle_s": 1.0}, {}, Ledger(), name="t", log=lambda _l: None)
        r = await llm.chat([{"role": "user", "content": "x"}], tag="chair")
        assert r["content"] == "the answer", r
    finally:
        await srv.close()


async def test_a_model_is_learned_to_hide_its_reasoning_from_its_reply(hidden):
    """Not named in the config: the first call is cut as silence, the encrypted piece of a reply that did answer marks
    the model, and its later calls survive keep-alives before their text."""
    logs = []
    short, long = await _hidden_model(0.0, encrypted=True), await _hidden_model(3.0)
    try:
        cut = LLM({"url": f"http://127.0.0.1:{long.port}", "model": "astra", "idle_s": 1.0}, {}, Ledger(), name="t", log=logs.append)
        assert (await cut.chat([{"role": "user", "content": "x"}], tag="chair"))["content"] is None, "not yet known: silence"
        first = LLM({"url": f"http://127.0.0.1:{short.port}", "model": "astra", "idle_s": 1.0}, {}, Ledger(), name="t", log=logs.append)
        assert (await first.chat([{"role": "user", "content": "x"}], tag="chair"))["content"] == "the answer"
        assert hidden.hidden_reasoning("astra") and any("hides its reasoning" in l for l in logs)
        r = await cut.chat([{"role": "user", "content": "x"}], tag="chair")
        assert r["content"] == "the answer", r
    finally:
        await short.close()
        await long.close()


async def test_a_hidden_models_summary_mid_think_does_not_end_its_thinking(hidden):
    """A summary may come mid-think, the next text 23.5 s later; with idle_s 20 the call would be cut if the exemption
    ended at the first text. Thinking ends when the answer begins, and the slow check waits for it too."""
    hidden.seed_hidden(["astra"])
    srv = await _hidden_model(3.0, first="summary")
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "astra", "idle_s": 1.0, "slow_tokens_per_s": 100,
                   "slow_window_s": 1.0}, {}, Ledger(), name="t", log=lambda _l: None)
        r = await llm.chat([{"role": "user", "content": "x"}], tag="chair")
        assert r["content"] == "the answer", r
    finally:
        await srv.close()


async def test_a_hidden_models_keepalives_after_its_answer_began_are_silence(hidden):
    """Once the answer is being written, keep-alives alone are silence for every model."""
    hidden.seed_hidden(["astra"])
    srv = await _hidden_model(3.0, first="answer")
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "astra", "idle_s": 1.0, "slow_tokens_per_s": 0}, {}, Ledger(),
                  name="t", log=lambda _l: None)
        r = await llm.chat([{"role": "user", "content": "x"}], tag="chair")
        assert r["content"] is None and "1 s" in r["error"], r
    finally:
        await srv.close()


async def _slow_hosts(hosts: list[str], refuse_all: bool):
    """A model served by `hosts`, every one slow (40 pieces 0.1 s apart); with every host ignored it answers as OpenRouter
    does, HTTP 404 "All providers have been ignored", when `refuse_all`."""
    import asyncio as aio
    bodies = []

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        ignored = set((body.get("provider") or {}).get("ignore") or [])
        left = [h for h in hosts if h not in ignored and h.lower() not in ignored]
        if refuse_all and not left:
            return web.json_response({"error": {"message": "All providers have been ignored. To change your default ignored "
                                                           "providers, visit: https://openrouter.ai/settings/privacy", "code": 404}}, status=404)
        host = left[0] if left else hosts[0]
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        try:
            for _ in range(40):
                chunk = {"model": "m", "provider": host, "choices": [{"delta": {"reasoning": "thinking " * 2}}]}
                await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
                await aio.sleep(0.1)
            for chunk in ({"model": "m", "provider": host, "choices": [{"delta": {"content": "the answer"}, "finish_reason": "stop"}]},
                          {"model": "m", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}}):
                await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await resp.write(b"data: [DONE]\n\n")
        except (ConnectionResetError, RuntimeError):
            pass
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv, bodies


async def test_when_every_provider_is_left_out_the_call_is_asked_again_with_all_of_them_and_waits():
    """A model cut for slowness on every host it has gets OpenRouter's 404 "All providers have been ignored", and the
    prover's turn is lost. Never all of them: the third ask has no
    provider left out and no slow check."""
    srv, bodies = await _slow_hosts(["Azure", "OpenAI"], refuse_all=True)
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "slow_tokens_per_s": 100, "slow_window_s": 1.0},
                  {}, Ledger(), name="t", log=logs.append)
        r = await llm.chat([{"role": "user", "content": "x"}], tag="formaliser.prover")
        assert r["content"] == "the answer", r
        assert [(b.get("provider") or {}).get("ignore") for b in bodies] == [None, ["Azure"], ["Azure", "OpenAI"], None]
        assert any("no provider of m is left" in l and "waiting however slow" in l for l in logs), logs
    finally:
        await srv.close()


async def test_a_model_s_allowed_hosts_are_never_all_left_out():
    """With [hosts] the client knows the hosts: when the last allowed one is slow too, it asks all of them again and waits,
    without first being refused."""
    srv, bodies = await _slow_hosts(["Phala", "Atlas Cloud"], refuse_all=False)
    try:
        logs = []
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m", "slow_tokens_per_s": 100, "slow_window_s": 1.0,
                   "provider": {"only": ["phala", "atlas-cloud"]}}, {}, Ledger(), name="t", log=logs.append)
        r = await llm.chat([{"role": "user", "content": "x"}], tag="genius")
        assert r["content"] == "the answer", r
        assert [(b.get("provider") or {}).get("ignore") for b in bodies] == [None, ["Phala"], None]
        assert bodies[-1]["provider"] == {"only": ["phala", "atlas-cloud"]}
        assert any("every allowed host of m has been slow" in l for l in logs), logs
    finally:
        await srv.close()


async def test_a_web_search_sends_its_plugin_and_its_pages_come_back_as_citations():
    """OpenRouter's web search answers with url_citation annotations, streamed in a delta; they come back as
    `citations`, https only, each URL once."""
    seen = []

    async def completions(req):
        seen.append(await req.json())
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        cite = lambda url, title: {"type": "url_citation", "url_citation": {"url": url, "title": title, "content": "Texte intégral"}}
        for chunk in [{"choices": [{"delta": {"content": "Found it."}}]},
                      {"choices": [{"delta": {"annotations": [cite("https://fr.wikisource.org/wiki/Statique", "Statique — Wikisource"),
                                                              cite("http://plain.example.org/x", "not https"),
                                                              cite("https://fr.wikisource.org/wiki/Statique", "again")]}, "finish_reason": "stop"}]},
                      {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 3, "cost": 0.02}}]:
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m"}, {}, Ledger(), name="t", log=lambda *_: None)
        r = await llm.chat([{"role": "user", "content": "Plateau 1873"}], plugins=[{"id": "web", "max_results": 5}], tag="librarian.web")
        assert seen[0]["plugins"] == [{"id": "web", "max_results": 5}]
        assert r["citations"] == [{"url": "https://fr.wikisource.org/wiki/Statique", "title": "Statique — Wikisource", "content": "Texte intégral"}]
        await llm.chat([{"role": "user", "content": "x"}], tag="t")
        assert "plugins" not in seen[1]                    # a call that asks no search sends no plugin
    finally:
        await srv.close()


async def test_no_call_has_a_token_limit_of_its_own_and_a_reply_stopped_at_the_money_s_says_so():
    """The only limit a call carries is what the money left buys, up to the model's own most (R-109); a reply that
    reached it is said so in the call's line of the log."""
    with pytest.raises(TypeError):
        await LLM({"url": "http://127.0.0.1:9", "model": "m"}, {}, Ledger(), name="t").chat([], max_tokens=10)
    stopped = {**_reply("half an answ", completion=50, reasoning=0)}
    stopped["choices"][0]["finish_reason"] = "length"
    srv, calls = await model([stopped])
    try:
        llm = await llm_for(srv, {"reasoning": {"enabled": False}})
        lines = []
        llm.log = lines.append
        await llm.chat([{"role": "user", "content": "x"}], tag="critic")
        assert calls[0]["max_tokens"] == MOST and any(f"stopped at the limit of {MOST} tokens" in line for line in lines)
    finally:
        await srv.close()



async def test_a_call_stopped_before_anything_came_back_is_charged_nothing(tmp_path, monkeypatch):
    """A stop before the first token (a Chair reply stopped by a new message while the model service was still reading
    its prompt) costs nothing at the model service, and the metering proxy counts nothing for it: the ledger agrees."""
    import asyncio as aio
    from agents import reasoning
    monkeypatch.setattr(reasoning, "DIR", tmp_path / "reasoning")

    async def silent(req):
        await req.json()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(b": OPENROUTER PROCESSING\n\n")
        await aio.sleep(30)
        return resp

    app = web.Application()
    app.router.add_post("/chat/completions", silent)
    srv = TestServer(app)
    await srv.start_server()
    try:
        from agents import llm as llm_mod
        monkeypatch.setitem(llm_mod._LIMITS, "test/priced", {"max_out": 100000, "out_price": 0.000001, "in_price": 0.0000005})
        logs, ledger = [], Ledger()
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "test/priced"}, {}, ledger, name="chair", log=logs.append)
        call = aio.create_task(llm.chat([{"role": "user", "content": "x" * 60000}], tag="chair.followup"))
        await aio.sleep(0.5)
        call.cancel()
        with pytest.raises(aio.CancelledError):
            await call
        assert ledger.cost_usd == 0.0, ledger.cost_usd
        assert any("nothing came back, so nothing charged" in l for l in logs), logs
    finally:
        await srv.close()
