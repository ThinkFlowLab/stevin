"""Kernel service: the only component that may say `proved`.

  GET  /info                 toolchain, Mathlib revision, checker tools, machine (R-4)
  POST /compile              {source, names?, inspect?, own?} -> compile result, messages, #print axioms, seconds; with
                             inspect, what the file declares in `Page` (kernel/decls.py); with own, every
                             declaration the file adds and its axioms
  POST /challenges           {name, source, session?} -> write the signed statement read-only, once it elaborates
  POST /certify              {name, solution_source, theorem_names} -> the certificate check (R-5)

The certificate check is leanprover/comparator at the tag of the pinned toolchain: challenge and
solution built in a landrun sandbox, exported with lean4export, statements compared as
elaborated terms outside the sandbox, axioms checked against the permitted list, replayed by the
Lean kernel and by nanoda; then `leanchecker` replays the solution module once more. Every
subprocess runs from kernel/lean with a wall-clock timeout, at most `[kernel] slots` of them at once, a number that follows
from the machine's memory and cores where the configuration does not set it (kernel/repl.machine_settings: 3 under 16 GB,
4 from 16 GB, 5 on 8 cores from 32 GB); a REPL's file takes none. Lean's 6 GiB of Mathlib are mapped
oleans, shared between the runs; each run's own memory is about 0.5 GB, comparator's 1.6 GB. Sixteen certifications
and 32 compiles at once in one checkout run sound on a 48-thread server, so the runs share the checkout; only two
runs on the same challenge name wait for each other, since its solution and comparator files are keyed by the name.
Every answer says which machine ran it (invariant 5: any machine the author controls).

Lean runs the code it elaborates, so every one of these runs is a run of a model's code. With `[kernel] sandbox`
on (the default) each goes behind the walls of sandbox/chain.py in the shape kernel/confine.py gives it: no network,
no socket of any family, the home directory out of reach, the project read-only and .lake writable only for builds.
At start the service sends a Lean file that tries the escapes through those walls; unless every one is refused it
answers 503 and runs nothing (fail closed).
"""

from __future__ import annotations

import asyncio
import dataclasses
import contextlib
import contextvars
import hashlib
import json
import logging
import math
import os
import re
import resource
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from aiohttp import web

from kernel.pool import LeanPool
from kernel import confine, decls as inspection, env as grading, leanid
from kernel.repl import WALL_S, ReplPool, machine_settings, visible_cores, visible_memory_gib
from kernel.certificate import (CompileResult, Message, Step, certificate_accepted, classify_failure, comparator_config, compile_ok,
                                parse_lake_comparator,
                                parse_axioms, parse_comparator, parse_lean_json, valid_decl_name,
                                valid_module_name, PERMITTED_AXIOMS, PERMITTED_AXIOM_SET)

from sandbox.runner import Native
from server.config import load_config as endpoints
from server.paths import inside

ROOT = Path(__file__).resolve().parent.parent
LEAN = ROOT / "kernel" / "lean"
log = logging.getLogger("stevin.kernel")


def _path(p: str) -> Path:
    q = Path(os.path.expanduser(p))
    return q if q.is_absolute() else ROOT / q


# the certificate check the code running now belongs to: its entry in `Kernel.checking`, which says "running" once a run of
# it has its slot
_CHECK: contextvars.ContextVar[dict | None] = contextvars.ContextVar("certificate_check", default=None)
CUT = (124, 125, 137)     # the exits of a run that was cut (its clock, its walls, its memory): no verdict on the file
PARANOID_CLOCK = 1.75     # a certification's clock under --paranoid, its five runs at once (measured 1.38 times one)


def valid_part_module(m: object, name: str) -> bool:
    """`Parts.<Name>.<Module>`, two plain components below `Parts` (each certification has a project of its own, so the
    name need not be its challenge's: a re-check certifies the archive's modules under `Recheck_<name>`)."""
    return isinstance(m, str) and bool(re.fullmatch(r"Parts\.[A-Z][A-Za-z0-9_]*\.[A-Z][A-Za-z0-9]*", m))


def lean_file(project: Path, folder: str, name: str) -> Path:
    """`<project>/<folder>/<name>.lean` for a module's name (`valid_module_name`), else `ValueError`: every challenge's
    and solution's file is built here, whoever asked for it (a route, a re-check reading an archive, the self-test)."""
    if not valid_module_name(name):
        raise ValueError(f"not a module's name: {name!r}")
    return inside(project, folder, f"{name}.lean")


def part_file(run: Path, module: str) -> Path:
    """The file of a part's module `Parts.<Name>.<Module>` (`valid_part_module`) in a run's project, else `ValueError`."""
    if not valid_part_module(module, ""):
        raise ValueError(f"not a part's module: {module!r}")
    *folders, last = module.split(".")
    return inside(run, *folders, f"{last}.lean")


def lake_checker(toolchain: str) -> bool:
    """Lean's own `lake comparator` from v4.35.0 on; before it, leanprover/comparator."""
    m = re.search(r"v4\.(\d+)", toolchain)
    return bool(m) and int(m.group(1)) >= 35


def _up(p: Path, n: int) -> Path:
    """The checkout a built binary sits in: `n` levels up (…/.lake/build/bin/x, …/target/release/x)."""
    return p.parents[n] if len(p.parents) > n else p.parent


# Lean read a file whose import had no object file: the run's own failure (a module not built, or removed under it)
MISSING_OLEAN = re.compile(r"object file .* of module \S+ does not exist")
# an error Lean reports in a module's text, as `lake build` prints it: `error: ./././Parts/A/Stubs.lean:12:4: …`
_BUILD_ERROR = re.compile(r"^error: (?:\./)*(?P<path>[\w./]+?)\.lean:(?P<line>\d+):(?P<col>\d+): (?P<text>.*)$")


def build_errors(out: str) -> list[Message]:
    """The errors Lean reported in the modules' text while lake built them, each said as in the stubs with its module
    and line (a reader of lake's own output, which says where Lean stopped); none when the build failed otherwise."""
    said = []
    for line in out.splitlines():
        m = _BUILD_ERROR.match(line.strip())
        if m:
            module = m["path"].replace("/", ".")
            said.append(Message("error", 0, 0, f"in the stubs ({module}, line {m['line']}): {m['text']}"))
    return said[:5]


def project_name(key: str | None, modules: dict[str, str]) -> str:
    """The compile project of one set of modules: the caller's key, then the hash of the modules' names and texts."""
    digest = hashlib.sha256(json.dumps(sorted(modules.items())).encode("utf-8")).hexdigest()[:16]
    return f"{(key or 'x')[:40]}-{digest}"


# the largest request body the service reads (aiohttp's `client_max_size`): a larger one is answered 413, unread
REQUEST_MAX_BYTES = 4 * 1024 * 1024

# the exit code `confined` gives a run whose output the walls cut (`sandbox/supervise.py` keeps `output_kb`)
OUTPUT_CUT = 140


