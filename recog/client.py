"""A recogniser of this installation's configuration ([recogniser] or a [bench.*] section of config/endpoints.toml,
R-27: every model is one configurable URL) called through the recognition library (stevin_ink). Errors are returned as
{"error": ...}, never raised, so a dead tunnel costs one message on the region's row and nothing else.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import aiohttp

from stevin_ink import Model, read
from stevin_ink.mathematics import reading_profile
from stevin_ink.model import DEFAULT_TIMEOUT
from stevin_ink.prompts import PROMPTS

ROOT = Path(__file__).resolve().parent.parent


def _secret(cfg: dict) -> str:
    """The bearer token for this endpoint, from the file named in the config (never the config itself).
    A local vLLM needs none; the metering proxy takes the application token."""
    name = cfg.get("api_key_file") or cfg.get("token_file") or cfg.get("app_token_file")
    if not name:
        return ""
    path = Path(os.path.expanduser(name))
    path = path if path.is_absolute() else ROOT / path
    return path.read_text().strip() if path.exists() else ""


def model_for(cfg: dict, session: aiohttp.ClientSession | None = None) -> Model:
    """The library's model for a config section: its url (the base, ending in /v1), its model, its token file, its
    timeout, and its `reasoning` sent verbatim when given (a reasoning model must be told to think or not)."""
    return Model(cfg["url"], _secret(cfg), cfg["model"], timeout=float(cfg.get("timeout_s", DEFAULT_TIMEOUT)),
                 body={"reasoning": cfg["reasoning"]} if cfg.get("reasoning") is not None else {}, session=session)


async def recognise(kind: str, png: bytes, cfg: dict, session: aiohttp.ClientSession | None = None, *,
                    prompt: str | None = None) -> dict:
    """`kind` picks the prompt and how the reply is split: `unified` for the workspace's one recogniser,
    the three per-kind prompts for a bench route. cfg is the [recogniser] section or one [bench.*]
    section: url, model, machine, timeout_s, and optionally api_key_file (a bearer token) and reasoning.
    `prompt` replaces the prompt text without changing how the reply is split. The rendered page may be of any size."""
    if kind not in PROMPTS:
        return {"error": f"unknown kind {kind!r}", "seconds": 0.0}
    profile = reading_profile(kind)
    if prompt:
        profile = replace(profile, reading=prompt)
    r = await read(model_for(cfg, session), image=png, mime="image/png", profile=profile, max_bytes=len(png))
    if not r.ok:
        data = r.reply.data if r.reply is not None else None
        return {"error": r.error, "seconds": r.seconds or 0.0, **({"unreachable": True} if r.unreachable else {}),
                **({"raw": data} if data is not None else {})}
    return {"kind": kind, "latex": r.latex, "text": r.text, "description": r.description, "model": r.model,
            "machine": cfg.get("machine", "?"), "seconds": round(r.seconds, 3), "usage": r.usage, "raw": r.raw}


async def health(cfg: dict) -> dict:
    """Whether the recogniser lists its models; asked with no token."""
    return await Model(cfg["url"], None, cfg.get("model", "")).health()
