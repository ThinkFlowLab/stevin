"""One daily limit over all agents, and a hold on spending the mathematician has not seen (R-108,
doc/spec/6-runtime/money-and-storage.md). The metering proxy counts and holds (proxy/broker.py: `hold_check`,
`checkpoint`, `release`); this module is the workspace's side of it.

    load / save            config/spending.toml (ignored by git; the gear's panel and `./stevinctl spending` write it): the daily
                           limit in dollars, whether the hold is on, its share of the limit, and the two UTC markers of the
                           weekly key budget (a working day's start, the split of a day); every change a line of
                           logs/spending.jsonl. Without the file: the limit of config/budgets.toml, the hold on at 10%,
                           the markers 5 and 12. With a key that has a weekly limit at OpenRouter the proxy spreads that
                           limit over the week (proxy/budget.py) and the daily limit is not used.
    Proxy                  the proxy's admin API: the hold report, a checkpoint, continue, the limit.
    Checkpoints            every action of the mathematician is a checkpoint, sent at most once a second.
    held_line, answer_continue
                           `./stevinctl spending show` says a hold in force (the setting does not: a hold the money set is
                           kept until answered, across restarts and a new key); `./stevinctl spending continue` answers it.

The proxy reads the same file when it changes, so a change of the share holds from the next call; the limit is sent to
it at once as well, so that `./stevinctl proxy status` and the dashboard agree.
"""

from __future__ import annotations

import asyncio
import json
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPENDING = ROOT / "config" / "spending.toml"
LOG = ROOT / "logs" / "spending.jsonl"
DEFAULT_PERCENT = 10.0
DAY_MARKER, SPLIT_MARKER = 5, 12
KEYS = ("daily_usd", "hold", "hold_percent", "day_marker_utc", "split_marker_utc", "plan_early")


def _hour(x: object) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 23


def spending_path() -> Path:
    """config/spending.toml, or $SPENDING_FILE (the proxy reads the same variable)."""
    import os
    return Path(os.environ["SPENDING_FILE"]) if os.environ.get("SPENDING_FILE") else SPENDING


def default_daily(root: Path = ROOT) -> float:
    try:
        return float(tomllib.loads((root / "config" / "budgets.toml").read_text())["daily"]["applications"]["agents"])
    except (OSError, KeyError, ValueError, TypeError):
        return 30.0


def load(path: Path | None = None) -> dict:
    """{daily_usd, hold, hold_percent, the markers, plan_early}: the file's, else the defaults, each checked. `plan_early`
    (on unless set false): a row's plan starts beside its search once the first context fails (R-115), sooner and dearer."""
    path = path or spending_path()
    try:
        raw = tomllib.loads(path.read_text()).get("spending") or {}
    except (OSError, ValueError):
        raw = {}
    daily = raw.get("daily_usd")
    pct = raw.get("hold_percent", DEFAULT_PERCENT)
    dm, sm = raw.get("day_marker_utc", DAY_MARKER), raw.get("split_marker_utc", SPLIT_MARKER)
    if not (_hour(dm) and _hour(sm) and dm < sm):
        dm, sm = DAY_MARKER, SPLIT_MARKER
    return {"daily_usd": float(daily) if isinstance(daily, (int, float)) and not isinstance(daily, bool) and daily > 0 else default_daily(),
            "hold": raw.get("hold", True) is not False,
            "hold_percent": float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) and 0 < pct <= 100 else DEFAULT_PERCENT,
            "day_marker_utc": dm, "split_marker_utc": sm, "plan_early": raw.get("plan_early", True) is not False}