# how long a compile waits for a REPL before its client is told, which says so on the row and asks again
WAIT_S = 3.0
NAME_OF_A_JOB = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Kernel:
    def __init__(self, cfg: dict, lean_dir: Path = LEAN):
        self.cfg = cfg
        self.lean = lean_dir
        self.timeout = float(cfg.get("timeout_s", 300))
        # the longest wall clock a compile may ask for (`clock`): an assembled proof's precheck asks for what its size
        # needs (agents/assemble.wall_s), which for a plan of a hundred steps is well over the default's 300 s
        self.max_timeout = max(self.timeout, float(cfg.get("max_timeout_s", 7200)))
        # the machine's numbers (kernel/repl.machine_settings), from the memory and the cores its Leans may use: what the
        # configuration sets wins, except in a kernel started as a simulated machine (scripts/bench.py,
        # STEVIN_KERNEL_DERIVE), which is the machine and nothing else
        slice_ = os.environ.get("STEVIN_KERNEL_SLICE")
        self.memory_gib = visible_memory_gib(slice_)
        self.cores = visible_cores(slice_ or cfg.get("slice"))
        derived = machine_settings(self.memory_gib, self.cores, shared=bool(cfg.get("pool_dir")))
        own = {} if os.environ.get("STEVIN_KERNEL_DERIVE") else cfg
        self.set_by_hand = sorted(k for k in ("slots", "repls", "lean_threads", "repl_threads") if k in own)
        if "repl_files" in cfg:
            log.warning("[kernel] repl_files is no longer read: a REPL elaborates as many of its job's files at once as it "
                        "has threads (repl_threads); remove the key")
        # the threads of every cold Lean a prover runs (`-j`): Lean's default is every hardware thread, and `exact?`'s first
        # call in a process builds its index on all of them, about seven times the CPU of 2 or 4 threads for the same wall
        # clock on a large machine; later calls run on one thread whatever the number. A REPL's: the threads its files
        # share, and how many of a job's files it elaborates at once, since a file is as fast beside others as alone
        # while they are no more than its threads
        for key in ("lean_threads", "repl_threads"):
            v = own.get(key, derived[key])
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise ValueError(f"[kernel] {key} = {v!r}: the threads each Lean runs on, a whole number of 1 or more")
            setattr(self, key, v)
        # the permitted axioms are fixed by invariants 2 and 4, not configured: a configuration that names others is refused
        if "permitted_axioms" in cfg and set(cfg["permitted_axioms"]) != PERMITTED_AXIOM_SET:
            raise ValueError(f"[kernel] permitted_axioms = {cfg['permitted_axioms']!r}: the permitted axioms are "
                             f"{PERMITTED_AXIOMS} (invariants 2 and 4) and cannot be configured; remove the key")
        self.permitted = list(PERMITTED_AXIOMS)
        self.comparator = _path(cfg["comparator"])
        self.lean4export = _path(cfg["lean4export"])
        self.landrun = _path(cfg["landrun"])
        self.nanoda = _path(cfg["nanoda"])
        self.fake_landrun = self.comparator.parent.parent.parent.parent / "scripts" / "fake-landrun.sh"
        self.landrun_real = self.landrun.exists()
        self.checker = "lake" if lake_checker((lean_dir / "lean-toolchain").read_text()) else "comparator"
        self.paranoid = bool(cfg.get("paranoid", True)) and self.checker == "lake"
        self.nanoda_enabled = self.nanoda.exists() or self.checker == "lake"     # nanoda comes with the toolchain since v4.35.0
        self.systemd = shutil.which("systemd-run") is not None and self._user_systemd()
        self.slots = max(1, int(own.get("slots", derived["slots"])))
        self.checking: dict[str, dict] = {}                # the certificate checks asked for and not answered, oldest first
        self.lock = asyncio.Semaphore(self.slots)          # one slot per cold Lean run, whatever it is; a REPL's file takes none
        self.certify_alone = derived["alone"]              # under 16 GB every cold run has the machine alone (`slot`)
        # and a token of the machine's pool, shared with every other account's kernel (kernel/pool.py)
        self.pool = LeanPool(cfg["pool_dir"], int(cfg.get("pool_size", 64))) if cfg.get("pool_dir") else None
        self.names: dict[str, asyncio.Lock] = {}           # a challenge's own files: one run per name at a time
        self.machine = socket.gethostname()
        self.sandbox_on = bool(cfg.get("sandbox", True))
        if not self.sandbox_on and not os.environ.get("PYTEST_CURRENT_TEST"):
            # a model's Lean runs code while it elaborates: without the walls it reads the keys and reaches the network
            raise SystemExit("[kernel] sandbox = false is refused: every Lean run goes behind the walls "
                             "(sandbox/chain.py); only the test suite runs Lean without them")
        self.sandbox: dict = {"on": self.sandbox_on, "ok": None, "checks": {}}     # filled by self_test at start
        # STEVIN_KERNEL_SLICE: a kernel started for one purpose (scripts/bench.py, one a worker) runs its Lean in a
        # slice of its own, so that the CPU it spends is read from that slice alone
        self.native = Native(landrun=self.landrun, scratch_root=ROOT / ".run" / "kernel",
                             slice=os.environ.get("STEVIN_KERNEL_SLICE") or cfg.get("slice"))
        self.packages = _path(cfg["mathlib_project"]) / ".lake" / "packages"
        self.limits = confine.lean_limits(wall_s=self.timeout, memory_mb=int(cfg.get("memory_max_mb", 6144)), data_mb=None)
        self.lenv: confine.LeanEnv | None = None
        self.info_cache = self._info()
        # the pool of REPLs (kernel/repl.py): a compile that names its `session` goes to one, behind the walls like a cold
        # one. STEVIN_KERNEL_REPLS: a kernel started for one purpose (scripts/bench.py) is told its number
        for old in ("warm", "warm_sessions"):
            if old in cfg:
                log.warning("[kernel] %s is no longer read: `repls` is the number of REPLs the kernel keeps (0: none); remove "
                            "the key, or run ./stevinctl setup, which proposes a number for this machine", old)
        # a machine whose Leans are one pool (`pool_dir`) is shared with other kernels, its memory too: at most 2 unasked
        repls = os.environ.get("STEVIN_KERNEL_REPLS") or own.get("repls", derived["repls"])
        if isinstance(repls, bool) or not re.fullmatch(r"\d+", str(repls)):
            raise ValueError(f"[kernel] repls = {repls!r}: the number of REPLs the kernel keeps, a whole number of 0 or more")
        self.total_memory_mb = int(cfg.get("total_memory_mb", max(1024, (self.memory_gib - 1) * 1024)))
        self.repl_memory_mb = min(int(cfg.get("repl_memory_max_mb", 9216)), self.total_memory_mb)
        self.repls = ReplPool(self.native, self.repl_spec, size=int(repls), gate=self.token, log=log.info, files_at_once=self.repl_threads,
                              tag=hashlib.sha256(f"{lean_dir}:{self.native.slice}".encode()).hexdigest()[:8]) \
            if self.sandbox_on and int(repls) else None

    def repl_spec(self, unit: str):
        """The walls of a REPL: a cold compile's (`read`), its stdin and stdout the kernel's, its memory cap its own."""
        if self.lenv is None:
            self.lenv = confine.lean_env(self.lean)
        limits = confine.lean_limits(wall_s=WALL_S, memory_mb=self.repl_memory_mb, data_mb=None)
        spec = confine.spec("read", [self._lean_bin(), f"-j{self.repl_threads}", "--run", "Repl.lean"], unit=unit, lean_dir=self.lean, lenv=self.lenv,
                            packages=self.packages, tools=[self.comparator.parents[3], self.nanoda.parent, self.landrun.parent],
                            meta=ROOT / ".run" / "kernel" / f"{unit}.json", limits=limits)
        # in this kernel's own slice, as its cold compiles are (sandbox/runner.py): a worktree slot's, or a slice given
        # for one purpose (STEVIN_KERNEL_SLICE), never the default installation's
        return dataclasses.replace(spec, pipe=True, slice=self.native.slice or spec.slice)

    def grading_env(self) -> dict:
        """The environment that grades here (kernel/env.py, invariant 5): read at each check, so a Mathlib bump between
        two certificates shows in the second."""
        if self.checker == "lake":
            if self.lenv is None:
                self.lenv = confine.lean_env(self.lean)
            return grading.lake_grading_env(lean_dir=self.lean, mathlib_project=_path(self.cfg["mathlib_project"]),
                                            sysroot=self.lenv.sysroot, paranoid=self.paranoid, permitted_axioms=self.permitted)
        return grading.grading_env(lean_dir=self.lean, mathlib_project=_path(self.cfg["mathlib_project"]),
                                   comparator_root=_up(self.comparator, 3), lean4export_root=_up(self.lean4export, 3),
                                   nanoda_root=_up(self.nanoda, 2), nanoda_enabled=self.nanoda_enabled,
                                   permitted_axioms=self.permitted,
                                   binaries={"comparator": self.comparator, "lean4export": self.lean4export, "nanoda": self.nanoda})

    # ---- environment ----
    @staticmethod
    def _user_systemd() -> bool:
        try:
            out = subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True, text=True, timeout=5)
            return out.stdout.strip() in ("running", "degraded")
        except Exception:
            return False

    def env(self) -> dict:
        e = dict(os.environ)
        e["PATH"] = f"{confine.elan_home() / 'bin'}:{e.get('PATH', '')}"
        e["COMPARATOR_LANDRUN"] = str(self.landrun if self.landrun_real else self.fake_landrun)
        e["COMPARATOR_LEAN4EXPORT"] = str(self.lean4export)
        e["COMPARATOR_NANODA"] = str(self.nanoda)
        return e

    def _info(self) -> dict:
        toolchain = (self.lean / "lean-toolchain").read_text().strip()
        mathlib_rev = None
        try:
            manifest = json.loads((_path(self.cfg["mathlib_project"]) / "lake-manifest.json").read_text())
            mathlib_rev = next(p["rev"] for p in manifest["packages"] if p["name"] == "mathlib")
        except Exception as e:  # noqa: BLE001
            log.warning("mathlib rev unknown: %s", e)
        tag = None
        try:
            tag = subprocess.run(["git", "describe", "--tags"], cwd=self.comparator.parents[3], capture_output=True,
                                 text=True, timeout=5).stdout.strip() or None
        except Exception:
            pass
        return {
            "kernel": "Lean 4", "toolchain": toolchain, "mathlib_rev": mathlib_rev,
            "machine": self.machine, "where": self.cfg.get("where") or self.machine, "slots": self.slots,
            # what the machine gives and what follows from it (kernel/repl.machine_settings), and what was set by hand
            "lean_threads": self.lean_threads, "repl_threads": self.repl_threads, "alone": self.certify_alone,
            "memory_gib": round(self.memory_gib, 1), "cores": self.cores, "set_by_hand": self.set_by_hand,
            **({"pool": {"size": self.pool.size, "dir": str(self.pool.dir)}} if self.pool else {}),
            "checker": "lake comparator" if self.checker == "lake" else "leanprover/comparator", "paranoid": self.paranoid,
            "comparator": {"tag": tag, "path": str(self.comparator), "present": self.comparator.exists()},
            "lean4export": {"path": str(self.lean4export), "present": self.lean4export.exists()},
            "landrun": {"path": str(self.landrun), "real": self.landrun_real},
            "nanoda": {"path": str(self.nanoda), "enabled": self.nanoda_enabled},
            "leanchecker": True, "systemd_run": self.systemd, "permitted_axioms": self.permitted,
            "sandbox": self.sandbox, "env": self.grading_env(),
        }

    async def make_room(self) -> None:
        """Before the first run. The REPLs an earlier run of this kernel left are stopped. And every Lean of this kernel
        together is kept within the machine's memory less 1 GiB for the rest of Stevin, so that when one grows it is a Lean
        that is ended and no other program. A slice given for one purpose has its giver's limit."""
        if not self.sandbox_on or self.native.available():
            return
        if self.repls is not None:
            await self.repls.clear()
        if os.environ.get("STEVIN_KERNEL_SLICE"):
            return
        native = self.native if self.native.slice else Native(landrun=self.landrun, scratch_root=self.native.scratch_root, slice=confine.SLICE)
        try:
            await native.limit_memory(self.total_memory_mb)
        except RuntimeError as e:
            log.warning("%s", e)

    # ---- the walls ----
    def comparator_env(self) -> dict:
        return {k: v for k, v in self.env().items() if k.startswith("COMPARATOR_")}

    async def confined(self, shape: str, argv: list[str], *, timeout: float | None = None,
                       extra_env: dict | None = None, project: Path | None = None) -> tuple[int, str, float]:
        """Like `run`, behind the walls. 124 for the wall clock, 137 for the memory cap, 125 when the unit never ran.
        `project`: a certification's own Lean project (`run_project`) in place of the kernel's: only its .lake is
        writable, and its LEAN_PATH names its own build, never the kernel project's."""
        if self.lenv is None:
            self.lenv = await asyncio.to_thread(confine.lean_env, self.lean)
        unit = f"stevin-k-{uuid.uuid4().hex[:10]}"
        limits = self.limits if timeout is None else confine.lean_limits(wall_s=timeout, memory_mb=self.limits.memory_mb,
                                                                          data_mb=None)
        lenv = self.lenv if project is None else confine.moved(self.lenv, self.lean, project)
        spec = confine.spec(shape, argv, unit=unit, lean_dir=project or self.lean, lenv=lenv, packages=self.packages,
                            tools=[] if shape == "certify" else [self.comparator.parents[3], self.nanoda.parent, self.landrun.parent],
                            meta=ROOT / ".run" / "kernel" / f"{unit}.json", limits=limits, extra_env=extra_env)
        t0 = time.monotonic()
        rep = await self.native.run(spec)
        secs = time.monotonic() - t0
        out = (rep.get("stdout") or "") + (rep.get("stderr") or "")
        if rep.get("killed") == "timeout":
            return 124, f"timeout after {limits.wall_s:.0f} s", secs
        if rep.get("killed") == "oom":
            return 137, out + f"\nkilled: over the memory cap of {limits.memory_mb} MB", secs
        if rep.get("exit") is None:
            return 125, f"the sandbox did not run: {rep.get('error')}", secs
        if rep.get("stdoutTruncated") or rep.get("stderrTruncated"):
            # the walls keep `output_kb` of what Lean printed: what came after is lost, and said so (OUTPUT_CUT)
            return OUTPUT_CUT, out + f"\nthe output passed the kernel's cap of {limits.output_kb} KB", secs
        return rep["exit"], out, secs

    async def exec(self, shape: str, argv: list[str], *, lake_env: bool = False, extra_env: dict | None = None, timeout: float | None = None,
                   project: Path | None = None):
        """One Lean run: behind the walls, or, with the sandbox switched off in the config, unconfined."""
        if self.sandbox_on:
            return await self.confined(shape, argv, extra_env=extra_env, timeout=timeout, project=project)
        return await self.run((["lake", "env"] if lake_env else []) + argv, timeout=timeout, cwd=project)

    async def self_test(self) -> dict:
        """Send the escapes through the walls (kernel/confine.probe_source). The verdict gates every route."""
        if not self.sandbox_on:
            self.sandbox.update(ok=None, note="switched off in config/endpoints.toml [kernel] sandbox")
            return self.sandbox
        missing = self.native.available()
        if missing:
            self.sandbox.update(ok=False, error=missing)
            return self.sandbox
        path = self.lean / "Scratch" / f"probe_{uuid.uuid4().hex[:8]}.lean"
        path.write_text(confine.probe_source(Path.home(), ROOT), encoding="utf-8")
        try:
            async with self.slot():
                rc, out, secs = await self.confined("read", [self._lean_bin(), "--json", f"Scratch/{path.name}"], timeout=60)
        except Exception as e:  # noqa: BLE001
            rc, out, secs = 125, f"{type(e).__name__}: {e}", 0.0
        finally:
            path.unlink(missing_ok=True)
        verdict = confine.probe_verdict(out)
        self.sandbox.update(ok=verdict["ok"] and rc == 0, checks=verdict["checks"], seconds=round(secs, 2))
        if not self.sandbox["ok"]:
            self.sandbox["error"] = out[-400:]
        elif self.checker == "lake":
            await self.self_test_certify()
        log.info("sandbox self-test: %s", json.dumps(self.sandbox))
        return self.sandbox

    async def self_test_certify(self) -> None:
        """The certify shape's own self-test: the probes sent through `lake comparator` as a challenge and
        as a solution, so that both builds run them inside bwrap inside these walls. One run, with no Mathlib: the
        probes are plain IO, the walls and bwrap are the same whatever the files import and whichever kernel replays
        afterwards, and an `import Mathlib` in each build and the five runs of --paranoid at once made the self-test
        take minutes on an 8 GB computer (each build reads Mathlib's 6 GB of .olean files). Every secret REFUSED, at the home
        directory and at every other mount of its disk; the writes bwrap lets into its own tmpfs must not exist outside
        afterwards. Fails closed: `self.sandbox["ok"]` becomes False and every route refuses."""
        home, aliases = Path.home(), confine.mount_aliases(Path.home())
        for f in confine.probe_paths(home, ROOT):
            f.unlink(missing_ok=True)
        for stale in (self.lean / "Challenges").glob("SelfTest*.lean"):      # a self-test a stopped process left
            stale.unlink(missing_ok=True)
        name = f"SelfTest{uuid.uuid4().hex[:8]}"
        outside = tuple(o for o in confine.OUTSIDE if Path(o).exists())
        probe = lambda tag: confine.probe_source(home, ROOT, aliases=aliases, outside=outside, tag=tag)       # noqa: E731
        ch = lean_file(self.lean, "Challenges", name)
        ch.write_text(f"{probe('c-')}\ntheorem t : True := by\n  sorry\n", encoding="utf-8")
        try:
            d = await self._certify(name, f"{probe('')}\ntheorem t : True := trivial\n", ["t"], timeout=300, paranoid=False)
            out = d.get("log") or ""
        except Exception as e:  # noqa: BLE001
            d, out = {"accepted": False}, f"{type(e).__name__}: {e}"
        finally:
            ch.unlink(missing_ok=True)
            lean_file(self.lean, "Solutions", name).unlink(missing_ok=True)
        persisted = any(f.exists() for f in confine.probe_paths(home, ROOT))
        checks, ok = {}, bool(d.get("accepted"))
        for tag in ("c-", ""):
            v = confine.probe_verdict(out, aliases=len(aliases), outside=len(outside), tag=tag, bwrap=True, persisted=persisted)
            checks.update(v["checks"])
            ok = ok and v["ok"]
        self.sandbox.update(ok=ok, certify={"ok": ok, "checks": checks, "accepted": d.get("accepted"),
                                            "seconds": (d.get("seconds") or {}).get("comparator")})
        if not ok:
            self.sandbox["error"] = "the certify shape's self-test failed: " + (out[-400:] if not d.get("accepted") else
                                                                                  ", ".join(k for k, v in checks.items() if not v))
        log.info("certify shape self-test: %s", json.dumps(self.sandbox.get("certify")))

    def _lean_bin(self) -> str:
        if self.lenv is None:
            self.lenv = confine.lean_env(self.lean)
        return self.lenv.lean

    def refuse_if_unsafe(self) -> None:
        if self.sandbox_on and self.sandbox.get("ok") is not True:
            raise web.HTTPServiceUnavailable(text="sandbox unsafe: the kernel service runs nothing until its self-test "
                                                  f"passes ({self.sandbox.get('error') or 'not run yet'})")

    # ---- subprocess runner ----
    async def run(self, argv: list[str], *, timeout: float | None = None, cwd: Path | None = None) -> tuple[int, str, float]:
        """Run argv in kernel/lean (or `cwd`); combined output; the wall clock, or a cancellation, kills the process group."""
        timeout = timeout or self.timeout
        cpu = int(timeout) + 30

        def limits() -> None:
            os.setsid()
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))

        t0 = time.monotonic()
        proc = await asyncio.create_subprocess_exec(*argv, cwd=cwd or self.lean, env=self.env(), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT, preexec_fn=limits)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as e:      # a run cancelled is killed as one out of time
            try:
                os.killpg(proc.pid, 9)
            except ProcessLookupError:
                pass
            await proc.wait()
            if isinstance(e, asyncio.CancelledError):
                raise
            return 124, f"timeout after {timeout:.0f} s", time.monotonic() - t0
        return proc.returncode or 0, out.decode("utf-8", "replace"), time.monotonic() - t0

    @contextlib.asynccontextmanager
    async def slot(self, job: str | None = None, why: str = "a Lean build"):
        """One cold Lean run: a slot of this kernel, then a token of the machine's pool when there is one. Under 16 GB it
        first has the machine alone (kernel/repl.py `certifying`): it waits until no other job has a REPL, `job`'s own
        given back, and the idle ones are stopped."""
        async with contextlib.AsyncExitStack() as stack:
            repls = getattr(self, "repls", None)
            if repls is not None and self.certify_alone:
                await stack.enter_async_context(repls.certifying(job, True, why))
            await stack.enter_async_context(self.lock)
            await stack.enter_async_context(self.token())
            if (check := _CHECK.get()) is not None:
                check["state"] = "running"
            yield

    @contextlib.asynccontextmanager
    async def token(self):
        """A token of the machine's pool where several kernels share it (`pool_dir`), else nothing: what a REPL's file
        takes, never a slot."""
        if self.pool is None:
            yield
        else:
            async with self.pool.token():
                yield

    # ---- operations ----
    def compile_project(self, key: str) -> Path:
        """A Lean project kept for one set of stub modules (`project_name`): built there once, and a turn whose stubs
        differ gets a project of its own, so no build ever runs under another compile's Lean. A compile turn sets no mark; the
        certification builds everything from source in a project of its own, so what a turn's code could leave here
        touches only that search's own later turns. Projects idle for six hours are removed when a new one is made."""
        run = self.lean / ".runs" / f"compile-{key}"
        # reused only whole: a project whose files went (scripts/slow-copies.sh empties a copy's files and keeps its
        # directories) says "no configuration file" for every module build; its files are written again below
        if run.is_dir() and (run / "lakefile.toml").exists():
            os.utime(run)
            return run
        cutoff = time.time() - 6 * 3600
        for old in (self.lean / ".runs").glob("compile-*"):
            lock = getattr(self, "names", {}).get(old.name)
            if lock is not None and lock.locked():     # a compile is building in it now
                continue
            try:
                if old.stat().st_mtime < cutoff:
                    _remove_tree(old)
            except OSError:
                pass
        for d in ("Scratch", "Parts", ".lake"):
            (run / d).mkdir(parents=True, exist_ok=True)
        for f in ("lakefile.toml", "lake-manifest.json", "lean-toolchain"):
            if (self.lean / f).exists():
                (run / f).write_bytes((self.lean / f).read_bytes())
        if (run / "lakefile.toml").exists():
            # the stubs' builds on the compiles' threads: a key of the package, so before the file's first table
            text = (run / "lakefile.toml").read_text(encoding="utf-8")
            (run / "lakefile.toml").write_text(f'moreLeanArgs = ["-j{self.lean_threads}"]\n' + text, encoding="utf-8")
        if (self.lean / "mathlib-project").exists() and not (run / "mathlib-project").exists():
            (run / "mathlib-project").symlink_to((self.lean / "mathlib-project").resolve())
        return run

    async def build_modules(self, run: Path, modules: dict[str, str], timeout: float | None) -> tuple[list[Message], str | None]:
        """Write the modules that changed and build them in `run`: (the build's errors, the run's own failure or None).
        An error Lean reports in a module's text is said as in the stubs, with the module and its line; a build that
        fails without one is the run's own failure (`build`), and its output says why."""
        changed = False
        for m, text in modules.items():
            f = part_file(run, m)
            f.parent.mkdir(parents=True, exist_ok=True)
            text = text.rstrip() + "\n"
            if not f.exists() or f.read_text(encoding="utf-8") != text:
                f.write_text(text, encoding="utf-8")
                changed = True
        if not changed and (run / ".lake" / "built").exists():
            return [], None
        rc, out, _ = await self.exec("build", ["lake", "build", *sorted(modules)], timeout=timeout, project=run)
        if rc != 0:
            if rc == 124:
                return [Message("error", 0, 0, "in the stubs: " + out[-500:])], "timeout"
            said = build_errors(out)
            if said:
                return said, None
            lines = [l for l in out.splitlines() if l.startswith("error:")][:5] or [out[-500:]]
            return [Message("error", 0, 0, "the kernel could not build the stubs (not an error in them): " + "\n".join(lines))], "build"
        (run / ".lake" / "built").write_text("ok")
        return [], None

    def clock(self, timeout: float | None) -> float | None:
        """The wall clock a compile that asks for `timeout` runs with: at least 5 s, at most `max_timeout_s`; None (the
        service's `timeout_s`) when it asks for none."""
        return None if timeout is None else max(5.0, min(float(timeout), self.max_timeout))

    async def compile(self, source: str, names: list[str], timeout: float | None = None, *,
                      inspect: bool = False, modules: dict[str, str] | None = None, key: str | None = None,
                      own: bool = False, session: str | None = None, owner: str = "",
                      patience: float | None = None) -> CompileResult | str:
        """`timeout`: this run's wall clock, at most `max_timeout_s` (`clock`); the default's `timeout_s` without one.
        A caller that must not hold a Lean slot long asks for a short one (the Lemma retriever's `exact?`). `inspect`: also report what the file
        declares in `Page` (kernel/decls.py), its output kept out of the messages. `own`: every declaration the file adds,
        read from Lean (`decls.own_snippet`), with its axioms; `axioms` then holds each of them by the name the file wrote
        (`Page.` left off), so no name need be guessed from the text."""
        timeout = self.clock(timeout)
        fid = f"c_{uuid.uuid4().hex[:12]}"
        project = None
        if modules:                         # a turn that imports its stubs as modules
            # a project per set of modules: a compile whose stubs differ never rebuilds a module another compile is
            # reading (an `.olean` gone under a running Lean, or the other's stubs read in its place); `key` names it
            name = project_name(key, modules)
            async with self.name_lock(f"compile-{name}"):
                project = await asyncio.to_thread(self.compile_project, name)
                async with self.slot(session, "a build of a file's modules"):
                    errs, infra = await self.build_modules(project, modules, timeout)
            if errs:
                return CompileResult(ok=False, messages=errs, axioms={}, seconds=0.0, inspect=None, infra=infra)
        path = (project or self.lean) / "Scratch" / f"{fid}.lean"
        sent, back = leanid.qualified(source, names)
        text = (source.rstrip() + "\n" + (inspection.snippet(source) if inspect else "") + (inspection.own_snippet() if own else "")
                + "".join(f"\n#print axioms {n}" for n in sent) + "\n")
        how = None
        if session and self.repls is not None and not modules:
            # the job's REPL (kernel/repl.py): the same text and the same answer, the imports not elaborated again;
            # a file whose imports are not a REPL's ("other") is compiled cold below
            rc, out, secs, how = await self.repls.elaborate(session, text, timeout or self.timeout, owner=owner, patience=patience)
            if how == "wait":
                return out
            if how != "other" and self.cfg.get("repl_verify"):
                # a bench's check that a REPL's answer is the cold one: both kept where they differ
                path.write_text(text, encoding="utf-8")
                try:
                    async with self.slot(session, "a cold compile"):
                        rc2, out2, _ = await self.exec("read", [self._lean_bin(), f"-j{self.lean_threads}", "-DautoImplicit=false", "--json", f"Scratch/{path.name}"],
                                                       lake_env=True, timeout=timeout, project=project)
                finally:
                    path.unlink(missing_ok=True)
                a, b = [m.as_dict() for m in parse_lean_json(out)], [m.as_dict() for m in parse_lean_json(out2)]
                if a != b or rc != rc2:
                    d = ROOT / "logs" / "repl-diff"
                    d.mkdir(parents=True, exist_ok=True)
                    stem = d / f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:6]}"
                    stem.with_suffix(".lean").write_text(text, encoding="utf-8")
                    stem.with_suffix(".json").write_text(json.dumps({"repl": [rc, a], "cold": [rc2, b]}, indent=1))
                    log.warning(f"repl: {session}: its answer differs from the cold one ({stem.name})")
        if how in (None, "other"):
            path.write_text(text, encoding="utf-8")
            try:
                async with self.slot(session, "a cold compile"):
                    lean = self._lean_bin() if self.sandbox_on else "lean"
                    # autoImplicit off, as the package intends: `lean` under `lake env` does not read the lakefile's
                    # leanOptions, and `theorem t (h : 0 < n) : n ≠ 0` would compile with `n` bound out of sight
                    rc, out, secs = await self.exec("read", [lean, f"-j{self.lean_threads}", "-DautoImplicit=false", "--json", f"Scratch/{path.name}"],
                                                    lake_env=True, timeout=timeout, project=project)
            finally:
                path.unlink(missing_ok=True)
        msgs = parse_lean_json(out)
        infra = None
        if rc == 124:
            msgs.append(Message("error", 0, 0, out))
            infra = "timeout"
        elif rc == 137:
            # the walls' memory cap ended Lean part-way: what it would have said after that is lost
            msgs.append(Message("error", 0, 0, (out.strip().splitlines() or ["killed"])[-1][:300]))
            infra = "memory"
        elif rc == OUTPUT_CUT:
            # Lean printed more than the walls keep: the messages after the cut are lost, so the file is not known to
            # compile and no answer is missing for its own sake
            msgs.append(Message("error", 0, 0, "Lean's output passed the kernel's cap: what it said after that is lost"))
            infra = "output"
        elif any(MISSING_OLEAN.search(m.text) for m in msgs if m.severity == "error"):
            infra = "olean"
        # the answers are taken only from the lines code appended: a message the file itself prints (its code runs while
        # Lean elaborates it) sits at one of its own lines. What Lean's tools report about a model's file stays untrusted
        # all the same (a file can write a whole message of its own to the output): it may guide, gate or refuse, never
        # accept (`4-proof/proof-search.md`)
        start = len(source.rstrip().splitlines())
        ours = [m.text for m in msgs if m.line > start]
        found = inspection.parse(ours, tag=self.hash_tag()) if inspect else None
        imported = inspection.parse_imported(ours, tag=self.hash_tag()) if inspect else None
        mine = inspection.parse_own(ours, tag=self.hash_tag()) if own else None
        refs = inspection.parse_refs(ours) if own else None
        axioms_said = parse_axioms([m for m in msgs if m.line > start])
        msgs = [m for m in msgs if not inspection.marker(m.text)]
        # every `#print axioms` code appended answers once, or Lean stopped before the end of the file (`#exit`, a
        # process exit): the file has not been read whole, whatever else it printed
        if rc not in (0, 124, 137, OUTPUT_CUT) and infra is None and not any(m.severity == "error" for m in msgs):
            # Lean ended with an exit code and said no error: it did not read the file to its end
            # Lean runs with LEAN_ABORT_ON_PANIC=1: a panic aborts it (signal 6), reported as signal 11 inside the walls,
            # where Lean is the first process of its PID namespace; such an exit points first at a program of ours that
            # calls Lean against its preconditions, and the line Lean printed before its backtrace says which
            said = [m.text for m in msgs]
            panic = said[said.index("backtrace:") - 1].splitlines()[0] if "backtrace:" in said[1:] else ""
            msgs.append(Message("error", 0, 0, f"Lean ended with exit code {rc} before it said what was wrong"
                                + (f" ({panic[:200]})" if panic else "")))
            infra = "exit"
        unanswered = [n for n in sent if n not in axioms_said]
        if unanswered and infra is None and rc == 0:
            msgs.append(Message("error", 0, 0, "Lean stopped before the end of the file: no answer for "
                                + ", ".join(back.get(n, n) for n in unanswered)))
        axioms = leanid.unqualified(axioms_said, back)
        for n, d in (mine or {}).items():
            axioms.setdefault(n.removeprefix("Page."), d["axioms"])
        return CompileResult(ok=compile_ok(msgs) and rc == 0, messages=msgs, axioms=axioms, seconds=secs, inspect=found, own=mine, refs=refs,
                             infra=infra, imported=imported)

    def hash_tag(self) -> str:
        """The toolchain a term's hash is of (kernel/decls.py)."""
        try:
            return (self.lean / "lean-toolchain").read_text().strip().rsplit(":", 1)[-1]
        except OSError:
            return inspection.HASH_TAG

    def name_lock(self, name: str) -> asyncio.Lock:
        return self.names.setdefault(name, asyncio.Lock())

    async def add_challenge(self, name: str, source: str, session: str | None = None, owner: str = "",
                            patience: float | None = None) -> dict | str:
        """The signed statement written read-only (R-14), once Lean has checked that it elaborates. With a job's `session`
        the job's REPL checks it (kernel/repl.py), as it compiles the job's files: a statement is elaborated as a cold
        Lean elaborates it, without a `lake build` of its own (11 to 12 s), whose `.olean` nothing reads, since a
        certification builds the challenge in a project of its own (R-5). Without one, or when its imports are not a
        REPL's, `lake build` as before. `patience`: as `compile`'s; every REPL in use that long, the reason is returned
        and nothing is written."""
        if not valid_module_name(name):
            raise web.HTTPBadRequest(text=f"a challenge's name is a module's name: {name!r}")
        text = source.rstrip() + "\n"
        async with self.name_lock(name):
            path = lean_file(self.lean, "Challenges", name)
            if path.exists():        # which text it holds: the asker's may be another under the same name
                held = grading.sha16(path.read_text(encoding="utf-8"))
                raise web.HTTPConflict(text=json.dumps({"error": f"challenge {name} already exists; signed statements are frozen (R-14)",
                                                        "challengeSha": held}), content_type="application/json")
            how = None
            if session and self.repls is not None:
                rc, out, secs, how = await self.repls.elaborate(session, text, self.timeout, owner=owner, patience=patience)
                if how == "wait":
                    return out
            if how in (None, "other"):
                path.write_text(text, encoding="utf-8")
                path.chmod(0o444)
                async with self.slot(session, "a signed statement's build"):
                    rc, out, secs = await self.exec("build", ["lake", "build", f"Challenges.{name}"])
                if rc != 0:
                    path.chmod(0o644)
                    path.unlink()
            elif rc == 0:            # elaborated in the REPL: written only now, so a refused statement never is
                path.write_text(text, encoding="utf-8")
                path.chmod(0o444)
        return {"name": name, "module": f"Challenges.{name}", "built": rc == 0, "log": out[-4000:],
                "seconds": round(secs, 3), "machine": self.machine, "repl": how not in (None, "other")}

    async def certify(self, name: str, solution: str, theorem_names: list[str], timeout: float | None = None,
                      parts: dict[str, str] | None = None, session: str | None = None, background: bool = False,
                      one_at_a_time: bool = False, ticket: str | None = None) -> dict:
        """`ticket`: the caller's name for this check, by which it asks where it stands (`standing`). `parts`: the modules a solution imports, {"Parts.<name>.<Module>": source},
        written into the certification's own project and built there with it, never kept. `session`: the job that asks,
        whose REPL another may have meanwhile (kernel/repl.py). `background`: a compiled proof's check (R-272), which
        on a machine where a check runs alone waits for the page to be idle without holding back its jobs.
        `one_at_a_time`: the kernels of a paranoid check one after another, each with the memory to itself: the second
        try of a check that was cut (`KernelClient.certify`)."""
        if not valid_module_name(name):
            raise web.HTTPBadRequest(text=f"a challenge's name is a module's name: {name!r}")
        for m in parts or {}:
            if not valid_part_module(m, name):
                raise web.HTTPBadRequest(text=f"a part's module must be Parts.<Name>.<Name>: {m!r}")
        key, entry = ticket or uuid.uuid4().hex, {"state": "waiting"}
        self.checking[key] = entry
        token = _CHECK.set(entry)
        try:
            async with self.name_lock(name):
                if self.repls is None:
                    return await self._certify(name, solution, theorem_names, timeout, parts=parts, one_at_a_time=one_at_a_time)
                async with self.repls.certifying(session, self.certify_alone, background=background):
                    return await self._certify(name, solution, theorem_names, timeout, parts=parts, one_at_a_time=one_at_a_time)
        finally:
            _CHECK.reset(token)
            if self.checking.get(key) is entry:
                del self.checking[key]

    def standing(self, ticket: str) -> dict | None:
        """Where a certificate check stands: running, or waiting with what is before it, the checks that came earlier
        (`checks`) and, where a check needs the machine alone, the jobs that use Lean or wait for it (`jobs`), which go
        first (`ReplPool.certifying`). None for a check this kernel does not have."""
        entry = self.checking.get(ticket)
        if entry is None:
            return None
        if entry["state"] == "running":
            return {"state": "running"}
        return {"state": "waiting", "checks": list(self.checking).index(ticket),
                "jobs": self.repls.jobs() if self.repls is not None and self.certify_alone else 0}

    def run_project(self, name: str) -> Path:
        """A Lean project of one certification's own (exploit 16): the kernel project's lakefile, manifest
        and toolchain, Mathlib by the same link, the signed challenge copied in read-only. Comparator builds the
        challenge and the solution in its .lake, which no other run can write and which is deleted afterwards, so no
        .olean another certification's model code wrote can stand for a challenge. Lake trusts a saved trace without
        hashing the .olean beside it; until today every certification shared the kernel project's .lake."""
        run = inside(self.lean, ".runs", f"{name}-{uuid.uuid4().hex[:10]}")
        for d in ("Challenges", "Solutions", ".lake"):
            (run / d).mkdir(parents=True, exist_ok=True)
        for f in ("lakefile.toml", "lake-manifest.json", "lean-toolchain"):
            if (self.lean / f).exists():
                (run / f).write_bytes((self.lean / f).read_bytes())
        if self.checker == "lake" and self.sandbox_on:
            (run / "mathlib-project").mkdir()       # the certify shape binds Mathlib's project here (kernel/confine.py)
        elif (self.lean / "mathlib-project").exists():
            (run / "mathlib-project").symlink_to((self.lean / "mathlib-project").resolve())
        c = lean_file(run, "Challenges", name)
        c.write_bytes(lean_file(self.lean, "Challenges", name).read_bytes())
        c.chmod(0o444)
        return run

    async def _certify(self, name: str, solution: str, theorem_names: list[str], timeout: float | None = None,
                       parts: dict[str, str] | None = None, paranoid: bool | None = None, one_at_a_time: bool = False) -> dict:
        """`timeout`: the wall clock of each run, the service's `timeout_s` by default. An assembled proof (a plan's
        steps put together) builds for minutes: one of 157 000 characters takes 280 s to compile, and comparator (build, export,
        replays) would be cut at the default 300 s. `paranoid`: the configuration's unless given (the self-test's
        one run, `self_test_certify`)."""
        if not lean_file(self.lean, "Challenges", name).exists():
            raise web.HTTPNotFound(text=f"no challenge {name}")
        lean_file(self.lean, "Solutions", name).write_text(solution.rstrip() + "\n", encoding="utf-8")   # the record
        challenge = lean_file(self.lean, "Challenges", name).read_text(encoding="utf-8")
        cfg = comparator_config(name, leanid.qualified(challenge, theorem_names)[0], permitted_axioms=self.permitted,
                                enable_nanoda=self.nanoda_enabled)
        env = grading.per_check(await asyncio.to_thread(self.grading_env), challenge=challenge,
                                solution=solution.rstrip() + "\n", config=cfg)
        if parts:       # every module graded, named with its hash (invariant 5)
            env["partsSha"] = {m: grading.sha16(t.rstrip() + "\n") for m, t in sorted(parts.items())}
        run = await asyncio.to_thread(self.run_project, name)
        for m, text in (parts or {}).items():
            f = part_file(run, m)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text.rstrip() + "\n", encoding="utf-8")
        try:
            res = await self._certify_in(run, name, solution, cfg, env, timeout, paranoid, one_at_a_time)
            return {**res, "memory_gib": round(self.memory_gib, 1)}
        finally:
            await asyncio.to_thread(_remove_tree, run)

    async def _certify_in(self, run: Path, name: str, solution: str, cfg: dict, env: dict, timeout: float | None,
                          paranoid: bool | None = None, one_at_a_time: bool = False) -> dict:
        lean_file(run, "Solutions", name).write_text(solution.rstrip() + "\n", encoding="utf-8")
        cpath = run / "comparator.json"
        cpath.write_text(json.dumps(cfg))
        if self.checker == "lake":
            return await self._certify_lake(run, name, env, timeout, paranoid, one_at_a_time)
        inner = ["lake", "env", str(self.comparator), str(cpath)]
        if self.sandbox_on:
            argv = []
        elif self.systemd:
            e = self.env()
            argv = ["systemd-run", "--user", "--pipe", "--wait", "--collect", "--quiet",
                    "-p", "RestrictAddressFamilies=~AF_UNIX", "--working-directory", str(run)]
            for k in ("PATH", "HOME", "COMPARATOR_LANDRUN", "COMPARATOR_LEAN4EXPORT", "COMPARATOR_NANODA"):
                argv += ["-E", f"{k}={e[k]}"]
            argv += ["--"] + inner
        else:
            argv = inner
        times: dict[str, float] = {}
        async with self.slot(why="a certificate check"):
            if self.sandbox_on:     # comparator's own landrun calls nest inside these walls
                rc, out, secs = await self.confined("build", [str(self.comparator), str(cpath)], extra_env=self.comparator_env(),
                                                    timeout=timeout, project=run)
            else:
                rc, out, secs = await self.run(argv, timeout=timeout, cwd=run)
            times["comparator"] = round(secs, 3)
            steps = parse_comparator(out, rc, nanoda_enabled=self.nanoda_enabled)
            failure = _failure(out, rc)             # what kind of failure, read before the log is cut
            log_text = out
            if certificate_accepted(steps):
                checker = str(Path(self._lean_bin()).parent / "leanchecker") if self.sandbox_on else "leanchecker"
                rc2, out2, secs2 = await self.exec("read", [checker, f"Solutions.{name}"], lake_env=True, timeout=timeout,
                                                   project=run)
                times["leanchecker"] = round(secs2, 3)
                failure = _failure(out2, rc2)
                steps.append(Step("replay_leanchecker", rc2 == 0, "" if rc2 == 0 else out2[-2000:]))
                log_text += "\n--- leanchecker ---\n" + out2
            else:
                steps.append(Step("replay_leanchecker", None))
        accepted = certificate_accepted(steps)
        log.info("certify %s: %s in %s", name, "ACCEPTED" if accepted else "refused at " +
                 next((s.name for s in steps if s.ok is False), "?"), times)
        return {"name": name, "accepted": accepted, "steps": [s.as_dict() for s in steps], "seconds": times,
                "sandbox": ("walls + landrun" if self.sandbox_on else "landrun") if self.landrun_real else "none (fake-landrun)",
                "nanoda": self.nanoda_enabled, "machine": self.machine, "env": env, "failure": failure,
                "log": log_text[-20000:]}


    async def _certify_lake(self, run: Path, name: str, env: dict, timeout: float | None, paranoid: bool | None = None,
                            one_at_a_time: bool = False) -> dict:
        """Lean's own `lake comparator` (v4.35.0), behind the walls in the certify shape (kernel/confine.py): its bwrap
        confines the code it builds. With `--paranoid` the five kernels --paranoid would run one after another run at once, one `lake comparator` each
        in a project of its own, named in its configuration as --paranoid names them (`Lake.Check.bundledKernels`); each
        run builds, exports, compares the statement and checks the axioms itself and replays with the Lean kernel too,
        and every run must accept. The first, with nanoda, gives the steps up to `replay_kernel`; the other four stand
        for `replay_leanchecker`. Without --paranoid, nanoda in the one run and leanchecker afterwards, as before.
        `one_at_a_time`: the runs one after another, in that order, the rest not begun once one has not accepted."""
        paranoid = self.paranoid if paranoid is None else paranoid
        if self.lenv is None:
            self.lenv = await asyncio.to_thread(confine.lean_env, self.lean)
        lake = str(self.lenv.sysroot / "bin" / "lake")
        # a caller's clock is sized for one nanoda and one Lean kernel replay (assemble.wall_s); the five runs at once
        # share the machine's disk and memory and take about 1.4 times as long as one, and a proof cut by the clock is redone
        timeout = (timeout or self.timeout) * (PARANOID_CLOCK if paranoid else 1.0)
        base = json.loads((run / "comparator.json").read_text())
        kernels = paranoid_kernels(self.lenv.sysroot) if paranoid else [("nanoda", [str(self.lenv.sysroot / "bin" / "nanoda_bin")])]
        runs = [run] + [await asyncio.to_thread(self._copy_run, run, name) for _ in kernels[1:]]
        for r, (kname, cmd) in zip(runs, kernels):
            cfg = {k: v for k, v in base.items() if k != "enable_nanoda"}
            (r / "comparator.json").write_text(json.dumps({**cfg, "external_kernels": {kname: cmd}}))
        argv = [lake, "comparator", "--config=comparator.json"]

        async def one(r: Path) -> tuple[int, str, float]:
            async with self.slot(why="a certificate check"):
                if self.sandbox_on:
                    return await self.confined("certify", argv, timeout=timeout, project=r)
                return await self.run(argv, timeout=timeout, cwd=r)
        try:
            if one_at_a_time:
                results = []
                for r in runs:
                    results.append(await one(r))
                    if not _accepts(*results[-1][:2]):
                        break
            else:
                results = await asyncio.gather(*[one(r) for r in runs])
        finally:
            for r in runs[1:]:
                await asyncio.to_thread(_remove_tree, r)
        times: dict[str, float] = {"comparator": round(max(sec for _, _, sec in results), 3)}
        rc, out, _ = results[0]
        steps = parse_lake_comparator(out, rc, paranoid=False)
        ends = [_failure(o, c) for c, o, _ in results]
        # a run that rejected the file is a verdict, whatever became of the runs beside it: only when every run that did
        # not accept was cut or died is the check without one
        refusing = [(k, f) for (k, _), f, (c, o, _) in zip(kernels, ends, results) if not _accepts(c, o) and (f or {}).get("kind") != "runtime"]
        failure = refusing[0][1] if refusing else next((f for f in ends if f), None)
        if refusing and failure is None and ends[0]:        # the steps say only how the first run was cut
            failure = {"kind": "solution", "site": None, "message": f"{refusing[0][0]} rejected the solution"}
        log_text = f"--- lake comparator with {kernels[0][0]} ---\n" + out
        if paranoid:
            bad = []
            for (kname, _), (rc_k, out_k, sec_k) in zip(kernels[1:], results[1:]):
                times[kname] = round(sec_k, 3)
                log_text += f"\n--- lake comparator with {kname} ---\n" + out_k
                if not _accepts(rc_k, out_k):
                    bad.append(f"{kname} " + ("did not finish" if (_failure(out_k, rc_k) or {}).get("kind") == "runtime" else "rejected the solution"))
            if certificate_accepted(steps):
                # every kernel's run is there and accepted; one not begun is no acceptance
                steps.append(Step("replay_leanchecker", not bad and len(results) == len(kernels), ", ".join(bad)))
            else:
                steps.append(Step("replay_leanchecker", None))
        elif certificate_accepted(steps):
            checker = str(self.lenv.sysroot / "bin" / "leanchecker")
            rc2, out2, secs2 = await self.exec("read", [checker, f"Solutions.{name}"], lake_env=True, timeout=timeout, project=run)
            times["leanchecker"] = round(secs2, 3)
            failure = _failure(out2, rc2)
            steps.append(Step("replay_leanchecker", rc2 == 0, "" if rc2 == 0 else out2[-2000:]))
            log_text += "\n--- leanchecker ---\n" + out2
        else:
            steps.append(Step("replay_leanchecker", None))
        accepted = certificate_accepted(steps)
        log.info("certify %s: %s in %s", name, "ACCEPTED" if accepted else "refused at " +
                 next((s.name for s in steps if s.ok is False), "?"), times)
        return {"name": name, "accepted": accepted, "steps": [s.as_dict() for s in steps], "seconds": times,
                "sandbox": "walls + bwrap" if self.sandbox_on else "bwrap", "nanoda": True, "paranoid": paranoid,
                "checker": "lake comparator", "machine": self.machine, "env": env, "failure": failure,
                "log": log_text[-40000:]}

    def _copy_run(self, run: Path, name: str) -> Path:
        """Another project of this certification's own, with the same challenge and solution (one per kernel)."""
        other = self.run_project(name)
        sol = lean_file(run, "Solutions", name)
        lean_file(other, "Solutions", name).write_bytes(sol.read_bytes())
        if (run / "Parts").is_dir():                # the solution's part modules, the same bytes
            shutil.copytree(run / "Parts", other / "Parts")
        return other


