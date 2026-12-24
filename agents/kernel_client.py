"""Thin client for the kernel service (kernel/service.py): compile turns, challenges, certificates."""

from __future__ import annotations

import asyncio
import contextvars
import uuid
import contextlib
import hashlib
import os
import socket
from pathlib import Path

import aiohttp

from agents.faults import fault

ROOT = Path(__file__).resolve().parent.parent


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


def installation() -> str:
    """This installation's name for a kernel it may share with another, made from where it is: a REPL never serves two."""
    return hashlib.sha256(f"{socket.gethostname()}:{os.getuid()}:{ROOT}".encode()).hexdigest()[:16]


# who is told where a certificate check stands while it waits and runs (`watched`): an async function of one dict
_WATCH: contextvars.ContextVar = contextvars.ContextVar("certificate_check_watch", default=None)
WATCH_S = 3.0               # how often the kernel is asked


@contextlib.contextmanager
def watched(say):
    """Inside, `say` is told of every change in where a `certify` stands: `{"state": "waiting", "jobs": n, "checks": n}` or
    `{"state": "running"}`, with `second` on its second try."""
    token = _WATCH.set(say)
    try:
        yield
    finally:
        _WATCH.reset(token)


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
            consent.refused("kernel", "Lean did not check anything.")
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

    takes_session = True                 # `compile`, `add_challenge` and `certify` take a `session`, the job that asks (kernel/repl.py)

    async def repls(self, **body) -> dict | None:
        """The kernel's pool of REPLs told that a driver runs (`driver`) or a job has ended (`release`); None from a kernel
        that has none. Asked once: a kernel that does not answer loses nothing by it."""
        if not self.url:
            return None
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.post(self.url + "/repls", json=body, headers=self.headers) as r:
                return (await r.json()).get("repls") if r.status == 200 else None

    async def compile(self, source: str, names: list[str] | None = None, timeout_s: float | None = None, *,
                      inspect: bool = False, modules: dict[str, str] | None = None, key: str | None = None,
                      own: bool = False, session: str | None = None, waiting=None) -> dict:
        """`session`: the job, whose REPL (kernel/repl.py) answers as a cold Lean does without the imports elaborated again.
        While every REPL is in use the job waits, and `waiting` is told why, then None once it goes on. `inspect`: also what the file declares in `Page`, `{"inspect": {name: {kind, hash, uses, shadows, token}}}`
        (kernel/decls.py). Names stay bare; the service qualifies them inside `namespace Page`. `own`: every declaration
        the file adds, read from Lean, `{"own": {full name: {kind, axioms, line, typeHash}}}`, and each one's axioms in
        `axioms` by the name the file wrote."""
        body = {"source": source, "names": names or [], **({"timeout_s": timeout_s} if timeout_s else {}),
                **({"inspect": True} if inspect else {}), **({"own": True} if own else {}),
                **({"modules": modules, "key": key} if modules else {}),
                **({"session": session, "owner": installation(), "waits": True} if session else {})}
        while True:
            status, d = await self._post("/compile", body)
            if waiting is not None:
                await waiting(str(d.get("waiting") or "it is in use") if status == 202 else None)
            if status != 202:
                break
            await asyncio.sleep(1.0)
        if status != 200:                   # the service failed, not the Lean: a fault of the job (agents/faults.py)
            fault(f"kernel ({self.url})", f"/compile answered HTTP {status}: {str(d)[:300]}", cls="service")
            # `infra` "service": no Lean ran, so the answer is no verdict on the file (a request over the kernel's
            # limit is answered 413 unread)
            return {"ok": False, "messages": [{"severity": "error", "line": 0, "col": 0, "text": f"kernel service: {d}"}], "axioms": {}, "seconds": 0,
                    "infra": "service", "status": status}
        return d

    async def add_challenge(self, name: str, source: str, session: str | None = None, waiting=None) -> tuple[int, dict]:
        """Freeze `source` as challenge `name` (R-14). `session`: the job, whose REPL checks that the statement elaborates
        in place of a `lake build`; while every REPL is in use the job waits, as for a compile, and `waiting` is told."""
        body = {"name": name, "source": source, **({"session": session, "owner": installation(), "waits": True} if session else {})}
        while True:
            status, d = await self._post("/challenges", body)
            if waiting is not None:
                await waiting(str(d.get("waiting") or "it is in use") if status == 202 else None)
            if status != 202:
                return status, d
            await asyncio.sleep(1.0)

    async def frozen_as(self, name: str, challenge: str) -> tuple[str, int, dict]:
        """The name under which this kernel holds `challenge`, freezing it if it holds it under none: its own name, or,
        when that name holds another text, `own_name` (frozen there once). (name, status, answer) of the last freeze."""
        status, d = await self.add_challenge(name, challenge)
        if held_by_other(status, d, challenge):
            name = own_name(name, challenge)
            status, d = await self.add_challenge(name, challenge)
        return name, status, d

    async def _certify_watched(self, body: dict, second: bool) -> tuple[int, dict]:
        """One `/certify`, and while it is out, whoever watches told where it stands (`watched`). A kernel that does not
        say, or a watcher that fails, changes nothing about the check."""
        say = _WATCH.get()
        if say is None:
            return await self._post("/certify", body)
        ticket = uuid.uuid4().hex

        async def watch():
            last = None
            while True:
                await asyncio.sleep(WATCH_S)
                with contextlib.suppress(Exception):
                    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
                        async with s.get(f"{self.url}/checks/{ticket}", headers=self.headers) as r:
                            now = await r.json() if r.status == 200 else None
                    if now and now != last:
                        await say({**now, **({"second": True} if second else {})})
                        last = now
        watcher = asyncio.create_task(watch())
        try:
            return await self._post("/certify", {**body, "ticket": ticket})
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

    async def certify(self, name: str, solution: str, theorem_names: list[str], challenge: str | None = None,
                      timeout_s: float | None = None, parts: dict[str, str] | None = None, session: str | None = None,
                      background: bool = False) -> dict:
        """`challenge`: the signed statement's Lean. It is graded under the name this kernel holds it by (`frozen_as`):
        its own, or, when another text holds that name here, the one made from its text, so a statement named by
        another kernel is still certified against itself. A kernel that has never seen it (the workspace's, standing
        in for a server that went down, or a server set up after the signature) has it frozen from the signed text,
        which is the same file on every machine.

        A check whose run was cut or died (`failure.kind` "runtime": its clock, its memory) is no verdict on the proof. It
        is asked once more with the checker's kernels one at a time, each with the machine's memory to itself; when that
        ends so too, or the kernel service answered no check at all, the answer says `noVerdict`, and nothing may take it
        for a refusal (R-272). `tries`: what each such try ended on."""
        if challenge:
            name, s2, c = await self.frozen_as(name, challenge)
            if s2 not in (200, 409) or (s2 == 200 and not c.get("built")):
                fault(f"kernel ({self.url})", f"the challenge {name} was not frozen: HTTP {s2}: {str(c)[:300]}", cls="service")
        body = {"name": name, "solution_source": solution, "theorem_names": theorem_names,
                **({"timeout_s": timeout_s} if timeout_s else {}), **({"parts": parts} if parts else {}),
                **({"session": session} if session else {}), **({"background": True} if background else {})}
        tries: list[dict] = []
        for again in ({}, {"one_at_a_time": True}):
            status, d = await self._certify_watched({**body, **again}, second=bool(again))
            if status != 200:
                fault(f"kernel ({self.url})", f"/certify answered HTTP {status}: {str(d)[:300]}", cls="service")
                return {"accepted": False, "steps": [], "seconds": {}, "log": f"kernel service {status}: {d}", "noVerdict": True,
                        "failure": {"kind": "service", "site": None, "message": f"the kernel service answered HTTP {status}"},
                        **({"tries": tries} if tries else {})}
            if d.get("accepted") or (d.get("failure") or {}).get("kind") != "runtime":
                return {**other_challenge(d, challenge, self.url), **({"tries": tries} if tries else {})}
            tries.append({"message": str(d["failure"].get("message") or "")[-300:], "seconds": d.get("seconds") or {}, **({"oneAtATime": True} if again else {})})
        return {**d, "noVerdict": True, "tries": tries}


