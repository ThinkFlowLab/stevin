#!/usr/bin/env python3
"""A budgeted benchmark of the row's Prove on public Lean statements: miniF2F (test) and PutnamBench.

The question it answers is how much is proved within a small budget of money and CPU, not how much is proved at all.
Each statement becomes one row of a page of its own, its Lean statement given (no formalisation), and the workspace's
own headless driver signs it and runs Prove on it, as a tap would: the closing steps, the search, planning, the
negation search, the certificate. A statement counts as proved when its certificate is accepted.

The statements are taken in a fixed shuffled order, the same for every run, so that two runs, or a run cut short,
compare on their common prefix; a run stops starting statements once its money or its CPU is spent.

    scripts/bench.py fetch                       clone the benchmarks at their pinned commits; write the statements
    scripts/bench.py prepare [--bench B]         compile each statement with `sorry` in this kernel; list the refused
    scripts/bench.py order [--bench B] [--seed 0]  the fixed order, written once
    scripts/bench.py run --bench B --usd 5 --cpu-h 10 --out DIR [--at-once 16] [--cap-usd 0.5] [--cap-cpu-min 10]
                         [--cap-wall-min 30] [--limit N]
    scripts/bench.py report DIR [DIR2 …]         Markdown: the run, or the runs compared on their common prefix

The statements run at once (`--at-once`), each on a kernel service of this checkout started for the run, whose Lean
runs in a systemd slice of its own (STEVIN_KERNEL_SLICE): a statement's CPU is that kernel's slice and service
process and its driver's, read while it runs, and a statement is stopped once it passes `--cap-cpu-min`. The units
that ran a certificate checker are counted apart, never against a cap or the budget; the certificate is checked as in
production. Every kernel draws on the machine's pool of Lean runs, so a run leaves the other accounts their share.
The sandbox's CPU and this script's own are the run's overhead, reported apart.

Files under logs/benches/bench/ (DIR): upstream/<bench>/ (the clones), <bench>/statements.jsonl, prepared.jsonl,
order.json; a run's directory holds header.json, results.jsonl (one line a statement, in order of starting) and,
per statement, its page's log and the driver's report.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import math
import os
import random
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DIR = ROOT / "logs" / "benches" / "bench"

BENCHES = {
    "minif2f": {"repo": "https://github.com/yangky11/miniF2F-lean4", "commit": "5746b7d6c47855ce1294bed87329618ff7f1bc31",
                "glob": "MiniF2F/Test/*.lean", "name": "miniF2F (test)"},
    "putnam": {"repo": "https://github.com/trishullab/PutnamBench", "commit": "5fb50bbcdc24954889e571005dee91c199384360",
               "glob": "lean4/src/*.lean", "name": "PutnamBench"},
}
# a unit running one of these programs is a certificate check (its process's name, or lake's subcommand): every
# confined run names the checkers' paths among its walls, so a command line's text alone does not tell
CERT_PROGRAMS = {"comparator", "leanchecker", "lean4lean", "nanoda_bin", "lean4export"}
ANSWERS = {"signer": "script", "default_choice": 0, "claims": [{"match": "", "sign": True, "search": True}]}


# ---- statements -----------------------------------------------------------------------------------------------------

DOC = re.compile(r"/--(.*?)-/", re.S)
SOLUTION = re.compile(r"^(abbrev \w+_solution\b[^\n]*?:=)\s*sorry\s*\n--\s?([^\n]*)\n", re.M)
LAST_SORRY = re.compile(r":=\s*(?:by\s+)?sorry\s*\Z")


def wrap(text: str) -> tuple[str, str]:
    """The upstream file as a page's statement: `namespace Page` after the imports, an answer the file leaves as
    `sorry` in its `_solution` abbrev filled from the comment under it (PutnamBench), the theorem's `sorry` written
    `by sorry`, a `set_option` line dropped (miniF2F's `maxHeartbeats 0` is the proof's limit, not the statement's).
    Returns (lean, theorem name)."""
    text = SOLUTION.sub(lambda m: f"{m[1]} {m[2].strip()}\n", text)
    body = LAST_SORRY.sub(":= by sorry", text.rstrip())
    lines = [x for x in body.splitlines() if not x.startswith("set_option ")]
    k = max((i for i, x in enumerate(lines) if x.startswith("import ")), default=-1) + 1
    rest = lines[k:]
    while rest and not rest[0].strip():
        rest = rest[1:]
    lean = "\n".join(lines[:k] + ["", "namespace Page", ""] + rest + ["", "end Page", ""])
    m = re.search(r"^theorem\s+([^\s(:{\[]+)", lean, re.M)
    if not m:
        raise ValueError("no theorem")
    return lean, m[1]


def informal(lean: str) -> str:
    m = DOC.search(lean)
    return " ".join(m[1].split()) if m else ""


def fetch(args) -> int:
    for b, spec in BENCHES.items():
        up = DIR / "upstream" / b
        if not (up / ".git").exists():
            up.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "-q", spec["repo"], str(up)], check=True)
        subprocess.run(["git", "-C", str(up), "checkout", "-q", spec["commit"]], check=True)
        commit = subprocess.run(["git", "-C", str(up), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        out = []
        for f in sorted(up.glob(spec["glob"])):
            lean, thm = wrap(f.read_text(encoding="utf-8"))
            out.append({"id": f.stem, "theorem": thm, "lean": lean, "informal": informal(lean),
                        "upstream": f"{spec['repo']}@{commit}", "path": str(f.relative_to(up)),
                        "answer_filled": bool(SOLUTION.search(f.read_text(encoding="utf-8")))})
        (DIR / b).mkdir(parents=True, exist_ok=True)
        write_jsonl(DIR / b / "statements.jsonl", out)
        print(f"{b}: {len(out)} statements at {commit[:12]}")
    return 0


async def _prepare(bench: str, at_once: int) -> int:
    from agents.kernel_client import KernelClient
    from server.config import load_config
    kernel = KernelClient(load_config()["kernel"]["url"])
    sts = read_jsonl(DIR / bench / "statements.jsonl")
    sem = asyncio.Semaphore(at_once)

    async def one(st):
        async with sem:
            r = await kernel.compile(st["lean"], [st["theorem"]], timeout_s=300)
            errs = [m.get("text", "") for m in r.get("messages") or [] if m.get("severity") == "error"]
            return {"id": st["id"], "ok": bool(r.get("ok")) and not errs, "error": (errs[0] if errs else "")[:500],
                    "seconds": r.get("seconds")}
    out = await asyncio.gather(*(one(s) for s in sts))
    write_jsonl(DIR / bench / "prepared.jsonl", out)
    bad = [o for o in out if not o["ok"]]
    print(f"{bench}: {len(out) - len(bad)} of {len(out)} elaborate here; refused: {', '.join(o['id'] for o in bad) or 'none'}")
    return 0


def prepare(args) -> int:
    for b in benches(args):
        asyncio.run(_prepare(b, args.at_once))
    return 0


def make_order(ids: list[str], seed: int) -> list[str]:
    ids = sorted(ids)
    random.Random(seed).shuffle(ids)
    return ids


def order(args) -> int:
    for b in benches(args):
        f = DIR / b / "order.json"
        if f.exists() and not args.force:
            print(f"{b}: {f} exists (kept; --force writes it again)")
            continue
        ids = [s["id"] for s in read_jsonl(DIR / b / "statements.jsonl")]
        f.write_text(json.dumps({"seed": args.seed, "ids": make_order(ids, args.seed)}, indent=0))
        print(f"{b}: {len(ids)} in order, seed {args.seed}")
    return 0


# ---- one statement: a page of its own, the driver headless ---------------------------------------------------------

def short_of(sid: str) -> str:
    """A row's short name (`[a-z][a-z0-9-]{0,30}`) for a benchmark's id: underscores as hyphens, cut at 31."""
    s = re.sub(r"[^a-z0-9-]+", "-", sid.lower()).strip("-")
    return (s if s[:1].isalpha() else "p-" + s)[:31].rstrip("-")


def page_log(st: dict, board: str, page: str, now_ms: int) -> list[dict]:
    """The page as the driver gets it: the format, one claim and its Lean statement, not yet signed (the scripted
    driver signs it, and the server freezes it as it would a tap). The claim cites one short stroke in the margin: a
    row needs its ink (R-9), and Prove does not read it."""
    from agents.formaliser import module_name_for
    from server.migrate import CURRENT
    short = short_of(st["id"])
    cid, sid = f"c-bench-{now_ms}", f"st-bench-{now_ms}"
    prose = st.get("informal") or f"The theorem `{st['theorem']}` as stated in Lean."
    base = {"board": board, "page": page}
    stroke = {**base, "type": "stroke", "id": f"s-bench-{now_ms}", "author": "script", "t0": now_ms, "ts": now_ms, "pointerId": 1,
              "pointerType": "pen", "tool": "pen", "colour": "graphite", "points": [[40.0 + 10 * k, 40.0, 0.5, 0, 0, 16 * k] for k in range(3)]}
    return [{"type": "format", "id": "format", "version": CURRENT}, stroke,
            {**base, "type": "claim", "id": cid, "author": "script", "t0": now_ms, "ts": now_ms, "strokeIds": [f"s-bench-{now_ms}"], "short": short,
             "prose": prose, "kind": "claim", "symbols": {}, "dependsOn": []},
            {**base, "type": "statement", "id": sid, "claimId": cid, "author": "formaliser", "t0": now_ms + 1, "ts": now_ms + 1,
             "version": 1, "name": module_name_for(short, 1), "theorem": st["theorem"], "lean": st["lean"],
             "readback": "A benchmark's statement, given in Lean.", "model": "benchmark"}]


def outcome(events: list[dict], statement_id: str) -> dict:
    """What the page says of the statement: proved (an accepted certificate), and the certificate's seconds."""
    certs = [e for e in events if e.get("type") == "certificate" and e.get("statementId") == statement_id]
    ok = [c for c in certs if c.get("accepted") is True]
    secs = (ok or certs or [{}])[-1].get("seconds") or {}
    return {"proved": bool(ok), "certificates": len(certs),
            "certificate_s": round(max(secs.values()), 1) if isinstance(secs, dict) and secs else None,
            "searches": sum(1 for e in events if e.get("type") == "search"),
            "negations": sum(1 for e in events if e.get("type") == "negation")}


def _cache_run():
    spec = importlib.util.spec_from_file_location("cache_run", ROOT / "scripts" / "cache-run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def run_one(st: dict, board: str, page: str, out: Path, kernel: "Worker", *, cap_usd: float, cap_cpu_s: float,
                  cap_s: float) -> dict:
    """One statement on one worker's kernel: the page served by a server in this process, the driver headless. Cut
    when its proving CPU (its kernel's, its driver's) passes `cap_cpu_s`; the driver stops itself at `cap_usd`; `cap_s`
    is a wall clock for a run that hangs."""
    cr = _cache_run()
    out.mkdir(parents=True, exist_ok=True)
    pages = Path(tempfile.mkdtemp(prefix="bench-pages-"))
    (pages / board).mkdir()
    now = int(time.time() * 1000)
    evs = page_log(st, board, page, now)
    log = pages / board / f"{page}.jsonl"
    log.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in evs))
    (out / "answers.json").write_text(json.dumps(ANSWERS))
    from aiohttp import web
    from server import app as srv
    # the installation's configuration (a `recogniser` passed would make it a test app with none), this worker's kernel
    # for the freeze; no driver started by the server
    app = srv.make_app(pages_root=pages, kernel_url=kernel.url, autostart=False)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    t0, since = time.monotonic(), time.time() * 1000
    kernel.mark()
    cut, driver_cpu = None, 0.0
    try:
        cmd = [sys.executable, "-m", "agents.driver", "--board", board, "--page", page, "--answers", str(out / "answers.json"),
               "--server", f"http://127.0.0.1:{port}", "--kernel", kernel.url, "--max-usd", str(cap_usd),
               "--out", str(out / "report.json")]
        with (out / "driver.log").open("w") as dl:
            proc = await asyncio.create_subprocess_exec(*cmd, cwd=ROOT, env={**os.environ}, stdout=dl, stderr=subprocess.STDOUT)
            while proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), 1.0)
                    break
                except asyncio.TimeoutError:
                    pass
                try:
                    driver_cpu = _proc_cpu_s(proc.pid)
                except OSError:
                    pass
                proving, _ = kernel.since_mark()
                if proving + driver_cpu > cap_cpu_s:
                    cut = f"the CPU cap ({cap_cpu_s / 60:g} CPU-min)"
                elif time.monotonic() - t0 > cap_s:
                    cut = f"the wall cap ({cap_s / 60:g} min)"
                if cut:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 60)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
    finally:
        await runner.cleanup()
    wall = time.monotonic() - t0
    proving, cert = kernel.since_mark()
    bursts, burst_cpu = kernel.bursts_since_mark()
    page_events = [json.loads(x) for x in log.read_text().splitlines() if x.strip()]
    shutil.copy(log, out / "page.jsonl")
    shutil.rmtree(pages, ignore_errors=True)
    calls = cr.calls_of(board, page, since)
    (out / "calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in calls))
    rep = json.loads((out / "report.json").read_text()) if (out / "report.json").exists() else {}
    status = next((c.get("status") for c in rep.get("claims") or []), None)
    return {**outcome(page_events, evs[-1]["id"]), "usd": round(sum(r["cost"] for r in calls), 5), "calls": len(calls),
            "wall_s": round(wall, 1), "status": status, "stopped": cut or rep.get("stopped"),
            "proving_cpu_s": round(proving + driver_cpu, 1), "driver_cpu_s": round(driver_cpu, 1),
            "certificate_cpu_s": round(cert, 1), "bursts": bursts, "burst_cpu_s": burst_cpu, "worker": kernel.n}


# ---- CPU ------------------------------------------------------------------------------------------------------------

def _user_cgroup() -> Path:
    return Path(f"/sys/fs/cgroup/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service")


def _cgroup_of_slice(name: str) -> Path | None:
    """A slice's cgroup: systemd nests `a-b-c.slice` in `a.slice/a-b.slice/`."""
    parts = name.removesuffix(".slice").split("-")
    p = _user_cgroup()
    for k in range(1, len(parts) + 1):
        p = p / ("-".join(parts[:k]) + ".slice")
    return p if p.exists() else None


def _usage_us(cg: Path) -> int:
    for x in (cg / "cpu.stat").read_text().splitlines():
        if x.startswith("usage_usec "):
            return int(x.split()[1])
    return 0


def _proc_cpu_s(pid: int) -> float:
    """A process's own CPU and its reaped children's, in seconds."""
    f = Path(f"/proc/{pid}/stat").read_text()
    v = f[f.rindex(")") + 2:].split()
    return sum(int(x) for x in v[11:15]) / os.sysconf("SC_CLK_TCK")


def _program(pid: str) -> str | None:
    """What a process runs: its executable's name, `lake <subcommand>` for lake."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return None
    name = os.path.basename(argv[0].decode(errors="replace")) if argv and argv[0] else ""
    if name == "lake" and len(argv) > 1:
        return "lake " + argv[1].decode(errors="replace")
    return name or None


BURST_CORES = 4.0


class SliceMeter:
    """A slice's CPU in seconds, the units that ran a certificate checker apart (`CERT_PROGRAMS`). A unit is a
    transient service of the slice; its usage is read while it lives (every `sample`), so a unit's last half second
    before it ends may be missed, and the slice's own count, which keeps it, is the total."""

    def __init__(self, name: str):
        self.name = name
        self.units: dict[str, dict] = {}
        self.base_us = 0

    def cg(self) -> Path | None:
        return _cgroup_of_slice(self.name)

    def start(self) -> None:
        self.sample()
        for d in self.units.values():
            d["first_us"] = d["usage_us"]          # what ran before belongs to nothing measured
        cg = self.cg()
        self.base_us = _usage_us(cg) if cg else 0

    def sample(self) -> None:
        cg = self.cg()
        if not cg:
            return
        for u in cg.iterdir():
            if not u.is_dir():
                continue
            d = self.units.setdefault(u.name, {"cert": False, "usage_us": 0, "first_us": 0, "programs": set(),
                                               "at": None, "burst_us": 0, "bursts": 0, "in_burst": False})
            try:
                now, used = time.monotonic(), _usage_us(u)
                if d["at"] is not None and now > d["at"]:
                    rate = (used - d["usage_us"]) / 1e6 / (now - d["at"])
                    hot = rate > BURST_CORES
                    if hot:
                        d["burst_us"] += used - d["usage_us"]
                        d["bursts"] += not d["in_burst"]
                    d["in_burst"] = hot
                d["at"], d["usage_us"] = now, used
                for pid in (u / "cgroup.procs").read_text().split():
                    prog = _program(pid)
                    if prog:
                        d["programs"].add(prog)
                        d["cert"] = d["cert"] or prog in CERT_PROGRAMS or prog == "lake comparator"
            except OSError:
                continue

    def read(self) -> tuple[float, float]:
        """(the slice's CPU, the certificate checks' part of it) since `start`."""
        self.sample()
        cg = self.cg()
        total = ((_usage_us(cg) if cg else 0) - self.base_us) / 1e6
        cert = sum(d["usage_us"] - d["first_us"] for d in self.units.values() if d["cert"]) / 1e6
        return total, min(cert, total)

    def bursts(self) -> tuple[int, float]:
        """(how many, their CPU in seconds): the stretches in which a proving unit ran on more than `BURST_CORES`
        cores. A Lean compile runs on about one; `exact?` builds its index of the library on every core, about 4
        CPU-minutes a call on a large machine, in a cold compile and in a warm Lean alike."""
        hot = [d for d in self.units.values() if not d["cert"]]
        return sum(d["bursts"] for d in hot), sum(d["burst_us"] for d in hot) / 1e6

    def units_seen(self) -> dict:
        out: dict[str, dict] = {}
        for d in self.units.values():
            if d["usage_us"] <= d["first_us"]:
                continue
            key = ("certificate: " if d["cert"] else "proving: ") + " + ".join(sorted(d["programs"] or {"?"}))
            o = out.setdefault(key, {"units": 0, "cpu_s": 0.0, "largest_cpu_s": 0.0})
            one = (d["usage_us"] - d["first_us"]) / 1e6
            o["units"] += 1
            o["cpu_s"] = round(o["cpu_s"] + one, 1)
            o["largest_cpu_s"] = round(max(o["largest_cpu_s"], one), 1)
        return out


class Worker:
    """A kernel service of this checkout started for the run, its Lean in a slice of its own (STEVIN_KERNEL_SLICE),
    so that one statement at a time on it is measured alone. It draws on the machine's pool of Lean runs as every
    kernel does."""

    def __init__(self, n: int, port: int, slice_name: str, log: Path):
        self.n, self.port, self.url = n, port, f"http://127.0.0.1:{port}"
        self.meter = SliceMeter(slice_name)
        self.log = log
        self.proc: subprocess.Popen | None = None
        self._mark = (0.0, 0.0, 0.0)

    def start(self) -> None:
        env = {**os.environ, "STEVIN_KERNEL_SLICE": self.meter.name}
        self.proc = subprocess.Popen([sys.executable, "-m", "kernel.service", str(self.port)], cwd=ROOT, env=env,
                                     stdout=self.log.open("w"), stderr=subprocess.STDOUT)

    async def ready(self, timeout: float = 600) -> None:
        import aiohttp
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(f"kernel {self.n} ended at start (exit {self.proc.returncode}); see {self.log}")
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as s:
                    async with s.get(self.url + "/info") as r:
                        ok = (await r.json()).get("sandbox", {}).get("ok") if r.status == 200 else None
                        if ok is True:
                            self.meter.start()
                            return
                        if ok is False:
                            raise RuntimeError(f"kernel {self.n}'s self-test failed; see {self.log}")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                pass
            await asyncio.sleep(2)
        raise RuntimeError(f"kernel {self.n} did not answer in {timeout:.0f} s; see {self.log}")

    def _now(self) -> tuple[float, float, float]:
        total, cert = self.meter.read()
        try:
            own = _proc_cpu_s(self.proc.pid)
        except OSError:
            own = 0.0
        return total, cert, own

    def mark(self) -> None:
        self._mark = self._now()
        self._mark_bursts = self.meter.bursts()

    def bursts_since_mark(self) -> tuple[int, float]:
        n, c = self.meter.bursts()
        return n - self._mark_bursts[0], round(c - self._mark_bursts[1], 1)

    def since_mark(self) -> tuple[float, float]:
        """(proving CPU, certificate CPU) of this kernel since `mark`: its slice and its service process."""
        t, c, o = self._now()
        cert = c - self._mark[1]
        return (t - self._mark[0]) - cert + (o - self._mark[2]), cert

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ---- a run ----------------------------------------------------------------------------------------------------------

def header(bench: str, args) -> dict:
    from server.config import load_config, role_config
    cfg = load_config()
    roles = {}
    for role in sorted((cfg.get("agents") or {}).keys()):
        try:
            t = role_config(cfg["agents"], role, None, hosts=cfg.get("hosts"), upstreams=cfg.get("upstream"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(t, dict) and t.get("model"):
            roles[role] = {k: t[k] for k in ("model", "reasoning", "effort") if k in t}
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.strip()   # noqa: E731
    return {"bench": bench, "name": BENCHES[bench]["name"], "upstream": BENCHES[bench]["repo"],
            "upstream_commit": BENCHES[bench]["commit"], "commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "-uno")),
            "started": time.strftime("%Y-%m-%d %H:%M:%S %z"), "usd": args.usd, "cpu_h": args.cpu_h, "at_once": args.at_once,
            "cap_usd": args.cap_usd, "cap_cpu_min": args.cap_cpu_min, "cap_wall_min": args.cap_wall_min, "models": roles,
            "lean_threads": (cfg.get("kernel") or {}).get("lean_threads", 2),
            "budgets_toml": (ROOT / "config" / "budgets.toml").read_text()}


def stop_reason(spent_usd: float, cpu_s: float, inflight: int, mean_usd: float, mean_cpu: float, usd: float, cpu_s_budget: float) -> str | None:
    """Why no further statement is started, or None: the money or the CPU spent, counting what the statements still
    running are expected to spend (the run's mean so far), would reach the budget."""
    if spent_usd + inflight * mean_usd >= usd:
        return f"money: ${spent_usd:.2f} spent of ${usd:.2f}"
    if cpu_s + inflight * mean_cpu >= cpu_s_budget:
        return f"CPU: {cpu_s / 3600:.2f} h spent of {cpu_s_budget / 3600:.2f} h"
    return None


async def _run(args) -> int:
    """Every benchmark asked for, one after the other, on the same worker kernels. They are started one at a time: a
    kernel's self-test removes the self-test challenges it finds, another's that is running included."""
    from server.config import load_config
    cfg = load_config()
    own = (cfg["kernel"].get("slice") or "stevin-kernel.slice").removesuffix(".slice")
    base_port = args.port or int(cfg["kernel"].get("port", 8600)) + 40
    root = Path(args.out)
    root.mkdir(parents=True, exist_ok=True)
    workers = [Worker(w, base_port + w, f"{own}-bench{w}.slice", root / f"kernel-{w}.log") for w in range(args.at_once)]
    print(f"starting {len(workers)} kernels on ports {base_port}–{base_port + len(workers) - 1}, one after another "
          f"(each runs its self-test)", flush=True)
    try:
        for w in workers:
            w.start()
            await w.ready()
        for bench in args.bench:
            await _run_bench(args, bench, root / bench if len(args.bench) > 1 else root, workers, cfg)
    finally:
        for w in workers:
            w.stop()
    return 0


async def _run_bench(args, bench: str, out: Path, workers: list, cfg: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for w in workers:
        w.meter.start()
    sts = {s["id"]: s for s in read_jsonl(DIR / bench / "statements.jsonl")}
    prep = {p["id"]: p for p in read_jsonl(DIR / bench / "prepared.jsonl")} if (DIR / bench / "prepared.jsonl").exists() else {}
    ids = json.loads((DIR / bench / "order.json").read_text())["ids"]
    if args.limit:
        ids = ids[:args.limit]
    hdr = header(bench, args)
    (out / "header.json").write_text(json.dumps(hdr, indent=1))
    sandbox = SliceMeter((cfg.get("sandbox") or {}).get("slice") or "stevin-sandbox.slice")
    sandbox.start()
    self0 = _self_cpu()
    print(f"{bench}: budget ${args.usd} and {args.cpu_h} CPU-h; a statement at most ${args.cap_usd}, "
          f"{args.cap_cpu_min} CPU-min, {args.cap_wall_min} min", flush=True)
    board = "Bench" + time.strftime("%m%d%H%M%S")
    results = out / "results.jsonl"
    done: list[dict] = []
    queue = list(enumerate(ids))
    running: dict[asyncio.Task, Worker] = {}
    free = list(workers)
    reason = None
    budget_cpu = args.cpu_h * 3600

    async def one(i: int, sid: str, w: Worker) -> dict:
        rec = {"i": i, "id": sid, "commit": hdr["commit"]}
        if prep and not prep.get(sid, {}).get("ok", True):
            rec.update(skipped="does not elaborate here", proved=False, usd=0.0, proving_cpu_s=0.0, certificate_cpu_s=0.0)
        else:
            rec.update(await run_one(sts[sid], board, str(i + 1), out / "statements" / sid, w, cap_usd=args.cap_usd,
                                     cap_cpu_s=args.cap_cpu_min * 60, cap_s=args.cap_wall_min * 60))
        rec["ended"] = time.strftime("%H:%M:%S")
        return rec

    with results.open("a") as rf:
        while True:
            while free and queue and reason is None:
                ran = [d for d in done if not d.get("skipped")]
                spent = sum(d.get("usd") or 0.0 for d in done)
                cpu_done = sum(d.get("proving_cpu_s") or 0.0 for d in done)
                cpu_now = cpu_done + sum(w.since_mark()[0] for w in running.values())
                started = len(ran) + len(running)
                reason = stop_reason(spent, cpu_now, len(running), (spent / len(ran)) if ran else 0.0,
                                     (cpu_now / started) if started else 0.0, args.usd, budget_cpu)
                if reason:
                    break
                i, sid = queue.pop(0)
                w = free.pop(0)
                running[asyncio.create_task(one(i, sid, w))] = w
            if not queue and reason is None:
                reason = "every statement taken"
            if not running:
                break
            fin, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for t in fin:
                free.append(running.pop(t))
                rec = t.result()
                done.append(rec)
                rf.write(json.dumps(rec) + "\n")
                rf.flush()
                spent = sum(d.get("usd") or 0.0 for d in done)
                cpu_done = sum(d.get("proving_cpu_s") or 0.0 for d in done)
                print(f"{rec['ended']} #{rec['i']:3d} {rec['id']:34s} "
                      f"{'PROVED' if rec.get('proved') else rec.get('skipped') or rec.get('stopped') or rec.get('status') or '-':>12.40s}"
                      f"  ${rec.get('usd', 0):.3f}  {rec.get('proving_cpu_s', 0) / 60:5.1f} CPU-min  {rec.get('wall_s', 0):5.0f} s"
                      f"  · run ${spent:.2f}, {cpu_done / 3600:.2f} CPU-h", flush=True)
    sb_total, _ = sandbox.read()
    hdr.update(ended=time.strftime("%Y-%m-%d %H:%M:%S %z"), stop=reason,
               overhead_cpu_s={"sandbox": round(sb_total, 1),
                               "this script and its servers": round(_self_cpu() - self0 - sum(d.get("driver_cpu_s") or 0 for d in done), 1)},
               units={f"kernel {w.n}": w.meter.units_seen() for w in workers})
    (out / "header.json").write_text(json.dumps(hdr, indent=1))
    print(f"{bench} stopped: {reason}", flush=True)


def _self_cpu() -> float:      # noqa: N802
    """This process's CPU (its in-process servers included) and its reaped children's (the drivers)."""
    a, b = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return a.ru_utime + a.ru_stime + b.ru_utime + b.ru_stime


def run(args) -> int:
    return asyncio.run(_run(args))


# ---- the report -----------------------------------------------------------------------------------------------------

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def mcnemar(b: int, c: int) -> float:
    """The exact two-sided McNemar p: the discordant pairs, b one way and c the other, under a fair coin."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, p)


def prefix(recs: list[dict]) -> list[dict]:
    """The records of the statements 0, 1, 2, … finished without a gap, in the order's sequence."""
    by = {r["i"]: r for r in recs}
    out, i = [], 0
    while i in by:
        out.append(by[i])
        i += 1
    return out


def within(recs: list[dict], usd: float | None = None, cpu_h: float | None = None) -> list[dict]:
    """The prefix a budget would have bought: statements in order while the money and the proving CPU they spent,
    each one's own summed, stay within it. A run made with a larger budget, cut to a smaller one."""
    out, spent, cpu = [], 0.0, 0.0
    for r in recs:
        spent += r.get("usd") or 0.0
        cpu += r.get("proving_cpu_s") or 0.0
        if (usd is not None and spent > usd) or (cpu_h is not None and cpu > cpu_h * 3600):
            break
        out.append(r)
    return out


def anytime(recs: list[dict], key: str, step: float) -> list[tuple[float, int]]:
    """Proved after each `step` of `key` (each statement's $ or proving CPU-s, summed in the order's sequence), the
    steps counted whole so that no sum of floats skips one; the last row is the run's end."""
    rows, spent, proved, k = [], 0.0, 0, 1
    for r in recs:
        spent += r.get("usd" if key == "usd" else "proving_cpu_s") or 0.0
        proved += bool(r.get("proved"))
        while spent >= k * step - 1e-9:
            rows.append((k * step, proved))
            k += 1
    rows.append((round(spent, 2), proved))
    return rows


def summary(recs: list[dict]) -> dict:
    used = [r for r in recs if not r.get("skipped")]
    k, n = sum(bool(r.get("proved")) for r in used), len(used)
    lo, hi = wilson(k, n)
    usd = sum(r.get("usd") or 0 for r in recs)
    cpu = sum(r.get("proving_cpu_s") or 0 for r in recs)
    cert = sum(r.get("certificate_cpu_s") or 0 for r in recs)
    return {"n": n, "skipped": len(recs) - n, "proved": k, "rate": k / n if n else 0.0, "lo": lo, "hi": hi,
            "sd_count": math.sqrt(n * (k / n) * (1 - k / n)) if n else 0.0, "usd": usd, "cpu_s": cpu, "cert_cpu_s": cert,
            "wall_s": sum(r.get("wall_s") or 0 for r in recs)}


def run_labels(dirs: list[Path]) -> list[str]:
    """Each run's name in the report: the fewest last parts of its path that tell the runs apart (a run keeps each
    benchmark in a directory of the benchmark's name, so two runs of one benchmark end alike)."""
    for k in range(1, max(len(d.parts) for d in dirs) + 1):
        labels = ["/".join(d.parts[-k:]) for d in dirs]
        if len(set(labels)) == len(labels):
            return labels
    return [str(d) for d in dirs]


def report_text(dirs: list[Path], usd: float | None = None, cpu_h: float | None = None) -> str:
    runs = []
    for d, label in zip(dirs, run_labels(dirs)):
        hdr = json.loads((d / "header.json").read_text())
        recs = within(prefix(read_jsonl(d / "results.jsonl")), usd, cpu_h)
        if usd is not None or cpu_h is not None:
            hdr = {**hdr, "stop": f"cut to ${usd if usd is not None else hdr['usd']} and "
                                  f"{cpu_h if cpu_h is not None else hdr['cpu_h']} CPU-h by the report (run: {hdr.get('stop') or 'cut short'})"}
        runs.append((label, hdr, recs))
    L = []
    for label, hdr, recs in runs:
        s = summary(recs)
        L += [f"## {hdr['name']}: {label}", "",
              f"Commit {hdr['commit'][:10]}{' (with changes not committed)' if hdr.get('dirty') else ''}, started {hdr['started']}; "
              f"budget ${hdr['usd']} and {hdr['cpu_h']} CPU-h; {hdr['at_once']} at once, each on a kernel of its own, "
              + (f"Lean on {hdr['lean_threads']} threads" if hdr.get("lean_threads")
                 else "Lean on every hardware thread (a run from before `[kernel] lean_threads`)") + "; per statement "
              f"${hdr['cap_usd']}, {hdr.get('cap_cpu_min')} CPU-min and {hdr.get('cap_wall_min')} min; "
              f"stopped: {hdr.get('stop') or 'not recorded (still running, or cut)'}.", "",
              "| attempted (prefix) | proved | rate | 95% interval | sd of the count | $ | proving CPU-h | certificates CPU-h | $ per proved | CPU-min per proved |",
              "|---|---|---|---|---|---|---|---|---|---|",
              f"| {s['n']} | {s['proved']} | {s['rate']:.0%} | {s['lo']:.0%}–{s['hi']:.0%} | {s['sd_count']:.1f} | {s['usd']:.2f} | "
              f"{s['cpu_s'] / 3600:.2f} | {s['cert_cpu_s'] / 3600:.2f} | "
              f"{(s['usd'] / s['proved']) if s['proved'] else float('nan'):.3f} | {(s['cpu_s'] / 60 / s['proved']) if s['proved'] else float('nan'):.1f} |", ""]
        if s["skipped"]:
            L += [f"{s['skipped']} statements of the prefix do not elaborate here and are not counted.", ""]
        burst = [r for r in recs if "bursts" in r]
        if burst:
            n, c = sum(r["bursts"] for r in burst), sum(r["burst_cpu_s"] for r in burst)
            own = sum(r.get("proving_cpu_s") or 0 for r in burst)
            L += [f"Proving on more than {BURST_CORES:g} cores at once (`exact?` and its like): {n} stretches in "
                  f"{sum(1 for r in burst if r['bursts'])} of {len(burst)} statements, {c / 3600:.2f} CPU-h, "
                  f"{c / own if own else 0:.0%} of their proving CPU.", ""]
        L += ["Proved as the money and the proving CPU are spent:", "",
              "| $ | proved |", "|---|---|", *[f"| {a:.2f} | {b} |" for a, b in anytime(recs, "usd", 0.1)], "",
              "| proving CPU-h | proved |", "|---|---|", *[f"| {a / 3600:.2f} | {b} |" for a, b in anytime(recs, "cpu", 1800.0)], "",
              "Models: " + "; ".join(f"{r} {m.get('model')}" for r, m in hdr.get("models", {}).items()) + ".", ""]
    if len(runs) >= 2:
        sets = [{r["id"]: bool(r.get("proved")) for r in recs if not r.get("skipped")} for _, _, recs in runs]
        orders = [[r["id"] for r in recs if not r.get("skipped")] for _, _, recs in runs]
        m = min(len(o) for o in orders)
        common = orders[0][:m]
        L += [f"## Compared on the common prefix of {m} statements", ""]
        a, b = sets[0], sets[1]
        both = sum(a[i] and b[i] for i in common)
        only_a = sum(a[i] and not b[i] for i in common)
        only_b = sum(b[i] and not a[i] for i in common)
        L += [f"| | {runs[0][0]} | {runs[1][0]} |", "|---|---|---|",
              f"| proved | {sum(a[i] for i in common)} | {sum(b[i] for i in common)} |", "",
              f"Both {both}, only {runs[0][0]} {only_a}, only {runs[1][0]} {only_b}, neither {m - both - only_a - only_b}; "
              f"exact McNemar p = {mcnemar(only_a, only_b):.3f}.", ""]
        if len(runs) > 2:
            ks = [sum(s[i] for i in common) for s in sets]
            mean = sum(ks) / len(ks)
            var = sum((x - mean) ** 2 for x in ks) / (len(ks) - 1)
            L += [f"Over the {len(runs)} runs: proved {', '.join(map(str, ks))}; mean {mean:.1f}, variance {var:.1f}.", ""]
    return "\n".join(L)


def report(args) -> int:
    print(report_text([Path(d) for d in args.dirs], args.usd, args.cpu_h))
    return 0


# ---- helpers ----------------------------------------------------------------------------------------------------------

def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def write_jsonl(p: Path, rows: list[dict]) -> None:
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def benches(args) -> list[str]:
    return [args.bench] if getattr(args, "bench", None) else list(BENCHES)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    p = sub.add_parser("prepare")
    p.add_argument("--bench", choices=list(BENCHES))
    p.add_argument("--at-once", type=int, default=8)
    p = sub.add_parser("order")
    p.add_argument("--bench", choices=list(BENCHES))
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("run")
    p.add_argument("--bench", choices=list(BENCHES), required=True, action="append",
                   help="a benchmark; given twice, both, one after the other on the same kernels, each in DIR/<bench>")
    p.add_argument("--usd", type=float, required=True, help="each benchmark's money")
    p.add_argument("--cpu-h", type=float, required=True, help="each benchmark's proving CPU, in hours")
    p.add_argument("--out", required=True)
    p.add_argument("--at-once", type=int, default=16, help="statements at once, each on a kernel of its own")
    p.add_argument("--cap-usd", type=float, default=0.5, help="a statement's money")
    p.add_argument("--cap-cpu-min", type=float, default=10, help="a statement's proving CPU, its certificate's apart")
    p.add_argument("--cap-wall-min", type=float, default=30, help="a statement's wall clock, for a run that hangs")
    p.add_argument("--port", type=int, default=0, help="the first worker kernel's port (default: this kernel's + 40)")
    p.add_argument("--limit", type=int, default=0, help="only the first N of the order (a pilot)")
    p = sub.add_parser("report")
    p.add_argument("dirs", nargs="+")
    p.add_argument("--usd", type=float, help="cut each run to what this money bought, in order")
    p.add_argument("--cpu-h", type=float, help="cut each run to what this proving CPU bought, in order")
    a = ap.parse_args(argv)
    return {"fetch": fetch, "prepare": prepare, "order": order, "run": run, "report": report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