def _accepts(rc: int, out: str) -> bool:
    """Whether one run of `lake comparator` accepted the solution."""
    return rc == 0 and "Your solution is okay!" in out


def _failure(out: str, rc: int) -> dict | None:
    """`classify_failure`, and a run cut by its clock, its walls or its memory: `runtime` too, no verdict on the file."""
    return classify_failure(out, rc) or ({"kind": "runtime", "site": None, "message": out[-300:].strip()} if rc in CUT else None)


def paranoid_kernels(sysroot: Path) -> list[tuple[str, list[str]]]:
    """The kernels `lake comparator --paranoid` runs besides the Lean kernel, named and called as it calls them
    (`Lake.Check.bundledKernels`, v4.35.0), nanoda first: its run gives the steps up to `replay_kernel`."""
    b = sysroot / "bin"
    return [("nanoda", [str(b / "nanoda_bin")]),
            ("Lean paranoid", [str(b / "leanchecker-paranoid"), "--silent", "--from-export"]),
            ("lean4lean", [str(b / "lean4lean"), "--import"]),
            ("con-leche", [str(b / "con-leche")]),
            ("con-ron", [str(b / "con-ron")])]


def _remove_tree(p: Path) -> None:
    for q in p.rglob("*"):
        if not q.is_symlink():
            try:
                q.chmod(0o755 if q.is_dir() else 0o644)
            except OSError:
                pass
    shutil.rmtree(p, ignore_errors=True)


