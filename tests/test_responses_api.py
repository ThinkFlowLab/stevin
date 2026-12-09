"""The Responses API at the edge of the model client (agents/responses_api.py):
a Chat Completions conversation translated into Responses input and back, a Responses stream read as the chunks the
client already reads (text, reasoning, function calls, apply_patch, the usage and its cost), an OpenAI model on a cloud
endpoint sent there by `auto`, and a model whose providers refuse the Responses API asked over Chat Completions."""

import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import llm as L
from agents import responses_api as R
from agents.ledger import Ledger
from agents.llm import LLM


def sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


async def server(responses=None, completions=None):
    app = web.Application()
    if responses:
        app.router.add_post("/v1/responses", responses)
    if completions:
        app.router.add_post("/v1/chat/completions", completions)
    srv = TestServer(app)
    await srv.start_server()
    return srv


def client(srv, model="openai/test-luna", **cfg):
    L._LIMITS[model] = {"max_out": 100000, "out_price": 0.0000005, "in_price": 0.0000001}
    m = LLM({"url": f"http://127.0.0.1:{srv.port}/v1", "model": model, **cfg}, {}, Ledger(), name="t")
    m.caps = lambda: asyncio.sleep(0, result=None)
    return m


def test_a_conversation_is_translated_into_responses_input_and_its_tools_too():
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "go"},
            {"role": "assistant", "content": None, "reasoning_details": [{"type": R.ITEM, "data": json.dumps({"type": "reasoning", "encrypted_content": "zz"})}],
             "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "lean_try", "arguments": '{"source": "x"}'}},
                            {"id": "c2", "type": "function", "function": {"name": R.APPLY_PATCH, "arguments": '{"type": "update_file", "path": "f1", "diff": "@@"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
            {"role": "tool", "tool_call_id": "c2", "content": R.NOT_APPLIED + " hunk 1 not found"}]
    body = R.to_responses({"model": "openai/x", "messages": msgs, "max_tokens": 500, "stream": True, "stream_options": {"include_usage": True},
                           "tools": [{"type": "function", "function": {"name": "lean_try", "description": "d", "parameters": {"type": "object"}}},
                                     {"type": "openrouter:apply_patch"}], "reasoning": {"effort": "low"}, "session_id": "s"})
    assert body["max_output_tokens"] == 500 and "messages" not in body and "stream_options" not in body and body["session_id"] == "s"
    assert body["prompt_cache_key"] == "s"
    assert body["tools"] == [{"type": "function", "name": "lean_try", "description": "d", "parameters": {"type": "object"}}, {"type": "openrouter:apply_patch"}]
    inp = body["input"]
    assert inp[0] == {"role": "system", "content": "sys"} and inp[1] == {"role": "user", "content": "go"}
    assert inp[2] == {"type": "reasoning", "encrypted_content": "zz"}                     # given back as it came
    assert inp[3] == {"type": "function_call", "call_id": "c1", "name": "lean_try", "arguments": '{"source": "x"}'}
    assert inp[4]["type"] == "apply_patch_call" and inp[4]["operation"]["path"] == "f1"
    assert inp[5] == {"type": "function_call_output", "call_id": "c1", "output": "ok"}
    assert inp[6]["type"] == "apply_patch_call_output" and inp[6]["status"] == "failed"


async def test_a_responses_stream_is_read_as_the_client_reads_any_stream():
    seen = []
    op = {"type": "update_file", "path": "f1", "diff": "@@\n-a\n+b\n"}

    async def responses(req):
        seen.append(await req.json())
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(sse([
            {"type": "response.created", "response": {"model": "openai/test-luna"}},
            {"type": "response.reasoning_summary_text.delta", "output_index": 0, "delta": "thinking"},
            {"type": "response.output_item.done", "output_index": 0, "item": {"type": "reasoning", "id": "rs_1", "encrypted_content": "enc"}},
            {"type": "response.output_text.delta", "output_index": 1, "delta": "Here is the fix."},
            {"type": "response.output_item.added", "output_index": 2, "item": {"type": "function_call", "call_id": "call_9", "name": "lean_try"}},
            {"type": "response.function_call_arguments.delta", "output_index": 2, "delta": '{"source": '},
            {"type": "response.function_call_arguments.delta", "output_index": 2, "delta": '"#check 1"}'},
            {"type": "response.apply_patch_call_operation_diff.delta", "output_index": 3, "delta": "@@\n-a\n"},
            {"type": "response.output_item.done", "output_index": 3, "item": {"type": "apply_patch_call", "call_id": "call_p", "operation": op}},
            {"type": "response.completed", "response": {"model": "openai/test-luna", "output": [{"type": "function_call"}], "usage": {
                "input_tokens": 843, "output_tokens": 56, "output_tokens_details": {"reasoning_tokens": 10},
                "input_tokens_details": {"cached_tokens": 800}, "cost": 0.0001123}}}]).encode())
        return resp
    srv = await server(responses=responses)
    try:
        m = client(srv)
        assert m.responses()
        r = await m.chat([{"role": "user", "content": "fix f1"}], tools=[{"type": "openrouter:apply_patch"}], tag="t")
        # the money's limit, the only one a call has (R-109), sent as Responses names it
        assert seen[0]["input"] == [{"role": "user", "content": "fix f1"}] and seen[0]["max_output_tokens"] > 0
        assert seen[0]["stream"] is True and "messages" not in seen[0]
        assert r["content"] == "Here is the fix."
        assert r["tool_calls"] == [{"id": "call_9", "name": "lean_try", "arguments": '{"source": "#check 1"}'},
                                   {"id": "call_p", "name": R.APPLY_PATCH, "arguments": json.dumps(op)}]
        assert r["usage"]["prompt_tokens"] == 843 and r["usage"]["completion_tokens"] == 56 and abs(r["cost"] - 0.0001123) < 1e-12
        assert m.ledger.cost_usd > 0 and r.get("finish") == "tool_calls"
        # the encrypted reasoning goes back with the next turn, and the patch's result as apply_patch_call_output
        nxt = R.to_input([r["message"], {"role": "tool", "tool_call_id": "call_p", "content": "File f2 (3 lines)."}])
        assert nxt[0] == {"type": "reasoning", "id": "rs_1", "encrypted_content": "enc"}
        assert nxt[-1] == {"type": "apply_patch_call_output", "call_id": "call_p", "status": "completed", "output": "File f2 (3 lines)."}
    finally:
        await srv.close()


async def test_openrouters_own_patch_item_is_an_edit_too():
    op = {"type": "update_file", "path": "f1", "diff": "@@\n-a\n+b\n"}

    async def responses(req):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(sse([{"type": "response.output_item.done", "output_index": 0,
                               "item": {"type": "openrouter:apply_patch", "status": "in_progress", "call_id": "toolu_1", "operation": op}},
                              {"type": "response.completed", "response": {"model": "x", "output": [{"type": "openrouter:apply_patch"}],
                                                                          "usage": {"input_tokens": 5, "output_tokens": 5, "cost": 0.00001}}}]).encode())
        return resp
    srv = await server(responses=responses)
    try:
        m = client(srv, "anthropic/test-haiku", api="responses")
        r = await m.chat([{"role": "user", "content": "x"}], tools=[{"type": "openrouter:apply_patch"}], tag="t")
        assert r["tool_calls"][0]["name"] == R.APPLY_PATCH and json.loads(r["tool_calls"][0]["arguments"]) == op
    finally:
        await srv.close()


async def test_an_error_event_is_a_failed_call_said_so():
    async def responses(req):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(sse([{"type": "error", "error": {"message": "the provider fell over"}}]).encode())
        return resp
    srv = await server(responses=responses)
    try:
        r = await client(srv).chat([{"role": "user", "content": "x"}], tag="t")
        assert r["content"] is None and "the provider fell over" in r["error"]
    finally:
        await srv.close()


async def test_a_model_whose_providers_refuse_the_responses_api_is_asked_over_chat_completions():
    hits = []

    async def responses(req):
        hits.append("responses")
        return web.json_response({"error": {"message": "No endpoints found that support the Responses API"}}, status=404)

    async def completions(req):
        hits.append("chat")
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(("data: " + json.dumps({"model": "openai/test-old", "choices": [{"delta": {"content": "plain"}}]}) + "\n\ndata: [DONE]\n\n").encode())
        return resp
    srv = await server(responses=responses, completions=completions)
    try:
        m = client(srv, "openai/test-old")
        r = await m.chat([{"role": "user", "content": "x"}], tag="t")
        assert r["content"] == "plain" and hits == ["responses", "chat"]
        await m.chat([{"role": "user", "content": "y"}], tag="t")
        assert hits == ["responses", "chat", "chat"]                                    # remembered
    finally:
        await srv.close()
        L._RESPONSES.pop("openai/test-old", None)


def test_which_api_a_model_is_asked_through():
    cfg = {"url": "http://127.0.0.1:1/v1"}
    assert LLM({**cfg, "model": "openai/gpt-6-luna"}, {}, Ledger()).responses()
    assert not LLM({**cfg, "model": "deepseek/deepseek-v4.1-flash"}, {}, Ledger()).responses()
    assert not LLM({**cfg, "model": "openai/gpt-oss-120b", "controlled": True}, {}, Ledger()).responses()    # a local server
    assert not LLM({**cfg, "model": "openai/gpt-6-luna", "api": "chat"}, {}, Ledger()).responses()
    assert LLM({**cfg, "model": "deepseek/deepseek-v4.1-flash", "api": "responses"}, {}, Ledger()).responses()


async def test_a_patch_only_in_the_completed_response_is_an_edit_too():
    """Through the client, OpenRouter may send the patch in output_item.added and response.completed only."""
    op = {"type": "update_file", "path": "f1", "diff": "@@\n-y = 2\n+y = 3\n"}

    async def responses(req):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        item = {"type": "openrouter:apply_patch", "status": "in_progress", "call_id": "call_G", "operation": op}
        await resp.write(sse([{"type": "response.output_item.added", "output_index": 0, "item": item},
                              {"type": "response.completed", "response": {"model": "openai/test-luna", "output": [item],
                                                                          "usage": {"input_tokens": 158, "output_tokens": 47, "cost": 0.0000393}}}]).encode())
        return resp
    srv = await server(responses=responses)
    try:
        r = await client(srv).chat([{"role": "user", "content": "x"}], tools=[{"type": "openrouter:apply_patch"}], tag="t")
        assert r["tool_calls"] == [{"id": "call_G", "name": R.APPLY_PATCH, "arguments": json.dumps(op)}]
    finally:
        await srv.close()


def test_a_patch_handed_over_once_though_the_completed_response_names_it_by_its_other_id():
    """output_item.done carries call_id, response.completed the item's id too: the patch, sent twice, is applied once."""
    ev = R.Events()
    item = {"type": "apply_patch_call", "id": "apc_1", "call_id": "call_1", "operation": {"type": "update_file", "path": "f1", "diff": "@@\n-a\n+b"}}
    first = ev.chunk({"type": "response.output_item.done", "output_index": 0, "item": item})
    last = ev.chunk({"type": "response.completed", "response": {"output": [{**item, "call_id": None}], "usage": {}}})
    assert len(first["choices"][0]["delta"]["tool_calls"]) == 1 and "tool_calls" not in last["choices"][0]["delta"]


async def test_a_web_searchs_pages_come_back_from_a_responses_stream():
    """The web search's url_citation annotations, events of their own in a Responses stream, are the reply's citations as
    they are over Chat Completions (agents/llm.url_citations)."""
    async def responses(req):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        await resp.write(sse([
            {"type": "response.output_text.delta", "output_index": 0, "delta": "Read it at the archive."},
            {"type": "response.output_text.annotation.added", "output_index": 0, "content_index": 0, "annotation_index": 0,
             "annotation": {"type": "url_citation", "url": "https://archive.example.org/details/book", "title": "The book",
                            "start_index": 0, "end_index": 23}},
            {"type": "response.output_text.annotation.added", "output_index": 0, "content_index": 0, "annotation_index": 1,
             "annotation": {"type": "file_citation", "file_id": "f1"}},
            {"type": "response.completed", "response": {"model": "openai/test-luna", "output": [], "usage": {
                "input_tokens": 10, "output_tokens": 5, "cost": 0.00001}}}]).encode())
        return resp
    srv = await server(responses=responses)
    try:
        r = await client(srv).chat([{"role": "user", "content": "where?"}], plugins=[{"id": "web", "max_results": 3}], tag="t")
        assert [c["url"] for c in r["citations"]] == ["https://archive.example.org/details/book"]
        assert r["citations"][0]["title"] == "The book"
    finally:
        await srv.close()
