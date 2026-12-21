"""The agents' way to the sandbox service. Errors are values, as with the model client: a run never raises; a sandbox
that refused or did not answer is also a fault of the job that asked (agents/faults.py)."""

from __future__ import annotations

import asyncio
import base64

import aiohttp

from agents.faults import fault


class SandboxClient:
    HELD_POLL_S = 3.0

    def __init__(self, url: str, timeout_s: float = 700.0, *, on_held=None, headers: dict | None = None):
        self.url = url.rstrip("/")
        if headers is None:                    # this installation's token for its own sandbox (server/bearer.py)
            from server import bearer
            from server.config import load_config
            headers = bearer.headers(load_config().get("sandbox", {}))
        self.headers = headers
        # no total: a run held by the storage or money hold is frozen, not over (R-112); the run's
        # own wall clock counts only its unfrozen seconds, so the connection is bounded by connecting, not by a total
        self.timeout = aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10)
        self.on_held = on_held

    async def info(self) -> dict:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as s, s.get(self.url + "/info") as r:
                return await r.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            return {"error": f"{type(e).__name__}: {e}"}

    async def run(self, code: str, *, language: str = "python", wall_s: float | None = None,
                  files: dict[str, bytes] | None = None) -> dict:
        if not self.url:                       # no sandbox consent allows (invariant 6): errors are values here
            from server import consent
            consent.refused("experiments", "A program was not run.")
            return {"exit": None, "killed": None, "stdout": "", "stderr": "", "error": str(consent.Off("experiments"))}
        body = {"code": code, "language": language, "wall_s": wall_s,
                "files": {k: base64.b64encode(v).decode() for k, v in (files or {}).items()}}
        try:
            while True:
                async with aiohttp.ClientSession(timeout=self.timeout) as s, s.post(self.url + "/run", json=body, headers=self.headers) as r:
                    if r.status == 423:         # everything is held: asked again until released; nothing ran, nothing counts
                        held = True
                    elif r.status != 200:
                        why = f"sandbox {r.status}: {(await r.text())[:300]}"
                        fault(f"sandbox ({self.url})", why, cls="service")
                        return {"exit": None, "killed": None, "error": why, "stdout": "", "stderr": ""}
                    else:
                        return await r.json()
                if held:
                    if self.on_held:
                        await self.on_held()
                    await asyncio.sleep(self.HELD_POLL_S)
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            why = f"sandbox unreachable: {type(e).__name__}: {e}"
            fault(f"sandbox ({self.url})", why, cls="service")
            return {"exit": None, "killed": None, "error": why, "stdout": "", "stderr": ""}