# ---- HTTP ----

def _kernel(request: web.Request) -> Kernel:
    return request.app["kernel"]


HELD = "held: all agent work is on hold until the mathematician says continue"


def _held(request: web.Request) -> web.Response | None:
    """A hold (R-112): new Lean runs are refused with 423, which the client waits out."""
    return web.Response(status=423, text=HELD) if request.app.get("held") else None


async def hold_route(request: web.Request) -> web.Response:
    request.app["held"] = True
    kernel = _kernel(request)
    frozen = await kernel.native.freeze()
    if kernel.pool is not None:
        kernel.pool.suspend()
    log.info("held: %d Lean run(s) frozen", len(frozen))
    return web.json_response({"held": True, "frozen": frozen})


async def release_route(request: web.Request) -> web.Response:
    request.app["held"] = False
    kernel = _kernel(request)
    if kernel.pool is not None:
        await kernel.pool.resume()
    thawed = await kernel.native.thaw()
    log.info("released: %d Lean run(s) thawed", len(thawed))
    return web.json_response({"held": False, "thawed": thawed})


async def info(request: web.Request) -> web.Response:
    k = _kernel(request)
    return web.json_response({**k.info_cache, **({"repls": k.repls.info()} if k.repls is not None else {})})


async def repls_route(request: web.Request) -> web.Response:
    """`{"driver": id}`: a page's driver runs, so the pool is kept ready. `{"release": job}`: that job has ended."""
    body, pool = await request.json(), _kernel(request).repls
    for k in ("driver", "release"):
        if body.get(k) is not None and not (isinstance(body[k], str) and NAME_OF_A_JOB.fullmatch(body[k])):
            raise web.HTTPBadRequest(text=f"{k} must be [A-Za-z0-9_-]{{1,64}}")
    if pool is None:
        return web.json_response({"repls": None})
    if body.get("release"):
        await pool.release(body["release"])
    if body.get("driver") and _kernel(request).sandbox.get("ok") is True:
        pool.here(body["driver"])
    return web.json_response({"repls": pool.info()})