def valid_change(change: object, path: Path | None = None) -> str | None:
    """Why a change from the panel is refused, or None. The markers are checked together with the one in force."""
    if not isinstance(change, dict) or not change or any(k not in KEYS for k in change):
        return ("need some of daily_usd (dollars), hold (true or false), hold_percent (1 to 100), day_marker_utc and "
                "split_marker_utc (whole UTC hours, the day's start before its split), plan_early (true or false)")
    if "day_marker_utc" in change or "split_marker_utc" in change:
        now = load(path)
        dm, sm = change.get("day_marker_utc", now["day_marker_utc"]), change.get("split_marker_utc", now["split_marker_utc"])
        if not (_hour(dm) and _hour(sm)):
            return "the markers are whole hours in UTC, 0 to 23"
        if not dm < sm:
            return "the day's start must come before its split"
    d, h, p = change.get("daily_usd"), change.get("hold"), change.get("hold_percent")
    if "daily_usd" in change and not (isinstance(d, (int, float)) and not isinstance(d, bool) and 0 < d <= 10_000):
        return "daily_usd must be dollars, more than 0"
    if "hold" in change and not isinstance(h, bool):
        return "hold must be true or false"
    if "plan_early" in change and not isinstance(change["plan_early"], bool):
        return "plan_early must be true or false"
    if "hold_percent" in change and not (isinstance(p, (int, float)) and not isinstance(p, bool) and 0 < p <= 100):
        return "hold_percent must be between 1 and 100"
    return None


def save(change: dict, *, path: Path | None = None, log: Path | None = None, who: str = "?") -> dict:
    """Write the settings with `change` applied (atomically), log what changed; returns what is now in force."""
    path = path or spending_path()
    log = log or (LOG if path == SPENDING else path.with_suffix(".jsonl"))
    before = load(path)
    now = {**before, **{k: (bool(v) if k in ("hold", "plan_early") else int(v) if k.endswith("_utc") else float(v)) for k, v in change.items()}}
    body = ["# What the agents may spend (R-50, R-108), written by the workspace (server/spending.py).",
            "# daily_usd: the limit over all agents for one day; hold_percent: the share of it the agents may spend between",
            "# two actions of yours before all their work is held until you say continue or cancel; hold = false: never.",
            "[spending]", f"daily_usd = {now['daily_usd']:.2f}", f"hold = {'true' if now['hold'] else 'false'}",
            f"hold_percent = {now['hold_percent']:g}",
            "# The weekly key budget (a key with a weekly limit at OpenRouter): the UTC hour a working day starts (Monday:",
            "# 00:00) and the UTC hour that splits a day in two parts.",
            f"day_marker_utc = {now['day_marker_utc']}", f"split_marker_utc = {now['split_marker_utc']}",
            "# plan_early: a row's plan starts beside its search once the search's first context fails, instead of after its",
            "# last: a split proof comes sooner, and a row its later contexts prove pays for the plan too (R-115).",
            f"plan_early = {'true' if now['plan_early'] else 'false'}"]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(body) + "\n")
    tmp.replace(path)
    changed = {k: now[k] for k in now if now[k] != before[k]}
    if changed:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "who": who, "changed": changed, "spending": now}) + "\n")
    return now


class Proxy:
    """The proxy's admin API, as the workspace server uses it (the browser never holds the admin token)."""

    def __init__(self, proxy_cfg: dict, root: Path = ROOT):
        self.cfg = proxy_cfg or {}
        p = Path(self.cfg.get("admin_token_file", "proxy/.admin-token"))
        self.token_path = p if p.is_absolute() else root / p
        self.url = self.cfg.get("admin_url", "http://127.0.0.1:8403").rstrip("/")
        self.app = self.cfg.get("application", "agents")

    @property
    def configured(self) -> bool:
        return bool(self.cfg) and self.token_path.exists()

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict | None:
        if not self.configured:
            return None
        import aiohttp
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as s:
                async with s.request(method, self.url + path, json=body,
                                     headers={"Authorization": f"Bearer {self.token_path.read_text().strip()}"}) as r:
                    return await r.json(content_type=None) if r.status == 200 else None
        except Exception:  # noqa: BLE001
            return None

    async def hold(self) -> dict | None:
        return await self._call("GET", f"/api/apps/{self.app}/hold")

    async def checkpoint(self) -> None:
        await self._call("POST", f"/api/apps/{self.app}/checkpoint", {})

    async def hold_for(self, reason: str) -> None:
        """Hold all agent calls for a reason of the workspace's own (the storage budget)."""
        await self._call("POST", f"/api/apps/{self.app}/hold", {"reason": reason})

    async def release(self) -> None:
        await self._call("POST", f"/api/apps/{self.app}/release", {})

    async def take(self, usd: float) -> None:
        """More for the part now running, taken from the rest of the week (the weekly key budget's `part` hold)."""
        await self._call("POST", f"/api/apps/{self.app}/take", {"usd": usd})

    async def set_daily(self, usd: float) -> None:
        await self._call("POST", f"/api/apps/{self.app}/budget_usd", {"budget_usd": usd})


