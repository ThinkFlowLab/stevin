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
    scripts/bench.py run --bench B --usd 10 --cpu-h 1 --out DIR [--at-once 4] [--cap-usd 0.5] [--cap-min 15] [--limit N]
    scripts/bench.py report DIR [DIR2 …]         Markdown: the run, or the runs compared on their common prefix

CPU is counted from the cgroups of this installation's kernel and sandbox slices (every Lean and sandbox run is a
unit there), the kernel's and sandbox's service processes and this script's own children (the workspace server and
the driver). The certificate checkers' units are summed apart and not counted against the budget. Run it in a
worktree slot whose kernel no one else uses (`[kernel] url` the slot's own).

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


async def run_one(st: dict, board: str, page: str, out: Path, cap_usd: float, cap_s: float) -> dict:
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
    # the configuration read as the installation's server reads it (a `recogniser` passed would make it a test app with
    # none, and no kernel to freeze the statement in); no driver started by the server
    app = srv.make_app(pages_root=pages, autostart=False)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    t0, since = time.monotonic(), time.time() * 1000
    cut = False
    try:
        cmd = [sys.executable, "-m", "agents.driver", "--board", board, "--page", page, "--answers", str(out / "answers.json"),
               "--server", f"http://127.0.0.1:{port}", "--max-usd", str(cap_usd), "--out", str(out / "report.json")]
        with (out / "driver.log").open("w") as dl:
            proc = await asyncio.create_subprocess_exec(*cmd, cwd=ROOT, env={**os.environ}, stdout=dl, stderr=subprocess.STDOUT)
            try:
                await asyncio.wait_for(proc.wait(), cap_s)
            except asyncio.TimeoutError:
                cut = True
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 60)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
    finally:
        await runner.cleanup()
    wall = time.monotonic() - t0
    page_events = [json.loads(x) for x in log.read_text().splitlines() if x.strip()]
    shutil.copy(log, out / "page.jsonl")
    shutil.rmtree(pages, ignore_errors=True)
    calls = cr.calls_of(board, page, since)
    (out / "calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in calls))
    rep = json.loads((out / "report.json").read_text()) if (out / "report.json").exists() else {}
    status = next((c.get("status") for c in rep.get("claims") or []), None)
    return {**outcome(page_events, evs[-1]["id"]), "usd": round(sum(r["cost"] for r in calls), 5), "calls": len(calls),
            "wall_s": round(wall, 1), "status": status, "stopped": rep.get("stopped") or ("the wall cap" if cut else None)}


# ---- CPU ------------------------------------------------------------------------------------------------------------

def _cgroup_of_slice(name: str) -> Path | None:
    base = Path(f"/sys/fs/cgroup/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service")
    hits = sorted(base.rglob(name)) if base.exists() else []
    return hits[0] if hits else None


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


def _service_pids() -> list[int]:
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode()
            cwd = os.readlink(p / "cwd")
        except OSError:
            continue
        if cwd == str(ROOT) and re.search(r"-m (kernel|sandbox)\.service\b", cmd):
            out.append(int(p.name))
    return out


class Cpu:
    """The proving CPU and the certificates' since `start()`, in seconds."""

    def __init__(self, kernel_slice: str, sandbox_slice: str | None):
        self.slices = [c for c in (_cgroup_of_slice(kernel_slice), _cgroup_of_slice(sandbox_slice) if sandbox_slice else None) if c]
        self.kernel_cg = self.slices[0] if self.slices else None
        self.units: dict[str, dict] = {}       # unit cgroup → {cert, usage_us, first_us}
        self.task: asyncio.Task | None = None
        self.started = False

    def _sample(self) -> None:
        if not self.kernel_cg:
            return
        for u in self.kernel_cg.iterdir():
            if not u.is_dir():
                continue
            d = self.units.setdefault(u.name, {"cert": False, "usage_us": 0, "first_us": None})
            try:
                use = _usage_us(u)
                if d["first_us"] is None:
                    d["first_us"] = use if self.started else 0
                d["usage_us"] = use
                for pid in (u / "cgroup.procs").read_text().split():
                    prog = _program(pid)
                    if prog:
                        d.setdefault("programs", set()).add(prog)
                        d["cert"] = d["cert"] or prog in CERT_PROGRAMS or prog == "lake comparator"
            except OSError:
                continue

    def start(self) -> None:
        self.started = False
        self._sample()                         # the units already running belong to no statement of this run
        for d in self.units.values():
            d["first_us"] = d["usage_us"]
        self.started = True
        self.base_slices = sum(_usage_us(c) for c in self.slices) / 1e6
        self.pids = _service_pids()
        self.base_pids = {p: _proc_cpu_s(p) for p in self.pids}
        self.base_self = self._self()
        self.task = asyncio.get_running_loop().create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            self._sample()
            await asyncio.sleep(0.5)

    @staticmethod
    def _self() -> float:
        a, b = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
        return a.ru_utime + a.ru_stime + b.ru_utime + b.ru_stime

    def read(self) -> dict:
        self._sample()
        slices = sum(_usage_us(c) for c in self.slices) / 1e6 - self.base_slices
        procs = 0.0
        for p in self.pids:
            try:
                procs += _proc_cpu_s(p) - self.base_pids[p]
            except OSError:
                pass
        cert = sum(d["usage_us"] - (d["first_us"] or 0) for d in self.units.values() if d["cert"]) / 1e6
        total = slices + procs + (self._self() - self.base_self)
        return {"proving_cpu_s": round(total - cert, 1), "certificate_cpu_s": round(cert, 1), "total_cpu_s": round(total, 1)}

    def units_seen(self) -> dict:
        """The units of the run, by what they ran: for checking that the certificate checks were told apart."""
        out: dict[str, dict] = {}
        for d in self.units.values():
            if d["first_us"] is None:
                continue
            key = ("certificate: " if d["cert"] else "proving: ") + " + ".join(sorted(d.get("programs") or {"?"}))
            o = out.setdefault(key, {"units": 0, "cpu_s": 0.0})
            o["units"] += 1
            o["cpu_s"] = round(o["cpu_s"] + (d["usage_us"] - d["first_us"]) / 1e6, 1)
        return out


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
            "cap_usd": args.cap_usd, "cap_min": args.cap_min, "models": roles,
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
    bench = args.bench
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sts = {s["id"]: s for s in read_jsonl(DIR / bench / "statements.jsonl")}
    prep = {p["id"]: p for p in read_jsonl(DIR / bench / "prepared.jsonl")} if (DIR / bench / "prepared.jsonl").exists() else {}
    ids = json.loads((DIR / bench / "order.json").read_text())["ids"]
    if args.limit:
        ids = ids[:args.limit]
    from server.config import load_config
    cfg = load_config()
    hdr = header(bench, args)
    (out / "header.json").write_text(json.dumps(hdr, indent=1))
    cpu = Cpu(cfg["kernel"].get("slice") or "stevin-kernel.slice", (cfg.get("sandbox") or {}).get("slice"))
    if not cpu.slices:
        print("bench: no kernel slice found under this user's systemd; CPU would not be counted", file=sys.stderr)
        return 2
    cpu.start()
    board = "Bench" + time.strftime("%m%d%H%M%S")
    results = out / "results.jsonl"
    done: list[dict] = []
    inflight: set[asyncio.Task] = set()
    spent = 0.0
    budget_cpu = args.cpu_h * 3600
    reason = None

    async def one(i: int, sid: str) -> dict:
        st = sts[sid]
        rec = {"i": i, "id": sid, "commit": hdr["commit"]}
        if prep and not prep.get(sid, {}).get("ok", True):
            rec.update(skipped="does not elaborate here", proved=False, usd=0.0)
        else:
            rec.update(await run_one(st, board, str(i + 1), out / "statements" / sid, args.cap_usd, args.cap_min * 60))
        rec.update(cpu.read(), ended=time.strftime("%H:%M:%S"))
        return rec

    with results.open("a") as rf:
        it = iter(enumerate(ids))
        while True:
            while len(inflight) < args.at_once and reason is None:
                ran = [d for d in done if not d.get("skipped")]
                c = cpu.read()
                reason = stop_reason(spent, c["proving_cpu_s"], len(inflight),
                                     (spent / len(ran)) if ran else 0.0, (c["proving_cpu_s"] / len(ran)) if ran else 0.0,
                                     args.usd, budget_cpu)
                if reason:
                    break
                nxt = next(it, None)
                if nxt is None:
                    reason = "every statement taken"
                    break
                inflight.add(asyncio.create_task(one(*nxt)))
            if not inflight:
                break
            fin, _ = await asyncio.wait(inflight, return_when=asyncio.FIRST_COMPLETED)
            for t in fin:
                inflight.discard(t)
                rec = t.result()
                spent += rec.get("usd") or 0.0
                done.append(rec)
                rf.write(json.dumps(rec) + "\n")
                rf.flush()
                print(f"{rec['ended']} #{rec['i']:3d} {rec['id']:34s} {'PROVED' if rec.get('proved') else rec.get('skipped') or rec.get('status') or '-':>10s}"
                      f"  ${rec.get('usd', 0):.3f}  {rec.get('wall_s', 0):6.0f} s  · run ${spent:.2f}, {rec['proving_cpu_s'] / 60:.1f} CPU-min "
                      f"(+{rec['certificate_cpu_s'] / 60:.1f} certificates)", flush=True)
    cpu.task.cancel()
    (out / "header.json").write_text(json.dumps({**hdr, "ended": time.strftime("%Y-%m-%d %H:%M:%S %z"), "stop": reason,
                                                 **cpu.read(), "units": cpu.units_seen()}, indent=1))
    print(f"stopped: {reason}")
    return 0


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


def anytime(recs: list[dict], key: str, step: float) -> list[tuple[float, int]]:
    """Proved after each `step` of `key` (cumulative $ or proving CPU-s), in the order's sequence."""
    rows, spent, proved, mark = [], 0.0, 0, step
    for r in recs:
        # the CPU is the run's cumulative count at the statement's end, which runs at once make not monotone in order
        spent = spent + (r.get("usd") or 0.0) if key == "usd" else max(spent, r.get("proving_cpu_s") or 0.0)
        proved += bool(r.get("proved"))
        while spent >= mark:
            rows.append((mark, proved))
            mark += step
    rows.append((round(spent, 2), proved))
    return rows


def summary(recs: list[dict]) -> dict:
    used = [r for r in recs if not r.get("skipped")]
    k, n = sum(bool(r.get("proved")) for r in used), len(used)
    lo, hi = wilson(k, n)
    usd = sum(r.get("usd") or 0 for r in recs)
    cpu = max((r.get("proving_cpu_s") or 0 for r in recs), default=0)
    cert = max((r.get("certificate_cpu_s") or 0 for r in recs), default=0)
    return {"n": n, "skipped": len(recs) - n, "proved": k, "rate": k / n if n else 0.0, "lo": lo, "hi": hi,
            "sd_count": math.sqrt(n * (k / n) * (1 - k / n)) if n else 0.0, "usd": usd, "cpu_s": cpu, "cert_cpu_s": cert,
            "wall_s": sum(r.get("wall_s") or 0 for r in recs)}


def report_text(dirs: list[Path]) -> str:
    runs = []
    for d in dirs:
        hdr = json.loads((d / "header.json").read_text())
        runs.append((d, hdr, prefix(read_jsonl(d / "results.jsonl"))))
    L = []
    for d, hdr, recs in runs:
        s = summary(recs)
        L += [f"## {hdr['name']}: {d.name}", "",
              f"Commit {hdr['commit'][:10]}{' (with changes not committed)' if hdr.get('dirty') else ''}, started {hdr['started']}; "
              f"budget ${hdr['usd']} and {hdr['cpu_h']} CPU-h; at most {hdr['at_once']} at once; per statement ${hdr['cap_usd']} and "
              f"{hdr['cap_min']} min; stopped: {hdr.get('stop') or 'not recorded (still running, or cut)'}.", "",
              "| attempted (prefix) | proved | rate | 95% interval | sd of the count | $ | proving CPU-h | certificates CPU-h | $ per proved | CPU-min per proved |",
              "|---|---|---|---|---|---|---|---|---|---|",
              f"| {s['n']} | {s['proved']} | {s['rate']:.0%} | {s['lo']:.0%}–{s['hi']:.0%} | {s['sd_count']:.1f} | {s['usd']:.2f} | "
              f"{s['cpu_s'] / 3600:.2f} | {s['cert_cpu_s'] / 3600:.2f} | "
              f"{(s['usd'] / s['proved']) if s['proved'] else float('nan'):.3f} | {(s['cpu_s'] / 60 / s['proved']) if s['proved'] else float('nan'):.1f} |", ""]
        if s["skipped"]:
            L += [f"{s['skipped']} statements of the prefix do not elaborate here and are not counted.", ""]
        L += ["Proved as the money and the proving CPU are spent:", "",
              "| $ | proved |", "|---|---|", *[f"| {a:g} | {b} |" for a, b in anytime(recs, "usd", 1.0)], "",
              "| proving CPU-min | proved |", "|---|---|", *[f"| {a / 60:g} | {b} |" for a, b in anytime(recs, "cpu", 360.0)], "",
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
        L += [f"| | {runs[0][0].name} | {runs[1][0].name} |", "|---|---|---|",
              f"| proved | {sum(a[i] for i in common)} | {sum(b[i] for i in common)} |", "",
              f"Both {both}, only {runs[0][0].name} {only_a}, only {runs[1][0].name} {only_b}, neither {m - both - only_a - only_b}; "
              f"exact McNemar p = {mcnemar(only_a, only_b):.3f}.", ""]
        if len(runs) > 2:
            ks = [sum(s[i] for i in common) for s in sets]
            mean = sum(ks) / len(ks)
            var = sum((x - mean) ** 2 for x in ks) / (len(ks) - 1)
            L += [f"Over the {len(runs)} runs: proved {', '.join(map(str, ks))}; mean {mean:.1f}, variance {var:.1f}.", ""]
    return "\n".join(L)


def report(args) -> int:
    print(report_text([Path(d) for d in args.dirs]))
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
    p.add_argument("--bench", choices=list(BENCHES), required=True)
    p.add_argument("--usd", type=float, required=True)
    p.add_argument("--cpu-h", type=float, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--at-once", type=int, default=4)
    p.add_argument("--cap-usd", type=float, default=0.5)
    p.add_argument("--cap-min", type=float, default=15)
    p.add_argument("--limit", type=int, default=0, help="only the first N of the order (a pilot)")
    p = sub.add_parser("report")
    p.add_argument("dirs", nargs="+")
    a = ap.parse_args(argv)
    return {"fetch": fetch, "prepare": prepare, "order": order, "run": run, "report": report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