async def compile_(request: web.Request) -> web.Response:
    if (h := _held(request)) is not None:
        return h
    body = await request.json()
    names = body.get("names") or []
    if not isinstance(body.get("source"), str) or not all(valid_decl_name(n) for n in names):
        raise web.HTTPBadRequest(text="need source: str and names: [decl]")
    limit = body.get("timeout_s")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0):
        raise web.HTTPBadRequest(text="timeout_s must be a positive number")
    _kernel(request).refuse_if_unsafe()
    k = _kernel(request)
    modules, key = body.get("modules"), body.get("key")
    if modules is not None and (not isinstance(modules, dict) or not all(valid_part_module(m, "") and isinstance(v, str)
                                                                         for m, v in modules.items())):
        raise web.HTTPBadRequest(text="modules must be {Parts.<Name>.<Name>: source}")
    if key is not None and not (isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key)):
        raise web.HTTPBadRequest(text="key must be [A-Za-z0-9_-]{1,64}")
    session = body.get("session")
    owner = body.get("owner") or ""
    for k_, v in (("session", session), ("owner", owner or None)):
        if v is not None and not (isinstance(v, str) and NAME_OF_A_JOB.fullmatch(v)):
            raise web.HTTPBadRequest(text=f"{k_} must be [A-Za-z0-9_-]{{1,64}}")
    # a client that says `waits` is told when every REPL is in use, and asks again; another one is kept waiting here
    res = await k.compile(body["source"], names, timeout=limit, inspect=body.get("inspect") is True, modules=modules, key=key,
                          own=body.get("own") is True, session=session, owner=owner, patience=WAIT_S if body.get("waits") is True else None)
    if isinstance(res, str):
        return web.json_response({"waiting": res}, status=202)
    # `wall_s`: the clock the run had, so that a caller whose file needs more than the kernel allows can say so
    return web.json_response({**res.as_dict(), "machine": k.machine, "wall_s": k.clock(limit) or k.timeout})


