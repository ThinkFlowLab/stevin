"""Voice for the Chair (doc/spec/2-page/voice.md): a recording is kept beside the page's log and
transcribed by the `[speech]` endpoint (OpenAI-compatible /audio/transcriptions, R-27; Whisper on a machine the author controls, or OpenRouter
through the proxy in Tier 2). The browser sends the transcript as a `say`, and the Chair reads it as a transcript
(agents/chair.said). Nothing here writes to the page: the server answers the browser, which says.

No condensing: a short turn that rewrites the transcript into the page's notation can copy its prompt's examples into a
spoken problem and drop the instruction at its end; the Chair reads speech itself."""

from __future__ import annotations

import time
from pathlib import Path

from server.paths import inside

import aiohttp

from agents.llm import app_token

MAX_BYTES = 8 * 1024 * 1024            # about four minutes of 16 kHz mono WAV
def audio_dir(pages_root: Path, board: str, page: str) -> Path:
    return inside(pages_root, board, f"{page}.audio")


def vocabulary(state: dict, limit: int = 60) -> str:
    """A hint for the speech model (the `prompt` of /audio/transcriptions): the page's row names and the longer words of its
    rows, so that "d28", "gcd" or "parabola" are heard as the page writes them."""
    import re as _re
    refs = [c["ref"] for c in state.get("claims") or [] if c.get("ref")]
    words: list[str] = []
    for c in state.get("claims") or []:
        for w in _re.findall(r"[A-Za-z][A-Za-z-]{3,}", _re.sub(r"\$[^$]*\$|\\[A-Za-z]+", " ", c.get("prose") or "")):
            if w.lower() not in (x.lower() for x in words):
                words.append(w)
    return ("Mathematics on a page with rows " + ", ".join(refs[:40]) + ". " if refs else "Mathematics. ") + ", ".join(words[:limit])


async def transcribe(cfg: dict, proxy_cfg: dict, wav: bytes, *, prompt: str | None = None) -> dict:
    """{text, seconds, model} or {error}. `prompt` is the page's vocabulary (`vocabulary`)."""
    url = cfg["url"].rstrip("/") + "/audio/transcriptions"
    form = aiohttp.FormData()
    form.add_field("file", wav, filename="speech.wav", content_type="audio/wav")
    form.add_field("model", cfg["model"])
    if cfg.get("language"):
        form.add_field("language", cfg["language"])
    if prompt:
        form.add_field("prompt", prompt[:800])
    headers = {"Authorization": f"Bearer {app_token(proxy_cfg)}"} if cfg.get("via_proxy") else {}
    t0 = time.monotonic()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=float(cfg.get("timeout_s", 60)))) as s:
            async with s.post(url, data=form, headers=headers) as r:
                body = await r.json(content_type=None)
                if r.status != 200 or not isinstance(body, dict) or not isinstance(body.get("text"), str):
                    return {"error": f"{r.status}: {str(body)[:200]}"}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    return {"text": body["text"].strip(), "seconds": round(time.monotonic() - t0, 2), "model": cfg["model"],
            "cost": float((body.get("usage") or {}).get("cost") or 0.0)}
