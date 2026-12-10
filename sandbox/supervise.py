"""The trusted main process of a sandbox unit. It stands outside the walls and reports what happened inside.

Runs the confined command, keeps at most --output-kb of each stream (a payload may print gigabytes), stops it at
the wall clock, and then reads its own cgroup: the memory peak, whether the kernel's OOM killer fired, the CPU
seconds. The report goes to --meta as JSON, a path the payload cannot reach. Standard library only; run with -I.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path


def cgroup_dir() -> Path:
    rel = Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1]
    return Path("/sys/fs/cgroup") / rel.lstrip("/")


def read_stat(path: Path, key: str) -> int | None:
    try:
        for line in path.read_text().splitlines():
            k, _, v = line.partition(" ")
            if k == key:
                return int(v)
    except (OSError, ValueError):
        pass
    return None


def pump(stream, keep: int, out: dict, name: str) -> None:
    kept, total = bytearray(), 0
    for chunk in iter(lambda: stream.read(65536), b""):
        total += len(chunk)
        if len(kept) < keep:
            kept += chunk[:keep - len(kept)]
    out[name] = kept.decode("utf-8", "replace")
    out[name + "Truncated"] = total > keep
    out[name + "Bytes"] = total


def disk_bytes(root: str, stop_at: int) -> int:
    """What the run's directory holds on disk, in bytes, counting no further than `stop_at`."""
    total, todo = 0, [root]
    while todo:
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_blocks * 512
                    except OSError:
                        continue
                    if total > stop_at:
                        return total
        except OSError:
            continue
    return total


STEP = 0.5          # how often the run is looked at
GAP = 2.0           # a look later than this is a freeze (R-112): the time beyond it is not the run's


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--meta", required=True)
    ap.add_argument("--wall", type=float, required=True)
    ap.add_argument("--output-kb", type=int, default=64)
    ap.add_argument("--stdin")
    ap.add_argument("--pipe", action="store_true", help="the payload's stdin and stdout are this process's (no output kept)")
    ap.add_argument("--scratch", help="the run's directory, looked at every half second (2026-10-07)")
    ap.add_argument("--scratch-mb", type=int, default=0)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    report: dict = {"killed": None}
    t0 = time.monotonic()
    stdin = None if a.pipe else open(a.stdin, "rb") if a.stdin else subprocess.DEVNULL
    try:
        proc = subprocess.Popen(cmd, stdin=stdin, stdout=None if a.pipe else subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
    except OSError as e:
        report.update(exit=127, error=f"{type(e).__name__}: {e}", wallS=0.0)
        Path(a.meta).write_text(json.dumps(report))
        return 0
    keep = a.output_kb * 1024
    threads = [*([] if a.pipe else [threading.Thread(target=pump, args=(proc.stdout, keep, report, "stdout"), daemon=True)]),
               threading.Thread(target=pump, args=(proc.stderr, keep, report, "stderr"), daemon=True)]
    for t in threads:
        t.start()
    # The wall clock counts the run's own seconds: a held run is frozen with this process, and a look that comes later than
    # GAP counts as GAP, so a thawed run is not killed for the time it was held (R-112). The run's directory is looked
    # at on every step, not only afterwards: a run can fill the disk within its wall.
    elapsed, last, cap = 0.0, time.monotonic(), a.scratch_mb * 2**20
    while proc.poll() is None:
        try:
            proc.wait(STEP)
            break
        except subprocess.TimeoutExpired:
            pass
        now = time.monotonic()
        elapsed += min(now - last, GAP)
        last = now
        why = "timeout" if elapsed >= a.wall else "disk" if a.scratch and cap and disk_bytes(a.scratch, cap) > cap else None
        if why:
            report["killed"] = why
            try:
                os.killpg(proc.pid, signal.SIGKILL)     # the first unshare; --kill-child takes the PID namespace with it
            except ProcessLookupError:
                pass
            proc.wait()
            break
    for t in threads:
        t.join(5)
    cg = cgroup_dir()
    oom = read_stat(cg / "memory.events", "oom_kill") or 0
    if oom and report["killed"] is None:
        report["killed"] = "oom"
    peak = None
    try:
        peak = round(int((cg / "memory.peak").read_text()) / 2**20, 1)
    except (OSError, ValueError):
        pass
    usec = read_stat(cg / "cpu.stat", "usage_usec")
    report.update(exit=proc.returncode, wallS=round(time.monotonic() - t0, 3), runS=round(elapsed, 3), memPeakMb=peak, oomKills=oom,
                  cpuS=None if usec is None else round(usec / 1e6, 3))
    Path(a.meta).write_text(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