class Checkpoints:
    """Every action of the mathematician is a checkpoint; sent to the proxy at most once a second, never awaited by the
    action itself (invariant 8)."""

    def __init__(self, proxy: Proxy, every_s: float = 1.0):
        self.proxy, self.every_s, self.last, self.task = proxy, every_s, 0.0, None

    def touch(self) -> None:
        now = time.monotonic()
        if now - self.last < self.every_s or (self.task is not None and not self.task.done()):
            return
        self.last = now
        try:
            self.task = asyncio.get_running_loop().create_task(self.proxy.checkpoint())
        except RuntimeError:
            pass


def proxy_report(root: Path = ROOT) -> dict | None:
    """The proxy's hold report, for `./stevinctl spending show`: through its admin API, as the server asks it."""
    import urllib.request
    try:
        from server.config import load_config    # merged and moved by the offset: a worktree slot's own proxy
        cfg = load_config(root).get("proxy") or {}
        p = Proxy(cfg, root)
        req = urllib.request.Request(f"{p.url}/api/apps/{p.app}/hold", headers={"Authorization": f"Bearer {p.token_path.read_text().strip()}"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.loads(r.read())
    except Exception:  # noqa: BLE001
        return None


def describe(rep: dict | None) -> list[str]:
    """The weekly budget as it stands, in a few lines; nothing when the key has none."""
    w = (rep or {}).get("weekly")
    if not w:
        return []
    t = lambda x: time.strftime("%a %H:%M UTC", time.gmtime(x))
    return [f"the key: ${w['limit']:.2f} a week (resets Monday 00:00 UTC), ${w['week_spent']:.2f} spent, ${w['key_left']:.2f} left"
            + (f"; wallet ${w['wallet']:.2f}" if w.get("wallet") is not None else ""),
            f"today ({t(w['day_start'])} to {t(w['day_end'])}): ${w['day_usd']:.2f}, ${w['spent_day']:.2f} spent",
            f"now: {w['part']} ({t(w['part_start'])} to {t(w['part_end'])}): ${w['part_usd'] + w['taken_usd']:.2f}, "
            f"${w['spent_part']:.2f} spent, ${w['left']:.2f} left" + (" (a snapshot was taken late)" if w.get("late") else "")] \
        + ([f"this account's share of it, {w['share'] * 100:g}%: ${w['own_usd']:.2f}, ${w['own_spent']:.2f} spent"]
           if w.get("own_usd") is not None else [])


WHY_HELD = {"part": "this half day's money was spent", "past_part": "an earlier half day's money was spent",
            "week": "the key's week (or its wallet) was spent", "cap": "this installation spent its share of the half day",
            "share": "the share of today's allowance since your last action was spent", "daily": "today's limit was spent"}


def held_line(rep: dict | None) -> str | None:
    """The hold in force, if any, in one line: the setting (`hold = false`) says nothing of it, since a hold set by
    the money, a key's or this installation's, is kept until it is answered, across a restart and a new key."""
    h = (rep or {}).get("held")
    if not h:
        return None
    reason = str(h.get("reason") or "?")
    since = time.strftime("%a %H:%M UTC", time.gmtime(h["at"])) if isinstance(h.get("at"), (int, float)) else "?"
    w = (rep or {}).get("weekly") or {}
    left = (f"; this half day has ${w['left']:.2f} left now" if reason in ("part", "past_part") and (w.get("left") or 0) > 0
            else "")
    return (f"held since {since}: {WHY_HELD.get(reason, reason)}{left}. Every agent call waits until it is answered: "
            "Continue on the page, or ./stevinctl spending continue")


def local_host(host) -> str:
    """The address on which this computer reaches its own workspace server: `[server] host` may be one address or a
    list (a hosted account's is loopback and its tunnel); loopback whenever the server listens there or everywhere."""
    hosts = [str(h) for h in (host if isinstance(host, list) else [host or "127.0.0.1"])] or ["127.0.0.1"]
    if any(h in ("127.0.0.1", "localhost", "0.0.0.0", "::", "") for h in hosts):
        return "127.0.0.1"
    return f"[{hosts[0]}]" if ":" in hosts[0] else hosts[0]


def answer_continue(root: Path = ROOT) -> str:
    """`./stevinctl spending continue`: the page's Continue, through the workspace server (which also counts it as an
    action and tells the open pages); the proxy's own release when the server is not running."""
    import urllib.request
    from server.config import load_config
    cfg = load_config(root)
    srv = cfg.get("server") or {}
    try:
        req = urllib.request.Request(f"http://{local_host(srv.get('host'))}:{srv.get('port', 8765)}/api/hold",
                                     data=b'{"choice": "continue"}', headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status == 200:
                return "continued: the hold is lifted"
    except Exception:  # noqa: BLE001
        pass
    p = Proxy(cfg.get("proxy") or {}, root)
    try:
        req = urllib.request.Request(f"{p.url}/api/apps/{p.app}/release", data=b"{}", method="POST",
                                     headers={"Authorization": f"Bearer {p.token_path.read_text().strip()}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            if r.status == 200:
                return "continued at the proxy (the workspace is not running): the hold is lifted"
    except Exception:  # noqa: BLE001
        pass
    return "neither the workspace nor the proxy answered: nothing was lifted"


def main(argv: list[str] | None = None) -> int:
    """./stevinctl spending [show] · daily [<dollars>] · hold <percent>|off|on · markers <day hour> <split hour> · continue
    `daily` alone prints today's limit in dollars and nothing else, for ./stevinctl to send to the proxy."""
    import sys
    a = list(sys.argv[1:] if argv is None else argv) or ["show"]
    if a == ["daily"]:
        print(load()["daily_usd"])
        return 0
    change: dict | None = None
    if a == ["continue"]:
        said = answer_continue()
        print(said)
        if said.startswith("neither"):
            return 1
        a = ["show"]
    if len(a) == 2 and a[0] == "daily":
        change = {"daily_usd": float(a[1])} if a[1].replace(".", "", 1).isdigit() else {}
    elif len(a) == 2 and a[0] == "plan-early":
        change = {"plan_early": True} if a[1] == "on" else {"plan_early": False} if a[1] == "off" else {}
    elif len(a) == 2 and a[0] == "hold":
        change = {"hold": False} if a[1] == "off" else {"hold": True} if a[1] == "on" else \
            ({"hold": True, "hold_percent": float(a[1])} if a[1].replace(".", "", 1).isdigit() else {})
    elif len(a) == 3 and a[0] == "markers":
        change = {"day_marker_utc": int(a[1]), "split_marker_utc": int(a[2])} if a[1].isdigit() and a[2].isdigit() else {}
    elif a != ["show"]:
        change = {}
    if change is not None:
        why = valid_change(change)
        if why:
            print(f"usage: ./stevinctl spending [show] | daily <dollars> | hold <percent>|on|off | markers <day> <split> | plan-early on|off | continue  ({why})")
            return 2
        save(change, who="./stevinctl spending " + " ".join(a))
        print("written; the proxy reads it at its next call (./stevinctl proxy start sends the limit at once)")
    s = load()
    rep = proxy_report()
    if rep and rep.get("mode") == "weekly":
        print(f"spending ({spending_path()}): the key's weekly limit, by day (from {s['day_marker_utc']:02d}:00 UTC) and half day "
              f"(split at {s['split_marker_utc']:02d}:00 UTC); "
              + (f"all agent work held at {s['hold_percent']:g}% of today's allowance spent since your last action" if s["hold"] else "no hold at a share"))
        for line in describe(rep):
            print("  " + line)
    else:
        print(f"spending ({spending_path()}): ${s['daily_usd']:.2f} a day over all agents; "
              + (f"all agent work held at {s['hold_percent']:g}% of it spent since your last action" if s["hold"] else "no hold at a share")
              + ("" if rep else " (the proxy is not answering)") + (f"; the key could not be read: {rep['key_error']}" if rep and rep.get("key_error") else ""))
    print("  a row's plan " + ("starts beside its search once the first context fails (plan_early)" if s["plan_early"]
                               else "starts after its search has failed (plan_early = false)"))
    held = held_line(rep)
    if held:
        print("  " + held)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
