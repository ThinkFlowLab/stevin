#!/usr/bin/env python3
"""What Stevin needs to know about an OpenAI-compatible model endpoint before its agents run on it.
Standard library only; never uses a proxy; run it where the endpoint is reachable.

    ZONE_URL=http://<host>:<port>/v1  ZONE_KEY=<key>  python3 zone-probe.py [--model M] [--header H] [--no-long]

--header is the header the key goes in: "Authorization" (the default, sent as "Bearer <key>") or another name (sent as
the bare key, e.g. "api-key"). It answers, one verdict line each:
  models      the model ids and their context length (vLLM's max_model_len)
  auth        whether the key is needed and accepted in that header
  plain       a short reply: its content, reasoning, usage, finish reason, seconds
  think-off   chat_template_kwargs.enable_thinking = false: does the reasoning stop?
  think-on    the same with true: is there a thinking mode at all?
  effort      reasoning_effort = "low": accepted or refused
  openrouter  OpenRouter's fields (reasoning, provider), which the agents send today: accepted, refused or ignored
  stream      a streamed reply with stream_options.include_usage: chunks, usage at the end, the reasoning field's name
  tools       a tool call with tool_choice "auto" and "required" (vLLM needs --enable-auto-tool-choice for auto)
  long        a needle at the start of a prompt of about 80% of the context (capped at 120 000 tokens): found or not

Nothing printed names the endpoint or the key; the replies' texts are cut to 80 characters. Read the output before
carrying any of it out of the zone."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never the proxy, whatever the environment says


def call(base: str, path: str, headers: dict, body: dict | None = None, stream: bool = False, timeout: float = 900):
    """(status, parsed JSON or list of stream chunks or error text, seconds)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method="POST" if body is not None else "GET",
                                 headers={**headers, **({"Content-Type": "application/json"} if data else {})})
    t0 = time.monotonic()
    try:
        with OPENER.open(req, timeout=timeout) as r:
            if not stream:
                return r.status, json.loads(r.read()), time.monotonic() - t0
            chunks = []
            for line in r:
                line = line.decode("utf-8", "replace").strip()
                if line.startswith("data:") and line[5:].strip() != "[DONE]":
                    chunks.append(json.loads(line[5:]))
            return r.status, chunks, time.monotonic() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300], time.monotonic() - t0
    except Exception as e:                                               # noqa: BLE001 (a probe reports, never raises)
        return 0, f"{type(e).__name__}: {e}"[:300], time.monotonic() - t0


def cut(s, n=80) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def reasoning_of(msg: dict) -> tuple[str, str]:
    """(field name, text) of a message's reasoning: vLLM's `reasoning_content` or `reasoning`, or <think> in the content."""
    for k in ("reasoning_content", "reasoning"):
        if msg.get(k):
            return k, msg[k]
    c = msg.get("content") or ""
    if "<think>" in c or "</think>" in c:
        return "<think> in content", c.split("</think>")[0]
    return "", ""


def chat(base, headers, model, prompt, max_tokens=2000, **extra):
    return call(base, "/chat/completions", headers,
                {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, **extra})


