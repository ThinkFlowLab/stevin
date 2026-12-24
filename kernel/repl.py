"""The kernel's pool of REPLs: Leans that have imported Mathlib and built the indexes of `exact?` and `rw?` before a job
needs them, and elaborate file after file against that environment.

A cold compile starts Lean, which imports Mathlib again (5 to 8 s) before it reads the file; a job compiles a file every
turn. And the first `exact?` and the first `rw?` of every process each build an index (11 to 17 s and 9 to 17 s), which
Lean keeps in the process's memory only. A REPL is `kernel/lean/Repl.lean` run by the toolchain's `lean --run` behind the
walls of a cold compile (the `read` shape of kernel/confine.py), its stdin and stdout the kernel's (`Spec.pipe`): a
request is a file, the answer what `lean --json` would print for it, ended by the request's nonce.

**Whose it is.** A job (a row's Prove with every step of its plan) takes a REPL at its first file and keeps it to its
end; where every REPL is in use, the next job waits, first come, first served. A job whose files overlap borrows an idle
one too, as long as no other job waits. While one waits, a job gives its REPL back early: after `YIELD_S` without a file,
or when its certificate check begins; it queues again at its next file, and loses nothing, since every file starts from
the imports alone.

**Reuse.** A file's code runs in the REPL's process while it is elaborated, as it does in a cold Lean, and could leave
something behind that changes what is said of a later file. So a REPL is checked on known files before another job gets
it, and never serves two installations. The check catches the common damage, not an attack: the answers stay as
untrusted as a cold run's and nothing is accepted on them (the certificate check is cold, in a project of its own:
kernel/service.py `certify`).

**Memory.** A REPL with both indexes holds about 4.7 GiB of its own. One that has grown past `grown_mb` is replaced, the
pool lives only while a page's driver runs, and on a small machine every cold Lean run runs alone (`alone`).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import secrets
import subprocess
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from sandbox.chain import unit_argv

GIB = 2**30
YIELD_S = 160.0             # a job silent this long gives its REPL to one that waits: a model's reply is seldom longer
CERTIFYING_S = 5.0          # and after this long once its certificate check runs
LEASE_S = 150.0             # a driver says it runs every minute; one not heard for this long is gone
ASKED_S = 30.0              # a waiting job asks again every few seconds; one that stopped asking has left the queue
WALL_S = 365 * 86400.0      # the unit's own clock: none in practice, every reason to stop a REPL being one of the pool's
STEP_S = 600.0              # the clock of an import or an index: from a cold disk on a small machine they take minutes
CHECK_S = 120.0             # the clock of the check's files together
AGAIN_S = 60.0              # a pool that could not make a REPL compiles cold for this long, then tries again

HEAD = "import Mathlib\n\nnamespace Page\n\n"
EXACT = HEAD + "theorem replExact (a b : ℕ) (h : a ≤ b) : a < b + 1 := by exact?\n\nend Page\n"
RW = HEAD + "theorem replRw (a b : ℕ) : a * b = b * a := by rw?\n\nend Page\n"
FALSE = HEAD + "theorem replFalse : (2 : ℕ) + 2 = 5 := by norm_num\n\nend Page\n"
TRUE = HEAD + "theorem replTrue : (2 : ℕ) + 2 = 4 := by norm_num\n\nend Page\n"
STEPS = (HEAD + "end Page\n", EXACT, RW)        # what makes a REPL ready: the imports, then one index each


def visible_memory_gib(slice_: str | None = None) -> float:
    """The memory this kernel's Leans may use, in GiB: the machine's as Linux sees it (in WSL what `.wslconfig` gives),
    or less where this process's own control group or `slice_`, the slice its Leans run in, is limited."""
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    dirs = []
    with contextlib.suppress(OSError, IndexError):
        own = Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1].lstrip("/")
        here = Path("/sys/fs/cgroup") / own
        dirs = [d for d in (here, *here.parents) if Path("/sys/fs/cgroup") in d.parents]
    for d in dirs:
        with contextlib.suppress(OSError, ValueError):
            total = min(total, int((d / "memory.max").read_text()))        # "max" is no number: no limit
    if slice_:
        with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
            total = min(total, int(subprocess.run(["systemctl", "--user", "show", "-p", "MemoryMax", "--value", slice_],
                                                  capture_output=True, text=True, timeout=5).stdout))
    return total / 2**30


