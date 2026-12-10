"""Thin client for the kernel service (kernel/service.py): compile turns, challenges, certificates."""

from __future__ import annotations

import asyncio
import hashlib

import aiohttp

from agents.faults import fault


def sha16(text: str) -> str:
    """As kernel/env.sha16."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def other_challenge(cert: dict, challenge: str | None, url: str) -> dict:
    """The certificate as it stands, or refused when the kernel graded another text under the challenge's name (two
    kernels, one name). The hash is the kernel's of its stored file, `source.rstrip() + "\\n"`."""
    had = (cert.get("env") or {}).get("challengeSha")
    if not challenge or not had or had == sha16(challenge.rstrip() + "\n"):
        return cert
    why = f"the kernel graded another text under this challenge's name ({had})"
    fault(f"kernel ({url})", why, cls="service")
    return {**cert, "accepted": False, "log": why}


def own_name(name: str, text: str) -> str:
    """The name a signed statement is frozen under when its own is held by another text in this kernel: a statement
    named by one kernel and certified by another (a page replayed, restored or imported; a kernel two installations
    share). Made from the text, so every asker of this text finds the same file, and another text never does."""
    return f"{name}T{sha16(text.rstrip() + chr(10))[:12]}"


def held_by_other(status: int, answer: dict, text: str) -> bool:
    """A freeze answered 409 for a file whose text is not `text` (a kernel that does not say which counts as the same,
    as before; `other_challenge` still refuses its certificate)."""
    had = status == 409 and isinstance(answer, dict) and answer.get("challengeSha")
    return bool(had) and had != sha16(text.rstrip() + "\n")


