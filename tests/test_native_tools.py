"""The providers' own tool calling: the request offers the tools as JSON Schema, the streamed reply's
`tool_calls` are put together from their pieces, the results go back as `tool` messages, and a model without tool calling
is asked again without them and falls back to the text protocol. Why: the text protocol loses calls to LaTeX
backslashes and can show a model's own call markup as the Chair's answer."""

import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import llm as L
from agents.ledger import Ledger
from agents.llm import LLM, FakeLLM
from agents.tools import Tool, native_args, params, run_with_tools, specs


def sse(chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


async def model_server(handler):
    app = web.Application()
    app.router.add_post("/v1/chat/completions", handler)

    async def models(_r):
        return web.json_response({"data": []})
    app.router.add_get("/v1/models", models)
    srv = TestServer(app)
    await srv.start_server()
    return srv


def client(srv, model="m/tools"):
    L._LIMITS[model] = {"max_out": 100000, "out_price": 0.000001, "in_price": 0.0000005}
    m = LLM({"url": f"http://127.0.0.1:{srv.port}/v1", "model": model}, {}, Ledger(), name="t")
    m.caps = lambda: asyncio.sleep(0, result=None)
    return m


def test_the_tools_are_offered_with_names_providers_allow():
    t = Tool("page.write", None, description="Write a row.", parameters=params(("kind",), kind="its kind", about=("array", "rows")))
    out = specs([t, Tool("page.get", None)])
    assert out[0] == {"type": "function", "function": {"name": "page_write", "description": "Write a row.", "parameters": {
        "type": "object", "properties": {"kind": {"type": "string", "description": "its kind"},
                                         "about": {"type": "array", "items": {"type": "string"}, "description": "rows"}}, "required": ["kind"]}}}
    assert out[1]["function"]["name"] == "page_get"


async def test_a_streamed_tool_call_is_put_together_and_handed_back():
    seen = []

    async def completions(req):
        body = await req.json()
        seen.append(body)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        d = lambda **x: {"model": "m/tools", "choices": [{"delta": x}]}
        await resp.write(sse([d(reasoning="thinking", reasoning_details=[{"type": "reasoning.text", "index": 0, "text": "think"}]),
                              d(reasoning_details=[{"type": "reasoning.text", "index": 0, "text": "ing"}]),
                              d(tool_calls=[{"index": 0, "id": "call_a", "function": {"name": "page_write", "arguments": '{"kind": "claim", '}}]),
                              d(tool_calls=[{"index": 0, "function": {"arguments": '"text": "$\\\\gcd(m,n) = 1$"}'}}]),
                              d(tool_calls=[{"index": 1, "id": "call_b", "function": {"name": "page_get", "arguments": '{"ref": "c1"}'}}]),
                              {"model": "m/tools", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.001}}]).encode())
        return resp
    srv = await model_server(completions)
    try:
        m = client(srv)
        tools = specs([Tool("page.write", None), Tool("page.get", None)])
        r = await m.chat([{"role": "user", "content": "write c1"}], tools=tools, tag="t")
        assert seen[0]["tools"] == tools and seen[0]["tool_choice"] == "auto"
        assert r["tool_calls"] == [{"id": "call_a", "name": "page_write", "arguments": '{"kind": "claim", "text": "$\\\\gcd(m,n) = 1$"}'},
                                   {"id": "call_b", "name": "page_get", "arguments": '{"ref": "c1"}'}]
        assert json.loads(r["tool_calls"][0]["arguments"])["text"] == "$\\gcd(m,n) = 1$"
        msg = r["message"]
        assert msg["role"] == "assistant" and msg["tool_calls"][1]["function"]["name"] == "page_get"
        assert msg["reasoning_details"] == [{"type": "reasoning.text", "index": 0, "text": "thinking"}]     # handed back whole
    finally:
        await srv.close()


async def test_a_model_without_tool_calling_is_asked_again_without_them():
    bodies = []

    async def completions(req):
        body = await req.json()
        bodies.append(body)
        if "tools" in body:
            return web.json_response({"error": {"message": "No endpoints found that support tool use."}}, status=404)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(sse([{"model": "m/notools", "choices": [{"delta": {"content": "plain"}}]}]).encode())
        return resp
    srv = await model_server(completions)
    try:
        m = client(srv, "m/notools")
        r = await m.chat([{"role": "user", "content": "x"}], tools=specs([Tool("page.get", None)]), tag="t")
        assert r["content"] == "plain" and "tools" in bodies[0] and "tools" not in bodies[1]
        await m.chat([{"role": "user", "content": "y"}], tools=specs([Tool("page.get", None)]), tag="t")
        assert "tools" not in bodies[2]                                             # remembered
    finally:
        await srv.close()
        L._TOOLS.pop("m/notools", None)
        L._TOOLS.pop("m/notools:asked", None)