def pool_size(memory_gib: float) -> int:
    """How many REPLs a machine's memory holds: one up to 31 GB, then one for every 16 GB. A machine reports a little
    less than it is sold with (15.5 GiB for 16), hence the 2."""
    return max(1, math.floor((memory_gib + 2) / 16))


def certifies_alone(memory_gib: float) -> bool:
    """Under 16 GB a cold Lean run does not fit beside a REPL: at 10 GiB a certificate check read Mathlib's files from the
    disk again and again and did not end in four minutes, where it takes 44 s; at 7 GiB a challenge's `lake build` beside
    a REPL that was priming took 300 s, where it takes 12 s. So there every cold run runs alone."""
    return memory_gib + 2 < 16


def visible_cores(slice_: str | None = None) -> int:
    """The cores this kernel's Leans may use: the ones this process may run on, or fewer where this process's own control
    group or `slice_`, the slice its Leans run in, has a CPU quota (a simulated machine's `CPUQuota=800%` is 8)."""
    try:
        n = float(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        n = float(os.cpu_count() or 1)
    with contextlib.suppress(OSError, IndexError):
        own = Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1].lstrip("/")
        here = Path("/sys/fs/cgroup") / own
        for d in (here, *here.parents):
            if Path("/sys/fs/cgroup") not in d.parents:
                continue
            with contextlib.suppress(OSError, ValueError):
                quota, period = (d / "cpu.max").read_text().split()
                if quota != "max":
                    n = min(n, int(quota) / int(period))
    if slice_:
        with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
            usec = subprocess.run(["systemctl", "--user", "show", "-p", "CPUQuotaPerSecUSec", "--value", slice_],
                                  capture_output=True, text=True, timeout=5).stdout.strip()
            if usec and usec != "infinity":
                n = min(n, _seconds(usec))
    return max(1, math.floor(n + 1e-9))


def _seconds(text: str) -> float:
    """systemd's time span ("8s", "500ms", "1s 500ms") in seconds."""
    total, units = 0.0, {"us": 1e-6, "ms": 1e-3, "s": 1.0, "min": 60.0}
    for part in text.split():
        num = part.rstrip("abcdefghijklmnopqrstuvwxyz")
        total += float(num) * units[part[len(num):]]
    return total