class WithRepl:
    """A job's kernel: every compile names the job, so that the formalisation's checks, the planner's tries and the proof
    search's turns, every step of a plan included, share its REPL (kernel/repl.py); a freeze is checked there too. A compile with stub modules, and a
    kernel that takes no session (a test's), are left as they are. Everything else is the kernel's. `say`: told when the
    job waits for a REPL, with why, and when it goes on (None)."""

    def __init__(self, kernel, session: str, say=None):
        self.kernel, self.session, self.say = kernel, session, say
        self.takes = getattr(kernel, "takes_session", False) is True
        self.used = False
        self.waits: str | None = None               # why, as last said

    def __getattr__(self, name):
        return getattr(self.kernel, name)

    async def _waiting(self, why: str | None) -> None:
        if why != self.waits:                       # once for all the steps that wait together
            self.waits = why
            if self.say is not None:
                with contextlib.suppress(Exception):
                    await self.say(why)

    async def compile(self, source, names=None, *args, **kw):
        if self.takes and not kw.get("modules"):
            self.used = True
            kw = {"session": self.session, "waiting": self._waiting, **kw}
        return await self.kernel.compile(source, names, *args, **kw)

    async def add_challenge(self, name, source, **kw):
        """A freeze checked in the job's REPL, as its compiles are (R-14)."""
        if self.takes:
            self.used = True
            kw = {"session": self.session, "waiting": self._waiting, **kw}
        return await self.kernel.add_challenge(name, source, **kw)

    async def certify(self, *args, **kw):
        return await self.kernel.certify(*args, **{**({"session": self.session} if self.takes else {}), **kw})

    def done(self) -> None:
        """The job has ended, whichever way: its REPL goes to the next. Told beside the job, whose end waits for no kernel;
        the driver waits for what is still under way when it ends (`given_back`)."""
        if self.used:
            t = asyncio.create_task(self._give_back())
            GIVING.add(t)
            t.add_done_callback(GIVING.discard)

    async def _give_back(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.kernel.repls(release=self.session), 10)


GIVING: set[asyncio.Task] = set()                   # the REPLs being given back


async def given_back() -> None:
    """Every REPL given back by now has reached the kernel, or ten seconds have passed."""
    if GIVING:
        await asyncio.wait(set(GIVING), timeout=10)