class KernelClient:
    def __init__(self, url: str, timeout_s: float = 400.0, *, headers: dict | None = None):
        self.url = url.rstrip("/")
        if headers is None:                    # this installation's token for its own kernel (server/bearer.py)
            from server import bearer
            from server.config import load_config
            headers = bearer.headers(load_config().get("kernel", {}))
        self.headers = headers
        # no total: a Lean run held by the storage or money hold is frozen, not over; a hold is waited out
        self.timeout = aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10)

    async def _post(self, path: str, body: dict) -> tuple[int, dict]:
        if not self.url:                       # no kernel consent allows (invariant 6, server/consent.py)
            from server import consent
            raise consent.NotAllowed(consent.Off("kernel"))
        while True:
            async with aiohttp.ClientSession(timeout=self.timeout) as s:
                async with s.post(self.url + path, json=body, headers=self.headers) as r:
                    if r.status == 423:         # held: asked again until released; nothing ran
                        held = True
                    else:
                        try:
                            data = await r.json()
                        except Exception:  # noqa: BLE001
                            data = {"error": (await r.text())[:500]}
                        return r.status, data
            if held:
                await asyncio.sleep(3.0)

    async def info(self) -> dict:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.get(self.url + "/info") as r:
                return await r.json()

    warm_sessions = True                 # `compile` takes a `session` (kernel/warm.py)

    async def compile(self, source: str, names: list[str] | None = None, timeout_s: float | None = None, *,
                      inspect: bool = False, modules: dict[str, str] | None = None, key: str | None = None,
                      own: bool = False, session: str | None = None) -> dict:
        """`session`: the search's warm Lean (kernel/warm.py), whose answer is a cold one's without the imports elaborated
        again; a kernel without warm sessions compiles cold. `inspect`: also what the file declares in `Page`, `{"inspect": {name: {kind, hash, uses, shadows, token}}}`
        (kernel/decls.py). Names stay bare; the service qualifies them inside `namespace Page`. `own`: every declaration
        the file adds, read from Lean, `{"own": {full name: {kind, axioms, line, typeHash}}}`, and each one's axioms in
        `axioms` by the name the file wrote."""
        status, d = await self._post("/compile", {"source": source, "names": names or [], **({"timeout_s": timeout_s} if timeout_s else {}),
                                                  **({"inspect": True} if inspect else {}), **({"own": True} if own else {}),
                                                  **({"modules": modules, "key": key} if modules else {}),
                                                  **({"session": session} if session else {})})
        if status != 200:                   # the service failed, not the Lean: a fault of the job (agents/faults.py)
            fault(f"kernel ({self.url})", f"/compile answered HTTP {status}: {str(d)[:300]}", cls="service")
            # `infra` "service": no Lean ran, so the answer is no verdict on the file (a request over the kernel's
            # limit is answered 413 unread)
            return {"ok": False, "messages": [{"severity": "error", "line": 0, "col": 0, "text": f"kernel service: {d}"}], "axioms": {}, "seconds": 0,
                    "infra": "service", "status": status}
        return d

    async def add_challenge(self, name: str, source: str, session: str | None = None) -> tuple[int, dict]:
        return await self._post("/challenges", {"name": name, "source": source, **({"session": session} if session else {})})

    async def frozen_as(self, name: str, challenge: str) -> tuple[str, int, dict]:
        """The name under which this kernel holds `challenge`, freezing it if it holds it under none: its own name, or,
        when that name holds another text, `own_name` (frozen there once). (name, status, answer) of the last freeze."""
        status, d = await self.add_challenge(name, challenge)
        if held_by_other(status, d, challenge):
            name = own_name(name, challenge)
            status, d = await self.add_challenge(name, challenge)
        return name, status, d

    async def certify(self, name: str, solution: str, theorem_names: list[str], challenge: str | None = None,
                      timeout_s: float | None = None, parts: dict[str, str] | None = None) -> dict:
        """`challenge`: the signed statement's Lean. It is graded under the name this kernel holds it by (`frozen_as`):
        its own, or, when another text holds that name here, the one made from its text, so a statement named by
        another kernel is still certified against itself. A kernel that has never seen it (the workspace's, standing
        in for a server that went down, or a server set up after the signature) has it frozen from the signed text,
        which is the same file on every machine."""
        if challenge:
            name, s2, c = await self.frozen_as(name, challenge)
            if s2 not in (200, 409) or (s2 == 200 and not c.get("built")):
                fault(f"kernel ({self.url})", f"the challenge {name} was not frozen: HTTP {s2}: {str(c)[:300]}", cls="service")
        status, d = await self._post("/certify", {"name": name, "solution_source": solution, "theorem_names": theorem_names,
                                                **({"timeout_s": timeout_s} if timeout_s else {}), **({"parts": parts} if parts else {})})
        if status != 200:
            fault(f"kernel ({self.url})", f"/certify answered HTTP {status}: {str(d)[:300]}", cls="service")
            return {"accepted": False, "steps": [], "seconds": {}, "log": f"kernel service {status}: {d}"}
        return other_challenge(d, challenge, self.url)


class Warmed:
    """A job's kernel: every compile names the job's warm Lean (`session`, kernel/warm.py), so that the formalisation's
    checks, the planner's tries and the proof search's turns of one job import Mathlib once; a freeze (`add_challenge`)
    is checked there too. A compile with stub modules, and a kernel that takes no session (a test's), are left as they
    are. Everything else is the kernel's."""

    def __init__(self, kernel, session: str):
        self.kernel, self.session = kernel, session

    def __getattr__(self, name):
        return getattr(self.kernel, name)

    async def compile(self, source, names=None, *args, **kw):
        if "session" not in kw and not kw.get("modules") and getattr(self.kernel, "warm_sessions", False) is True:
            kw = {**kw, "session": self.session}
        return await self.kernel.compile(source, names, *args, **kw)

    async def add_challenge(self, name, source, **kw):
        """A freeze in the job's warm Lean, as its compiles are (R-14)."""
        if "session" not in kw and getattr(self.kernel, "warm_sessions", False) is True:
            kw = {**kw, "session": self.session}
        return await self.kernel.add_challenge(name, source, **kw)