def machine_settings(memory_gib: float, cores: int, shared: bool = False) -> dict:
    """The kernel's numbers for a machine, where the configuration does not set them: how many REPLs it keeps, how many
    cold Lean runs it runs at once (its slots: compiles, builds, a certificate check's comparator runs; a REPL's files
    take none), the threads of each, and whether a cold run needs the machine alone.

    Measured on simulated machines of 8 cores, a REPL's files outside the slots: under 16 GB 3 slots
    with Lean on 2 threads (on 4 threads only 1 fits; a cold run is no faster on 4), the REPL stopped for every cold run;
    at 16 GB 4 beside one REPL (5 finish no more and read Mathlib from the disk again); at 32 GB 5 beside two, where the
    cores, not memory, stop the gain (memory held 8 with no stall). Above 32 GB nothing was measured: 4 slots more for
    every further 16 GB, beside its REPL. Never more than 5 for every 8 cores. A REPL runs on 4 threads and elaborates as
    many of its job's files at once: a file is as fast beside the others as alone while they are no more than its
    threads."""
    small = certifies_alone(memory_gib)
    repls = pool_size(memory_gib)
    if shared:
        repls = min(repls, 2)
    by_memory = 3 if small else 4 if memory_gib + 2 < 32 else 8 + 4 * (pool_size(memory_gib) - 2)
    by_cores = max(1, cores * 5 // 8)
    return {"repls": repls, "slots": min(by_memory, by_cores), "lean_threads": 2 if small else 4, "repl_threads": 4,
            "alone": small}


@dataclass(eq=False)
class Repl:
    unit: str
    proc: asyncio.subprocess.Process | None = None
    meta: Path | None = None            # the supervisor's report, written when the process has ended
    cgroup: Path | None = None
    ready: bool = False                 # it can take a file; until then it is being made or checked
    taken: int = 0                      # its job's files given to it and not yet answered
    pending: dict = field(default_factory=dict)     # the files in flight, by nonce: the futures their answers resolve
    reader: asyncio.Task | None = None
    retiring: str | None = None         # why it is stopped once its files in flight are answered; it takes no more
    stage: int = 0                      # how many of STEPS it has done
    job: str | None = None
    last_job: str | None = None
    owner: str | None = None            # the installation it has served
    used: float = field(default_factory=time.monotonic)
    files: int = 0
    own_peak: int = 0                   # the largest anonymous memory seen, in bytes
    task: asyncio.Task | None = None    # making or checking it


@dataclass
class Waiter:
    owner: str
    since: float = field(default_factory=time.monotonic)
    seen: float = field(default_factory=time.monotonic)


def _used(r: "Repl") -> int:
    """How many of a REPL's threads its files hold: those its job waits for, and those a stopped step left running."""
    return r.taken + sum(f.cancelled() for f in r.pending.values())


def _busy(r: "Repl") -> bool:
    return r.taken > 0 or bool(r.pending)


def _errors(out: str) -> bool:
    return any('"severity":"error"' in ln.replace(" ", "") for ln in out.splitlines())


def _found(out: str) -> str:
    """What `exact?` answered, as one text; empty when it found nothing."""
    said = []
    for ln in out.splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            said.append(str(json.loads(ln).get("data") or ""))
    return "\n".join(s for s in said if "Try this" in s)


class ReplPool:
    """`spec_for(unit)` gives the walls' Spec of a REPL; `gate()` the machine's token where several kernels share it,
    taken for each file and never while a job waits for a REPL. A file takes none of the kernel's slots, which are its
    cold runs': a search's file never waits behind a certificate check."""

    def __init__(self, native, spec_for, *, size: int = 1, grown_mb: int = 6144, gate=contextlib.nullcontext, log=print,
                 argv_for=None, own_memory=None, tag: str = "", files_at_once: int = 4):
        # its units are named after this kernel and its process, so that the next one finds what a killed one left
        self.tag = f"stevin-r-{tag}-" if tag else "stevin-r-"
        self.native, self.spec_for, self.size, self.grown, self.gate, self.log = native, spec_for, size, grown_mb * 2**20, gate, log
        # the command a REPL runs: the walls' unit (sandbox/chain.unit_argv); a test gives its own, and its own memory
        self.argv_for = argv_for or (lambda spec: unit_argv(spec, landrun=native.landrun, python=native.python,
                                                            supervise=Path(__file__).resolve().parent.parent / "sandbox" / "supervise.py"))
        self.own_memory = own_memory or self._anon
        self.files_at_once = files_at_once
        self.repls: list[Repl] = []
        self.waiting: dict[str, Waiter] = {}        # by job, in the order they came
        self.drivers: dict[str, float] = {}
        self.yielding: Counter = Counter()          # jobs whose certificate check runs
        self.checks = 0                             # cold runs that want the machine alone, waiting or running
        self.alone_for: Counter = Counter()         # and what they are, for the reason a job waits
        self.known: str | None = None               # what `exact?` answers on EXACT in a fresh REPL
        self.broken = 0.0                           # until when the pool compiles cold, a REPL having failed to start
        self.started = self.reused = self.files = self.others = 0
        self.beside: Counter = Counter()      # files sent, by how many of its job's were in flight with it
        self.stopped: Counter = Counter()
        self.own_peak = self.at_cap = 0
        self.changed = asyncio.Event()
        self.tender: asyncio.Task | None = None
        self.closed = False
        self.tick_s = 2.0

    # ---- what the kernel asks ----
    def here(self, driver: str) -> None:
        """A page's driver runs: the pool is kept ready while one does."""
        self.drivers[driver] = time.monotonic()
        self._fill()

    async def elaborate(self, job: str, text: str, timeout: float, *, owner: str = "", patience: float | None = None) -> tuple[int, str, float, str]:
        """(rc, what `lean --json` would print, seconds, how). how: "repl"; "other", nothing elaborated and the caller
        compiles the file cold, since its imports are not a REPL's (a Lean imports once) or no REPL can be started;
        "wait", every REPL in use for `patience` seconds, the output saying why, and the job keeps its place in the queue
        while it asks again. rc as a cold Lean's: 0, or 1 when it reported an error; 124 past the clock, 137 past the
        memory cap, 1 when the process ended or broke the protocol."""
        t0 = time.monotonic()
        while (r := self._pick(job, owner)) is None:
            if self.closed or self.size < 1 or time.monotonic() < self.broken:
                self.waiting.pop(job, None)
                return 0, "", 0.0, "other"
            if not self._of(job):
                self.waiting.setdefault(job, Waiter(owner)).seen = time.monotonic()
            self._tend()
            left = 1.0 if patience is None else patience - (time.monotonic() - t0)
            if left <= 0:
                return 0, self._why(), 0.0, "wait"
            changed = self.changed
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(changed.wait(), min(left, 1.0))
        try:
            async with self.gate():
                self.beside[r.taken] += 1
                rc, out, secs, how = await self._ask(r, text, timeout)
            if how == "other":
                self.others += 1
            else:
                self.files += 1
                r.files += 1
        finally:
            r.taken -= 1
            r.used = time.monotonic()
            if r in self.repls and (self.own_memory(r) or 0) > self.grown:      # so a file always has room under the cap
                r.retiring = "grown"
            if r in self.repls and r.retiring and not _busy(r):
                await self.stop(r, r.retiring)
            self._tend()
        return rc, out, secs, how

    async def release(self, job: str) -> None:
        """The job has ended: its REPLs are checked and go back to the pool."""
        self.waiting.pop(job, None)
        self.yielding.pop(job, None)
        for r in self._of(job):
            if _busy(r):                            # the job was cut off in a file: not worth waiting for
                await self.stop(r, "its job ended in a file")
            else:
                self._give_back(r)
        self._tend()

    @contextlib.asynccontextmanager
    async def certifying(self, job: str | None, alone: bool, why: str = "a certificate check", background: bool = False):
        """A certificate check or another cold Lean run (`why`), which needs no REPL: its job's goes to a job that waits.
        `alone`: the machine has no room for both, so it waits until no job has a REPL, and the idle ones are stopped;
        jobs that come meanwhile wait. Runs inside one another (a check's comparator runs) wait once. `background`: a
        check nobody waits for (a compiled proof's, R-272) waits for the page to be idle, no job with a REPL and none
        waiting for one, without holding back the jobs that come while it waits."""
        while alone and background and (any(r.job for r in self.repls) or self.waiting):
            self._tend()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.changed.wait(), 1.0)
        if job:
            self.yielding[job] += 1
        self.checks += alone
        if alone:
            self.alone_for[why] += 1
        try:
            self._tend()
            while alone and any(r.job for r in self.repls):
                self._tend()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self.changed.wait(), 1.0)
            if alone:
                for r in list(self.repls):
                    await self.stop(r, f"for {why}")
            yield
        finally:
            self.checks -= alone
            if alone:
                self.alone_for[why] -= 1
            if job and self.yielding[job] > 0:
                self.yielding[job] -= 1
            self._tend()

    def jobs(self) -> int:
        """The jobs that have a REPL or wait for one."""
        return len({r.job for r in self.repls if r.job} | set(self.waiting))

    def info(self) -> dict:
        own = max([self.own_peak, *(r.own_peak for r in self.repls)])
        return {"size": self.size, "idle": sum(r.ready and not r.job for r in self.repls),
                "in use": sum(r.job is not None for r in self.repls), "starting": sum(not r.ready for r in self.repls),
                "waiting": len(self.waiting), "started": self.started, "reused": self.reused, "files": self.files,
                "other imports": self.others, "own peak GiB": round(own / GIB, 2),
                "reclaims at the cap": self.at_cap + sum(self._events(r).get("max", 0) for r in self.repls),
                "stopped": dict(self.stopped), "files by how many at once": dict(sorted(self.beside.items()))}

    async def clear(self) -> None:
        """The REPLs an earlier run of this kernel left, killed before it could stop them: nothing else would end one. Those
        of another process of it that still runs (a test's beside the live one) are left alone."""
        for unit in await self.native.units(f"{self.tag}*"):
            pid = unit.removeprefix(self.tag).split("-")[0]
            if not (pid.isdigit() and Path(f"/proc/{pid}").exists()):
                self.log(f"repl: {unit} was left by a kernel that is gone")
                await self.native.stop(unit)

    async def close(self) -> None:
        self.closed = True
        if self.tender:
            self.tender.cancel()
        for r in list(self.repls):
            await self.stop(r, "the kernel stops")
        self._say()

    # ---- whose turn it is ----
    def _of(self, job: str) -> list[Repl]:
        return [r for r in self.repls if r.job == job]

    def _pick(self, job: str, owner: str) -> Repl | None:
        """The job's own REPL when it is free; else an idle one, when the job is the next in the queue, or has one
        already and nobody waits. A job's files go side by side to its REPL, up to `files` at once. Taken before anything
        else can run."""
        mine = self._of(job)
        r = next((r for r in mine if r.ready and not r.retiring and _used(r) < self.files_at_once), None)
        if r is None:
            if self.checks or (self.waiting if mine else next(iter(self.waiting), job) != job):
                return None
            idle = [r for r in self.repls if r.ready and not r.job and r.owner in (None, owner)]
            if not idle:
                return None
            r = max(idle, key=lambda r: r.stage)
            self.reused += r.last_job not in (None, job)
            r.job = r.last_job = job
            r.owner = owner
            self.waiting.pop(job, None)
        r.taken += 1
        return r

    def _why(self) -> str:
        if self.checks:
            why = next((w for w, n in self.alone_for.items() if n > 0), "a certificate check")
            return f"{why} needs the machine's memory"
        return "another job is using it" if any(r.job for r in self.repls) else "Lean is starting"

    def _wanted(self) -> bool:
        return bool(self.waiting) or self.checks > 0

    def _alive(self) -> bool:
        now = time.monotonic()
        self.drivers = {d: t for d, t in self.drivers.items() if now - t < LEASE_S}
        return bool(self.drivers)

    def _done_with(self, r: Repl, now: float) -> bool:
        """Whether a job gives this REPL to one that waits: it has another, it has been silent, or its certificate check
        runs and no other step of it compiles."""
        quiet = CERTIFYING_S if self.yielding[r.job] > 0 else YIELD_S
        return len(self._of(r.job)) > 1 or now - r.used > (0.0 if self.checks and self.yielding[r.job] > 0 else quiet)

    def _say(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    def _give_back(self, r: Repl) -> None:
        r.job, r.ready = None, False
        r.task = asyncio.create_task(self._checked(r))

    def _tend(self) -> None:
        """Everything that is due: REPLs given back, dead ones and unused ones stopped, missing ones made."""
        if self.closed:
            return
        now = time.monotonic()
        for job in [j for j, w in self.waiting.items() if now - w.seen > ASKED_S]:
            del self.waiting[job]
        for r in list(self.repls):
            if r.retiring and not _busy(r):
                self._stop_soon(r, r.retiring)
                continue
            if _busy(r) or not r.ready:
                continue
            if r.proc.returncode is not None:
                self._stop_soon(r, "its process ended")
            elif r.job and self._wanted() and self._done_with(r, now):
                self._give_back(r)
            elif not self._alive() and not self.waiting and (not r.job or now - r.used > YIELD_S):
                self._stop_soon(r, "no driver runs")
            elif not r.job and r.stage < len(STEPS) and not self._wanted():
                r.ready = False
                r.task = asyncio.create_task(self._steps(r))
        first = next(iter(self.waiting.values()), None)
        if first and not self.checks and len(self.repls) >= self.size and all(r.ready and not r.job for r in self.repls) \
                and not any(r.owner in (None, first.owner) for r in self.repls):
            self._stop_soon(self.repls[0], "another installation's turn")
        self._fill()
        if self.tender is None or self.tender.done():
            self.tender = asyncio.create_task(self._tending())
        self._say()

    async def _tending(self) -> None:
        while self.repls or self.waiting or self._alive():
            await asyncio.sleep(self.tick_s)
            try:
                self._tend()
            except Exception as e:  # noqa: BLE001  (the pool is tended as long as the kernel runs)
                self.log(f"repl: tending failed: {type(e).__name__}: {e}")

    def _fill(self) -> None:
        if self.closed or self.checks or time.monotonic() < self.broken:
            return
        want = self.size if self._alive() else min(self.size, len({r.job for r in self.repls if r.job}) + len(self.waiting))
        while len(self.repls) < want:
            r = Repl(f"{self.tag}{os.getpid()}-{uuid.uuid4().hex[:10]}")
            self.repls.append(r)
            r.task = asyncio.create_task(self._make(r))
        if self.repls and (self.tender is None or self.tender.done()):
            self.tender = asyncio.create_task(self._tending())

    # ---- a REPL's life ----
    async def _make(self, r: Repl) -> None:
        try:
            while self.native.held:                 # nothing starts under a hold (R-112)
                await self.native.thawed.wait()
            spec = self.spec_for(r.unit)
            argv = self.argv_for(spec)
            spec.meta.parent.mkdir(parents=True, exist_ok=True)
            r.meta = spec.meta
            r.proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                          stderr=asyncio.subprocess.DEVNULL, limit=64 * 2**20)
            r.reader = asyncio.create_task(self._read(r))
            self.native.active.add(r.unit)          # held and thawed with the other runs (R-112)
            self.started += 1
            self.log(f"repl: {r.unit} started")
        except OSError as e:
            await self._fail(r, f"{type(e).__name__}: {e}")
            return
        await self._steps(r)

    async def _steps(self, r: Repl) -> None:
        """The imports, then an index at a time; a job that waits takes it as soon as it has the imports."""
        while r.stage < len(STEPS) and not (r.stage and self._wanted()):
            async with self.gate():
                rc, out, secs, how = await self._ask(r, STEPS[r.stage], STEP_S)
            if how == "other" or (r.stage == 0 and rc != 0):
                await self._fail(r, f"its imports failed (exit {rc}) {out[-300:]}")
                return
            if r not in self.repls:                 # stopped while it was asked; `_ask` said why
                self._tend()
                return
            if STEPS[r.stage] == EXACT and self.known is None and not r.files:
                self.known = _found(out) or None
            r.stage += 1
            self.log(f"repl: {r.unit}: step {r.stage} of {len(STEPS)} in {secs:.1f} s")
        r.used, r.ready = time.monotonic(), True
        self._tend()

    async def _fail(self, r: Repl, why: str) -> None:
        self.broken = time.monotonic() + AGAIN_S
        self.log(f"repl: none could be made, files are compiled cold for {AGAIN_S:.0f} s: {why}")
        await self.stop(r, "could not start")

    async def _checked(self, r: Repl) -> None:
        """The known files before another job gets it: the false one refused, the true one passed, `exact?` as it was."""
        t0, why = time.monotonic(), None
        for text, good in ((FALSE, lambda rc, out: rc == 1 and _errors(out)), (TRUE, lambda rc, out: rc == 0),
                           (EXACT, lambda rc, out: self.known is None or _found(out) == self.known)):
            if text == EXACT and r.stage < 2:
                break
            async with self.gate():
                rc, out, _, how = await self._ask(r, text, CHECK_S)
            if r not in self.repls:
                self._tend()
                return
            if how == "other" or not good(rc, out):
                why = "failed its check"
                break
        own = self.own_memory(r) or 0
        if why is None and own > self.grown:
            why = "grown"
        if why:
            await self.stop(r, why)
            self._tend()
            return
        self.log(f"repl: {r.unit} checked in {time.monotonic() - t0:.1f} s, {own / GIB:.2f} GiB of its own after {r.files} file(s)")
        await self._steps(r)

    def _stop_soon(self, r: Repl, why: str) -> None:
        r.ready = False
        r.task = asyncio.create_task(self.stop(r, why))

    async def stop(self, r: Repl, why: str) -> None:
        if r not in self.repls:
            return
        self.repls.remove(r)
        self.at_cap += self._events(r).get("max", 0)
        self.own_peak = max(self.own_peak, r.own_peak)
        self.stopped[why] += 1
        self.native.active.discard(r.unit)
        for t in (r.task, r.reader):
            if t and t is not asyncio.current_task():
                t.cancel()
        for fut in r.pending.values():              # the files still in flight are compiled cold
            if not fut.done():
                fut.set_result(("other",))
        r.pending.clear()
        if r.proc is not None:
            with contextlib.suppress(OSError, RuntimeError):
                r.proc.stdin.close()
            await self.native.stop(r.unit)
            with contextlib.suppress(ProcessLookupError):
                r.proc.kill()
        self.log(f"repl: {r.unit} stopped: {why}; {r.files} file(s), at most {r.own_peak / GIB:.2f} GiB of its own")
        self._say()

    # ---- the files in flight ----
    async def _read(self, r: Repl) -> None:
        """Every answer to the file whose nonce its `done` line names: a REPL prints each answer whole, its messages and
        then that line, in the order its files end. Anything else ends it."""
        lines: list[str] = []
        try:
            while True:
                raw = await r.proc.stdout.readline()
                if not raw:                     # the process ended: a file's `IO.Process.exit`, a panic, the memory cap
                    await self._died(r)
                    return
                line = raw.decode("utf-8", "replace")
                try:
                    d = json.loads(line)
                except ValueError:
                    d = None
                if isinstance(d, dict) and set(d) >= {"done", "header"} and set(d) <= {"done", "header", "error"}:
                    fut = r.pending.pop(d["done"], None)
                    if fut is None:             # an end no file in flight has: what follows can no longer be read
                        await self.stop(r, "an answer out of turn")
                        return
                    if not fut.done():          # a step stopped meanwhile leaves its answer to be dropped here
                        fut.set_result(("answer", "".join(lines), d["header"]))
                    lines = []
                    self._say()
                elif not r.pending:             # output outside a request: something of a file still runs
                    await self.stop(r, "it printed outside a request")
                    return
                else:
                    lines.append(line)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  (a reader that fails ends its REPL, never the kernel)
            await self.stop(r, f"its answers could not be read: {type(e).__name__}")

    async def _died(self, r: Repl) -> None:
        """A REPL whose process ended with files in flight, and why, from its supervisor's report. With one file it is
        that file's doing; with several it is not known whose, so each of them is compiled cold, where a file that
        grows without end is caught under a cold run's cap of its own."""
        killed = None
        for _ in range(20):
            try:
                killed = json.loads(r.meta.read_text()).get("killed")
                break
            except (OSError, ValueError, AttributeError):
                if r.proc.returncode is not None:
                    break
                await asyncio.sleep(0.1)
        live = [f for f in r.pending.values() if not f.done()]
        if len(live) == 1:
            r.pending.clear()
            live[0].set_result(("rc", 137, "\nkilled: over the memory cap of a REPL") if killed == "oom" else ("rc", 1, ""))
        await self.stop(r, "over its memory cap" if killed == "oom" else "its process ended")

    async def _ask(self, r: Repl, text: str, timeout: float) -> tuple[int, str, float, str]:
        """One file's answer (`elaborate`), beside the others in flight; a REPL that broke the protocol, ended or ran
        out of time is stopped. "other": the REPL could not answer this file, which is then compiled cold."""
        t0 = time.monotonic()
        if r not in self.repls or r.proc is None:
            return 0, "", 0.0, "other"
        nonce = secrets.token_hex(16)
        fut = asyncio.get_running_loop().create_future()
        r.pending[nonce] = fut
        took = 0.0
        try:
            r.proc.stdin.write((json.dumps({"nonce": nonce, "text": text}) + "\n").encode())
            await r.proc.stdin.drain()
            while not fut.done():               # its clock, the seconds of a hold not counted; the memory every second
                held, t1 = self.native.held, time.monotonic()
                await asyncio.wait({fut}, timeout=min(1.0, max(0.01, timeout - took)))
                took += 0.0 if held or self.native.held else time.monotonic() - t1
                self.own_memory(r)
                if not fut.done() and took >= timeout:
                    r.pending.pop(nonce, None)
                    fut.cancel()
                    await self.stop(r, "past its clock")
                    return 124, f"timeout after {timeout:.0f} s", time.monotonic() - t0, "repl"
        except (BrokenPipeError, ConnectionResetError):
            await self._died(r)
        except BaseException:
            fut.cancel()                        # the step was stopped: its answer is dropped when it comes
            raise
        secs = time.monotonic() - t0
        got = fut.result() if fut.done() and not fut.cancelled() else ("other",)
        if got[0] == "other":
            return 0, "", secs, "other"
        if got[0] == "rc":
            return got[1], got[2], secs, "repl"
        _, out, header = got
        self.own_memory(r)
        if header == "other":
            return 0, "", secs, "other"
        # the exit code a cold Lean gives: 1 when it reported an error, which the kernel reads (kernel/service.py)
        return int(_errors(out)), out, secs, "repl"

    # ---- its memory ----
    def _stat(self, r: Repl, name: str) -> dict:
        if r.cgroup is None and r.proc is not None:
            r.cgroup = self.native.cgroup(r.unit)
        try:
            return {k: int(v) for k, v in (x.split() for x in (r.cgroup / name).read_text().splitlines())}
        except (OSError, ValueError, TypeError):
            return {}

    def _events(self, r: Repl) -> dict:
        return self._stat(r, "memory.events")

    def _anon(self, r: Repl) -> int | None:
        """Its own memory, without the files of Mathlib it reads, which the system can drop."""
        own = self._stat(r, "memory.stat").get("anon")
        r.own_peak = max(r.own_peak, own or 0)
        return own
