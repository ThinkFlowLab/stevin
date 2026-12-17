"""A warm Lean per search: the imports elaborated once, every later file of the search elaborated against them.

A cold compile starts Lean, which imports Mathlib again (about 5 s on the worker) before it reads the file; a search
compiles two outlines and a file every turn, so most of a simple search's time was importing (test2/1: about 208 of
268 s, doc/plan/fast-simple-proofs.md). A session is `kernel/lean/Warm.lean` run by the toolchain's `lean --run`
behind the same walls as a cold compile (the `read` shape of kernel/confine.py), its stdin and stdout the kernel's
(`Spec.pipe`): a request is a file, the answer what `lean --json` would print for it, ended by the request's nonce.

A session is one search's (its `key`, which the agents give), never shared between searches, pages or accounts: the
file's code runs in the session's process while it is elaborated, as it does in a cold Lean, and could leave something
behind that changes what the same session says of a later file. The answers stay as untrusted as a cold run's; nothing
is accepted on them (the certificate check is cold, in a project of its own: kernel/service.py `certify`). A session is
stopped when its process ends, when it prints outside a request (a file's task left running), when a request runs past
its clock, and after `IDLE_S` without a request; at most `max_sessions` live at once, the longest idle stopped first.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sandbox.chain import unit_argv

IDLE_S = 600.0              # a search's turns come seconds apart; a session idle this long is done
LIFETIME_S = 3 * 3600.0     # the unit's own wall clock: a session lives no longer than a long search


@dataclass
class Session:
    key: str
    unit: str
    proc: asyncio.subprocess.Process
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    used: float = field(default_factory=time.monotonic)
    files: int = 0


class Warm:
    """The kernel's warm sessions. `spec_for(unit)` gives the walls' Spec of a session (kernel/service.py)."""

    def __init__(self, native, spec_for, *, max_sessions: int = 8, log=print, argv_for=None):
        self.native, self.spec_for, self.max_sessions, self.log = native, spec_for, max_sessions, log
        # the command a session runs: the walls' unit (sandbox/chain.unit_argv); a test gives its own
        self.argv_for = argv_for or (lambda spec: unit_argv(spec, landrun=native.landrun, python=native.python,
                                                            supervise=Path(__file__).resolve().parent.parent / "sandbox" / "supervise.py"))
        self.sessions: dict[str, Session] = {}
        self.starting = asyncio.Lock()

    async def _start(self, key: str) -> Session:
        while len(self.sessions) >= self.max_sessions:
            oldest = min(self.sessions.values(), key=lambda s: s.used)
            await self.stop(oldest.key, "the oldest of too many")
        unit = f"stevin-w-{uuid.uuid4().hex[:10]}"
        spec = self.spec_for(unit)
        argv = self.argv_for(spec)
        spec.meta.parent.mkdir(parents=True, exist_ok=True)
        proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL, limit=64 * 2**20)
        self.native.active.add(unit)            # held and thawed with the other runs (R-112)
        s = Session(key, unit, proc)
        self.sessions[key] = s
        self.log(f"warm: {unit} for {key}")
        return s

    async def stop(self, key: str, why: str = "") -> None:
        s = self.sessions.pop(key, None)
        if s is None:
            return
        self.native.active.discard(s.unit)
        try:
            s.proc.stdin.close()
        except (OSError, RuntimeError):
            pass
        await self.native.stop(s.unit)
        try:
            s.proc.kill()
        except ProcessLookupError:
            pass
        self.log(f"warm: {s.unit} for {key} stopped{': ' + why if why else ''} after {s.files} file(s)")

    async def reap(self) -> None:
        now = time.monotonic()
        for s in list(self.sessions.values()):
            if now - s.used > IDLE_S and not s.lock.locked():
                await self.stop(s.key, "idle")

    async def elaborate(self, key: str, text: str, timeout: float) -> tuple[int, str, float, str]:
        """(rc, what `lean --json` would print, seconds, "warm" | "cold" | "other"). "other": the file's imports are not
        the session's (a Lean imports once), and nothing was elaborated: the caller compiles it cold. rc as a cold Lean's (0, or 1 when it reported an
        error) when the session answered; 124 when the
        clock ran out, 1 when the process ended or broke the protocol: the session is then stopped, and the caller takes
        the answer as a cold run's that failed on its own."""
        await self.reap()
        async with self.starting:
            s = self.sessions.get(key)
            if s is None or s.proc.returncode is not None:
                if s is not None:
                    await self.stop(key, "its process had ended")
                s = await self._start(key)
        async with s.lock:
            t0 = time.monotonic()
            nonce = secrets.token_hex(16)
            if s.proc.stdout._buffer:            # noqa: SLF001  (output outside a request: something of a file still runs)
                await self.stop(key, "it printed outside a request")
                return 1, "the warm Lean printed outside a request; stopped", 0.0, "cold"
            try:
                s.proc.stdin.write((json.dumps({"nonce": nonce, "text": text}) + "\n").encode())
                await s.proc.stdin.drain()
                lines: list[str] = []
                how = "cold"
                while True:
                    raw = await asyncio.wait_for(s.proc.stdout.readline(), max(1.0, timeout - (time.monotonic() - t0)))
                    if not raw:                  # the process ended (a file's `IO.Process.exit`, a panic, the memory cap)
                        await self.stop(key, "its process ended")
                        return 1, "".join(lines), time.monotonic() - t0, how
                    line = raw.decode("utf-8", "replace")
                    try:
                        d = json.loads(line)
                    except ValueError:
                        d = None
                    if isinstance(d, dict) and set(d) == {"done", "header"}:
                        if d["done"] != nonce:   # an end that is not this request's: the session can no longer be read
                            await self.stop(key, "an answer out of turn")
                            return 1, "".join(lines), time.monotonic() - t0, how
                        how = d["header"]
                        break
                    lines.append(line)
            except asyncio.TimeoutError:
                await self.stop(key, "past its clock")
                return 124, f"timeout after {timeout:.0f} s", time.monotonic() - t0, "cold"
            except (BrokenPipeError, ConnectionResetError):
                await self.stop(key, "its pipe broke")
                return 1, "", time.monotonic() - t0, "cold"
            except BaseException:
                # a request left half read would be read as the next one's answer: the session goes with it
                await self.stop(key, "a request was not read to its end")
                raise
            s.used = time.monotonic()
            s.files += 1
            # the exit code a cold Lean gives: 1 when it reported an error, which the kernel reads (kernel/service.py)
            erred = any('"severity":"error"' in ln.replace(" ", "") for ln in lines)
            return int(erred), "".join(lines), s.used - t0, how

    async def close(self) -> None:
        for key in list(self.sessions):
            await self.stop(key, "the kernel stops")
