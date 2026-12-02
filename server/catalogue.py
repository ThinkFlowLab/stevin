"""A model service's catalogue as rows: what the gear's dialog lists (through the proxy, server/app.catalogue_route) and
what setup's model picker lists (server/model_picker.py), which reads the service directly, before the proxy runs.
Standard library only, beside server/store's pattern of a model's id."""

from __future__ import annotations

import json
import urllib.request

from server.store import MODEL_ID

TIMEOUT_S = 20
ANTHROPIC_VERSION = "2023-06-01"


def trim(data: dict) -> list[dict]:
    """A /models reply (every upstream's through the proxy, proxy/upstreams.py, or one service's own) to rows: id, name,
    context, dollars per million tokens in and out, whether the model takes a reasoning effort, whether its reasoning
    cannot be turned off (`mandatory`: the short turns then run at its lowest effort, agents/llm.py), whether it reads
    images (`vision`), its maker (the id's part before `/`), and the upstream it is reached through with that upstream's
    kind. `reasoning` and `vision` are what the catalogue says, None when it does not (OpenAI's own catalogue lists no
    parameters): never guessed. Ids the record would refuse (server/store.MODEL_ID) are left out, and OpenRouter's
    `:batch` variants, which its chat endpoint refuses ("cannot be used with the chat/completions endpoint"), while every
    agent call is a chat."""
    def per_m(v):
        try:
            return round(float(v) * 1e6, 4)
        except (TypeError, ValueError):
            return None
    out = []
    for m in (data or {}).get("data") or []:
        mid = str(m.get("id") or "")
        if not MODEL_ID.match(mid) or len(mid) > 100 or mid.endswith(":batch"):
            continue
        p = m.get("pricing") or {}
        up = m.get("stevin") if isinstance(m.get("stevin"), dict) else {}
        kind = str(up.get("kind") or "openrouter")
        modalities = (m.get("architecture") or {}).get("input_modalities")
        bare = mid.split(":", 1)[1] if ":" in mid.split("/", 1)[0] else mid      # `local:Qwen/…`: the maker after the upstream
        out.append({"id": mid, "name": str(m.get("name") or m.get("display_name") or mid)[:120], "context": m.get("context_length"),
                    "in": per_m(p.get("prompt")), "out": per_m(p.get("completion")),
                    "reasoning": ("reasoning" in m["supported_parameters"]) if isinstance(m.get("supported_parameters"), list) else None,
                    "mandatory": bool((m.get("reasoning") or {}).get("mandatory")),
                    "vision": ("image" in modalities) if isinstance(modalities, list) else None,
                    "maker": bare.split("/", 1)[0] if "/" in bare else "",
                    "upstream": str(up.get("upstream") or ""), "kind": kind})
    return sorted(out, key=lambda x: x["id"])


def request(url: str, kind: str, key: str | None) -> tuple[str, dict]:
    """The GET of a service's model list and its headers. OpenRouter's list is public: no key is sent to it. OpenAI's
    and Anthropic's lists ask for the key, in the header each of them reads."""
    headers = {"Accept": "application/json", "User-Agent": "stevin-setup"}
    if kind == "anthropic" and key:
        headers |= {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    elif kind != "openrouter" and key:
        headers["Authorization"] = "Bearer " + key
    return url.rstrip("/") + "/models", headers


def sends_key(kind: str) -> bool:
    return kind != "openrouter"


def fetch(url: str, kind: str, key: str | None, *, opener=urllib.request.urlopen) -> dict:
    """The service's /models reply as JSON; raises OSError (urllib's errors are) or ValueError on a reply that is not."""
    u, headers = request(url, kind, key)
    with opener(urllib.request.Request(u, headers=headers), timeout=TIMEOUT_S) as r:
        data = json.loads(r.read() or b"{}")
    if not isinstance(data, dict):
        raise ValueError("the model list is not a JSON object")
    return data
