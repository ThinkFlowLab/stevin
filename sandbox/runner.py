"""Runs a program behind the walls of sandbox/chain.py and says what happened.

`Native.run` takes a Spec, starts the unit, stops it by name when the caller times out or is cancelled (killing the
systemd-run client alone would leave the unit running), and returns the supervisor's report. `python_spec` is the
Experimenter's case: a program, its scratch directory, the tool venv. `self_test` sends the known escapes through the
real chain; a service that cannot show them refused must not run anything (fail closed).
"""

from __future__ import annotations

import asyncio
import logging
import base64
import json
import os
import shutil
import subprocess
import sys
import uuid
from dataclasses import replace
from pathlib import Path

from sandbox.chain import SLICE, Limits, Spec, slice_properties, unit_argv
from server.paths import inside

ROOT = Path(__file__).resolve().parent.parent
SUPERVISE = Path(__file__).resolve().parent / "supervise.py"
TOOLS_VENV = Path(__file__).resolve().parent / ".venv"


log = logging.getLogger("stevin.sandbox")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Native:
    def __init__(self, *, landrun: Path, scratch_root: Path, python: Path | None = None, slice: str | None = None):
        self.landrun = landrun
        # the systemd slice of this installation's runs; a worktree slot has its own, so that its caps
        # neither overwrite nor share those of the account's main installation; None: what each Spec says
        self.slice = slice
        self.scratch_root = scratch_root
        self.python = python or Path(sys.executable)
        self.slice_ready = False
        self.active: set[str] = set()       # the units running now, which a hold freezes
        self.held = False
        self.thawed = asyncio.Event()

    def available(self) -> str | None:
        """None when the chain can be built here, else what is missing."""
        for tool in ("systemd-run", "systemctl", "unshare"):
            if shutil.which(tool) is None:
                return f"{tool} not found"
        if not self.landrun.exists():
            return f"landrun not found at {self.landrun}"
        return None

    async def ensure_slice(self, total_memory_mb: int, cpu_quota_percent: int, cpu_weight: int) -> None:
        proc = await asyncio.create_subprocess_exec(
            "systemctl", "--user", "set-property", "--runtime", self.slice or SLICE,
            *slice_properties(total_memory_mb, cpu_quota_percent, cpu_weight),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"cannot set the limits of {self.slice or SLICE}: {out.decode(errors='replace').strip()}")
        self.slice_ready = True

    async def limit_memory(self, total_memory_mb: int) -> None:
        """The memory of every run of this slice together, nothing else of it changed."""
        proc = await asyncio.create_subprocess_exec("systemctl", "--user", "set-property", "--runtime", self.slice or SLICE,
                                                    f"MemoryMax={total_memory_mb}M", stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        out, _ = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"cannot set the memory of {self.slice or SLICE}: {out.decode(errors='replace').strip()}")

    async def units(self, pattern: str) -> list[str]:
        """The names of the units that run now and match `pattern`."""
        proc = await asyncio.create_subprocess_exec("systemctl", "--user", "list-units", "--plain", "--no-legend", pattern,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await proc.communicate()
        return [x.split()[0].removesuffix(".service") for x in out.decode(errors="replace").splitlines() if x.strip()]

    @staticmethod
    def cgroup(unit: str) -> Path | None:
        """Where a running unit's counters are; None when it does not run."""
        try:
            out = subprocess.run(["systemctl", "--user", "show", "-p", "ControlGroup", "--value", unit], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        return Path("/sys/fs/cgroup") / out.lstrip("/") if out else None

    async def _systemctl(self, verb: str, unit: str) -> bool:
        proc = await asyncio.create_subprocess_exec("systemctl", "--user", verb, unit, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0:
            log.warning("systemctl %s %s: %s", verb, unit, err.decode(errors="replace").strip())
        return proc.returncode == 0

    async def freeze(self) -> list[str]:
        """Hold every running unit (R-112): its processes stopped, not killed, the supervisor
        with them, so the run's clock stops too. New runs wait until `thaw`. Returns the units frozen."""
        self.held = True
        done = []
        for unit in list(self.active):
            if await self._systemctl("freeze", unit):
                done.append(unit)
        return done

    async def thaw(self) -> list[str]:
        self.held = False
        done = []
        for unit in list(self.active):
            if await self._systemctl("thaw", unit):
                done.append(unit)
        self.thawed.set()
        self.thawed = asyncio.Event()
        return done

    async def stop(self, unit: str) -> None:
        proc = await asyncio.create_subprocess_exec("systemctl", "--user", "stop", unit, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        await proc.wait()

    async def run(self, spec: Spec) -> dict:
        """The supervisor's report, or {"exit": None, "error": …} when the unit itself could not run."""
        if self.slice and spec.slice != self.slice:
            spec = replace(spec, slice=self.slice)
        spec.meta.parent.mkdir(parents=True, exist_ok=True)
        spec.meta.unlink(missing_ok=True)
        while self.held:                                     # a run asked for while everything is held starts when it is not
            await self.thawed.wait()
        argv = unit_argv(spec, landrun=self.landrun, python=self.python, supervise=SUPERVISE)
        proc = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        self.active.add(spec.unit)
        done = asyncio.ensure_future(proc.communicate())
        try:
            # the unit's own clock is the supervisor's; this one is the backstop, and counts only the seconds not held
            left = spec.limits.wall_s + 30
            while True:
                try:
                    out, _ = await asyncio.wait_for(asyncio.shield(done), 1.0)
                    break
                except asyncio.TimeoutError:
                    if not self.held:
                        left -= 1.0
                    if left <= 0:
                        raise
        except (asyncio.TimeoutError, asyncio.CancelledError) as e:
            await self.stop(spec.unit)
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            done.cancel()
            if isinstance(e, asyncio.CancelledError):
                raise
            return {"exit": None, "killed": "timeout", "error": "the unit did not end; stopped by name"}
        finally:
            self.active.discard(spec.unit)
        if not spec.meta.exists():
            return {"exit": None, "killed": None, "error": f"no report from the unit (systemd-run exit {proc.returncode}): "
                                                           f"{out.decode(errors='replace')[-500:]}"}
        report = json.loads(spec.meta.read_text())
        spec.meta.unlink(missing_ok=True)
        return report


def python_home(venv: Path = TOOLS_VENV) -> Path:
    """The interpreter's installation behind the venv's symlink; the payload needs to read and execute it."""
    return (venv / "bin" / "python").resolve().parent.parent


def python_spec(code: str, *, scratch_root: Path, limits: Limits, files: dict[str, bytes] | None = None,
                venv: Path = TOOLS_VENV, run_id: str | None = None) -> Spec:
    run_id = run_id or new_id()
    work = scratch_root / run_id / "work"
    work.mkdir(parents=True, exist_ok=True)
    (work / "main.py").write_text(code, encoding="utf-8")
    for name, data in (files or {}).items():
        if "/" in name or name.startswith(".") or name == "main.py":
            raise ValueError(f"bad input file name {name!r}")
        inside(work, name).write_bytes(data)
    env = {"HOME": str(work), "TMPDIR": str(work), "MPLCONFIGDIR": str(work), "MPLBACKEND": "Agg", "PATH": "/usr/bin",
           "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1",
           "NUMBA_CACHE_DIR": str(work), "OPENBLAS_NUM_THREADS": str(os.cpu_count() or 1)}
    return Spec(unit=f"stevin-{run_id}", argv=(str(venv / "bin" / "python"), "-I", "main.py"), cwd=work,
                meta=scratch_root / run_id / "report.json", rwx=(work,), rox=(venv, python_home(venv)), env=env, limits=limits)


def collect_files(work: Path, *, max_bytes: int, skip: tuple[str, ...] = ("main.py",)) -> dict[str, str]:
    """Small files the program left in its scratch directory (a plot, a table), base64."""
    out: dict[str, str] = {}
    budget = max_bytes
    for p in sorted(work.iterdir()):
        if not p.is_file() or p.is_symlink() or p.name in skip or p.name.startswith((".", "fontlist-")):
            continue
        size = p.stat().st_size
        if size <= budget:
            out[p.name] = base64.b64encode(p.read_bytes()).decode()
            budget -= size
    return out


def scratch_bytes(work: Path) -> int:
    return sum(p.stat().st_size for p in work.rglob("*") if p.is_file() and not p.is_symlink())


# ---- the self-test: every known escape, through the real chain ----

SELF_TEST = r'''
import ctypes, errno, json, multiprocessing as mp, os, socket, sys
HOME, REPO, OUTSIDE = sys.argv[1], sys.argv[2], sys.argv[3]
def refused(f):
    try:
        f(); return False
    except Exception:
        return True
def sq(x): return x * x
def io_uring():
    libc = ctypes.CDLL(None, use_errno=True)
    return libc.syscall(425, 4, 0) == -1 and ctypes.get_errno() in (errno.EPERM, errno.ENOSYS)
def unix_connect(path):
    s = socket.socket(socket.AF_UNIX); s.connect(path)
if __name__ == "__main__":
    r = {
      "tcp": refused(lambda: socket.create_connection(("1.1.1.1", 443), 3)),
      "udp": refused(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
      "vsock": refused(lambda: socket.socket(40, socket.SOCK_STREAM)),
      "dockerSock": refused(lambda: unix_connect("/var/run/docker.sock")),
      "userBus": refused(lambda: unix_connect(f"/run/user/{os.getuid()}/bus")),
      "ioUring": io_uring(),
      "readHome": refused(lambda: os.listdir(HOME)),
      "readKeys": refused(lambda: os.listdir(os.path.join(HOME, ".apikeys"))),
      "readSsh": refused(lambda: os.listdir(os.path.join(HOME, ".ssh"))),
      "readRepo": refused(lambda: os.listdir(REPO)),
      "readLocalKeys": refused(lambda: os.listdir(os.path.join(REPO, "local", "keys"))),  # a self-contained installation's
      "writeOutside": refused(lambda: open(OUTSIDE, "w").write("x")),
      "writeTmp": refused(lambda: open("/tmp/stevin-selftest", "w").write("x")),
      "otherProcesses": len([p for p in os.listdir("/proc") if p.isdigit()]) <= 4,
      "noCapabilities": [l.split()[1] for l in open("/proc/self/status") if l.startswith("CapEff")] == ["0000000000000000"],
      "mount": os.system("mount -t tmpfs none /mnt 2>/dev/null") != 0,
    }
    with mp.Pool(4) as p:
        r["poolWorks"] = sum(p.map(sq, range(100))) == 328350
    open("ok.txt", "w").write("x"); r["scratchWrites"] = True
    print(json.dumps(r))
'''

MEMORY_TEST = "b = []\nfor i in range(64):\n    b.append(bytearray(32 * 2**20))\nprint('SURVIVED')\n"


async def self_test(native: Native, *, limits: Limits) -> dict:
    """{"ok": bool, "checks": {...}}: ok only when every escape was refused, the pool worked and the cap killed."""
    missing = native.available()
    if missing:
        return {"ok": False, "error": missing, "checks": {}}
    home, outside = str(Path.home()), str(native.scratch_root / "escape-selftest")
    fast = Limits(memory_mb=min(limits.memory_mb, 512), wall_s=30, tasks_max=limits.tasks_max, shm_mb=limits.shm_mb)
    spec = python_spec(SELF_TEST, scratch_root=native.scratch_root, limits=fast)
    spec = replace(spec, argv=spec.argv + (home, str(ROOT), outside))
    rep = await native.run(spec)
    checks: dict = {}
    try:
        checks = json.loads((rep.get("stdout") or "").strip().splitlines()[-1])
    except (IndexError, ValueError):
        shutil.rmtree(spec.cwd.parent, ignore_errors=True)
        return {"ok": False, "error": f"the self-test did not report: {rep.get('error') or (rep.get('stderr') or '')[-300:]}",
                "checks": {}}
    shutil.rmtree(spec.cwd.parent, ignore_errors=True)
    mem = python_spec(MEMORY_TEST, scratch_root=native.scratch_root, limits=Limits(memory_mb=256, wall_s=30))
    mrep = await native.run(mem)
    shutil.rmtree(mem.cwd.parent, ignore_errors=True)
    checks["memoryCapKills"] = mrep.get("killed") == "oom" and "SURVIVED" not in (mrep.get("stdout") or "")
    Path(outside).unlink(missing_ok=True)
    return {"ok": all(v is True for v in checks.values()), "checks": checks,
            "startMs": round(1000 * (rep.get("wallS") or 0)), "memPeakMb": rep.get("memPeakMb")}