def test_the_loop_runs_native_calls_and_sends_the_results_back_as_tool_messages():
    got = []

    async def write(args):
        got.append(args)
        return "c1 written"
    llm = FakeLLM([{"match": "", "tag": "t", "once": True, "calls": [{"name": "page.write", "args": {"kind": "claim", "text": "$\\gcd$"}},
                                                                    {"name": "page.nope", "args": {}}]},
                   {"match": "", "tag": "t", "reply": "Done: c1."}], Ledger())
    messages = [{"role": "system", "content": "You may use tools."}, {"role": "user", "content": "go"}]
    used = []
    r, why = asyncio.run(run_with_tools(llm, messages, [Tool("page.write", write, parameters=params(("kind", "text"), kind="k", text="t"))],
                                        tag="t", tool_calls=4, used=used))
    assert why is None and r["content"] == "Done: c1." and got == [{"kind": "claim", "text": "$\\gcd$"}]
    assert llm.calls[0]["tools"] == ["page_write"]
    tool_msgs = [m for m in messages if m["role"] == "tool"]
    assert [m["content"] for m in tool_msgs] == ["c1 written", "There is no tool page_nope; nothing was run."]
    assert messages[2]["tool_calls"][0]["function"]["name"] == "page_write" and used[0]["tool"] == "page.write"


def test_arguments_with_latex_are_read_whatever_the_model_did_with_the_backslashes():
    assert native_args('{"text": "$\\\\frac{1}{2}$"}') == {"text": "$\\frac{1}{2}$"}           # escaped as JSON wants
    assert native_args('{"text": "$\\frac{1}{2}$"}') == {"text": "$\\frac{1}{2}$"}             # \f taken for a form feed: read again
    assert native_args('{"text": "$\\gcd(m,n)$"}') == {"text": "$\\gcd(m,n)$"}                  # not JSON at all: repaired
    assert native_args("[1]") == "its arguments are not an object" and native_args("{nope") == "its arguments are not JSON"


def test_a_chair_task_with_native_calls():
    from tests.test_chair_task import Bus, say
    from agents import chair
    llm = FakeLLM([{"tag": "chair", "match": "", "once": True, "calls": [
                       {"name": "page.write", "args": {"kind": "definition", "text": "A move replaces $m,n$ by $\\gcd(m,n)$."}},
                       {"name": "page.write", "args": {"kind": "claim", "text": "Exactly one entry $>1$ remains."}}]},
                   {"tag": "chair", "match": "", "reply": "d1 and c1 are on the page."}], Ledger())
    bus = Bus()
    bus.log = bus.log[:2]
    bus.log.append(dict(say("Write it as a definition and a claim"), seq=3, ts=5000, board="t", page="1"))
    out = asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    from server.store import fold
    rows = fold(bus.log)["claims"]
    assert [(c["ref"], c["prose"]) for c in rows] == [("d1", "A move replaces $m,n$ by $\\gcd(m,n)$."), ("c1", "Exactly one entry $>1$ remains.")]
    assert out["steps"] == ["wrote d1", "wrote c1"] and "page_do" in llm.calls[0]["tools"] and "page_wait" not in llm.calls[0]["tools"]


def test_a_prompt_names_its_tools_once_in_the_form_that_fits():
    """With the tools themselves given, the prompt does not teach typing calls as text; without them it does."""
    from agents import chair
    from agents.prompts import tool_form
    from server.store import fold
    from tests.test_chair_task import PAGE
    msgs = chair.turn_messages([], fold([dict(e, seq=i + 1, ts=i, board="t", page="1") for i, e in enumerate(PAGE)]), [],
                               [{"id": "sy-1", "text": "Write it", "seq": 9}], page_calls=6)
    system = msgs[0]["content"]
    native, text = tool_form(system, True), tool_form(system, False)
    assert "⟦" not in native and "⟦" not in text
    assert '{"tool": "page.write"' not in native and "page_write, page_ask, page_hint, page_section, page_do, page_fetch, page_review)" in native
    assert '{"tool": "page.write"' in text and "page_write, page_ask" not in text and '{"tool": "page.get"' in text
    assert "with the page tools (page_get, page_search, page_proof, page_at_work; more and grep read past a cut)" in native


def test_the_model_client_sends_the_form_that_fits_the_call():
    llm = FakeLLM([{"match": "", "tag": "t", "reply": "ok"}], Ledger())
    system = "Intro. ⟦text⟧Type {\"tool\": …}.⟦/text⟧⟦native⟧Use the tools offered.⟦/native⟧ End."
    asyncio.run(run_with_tools(llm, [{"role": "system", "content": system}, {"role": "user", "content": "go"}],
                               [Tool("page.get", None)], tag="t"))
    assert llm.prompts[-1] == "Intro. Use the tools offered. End."
    asyncio.run(llm.chat([{"role": "system", "content": system}], tag="t"))
    assert llm.prompts[-1] == "Intro. Type {\"tool\": …}. End."


def test_a_prompt_full_of_unclosed_forms_is_read_in_linear_time():
    """A prompt can carry what a model or a fetched page wrote; the forms are found by str.find (CodeQL py/polynomial-redos)."""
    import time
    from agents.prompts import tool_form
    from agents.views import unreadable_cuts
    for opening in ("⟦text⟧a", "⟦native⟧a", "⟦edit⟧a"):
        t0 = time.monotonic()
        assert tool_form("⟦text⟧" + opening * 50_000, native=True) == "⟦text⟧" + opening * 50_000
        assert time.monotonic() - t0 < 1
    assert tool_form("a ⟦text⟧T⟦/text⟧ b ⟦native⟧N⟦/native⟧ c ⟦edit⟧E⟦/edit⟧ ⟦text⟧open", native=False, edit=False) == "a T b  c  ⟦text⟧open"
    t0 = time.monotonic()
    unreadable_cuts([{"role": "user", "content": "[cut:\\" * 50_000}], readers=["more"])
    assert time.monotonic() - t0 < 1
