"""The coverage lookup: a cheap model with the Mathlib tools (`mathlib.search`, `mathlib.get`, `mathlib.area`) judges
whether Mathlib already contains what one stated step needs, present, near or missing. Method C of the spike
(agents/coverage_spike.py), the only method that met its criteria: looked up, not remembered, and nearly the same call
whichever model asks (kappa 0.64). Run on each step as it is stated in Lean, never from a plan's prose (where nothing
predicted). Its call is recorded on the node; a `missing` call puts a predicted `costly` on the step, and the forecast
draws its class from its call's rates."""

from __future__ import annotations

import re

CALLS = ("present", "near", "missing")
TOOL_NAMES = ("mathlib.search", "mathlib.get", "mathlib.area")

SYSTEM = """You judge whether Mathlib (Lean 4's mathematics library, as of late 2026) already contains the theory that one step
of a proof needs, so that a Lean proof of the step is a short application of existing declarations.

Answer with one JSON object and nothing else:
{"coverage": "present" | "near" | "missing", "declarations": ["<full Mathlib names you rely on>"], "why": "<one sentence, at most 30 words>"}

- present: Mathlib states this step, or it follows from one or two named declarations with routine glue.
- near: Mathlib has the surrounding theory, but the step needs real work in Lean: several lemmas combined, a computation
  with explicit numbers, coordinates or cases, or a notion phrased differently from Mathlib's.
- missing: Mathlib lacks a notion or a theorem the step needs, so it would have to be developed."""

TOOLS_NOTE = """You have tools to look Mathlib up at the pinned revision. Look before you judge: search for the notions and
the result, read what you find, then answer. Your last message is the JSON object alone."""


def parse_call(text: str) -> dict:
    """{call, declarations, why} from the model's last message; `call` None when it said none of the three."""
    from agents.schemas import extract_json
    j = extract_json(text or "")
    c = str((j or {}).get("coverage") or "").strip().lower() if isinstance(j, dict) else ""
    if c not in CALLS:
        m = re.findall(r"\b(present|near|missing)\b", (text or "").lower())
        c = m[-1] if m else ""
    decls = (j or {}).get("declarations") if isinstance(j, dict) else None
    return {"call": c or None, "declarations": [str(x) for x in decls][:8] if isinstance(decls, list) else [],
            "why": str((j or {}).get("why") or "") if isinstance(j, dict) else ""}


def statement_of(lean: str, theorem: str) -> str:
    """The node's own theorem, from `theorem <name>` to its `:=`, without the page's definitions above it."""
    i = lean.find(f"theorem {theorem}") if theorem else -1
    if i < 0:
        return ""
    j = lean.find(":= by", i)
    return lean[i:j if j > 0 else len(lean)].strip()        # whole


def user_text(node: dict, area: str = "") -> str:
    """The step as the spike showed a hidden step: its read-back when there is one, else its title, and its Lean."""
    head = node.get("readback") or node.get("title") or ""
    st = statement_of(node.get("lean") or "", node.get("theorem") or "")
    return f"The step (from a proof plan{f' in {area}' if area else ''}):\n{head}\n\n{st}".strip()


async def lookup(llm, tools: list, node: dict, *, area: str = "", log=print) -> dict | None:
    """One stated step looked up: {call, declarations, why}, or None when the model gave no call (the pooled rates stand)."""
    from agents.tools import run_with_tools
    tools = [t for t in tools if t.name in TOOL_NAMES]
    if not tools or not node.get("lean"):
        return None
    msgs = [{"role": "system", "content": SYSTEM + "\n\n" + TOOLS_NOTE}, {"role": "user", "content": user_text(node, area)}]
    r, why = await run_with_tools(llm, msgs, tools, tag="coverage", tool_calls=8, lean_calls=8, log=log,
                                  cache=True, reasoning={"enabled": False})
    if r is None:
        log(f"coverage: {node.get('theorem')}: no call: {why}"[:200])
        return None
    got = parse_call(r.get("content") or "")
    return got if got["call"] else None