async def challenges(request: web.Request) -> web.Response:
    if (h := _held(request)) is not None:
        return h
    body = await request.json()
    name, source = body.get("name"), body.get("source")
    if not valid_module_name(name) or not isinstance(source, str):
        raise web.HTTPBadRequest(text="need name: Module and source: str")
    if "sorry" not in source:
        raise web.HTTPBadRequest(text="a challenge states a theorem with sorry for its proof")
    session = body.get("session")
    owner = body.get("owner") or ""
    for k_, v in (("session", session), ("owner", owner or None)):
        if v is not None and not (isinstance(v, str) and NAME_OF_A_JOB.fullmatch(v)):
            raise web.HTTPBadRequest(text=f"{k_} must be [A-Za-z0-9_-]{{1,64}}")
    _kernel(request).refuse_if_unsafe()
    res = await _kernel(request).add_challenge(name, source, session=session, owner=owner,
                                               patience=WAIT_S if body.get("waits") is True else None)
    if isinstance(res, str):     # every REPL in use: the client asks again, as for a compile
        return web.json_response({"waiting": res}, status=202)
    return web.json_response(res)


async def certify(request: web.Request) -> web.Response:
    if (h := _held(request)) is not None:
        return h
    body = await request.json()
    name, src, names = body.get("name"), body.get("solution_source"), body.get("theorem_names")
    if not valid_module_name(name) or not isinstance(src, str) or not isinstance(names, list) \
            or not names or not all(valid_decl_name(n) for n in names):
        raise web.HTTPBadRequest(text="need name: Module, solution_source: str, theorem_names: [decl]")
    limit = body.get("timeout_s")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0):
        raise web.HTTPBadRequest(text="timeout_s must be a positive number")
    parts = body.get("parts")
    if parts is not None and (not isinstance(parts, dict) or not all(isinstance(v, str) for v in parts.values())):
        raise web.HTTPBadRequest(text="parts must be {module: source}")
    session = body.get("session")
    if session is not None and not (isinstance(session, str) and NAME_OF_A_JOB.fullmatch(session)):
        raise web.HTTPBadRequest(text="session must be [A-Za-z0-9_-]{1,64}")
    ticket = body.get("ticket")
    if ticket is not None and not (isinstance(ticket, str) and NAME_OF_A_JOB.fullmatch(ticket)):
        raise web.HTTPBadRequest(text="ticket must be [A-Za-z0-9_-]{1,64}")
    _kernel(request).refuse_if_unsafe()
    return web.json_response(await _kernel(request).certify(name, src, names, timeout=limit, parts=parts, session=session, ticket=ticket,
                                                            background=body.get("background") is True,
                                                            one_at_a_time=body.get("one_at_a_time") is True))


