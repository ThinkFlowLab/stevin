"""The Responses API at the edge of the model client. Inside Stevin every call
and every conversation is in the shape of Chat Completions (R-27: every local inference server speaks it); an endpoint
that speaks the Responses API, where a model's maker offers what Chat Completions does not carry (OpenAI's `apply_patch`
through `openrouter:apply_patch`), is reached by translating at the edge, both ways:

- `to_responses(body)`: a Chat Completions request body as a Responses one (messages as `input` items, tools as
  Responses tools, `max_tokens` as `max_output_tokens`, the rest carried as it is);
- `Events`: a Responses stream's events, one by one, as the Chat Completions chunks `LLM._read_stream` reads, so that
  everything the client does with a stream (counting, the slow cut, silence, Stop, the ledger) is one code path.

An edit by `apply_patch` comes back as a tool call named APPLY_PATCH whose arguments are the patch's `operation` as JSON;
its result goes back as `apply_patch_call_output`, failed when the result text begins with NOT_APPLIED. A reasoning item
(OpenAI's encrypted reasoning) is kept whole in the message's `reasoning_details` as {"type": ITEM, "data": its JSON}, and
given back as it came."""

from __future__ import annotations

import json

APPLY_PATCH = "apply_patch"
NOT_APPLIED = "Not applied:"
ITEM = "responses.item"
PATCH_ITEMS = ("apply_patch_call", "openrouter:apply_patch")   # OpenAI's own; OpenRouter's validator for other models


class UpstreamError(Exception):
    """A Responses stream that ended in `error` or `response.failed`."""


def _parts(content) -> str | list[dict]:
    """A Chat Completions message content as Responses input content."""
    if isinstance(content, str) or content is None:
        return content or ""
    out = []
    for p in content:
        if p.get("type") == "text":
            out.append({"type": "input_text", "text": p.get("text") or ""})
        elif p.get("type") == "image_url":
            out.append({"type": "input_image", "image_url": (p.get("image_url") or {}).get("url")})
        else:
            out.append(p)
    return out


def _tool(spec: dict) -> dict:
    if spec.get("type") == "function" and isinstance(spec.get("function"), dict):
        f = spec["function"]
        return {"type": "function", "name": f.get("name"), "description": f.get("description") or "",
                "parameters": f.get("parameters") or {"type": "object", "properties": {}}}
    return spec                                  # a server tool ({"type": "openrouter:apply_patch"}) as it is