def summary(status, r, secs) -> tuple[str, dict]:
    if status != 200:
        return f"HTTP {status} {cut(r, 160)}", {}
    ch = r["choices"][0]
    msg = ch.get("message") or {}
    field, think = reasoning_of(msg)
    u = r.get("usage") or {}
    content = msg.get("content") or ""
    if field == "<think> in content":
        content = content.split("</think>")[-1]
    return (f"content {cut(content)!r}; reasoning {f'{len(think)} chars in {field}' if field else 'none'}; "
            f"tokens in {u.get('prompt_tokens')} out {u.get('completion_tokens')}; finish {ch.get('finish_reason')}; "
            f"{secs:.1f} s"), {"field": field, "think": think, "content": content}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model")
    ap.add_argument("--header", default=os.environ.get("ZONE_HEADER", "Authorization"))
    ap.add_argument("--no-long", action="store_true")
    a = ap.parse_args()
    base, key = os.environ.get("ZONE_URL"), os.environ.get("ZONE_KEY", "")
    if not base:
        print("set ZONE_URL (ending in /v1) and ZONE_KEY")
        return 2
    auth = {} if not key else {a.header: (f"Bearer {key}" if a.header.lower() == "authorization" else key)}

    # models and auth
    s, r, _ = call(base, "/models", auth)
    if s != 200:
        print(f"models      HTTP {s} {cut(r, 160)}")
        return 1
    models = r.get("data") or []
    for m in models:
        print(f"models      {m.get('id')}  context {m.get('max_model_len', '?')}  root {m.get('root', '?')}")
    model = a.model or (models[0]["id"] if models else None)
    ctx = next((m.get("max_model_len") for m in models if m.get("id") == model), None)
    s0, _, _ = call(base, "/models", {})
    s1, _, _ = call(base, "/models", {a.header: "Bearer wrong" if a.header.lower() == "authorization" else "wrong"})
    print(f"auth        without a key HTTP {s0}, with a wrong key HTTP {s1}, with this key HTTP 200 ({a.header})")

    q = "What is 17 * 23? Reply with the number only."
    line, plain = summary(*chat(base, auth, model, q))
    print(f"plain       {line}")
    line, off = summary(*chat(base, auth, model, q, chat_template_kwargs={"enable_thinking": False}))
    print(f"think-off   {line}")
    line, on = summary(*chat(base, auth, model, q, chat_template_kwargs={"enable_thinking": True}))
    print(f"think-on    {line}")
    if on.get("field") and off and not off.get("field"):
        print("            -> a thinking mode, switched by chat_template_kwargs.enable_thinking")
    elif on.get("field") and off.get("field"):
        print("            -> reasoning that enable_thinking does not switch off")
    elif not on.get("field") and not plain.get("field"):
        print("            -> no reasoning seen: no thinking mode, or no reasoning parser on the server")
    line, _ = summary(*chat(base, auth, model, q, reasoning_effort="low"))
    print(f"effort      {line}")
    line, orr = summary(*chat(base, auth, model, q, reasoning={"enabled": False}, provider={"only": ["nobody"]}))
    print(f"openrouter  {line}")

    s, chunks, secs = call(base, "/chat/completions", auth, {"model": model, "messages": [{"role": "user", "content": q}],
                           "max_tokens": 2000, "stream": True, "stream_options": {"include_usage": True}}, stream=True)
    if s != 200:
        print(f"stream      HTTP {s} {cut(chunks, 160)}")
    else:
        fields = sorted({k for c in chunks for ch in c.get("choices") or [] for k in (ch.get("delta") or {})})
        usage = next((c["usage"] for c in reversed(chunks) if c.get("usage")), None)
        text = "".join((ch.get("delta") or {}).get("content") or "" for c in chunks for ch in c.get("choices") or [])
        print(f"stream      {len(chunks)} chunks; delta fields {fields}; usage at the end {'yes' if usage else 'no'}; "
              f"content {cut(text.split('</think>')[-1])!r}; {secs:.1f} s")

    tool = {"type": "function", "function": {"name": "add", "description": "Add two integers.", "parameters": {
        "type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}, "required": ["a", "b"]}}}
    for choice in ("auto", "required"):
        s, r, secs = chat(base, auth, model, "Use the add tool to add 2 and 3.", tools=[tool], tool_choice=choice)
        if s != 200:
            print(f"tools       {choice}: HTTP {s} {cut(r, 160)}")
            continue
        calls = (r["choices"][0].get("message") or {}).get("tool_calls") or []
        print(f"tools       {choice}: {len(calls)} call(s) "
              + "; ".join(f"{c['function']['name']}({cut(c['function'].get('arguments'), 40)})" for c in calls)
              + f"; finish {r['choices'][0].get('finish_reason')}; {secs:.1f} s")

    if a.no_long:
        print("long        skipped (--no-long)")
    else:
        target = int(min((ctx or 32768) * 0.8, 120_000))
        needle = "The secret word is HELIOTROPE."
        filler, n = [], 0
        while n < target:                                        # about 12 tokens a line; the server's count is printed
            filler.append(f"Line {len(filler) + 1}: the quick brown fox jumps over the lazy dog.")
            n += 12
        prompt = needle + "\n" + "\n".join(filler) + "\n\nWhat is the secret word stated at the very start? Reply with the word only."
        line, res = summary(*chat(base, auth, model, prompt, max_tokens=2000, chat_template_kwargs={"enable_thinking": False}))
        print(f"long        {'found' if 'HELIOTROPE' in (res.get('content') or '').upper() else 'NOT found'}; {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
