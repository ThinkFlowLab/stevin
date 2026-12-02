"""The Prove forecast's rates and calibration, refreshed outside the driver. One process: the rates from
this installation's pages and the seed of every other account (`logs/forecast-rates.json`), and the backtest over this
installation's Proves (`logs/forecast-calibration.json`). No model, no kernel, no API token: about 7 s of one core. The
driver starts it as a detached, `nice`d subprocess when the rates are older than an hour, and only ever reads the files,
so no job, tap or stream waits on it (a Monte Carlo in the driver's own process would stall its event loop).

    uv run python -m agents.forecast_refresh            (what the driver starts)

Calibration: with at least MIN_OWN_JOBS of this installation's own Proves with a tree, its own backtest decides whether
the forecast is reliable; with fewer, the seed's backtest over every account's Proves does (`source`)."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from agents import forecast_rates as R

CALIBRATION = R.ROOT / "logs" / "forecast-calibration.json"
LOCK = R.ROOT / "logs" / "forecast-refresh.lock"
MIN_OWN_JOBS = 20
LOCK_STALE_S = 600


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def refresh(*, rates_path: Path = R.CACHE, calibration_path: Path = CALIBRATION, pattern: str | None = None,
            seed_path: Path = R.SEED, draws: int = 500) -> dict:
    from agents import forecast_backtest as B
    files = R.page_files(pattern)
    pages = {name: R.events_of(f) for name, f in files.items()}
    parts = {name: R.page_rates(name, evs) for name, evs in pages.items()}
    seed = R.seed_parts(seed_path)
    rates = R.merge(list(parts.values()) + list(seed.values()))
    _write(rates_path, rates)
    own = B.summary(B.run(pages=pages, parts=parts, extra=list(seed.values()), draws=draws))
    if own["jobs"] >= MIN_OWN_JOBS:
        cal = {"source": "own", "jobs": own["jobs"], "passes": own["gate"]["passes"], "p90_exceeded": own["gate"]["p90_exceeded"]}
    else:
        sb = R.seed_backtest(seed_path) or {}
        cal = {"source": "seed", "jobs": sb.get("jobs", 0), "passes": bool(sb.get("passes")), "p90_exceeded": sb.get("p90_exceeded"),
               "ownJobs": own["jobs"]}
    cal["at"] = time.strftime("%Y-%m-%d %H:%M")
    _write(calibration_path, cal)
    return cal


def calibration(path: Path = CALIBRATION, seed_path: Path = R.SEED) -> dict:
    """What the line says of its reliability: the last refresh's, else the seed's."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        sb = R.seed_backtest(seed_path) or {}
        return {"source": "seed", "jobs": sb.get("jobs", 0), "passes": bool(sb.get("passes"))}


def take_lock(path: Path = LOCK) -> bool:
    """One refresh at a time: the lock file, created exclusively; one older than ten minutes is a dead refresh's."""
    try:
        if path.exists() and time.time() - path.stat().st_mtime > LOCK_STALE_S:
            path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        return False
    except OSError:
        return False


async def start_if_stale(log=print, *, rates_path: Path = R.CACHE, lock: Path = LOCK) -> bool:
    """From the driver: the refresh as a detached, `nice`d process when the rates are stale and none runs. Never awaited
    beyond its start; True when one was started."""
    import asyncio
    if not R.stale(rates_path) or (lock.exists() and time.time() - lock.stat().st_mtime <= LOCK_STALE_S):
        return False
    try:
        await asyncio.create_subprocess_exec("nice", "-n", "10", sys.executable, "-m", "agents.forecast_refresh",
                                             cwd=str(R.ROOT), stdin=asyncio.subprocess.DEVNULL,
                                             stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                                             start_new_session=True)
        log("forecast: the rates are refreshed in the background (agents/forecast_refresh.py)")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"forecast: the refresh did not start: {type(e).__name__}: {e}"[:200])
        return False


def main() -> int:
    if not take_lock():
        return 0
    try:
        cal = refresh()
        print(f"forecast refresh: {cal}")
    finally:
        try:
            LOCK.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