def to_input(messages: list[dict]) -> list[dict]:
    """The conversation as Responses input items."""
    items: list[dict] = []
    patches: set[str] = set()                    # call ids of apply_patch calls, whose results go back as theirs
    for m in messages:
        role = m.get("role")
        if role == "tool":
            cid = m.get("tool_call_id") or ""
            text = m.get("content") if isinstance(m.get("content"), str) else json.dumps(m.get("content"))
            if cid in patches:
                items.append({"type": "apply_patch_call_output", "call_id": cid,
                              "status": "failed" if text.startswith(NOT_APPLIED) else "completed", "output": text})
            else:
                items.append({"type": "function_call_output", "call_id": cid, "output": text})
            continue
        if role == "assistant":
            for d in m.get("reasoning_details") or []:
                if isinstance(d, dict) and d.get("type") == ITEM:
                    try:
                        items.append(json.loads(d.get("data") or "{}"))
                    except ValueError:
                        pass
            if m.get("content"):
                items.append({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": m["content"]}]})
            for c in m.get("tool_calls") or []:
                f = c.get("function") or {}
                if f.get("name") == APPLY_PATCH:
                    patches.add(c.get("id") or "")
                    try:
                        op = json.loads(f.get("arguments") or "{}")
                    except ValueError:
                        op = {}
                    items.append({"type": "apply_patch_call", "call_id": c.get("id"), "status": "completed", "operation": op})
                else:
                    items.append({"type": "function_call", "call_id": c.get("id"), "name": f.get("name"), "arguments": f.get("arguments") or "{}"})
            continue
        items.append({"role": role if role in ("system", "developer", "user") else "user", "content": _parts(m.get("content"))})
    return items


def to_responses(body: dict) -> dict:
    """A Chat Completions request body as a Responses one."""
    out = {k: v for k, v in body.items() if k not in ("messages", "max_tokens", "tools", "stream_options")}
    out["input"] = to_input(body.get("messages") or [])
    if body.get("max_tokens"):
        out["max_output_tokens"] = body["max_tokens"]
    if body.get("tools"):
        out["tools"] = [_tool(t) for t in body["tools"]]
    if body.get("session_id") and "prompt_cache_key" not in out:
        # OpenAI routes a request to its prompt cache by this key (its documentation), so the conversation's id goes as it too
        out["prompt_cache_key"] = body["session_id"]
    return out


def usage_of(u: dict) -> dict:
    """A Responses usage record in Chat Completions' names (the ledger's and the log line's)."""
    u = u or {}
    out = {"prompt_tokens": int(u.get("input_tokens") or 0), "completion_tokens": int(u.get("output_tokens") or 0),
           "total_tokens": int(u.get("total_tokens") or 0),
           "completion_tokens_details": {"reasoning_tokens": int((u.get("output_tokens_details") or {}).get("reasoning_tokens") or 0)},
           "prompt_tokens_details": {k: v for k, v in (u.get("input_tokens_details") or {}).items()}}
    if u.get("cost") is not None:
        out["cost"] = u["cost"]
    return out


class Events:
    """A Responses stream's events as Chat Completions chunks, in order. `chunk(ev)` returns the chunk (None when the event
    adds nothing to the reply) and raises UpstreamError for an error event."""

    def __init__(self):
        self.patch_chars = 0                     # a patch's diff as it streams: the reply going on, though it is not text yet
        self.emitted: set[str] = set()           # call ids already handed over as tool calls
        self.indexes: set[int] = set()           # output indexes used by them

    def _call(self, idx: int, item: dict, name: str, arguments: str) -> dict:
        cid = item.get("call_id") or item.get("id") or f"call_{idx}"
        # an item has an id and a call id, and an event may carry one where the completed response carries the other
        # (otherwise every apply_patch of GPT-6 Luna is handed over twice, and the copy refused)
        self.emitted.update(x for x in (item.get("call_id"), item.get("id"), cid) if x)
        self.indexes.add(idx)
        return {"index": idx, "id": cid, "function": {"name": name, "arguments": arguments}}

    def chunk(self, ev: dict) -> dict | None:
        t = ev.get("type") or ""
        idx = int(ev.get("output_index") or 0)
        if t == "response.output_text.delta":
            return {"choices": [{"delta": {"content": ev.get("delta") or ""}}]}
        if t == "response.output_text.annotation.added":
            # a web search's page, cited in the text: Chat Completions nests it under `url_citation`
            a = ev.get("annotation") or {}
            if a.get("type") != "url_citation":
                return None
            cite = {k: a[k] for k in ("url", "title", "content", "start_index", "end_index") if k in a}
            return {"choices": [{"delta": {"annotations": [{"type": "url_citation", "url_citation": cite}]}}]}
        if t in ("response.reasoning_text.delta", "response.reasoning_summary_text.delta", "response.reasoning.delta"):
            return {"choices": [{"delta": {"reasoning": ev.get("delta") or ""}}]}
        if t == "response.output_item.added":
            item = ev.get("item") or {}
            if item.get("type") == "function_call":
                return {"choices": [{"delta": {"tool_calls": [self._call(idx, item, item.get("name") or "", "")]}}]}
            return None
        if t == "response.function_call_arguments.delta":
            return {"choices": [{"delta": {"tool_calls": [{"index": idx, "function": {"arguments": ev.get("delta") or ""}}]}}]}
        if t == "response.apply_patch_call_operation_diff.delta":
            self.patch_chars += len(ev.get("delta") or "")
            return {"_progress": len(ev.get("delta") or "")}
        if t == "response.output_item.done":
            item = ev.get("item") or {}
            if item.get("type") in PATCH_ITEMS and (item.get("call_id") or item.get("id")) not in self.emitted:
                return {"choices": [{"delta": {"tool_calls": [self._call(idx, item, APPLY_PATCH,
                                                                         json.dumps(item.get("operation") or {}, ensure_ascii=False))]}}]}
            if item.get("type") == "reasoning" and item.get("encrypted_content"):
                return {"choices": [{"delta": {"reasoning_details": [{"type": ITEM, "index": idx, "data": json.dumps(item, ensure_ascii=False)}]}}]}
            return None
        if t in ("response.completed", "response.incomplete"):
            resp = ev.get("response") or {}
            out = resp.get("output") or []
            calls = any(i.get("type") in ("function_call", *PATCH_ITEMS) for i in out)
            length = t == "response.incomplete" and (resp.get("incomplete_details") or {}).get("reason") == "max_output_tokens"
            # a call no event handed over: OpenRouter's validator sends a patch only in output_item.added (status
            # in_progress, often with no done event) and then here
            late = []
            for k, item in enumerate(out):
                ids = {x for x in (item.get("call_id"), item.get("id")) if x}
                if not ids or ids & self.emitted:
                    continue
                idx = max(self.indexes | {k - 1}) + 1 if self.indexes else k
                if item.get("type") in PATCH_ITEMS:
                    late.append(self._call(idx, item, APPLY_PATCH, json.dumps(item.get("operation") or {}, ensure_ascii=False)))
                elif item.get("type") == "function_call":
                    late.append(self._call(idx, item, item.get("name") or "", item.get("arguments") or "{}"))
            return {"model": resp.get("model"), **({"provider": resp["provider"]} if resp.get("provider") else {}),
                    "usage": usage_of(resp.get("usage") or {}),
                    "choices": [{"delta": {"tool_calls": late} if late else {},
                                 "finish_reason": "length" if length else "tool_calls" if calls else "stop"}]}
        if t in ("error", "response.failed"):
            err = ev.get("error") or (ev.get("response") or {}).get("error") or {}
            raise UpstreamError(str(err.get("message") or err or t)[:500])
        return None