async def check_route(request: web.Request) -> web.Response:
    """Where a certificate check stands (`Kernel.standing`), by the ticket its caller gave it."""
    got = _kernel(request).standing(request.match_info["ticket"])
    return web.json_response(got if got is not None else {"error": "no such check"}, status=200 if got is not None else 404)


def load_config() -> dict:
    """[kernel] of config/endpoints.toml, with this machine's endpoints.local.toml over it (`slots` on a server)."""
    return endpoints()["kernel"]


def make_app(cfg: dict | None = None, lean_dir: Path = LEAN) -> web.Application:
    from server import bearer
    cfg = cfg or load_config()
    app = web.Application(client_max_size=REQUEST_MAX_BYTES, middlewares=[bearer.middleware(cfg)])
    app["kernel"] = Kernel(cfg, lean_dir)

    async def stop_repls(app: web.Application) -> None:          # no REPL outlives the kernel
        if app["kernel"].repls is not None:
            await app["kernel"].repls.close()
    app.on_cleanup.append(stop_repls)

    async def start(app_: web.Application) -> None:
        await app_["kernel"].make_room()
        await app_["kernel"].self_test()

    app.on_startup.append(start)
    app.router.add_get("/info", info)
    app.router.add_post("/compile", compile_)
    app.router.add_post("/challenges", challenges)
    app.router.add_post("/certify", certify)
    app.router.add_get("/checks/{ticket}", check_route)
    app.router.add_post("/repls", repls_route)
    app.router.add_post("/hold", hold_route)
    app.router.add_post("/release", release_route)
    return app


def project_dir() -> Path:
    """The kernel's Lean project: kernel/lean, or, for a kernel started for one purpose (scripts/bench.py, a simulated
    machine), the project STEVIN_KERNEL_PROJECT names, whose `mathlib-project` is that machine's own copy of Mathlib."""
    return Path(os.environ["STEVIN_KERNEL_PROJECT"]) if os.environ.get("STEVIN_KERNEL_PROJECT") else LEAN


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    from server import stevinlog                # its own lines, not the access log, into the central log too
    stevinlog.install("kernel")
    cfg = load_config()
    host, port = cfg.get("host", "127.0.0.1"), int(cfg.get("port", 8600))
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    lean_dir = project_dir()
    app = make_app(cfg, lean_dir)
    log.info("kernel service on http://%s:%d/  project %s  %s", host, port, lean_dir, json.dumps(app["kernel"].info_cache))
    web.run_app(app, host=host, port=port, print=None, handler_cancellation=True)


if __name__ == "__main__":
    main()
