#!/usr/bin/env python3
"""Which way, if any, makes a model that always reasons think less (for a restricted zone: such a model can spend about
8 000 tokens a prover turn thinking, ignoring `chat_template_kwargs.enable_thinking`, `reasoning_effort` and OpenRouter's
`reasoning`; the prover's turns are meant to be short). Standard library only; never uses a proxy. Run where the
endpoint is reachable:

    ZONE_URL=http://<host>:<port>/v1  ZONE_KEY=<key>  python3 zone-probe-thinking.py [--model M] [--repeat 2]

The same neutral task each time (a Lean 4 proof that the sum of two even integers is even), once as is and once with
each switch a model family knows: DeepSeek's `thinking: false`, Qwen3's `enable_thinking: false` and `/no_think` in the
message, gpt-oss's "Reasoning: low" in the system message and `reasoning_effort`. One line per way: whether the server
took it, the reasoning's length in characters, the completion tokens (thinking included), the seconds, and whether an
answer came. The model's words are not printed."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
TASK = ("Write a Lean 4 proof, using Mathlib, that the sum of two even integers is even. "
        "Reply with the Lean code only, in one code block.")
WAYS = [
    ("as is", {}, None, ""),
    ("thinking: false (DeepSeek)", {"chat_template_kwargs": {"thinking": False}}, None, ""),
    ("enable_thinking: false (Qwen3)", {"chat_template_kwargs": {"enable_thinking": False}}, None, ""),
    ("/no_think in the message (Qwen3)", {}, None, " /no_think"),
    ("system: Reasoning: low (gpt-oss)", {}, "Reasoning: low", ""),
    ("reasoning_effort: low", {"reasoning_effort": "low"}, None, ""),
    ("reasoning_effort: minimal", {"reasoning_effort": "minimal"}, None, ""),
    ("both kwargs false", {"chat_template_kwargs": {"thinking": False, "enable_thinking": False}}, None, " /no_think"),
]


def call(base: str, headers: dict, body: dict):
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                 headers={**headers, "Content-Type": "application/json"})
    t0 = time.monotonic()
    try:
        with OPENER.open(req, timeout=900) as r:
            return r.status, json.loads(r.read()), time.monotonic() - t0
    except urllib.error.HTTPError as e:                              # the server's own message: about the request, never
        try:                                                         # the model's words (a 500 to explain)
            said = json.loads(e.read() or b"{}")
            said = (said.get("error") or {}).get("message") if isinstance(said.get("error"), dict) else said.get("error") or said.get("message")
        except Exception:                                            # noqa: BLE001
            said = None
        return e.code, " ".join(str(said or "").split())[:120], time.monotonic() - t0
    except Exception as e:                                               # noqa: BLE001 (a probe reports, never raises)
        return 0, type(e).__name__, time.monotonic() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model")
    ap.add_argument("--header", default=os.environ.get("ZONE_HEADER", "Authorization"))
    ap.add_argument("--repeat", type=int, default=1, help="tries per way (the length varies from call to call)")
    a = ap.parse_args()
    base, key = os.environ.get("ZONE_URL"), os.environ.get("ZONE_KEY", "")
    if not base:
        print("set ZONE_URL (ending in /v1) and ZONE_KEY")
        return 2
    auth = {} if not key else {a.header: (f"Bearer {key}" if a.header.lower() == "authorization" else key)}
    model = a.model
    if not model:
        with OPENER.open(urllib.request.Request(base.rstrip("/") + "/models", headers=auth), timeout=60) as r:
            model = json.loads(r.read())["data"][0]["id"]
    print(f"{'way':36s} {'HTTP':>4s} {'think chars':>11s} {'tokens':>7s} {'seconds':>7s}  answer")
    for name, extra, system, suffix in WAYS:
        for _ in range(max(1, a.repeat)):
            msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": TASK + suffix}]
            status, r, secs = call(base, auth, {"model": model, "messages": msgs, "max_tokens": 16000, "temperature": 0.2, **extra})
            if status != 200 or not isinstance(r, dict):
                print(f"{name:36s} {status:4d} {'':>11s} {'':>7s} {secs:7.1f}  refused or failed{': ' + r if isinstance(r, str) and r else ''}")
                continue
            m = (r.get("choices") or [{}])[0].get("message") or {}
            think = m.get("reasoning_content") or m.get("reasoning") or ""
            content = m.get("content") or ""
            if not think and "</think>" in content:
                think, content = content.split("</think>", 1)
            toks = (r.get("usage") or {}).get("completion_tokens")
            print(f"{name:36s} {status:4d} {len(think):11d} {str(toks):>7s} {secs:7.1f}  {'yes' if '```' in content or 'theorem' in content else 'no'}")
    print("\nA way with far fewer thinking characters and tokens than 'as is', and an answer, is the switch to use.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
