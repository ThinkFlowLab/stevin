"""The caller's model: an OpenAI-compatible endpoint that reads images, reached with one plain HTTP request per call.

The library's functions take any object with an async `complete(messages, *, image, mime, sampling) -> Reply` (and,
optionally, `vision`: False for a model that reads text only); `Model` is the one for an address and a key. An
application that has a model client of its own (a metering proxy, a ledger, a consent check) passes an object of its
own instead, and every call goes through it.
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

import aiohttp

from stevin_ink.shapes import Reply

DEFAULT_TIMEOUT = 30.0
# The sampling keys a request carries by default: a proxy in front of the endpoint may strip or refuse any other.
SAMPLING_KEYS = ("max_tokens", "temperature", "top_p")


class Caller(Protocol):
    async def complete(self, messages: list[dict], *, image: bytes | None = None, mime: str = "image/png",
                       sampling: Mapping[str, Any] | None = None) -> Reply: ...


def with_image(messages: list[dict], image: bytes | None, mime: str) -> list[dict]:
    """The messages with the image put before the text of the last one, a user's, as a data URI."""
    msgs = [dict(m) for m in messages]
    if image is not None and msgs and msgs[-1]["role"] == "user":
        msgs[-1]["content"] = [
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(image).decode()}},
            {"type": "text", "text": msgs[-1]["content"]}]
    return msgs


@dataclass
class Model:
    """An OpenAI-compatible endpoint: `url` is its base, ending in /v1 (a trailing slash or not), `key` the bearer
    token (None or "" for none), `model` the model's name. A request is one POST to <url>/chat/completions, not
    streamed, whose body holds `model`, `messages` and the sampling keys of SAMPLING_KEYS the call gives, and nothing
    else unless asked: `body` adds fields to every request (a `reasoning` field, say), `headers` adds headers.
    `trust_env`: read proxy settings from the environment (off unless asked). `session`: an aiohttp session to use,
    left open. The library holds no key of its own."""
    url: str
    key: str | None
    model: str
    timeout: float = DEFAULT_TIMEOUT
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] = field(default_factory=dict)
    vision: bool = True
    trust_env: bool = False
    session: aiohttp.ClientSession | None = None

    def _headers(self) -> dict:
        h = dict(self.headers)
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"
        return h

    async def complete(self, messages: list[dict], *, image: bytes | None = None, mime: str = "image/png",
                       sampling: Mapping[str, Any] | None = None) -> Reply:
        body = {"model": self.model, "messages": with_image(messages, image, mime),
                **{k: v for k, v in (sampling or {}).items() if k in SAMPLING_KEYS}, **self.body}
        timeout = aiohttp.ClientTimeout(total=float(self.timeout))
        own = self.session is None
        session = self.session or aiohttp.ClientSession(timeout=timeout, trust_env=self.trust_env)
        t0 = time.monotonic()
        try:
            async with session.post(self.url.rstrip("/") + "/chat/completions", json=body, headers=self._headers(),
                                    timeout=timeout) as r:
                secs = time.monotonic() - t0
                if r.status != 200:
                    return Reply(None, f"{self.model} at {self.url}: HTTP {r.status} {(await r.text())[:300]}", seconds=secs,
                                 unreachable=r.status in (502, 503, 504))
                data = await r.json()
        except TimeoutError:
            # Up, but no answer in time: most often a reasoning model thinking before it writes.
            return Reply(None, f"{self.model} at {self.url}: no answer within {float(self.timeout):g} s, the Model's "
                               "timeout. A reasoning model may still be thinking: turn its reasoning off for reading "
                               "(stevin-ink's README, \"Reasoning models\"), or give the Model a longer timeout.",
                         seconds=time.monotonic() - t0)
        except aiohttp.ClientError as e:
            # No connection, or one closed at once: nothing answers on the far side yet (a server still loading its
            # weights refuses the port). A timeout, above, is a model that is up.
            unreachable = isinstance(e, aiohttp.ClientConnectionError)
            return Reply(None, f"{self.model} at {self.url}: {type(e).__name__}: {e}", seconds=time.monotonic() - t0,
                         unreachable=unreachable)
        except ValueError as e:                  # a 200 whose body is not JSON
            return Reply(None, f"{self.model} at {self.url}: not JSON: {e}", seconds=time.monotonic() - t0)
        finally:
            if own:
                await session.close()
        try:
            content = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            return Reply(None, "malformed completion", seconds=secs, data=data)
        return Reply(content, model=data.get("model", self.model) if isinstance(data, dict) else self.model,
                     seconds=secs, usage=data.get("usage"), data=data)

    async def health(self, timeout: float = 5.0) -> dict:
        """Whether the endpoint answers: {ok, models, seconds}, or {ok: False, error, seconds}."""
        t0 = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout), trust_env=self.trust_env) as s:
                async with s.get(self.url.rstrip("/") + "/models", headers=self._headers()) as r:
                    data = await r.json()
                    return {"ok": r.status == 200, "models": [m.get("id") for m in data.get("data", [])],
                            "seconds": round(time.monotonic() - t0, 3)}
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}", "seconds": round(time.monotonic() - t0, 3)}
