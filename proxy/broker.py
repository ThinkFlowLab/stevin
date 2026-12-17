#!/usr/bin/env python3
"""
stevin-broker — credential broker with per-application token metering.

Replaces the nginx broker (`../proxy/default.conf.template`). It keeps every
property that one had:

  * the real upstream key lives only in this container's environment; clients
    send an application token that is worth nothing upstream,
  * the upstreams fixed at start (proxy/upstreams.py: one default, others named by a
    model id's prefix), each with its own key,
  * anything outside a registered application's /v1/ path is refused,

and adds the two the nginx version structurally could not provide: it reads
response bodies, so it can *count* tokens per application, and it refuses new
requests for an application that is over budget.

Why nginx could not: counting means parsing the response, and streamed
completions arrive as SSE, which `proxy_buffering off` exists precisely to pass
through untouched.

Routing — the application is the first path segment:

    POST http://broker:8080/imo-bench/v1/chat/completions   -> upstream /v1/chat/completions
    POST http://broker:8080/chat/v1/chat/completions        -> same upstream, separate meter

Two listeners, deliberately separate:

    8080  the proxy. Reachable by agents. Requires an application token.
    8081  the dashboard and admin API. Requires the admin token, and refuses
          any source inside the confined agent network outright — an agent that
          could raise its own budget is not metered, it is on the honour system.

Streaming: OpenAI-compatible endpoints emit a usage record for a streamed
response only when the request carries stream_options.include_usage. The broker
sets that itself when the client did not, and then strips the resulting
usage-only chunk back out before the client sees it, so metering never changes
what the caller receives.

Stdlib only, on purpose: this container sits in the credential path, and its
dependency list is the part of it nobody re-reads.
"""

import http.client
import ipaddress
import json
import os
import re
import secrets
import ssl
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))

# --- configuration ------------------------------------------------------------

try:                                    # run as proxy/broker.py, or imported as proxy.broker by the tests
    import upstreams as _ups
except ImportError:
    from proxy import upstreams as _ups
STATE_PATH = os.environ.get("STATE_PATH", "/state/broker-state.json")
PROXY_PORT = int(os.environ.get("PROXY_PORT", "8080"))
ADMIN_PORT = int(os.environ.get("ADMIN_PORT", "8081"))
ADMIN_TOKEN_GIVEN = bool(os.environ.get("ADMIN_TOKEN"))
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "") or secrets.token_urlsafe(18)
UPSTREAM_TIMEOUT = float(os.environ.get("UPSTREAM_TIMEOUT", "600"))
CROWD_WAIT_S = 120.0                # the longest a call waits for those ahead of it near the day's limit
EVENT_LIMIT = int(os.environ.get("EVENT_LIMIT", "200"))
# Stevin: both listeners stay on loopback (no container in front of them).
BIND = os.environ.get("BIND", "127.0.0.1")
# Stevin (invariant 6): everything this proxy forwards leaves the author's machines, so a call goes
# only for a component the author consented to (config/consent.toml, written by the gear's panel; server/consent.py is
# the workspace's side). Read again whenever the file changes: a withdrawal holds from the next request. A missing or
# unreadable file consents to nothing.
CONSENT_PATH = os.environ.get("CONSENT_FILE", os.path.join(HERE, "..", "config", "consent.toml"))


class Consent:
    def __init__(self, path):
        self.path, self.mtime, self.consent = path, None, {}

    def allows(self, component):
        import tomllib
        try:
            m = os.stat(self.path).st_mtime_ns
        except OSError:
            m = None
        if m != self.mtime:
            try:
                with open(self.path, "rb") as fh:
                    self.consent = tomllib.load(fh).get("consent") or {}
            except (OSError, ValueError):
                self.consent = {}
            self.mtime = m
        return self.consent.get(component) is True and component not in zone_locked()


# A restricted zone: its lock (server/consent.zone, which this stdlib-only file
# does not import) holds here too, so that a consent file edited by hand sends nothing outside; and an upstream on a
# machine the author controls (`controlled = true` in its [upstream.<name>]: the zone's own model, a self-hosted vLLM)
# is no call outside at all, so no consent is asked for a call routed to it, as for every endpoint inside (invariant 6).
SYSTEM_ZONE = "/etc/stevin-zone.toml"
ZONE_PATH = os.environ.get("STEVIN_ZONE") or SYSTEM_ZONE
EVERY = frozenset({"models", "speech", "mathlib_search", "literature", "web_research", "experiments", "kernel", "updates", "telemetry"})   # server/consent.COMPONENTS
RENAMED = {"web": "web_research"}         # server/consent.RENAMED: a zone file's older name of a component


def _locked(path):
    """As server/consent._zone: nothing when the file is known not to be there; every component when it cannot be read or
    is anything but a [zone] with a non-empty list of known components."""
    import tomllib
    try:
        os.stat(path)
    except FileNotFoundError:
        return frozenset()
    except OSError:
        return EVERY
    try:
        with open(path, "rb") as fh:
            z = tomllib.load(fh).get("zone")
        off = z.get("locked_off") if isinstance(z, dict) else None
        off = [RENAMED.get(c, c) for c in off] if isinstance(off, list) else None
        if not off or any(c not in EVERY for c in off):
            return EVERY
        return frozenset(off)
    except (OSError, ValueError, TypeError, AttributeError):
        return EVERY


def zone_locked():
    """The components the zone's lock keeps off: the machine's lock whatever STEVIN_ZONE says, and that file's beside it."""
    return _locked(SYSTEM_ZONE) | (_locked(ZONE_PATH) if ZONE_PATH != SYSTEM_ZONE else frozenset())


CONSENT = Consent(CONSENT_PATH)

# Stevin (R-50, R-108): one daily limit over all agents, and a hold on spending the
# mathematician has not seen. Every action of theirs is a checkpoint (the workspace server calls `checkpoint`); when
# the agents together have spent `hold_percent` of the daily limit since the last one, every call is answered 423 until
# the mathematician says continue (`release`) or cancels. The daily limit reached holds the same way. Settings in
# config/spending.toml (server/spending.py writes it), read again when the file changes; without it: the budget the
# admin API set, the hold on at 10%.
SPENDING_PATH = os.environ.get("SPENDING_FILE", os.path.join(HERE, "..", "config", "spending.toml"))


class Spending:
    def __init__(self, path):
        self.path, self.mtime, self.values = path, None, {}

    def get(self):
        import tomllib
        try:
            m = os.stat(self.path).st_mtime_ns
        except OSError:
            m = None
        if m != self.mtime:
            try:
                with open(self.path, "rb") as fh:
                    self.values = tomllib.load(fh).get("spending") or {}
            except (OSError, ValueError):
                self.values = {}
            self.mtime = m
        v = self.values
        daily = v.get("daily_usd")
        pct = v.get("hold_percent", 10)
        dm, sm = v.get("day_marker_utc", 5), v.get("split_marker_utc", 12)
        if _budget.valid_markers(dm, sm):
            dm, sm = _budget.DAY_MARKER, _budget.SPLIT_MARKER
        return {"daily_usd": float(daily) if isinstance(daily, (int, float)) and daily > 0 else None,
                "hold": v.get("hold", True) is not False,
                "hold_percent": float(pct) if isinstance(pct, (int, float)) and 0 < pct <= 100 else 10.0,
                "day_marker": dm, "split_marker": sm}


SPENDING = Spending(SPENDING_PATH)


def asks_web(body):
    """Does a call ask for OpenRouter's web search (a `web` plugin, or a model id ending in `:online`)? It needs the web
    check-mark as well as the models'."""
    try:
        obj = json.loads(body or b"{}")
    except ValueError:
        return False
    return isinstance(obj, dict) and _ups.asks_web(obj)


def component_of(rest):
    """Which check-mark a call needs: speech for /v1/audio/..., the agents' models for everything else."""
    return "speech" if rest.startswith("v1/audio/") else "models"
# Daily window for the dollar ceiling: counters roll over at local midnight (budgets.toml [daily]).
DAILY = os.environ.get("DAILY", "1") not in ("0", "false", "no")
# How a client outside this container should address the proxy. Display only —
# the dashboard prints it next to each application so the URI is copy-pastable.
PROXY_PUBLIC = os.environ.get("PROXY_PUBLIC", "").rstrip("/")

# Sources that may never reach the admin listener even with a token: the agent
# networks. Comma-separated CIDRs; the launcher fills this from `docker network
# inspect`.
CONFINED_CIDRS = [
    ipaddress.ip_network(c.strip())
    for c in os.environ.get("CONFINED_CIDRS", "").split(",")
    if c.strip()
]

APP_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
}
# BaseHTTPRequestHandler emits its own Server and Date. Forwarding the
# upstream's as well would put each header on the wire twice.
DROP_FROM_UPSTREAM = HOP_BY_HOP | {"server", "date"}

# Every upstream (proxy/upstreams.py): from UPSTREAMS_FILE, written by ./stevinctl from [upstream.*], or the one that
# UPSTREAM and API_TOKEN name. Without UPSTREAMS_FILE the one upstream is taken to be OpenRouter-shaped unless
# UPSTREAM_KIND says otherwise: that is how this broker was always run on its own.
if not os.environ.get("UPSTREAMS_FILE"):
    os.environ.setdefault("UPSTREAM_KIND", "openrouter")
try:
    UPS = _ups.load()
except (OSError, ValueError) as _e:
    sys.exit(f"broker: {_e}")
if not UPS.default.token and not os.environ.get("UPSTREAMS_FILE"):
    sys.exit("broker: API_TOKEN is required")
# the default upstream: the weekly key budget reads its key (OpenRouter's /api/v1/key)
UPSTREAM_HOST, UPSTREAM_PORT, UPSTREAM_TLS, UPSTREAM_PREFIX = UPS.default.host, UPS.default.port, UPS.default.tls, UPS.default.prefix
API_TOKEN = UPS.default.token


def connect(up, timeout):
    if up.tls:
        return http.client.HTTPSConnection(up.host, up.port, timeout=timeout, context=ssl.create_default_context())
    return http.client.HTTPConnection(up.host, up.port, timeout=timeout)
if not PROXY_PUBLIC:
    PROXY_PUBLIC = f"http://stevin-llm-broker:{PROXY_PORT}"


# --- the key's weekly budget (Stevin, R-210) ---------------------------------------------------------------------
# A key with a weekly limit at OpenRouter (reset Monday 00:00 UTC) is spread over the working week by proxy/budget.py: a
# fifth of what is left to each day from Monday to Thursday, the rest to Friday, each day halved at the split marker. The
# limit, the week's spending and the wallet's balance are read from OpenRouter (GET /api/v1/key and /api/v1/credits,
# free) every KEY_POLL_S, so every installation on one key sees what all of them spent. A key without a weekly limit, or
# none read yet, leaves the daily limit of config/spending.toml as it was.
#
# Several accounts on one key draw on one part. PART_SHARE (0 < x <= 1, the registry's `part_share` of the account, passed
# by ./stevinctl) caps what this installation's own calls may spend in a part at that share of the part's allowance: at
# it, this installation is held (`cap`, no continue) until the part ends. The shares of the accounts on a key may add up
# to more than 1. Without it, nothing is capped.
try:
    from proxy import budget as _budget
except ImportError:                     # run as `python3 proxy/broker.py`: this file's directory is on the path
    import budget as _budget

KEY_POLL_S = float(os.environ.get("KEY_POLL_S", "60"))
PART_SHARE = (lambda v: v if 0 < v <= 1 else None)(float(os.environ.get("PART_SHARE") or 0))
KEY_LAG_S = 120.0                       # OpenRouter's figures may lag a call: this proxy's own spending of that long is added
NOW = time.time                         # the clock of the weekly budget, replaced in tests


class KeyBudget:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.reading = None             # {limit, limit_reset, limit_remaining, usage_weekly, resets_at, wallet, t}
        self.snapshots = {}             # a boundary's epoch (str) -> the key's usage_weekly when it was crossed
        self.taken = {}                 # a part's start (str) -> dollars taken from the rest of the week for it
        self.local = []                 # (t, cost) of this proxy's calls in the last minutes
        self.own = {}                   # a part's start (str) -> what this proxy's own calls spent in it
        self.error = None
        try:
            with open(path) as fh:
                raw = json.load(fh)
            self.reading, self.snapshots, self.taken = raw.get("reading"), raw.get("snapshots") or {}, raw.get("taken") or {}
            self.own = raw.get("own") or {}
        except (OSError, ValueError):
            pass

    def _save(self):
        tmp = self.path + ".tmp"
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(tmp, "w") as fh:
            json.dump({"reading": self.reading, "snapshots": self.snapshots, "taken": self.taken, "own": self.own}, fh, indent=1)
        os.replace(tmp, self.path)

    @staticmethod
    def _get(path):
        conn = (http.client.HTTPSConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=15, context=ssl.create_default_context())
                if UPSTREAM_TLS else http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=15))
        try:
            conn.request("GET", f"{UPSTREAM_PREFIX}{path}", headers={"Authorization": "Bearer " + API_TOKEN, "Host": UPSTREAM_HOST})
            r = conn.getresponse()
            body = r.read()
            if r.status != 200:
                raise OSError(f"HTTP {r.status}")
            return json.loads(body).get("data") or {}
        finally:
            conn.close()

    def read(self, settings):
        """Ask OpenRouter for the key and the wallet; the first reading past a boundary is its snapshot."""
        try:
            k, c = self._get("/v1/key"), self._get("/v1/credits")
        except (OSError, ValueError, http.client.HTTPException) as e:
            with self.lock:
                self.error = f"{type(e).__name__}: {e}"[:200]
            return False
        now = NOW()
        r = {"limit": k.get("limit"), "limit_reset": k.get("limit_reset"), "limit_remaining": k.get("limit_remaining"),
             "usage_weekly": float(k.get("usage_weekly") or 0.0), "resets_at": (k.get("effective_budget") or {}).get("resets_at"),
             "wallet": (float(c["total_credits"]) - float(c["total_usage"])) if "total_credits" in c and "total_usage" in c else None,
             "t": now}
        with self.lock:
            self.reading, self.error = r, None
            if self.weekly():
                p = _budget.part_at(now, settings["day_marker"], settings["split_marker"])
                week = _budget.week_start(now)
                for t in (p["day_start"], p["start"]):
                    if str(t) not in self.snapshots and t != week:
                        self.snapshots[str(t)] = r["usage_weekly"]
                        if now - t > 3 * KEY_POLL_S:
                            say(f"broker: the snapshot of {time.strftime('%a %H:%M UTC', time.gmtime(t))} was taken late, "
                                  f"{int((now - t) // 60)} min after it: what was spent before it is not counted", flush=True)
                self.snapshots = {s: v for s, v in self.snapshots.items() if int(s) >= week}
                self.taken = {s: v for s, v in self.taken.items() if int(s) >= week}
                self.own = {s: v for s, v in self.own.items() if int(s) >= week}
            self.local = [x for x in self.local if x[0] >= now - 600]
            self._save()
        return True

    def weekly(self):
        r = self.reading
        return bool(r) and r.get("limit_reset") == "weekly" and isinstance(r.get("limit"), (int, float))

    def spent(self, cost):
        """This proxy's own call, counted at once: OpenRouter's figures come later; and in its part, for the cap."""
        if cost:
            with self.lock:
                now = NOW()
                self.local.append((now, float(cost)))
                if PART_SHARE is not None:
                    s = SPENDING.get()
                    k = str(_budget.part_at(now, s["day_marker"], s["split_marker"])["start"])
                    self.own[k] = round(float(self.own.get(k, 0.0)) + float(cost), 6)
                    self._save()

    def take(self, part_start, usd):
        with self.lock:
            k = str(int(part_start))
            self.taken[k] = round(float(self.taken.get(k, 0.0)) + max(0.0, float(usd)), 6)
            self._save()

    def status(self, settings):
        """The week, the day and the part as they stand, or None when the key has no weekly limit (or none was read)."""
        with self.lock:
            if not self.weekly():
                return None
            r, now = self.reading, NOW()
            week = _budget.week_start(now)
            fresh = r["t"] >= week
            since = r["t"] - KEY_LAG_S if fresh else week
            local = sum(c for t, c in self.local if t >= since)
            usage = (r["usage_weekly"] if fresh else 0.0) + local
            p = _budget.part_at(now, settings["day_marker"], settings["split_marker"])
            a = _budget.allowance(now, float(r["limit"]), usage, self.snapshots, day_marker=settings["day_marker"],
                                  split_marker=settings["split_marker"], taken=float(self.taken.get(str(p["start"]), 0.0)))
            wallet = r["wallet"] - sum(c for t, c in self.local if t >= r["t"] - KEY_LAG_S) if r.get("wallet") is not None else None
            key_left = max(0.0, float(r["limit"]) - usage)
            a.update(limit=float(r["limit"]), week_spent=round(usage, 6), key_left=round(key_left, 6),
                     wallet=round(wallet, 6) if wallet is not None else None, read_at=r["t"], read_error=self.error,
                     day_marker=settings["day_marker"], split_marker=settings["split_marker"])
            if wallet is not None:
                a["left"] = round(max(0.0, min(a["left"], wallet)), 6)
            if PART_SHARE is not None:      # this installation's share of the part (several accounts on one key)
                own_usd, own_spent = PART_SHARE * a["part_usd"], float(self.own.get(str(p["start"]), 0.0))
                a.update(share=PART_SHARE, own_usd=round(own_usd, 6), own_spent=round(own_spent, 6))
                a["left"] = round(max(0.0, min(a["left"], own_usd - own_spent)), 6)
            return a


KEY = KeyBudget(os.path.splitext(STATE_PATH)[0] + "-key.json")


def poll_key():
    while True:
        KEY.read(SPENDING.get())
        time.sleep(KEY_POLL_S)


# --- state --------------------------------------------------------------------

def _period_start():
    """Local midnight of today, as an epoch; the daily window of the dollar ceiling."""
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def _roll_if_new_day(app):
    """Zero the day's counters when the local day has changed since the app's period started. Not the count since the
    mathematician last acted, and not a hold: only the mathematician's continue lifts one, or a search held in the
    evening would go on unattended from midnight. A daily hold carried over says so, `past_daily`: there is no limit
    to raise."""
    if not DAILY:
        return
    ps = app.get("period_start") or 0
    now_start = _period_start()
    if ps < now_start:
        u = app.setdefault("used", {})
        u.update(input=0, output=0, total=0, cached=0, requests=0, errors=0, unmetered=0, blocked=0, cost=0.0)
        if (app.get("hold") or {}).get("reason") == "daily":
            app["hold"] = {**app["hold"], "reason": "past_daily"}
        app["period_start"] = now_start


def _new_app(name, budget_tokens=0):
    return {
        "name": name,
        "token": "app-" + secrets.token_urlsafe(24),
        "budget_tokens": int(budget_tokens),
        # Stevin: a dollar ceiling per daily window, from the upstream's own cost figure
        # (OpenRouter returns usage.cost); 0 means no dollar ceiling.
        "budget_usd": 0.0,
        "period_start": _period_start(),
        "enabled": True,
        "created": time.time(),
        "used": {
            "input": 0, "output": 0, "total": 0, "cached": 0,
            "requests": 0, "errors": 0, "unmetered": 0, "blocked": 0, "cost": 0.0,
        },
        "last_seen": None,
        # Display only. Left at 0 unless you enter your own rates — the broker
        # does not ship guessed prices.
        "price_in_per_m": 0.0,
        "price_out_per_m": 0.0,
    }


class State:
    """The meter. One lock, atomic writes, no database."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.apps = {}
        self.events = []
        # Requests currently open. A streamed reply reports its usage only in
        # its final chunk, so without this the meter shows nothing at all while
        # a long one is running — the dashboard looks idle at exactly the moment
        # it is being asked whether anything is happening.
        self.inflight = {}
        # A model service that answered that the account has no credit: {service: {said, site, since}}, until it next
        # answers a call (the status strip says it, doc/spec/6-runtime/jobs-waits-and-failures.md)
        self.no_credit = {}
        self._next_rid = 0
        self.version = 0          # bumped on every change, for the live feed
        self.cond = threading.Condition(self.lock)
        self._load()

    def _load(self):
        try:
            with open(self.path) as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return
        for name, app in (raw.get("apps") or {}).items():
            base = _new_app(name)
            base.update(app)
            base["used"] = {**_new_app(name)["used"], **(app.get("used") or {})}
            self.apps[name] = base
        self.events = raw.get("events") or []

    def _save_locked(self):
        tmp = self.path + ".tmp"
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(tmp, "w") as fh:
            json.dump({"apps": self.apps, "events": self.events[-EVENT_LIMIT:]}, fh, indent=1)
        os.replace(tmp, self.path)

    def touch(self):
        """Mark changed and wake the dashboards. Caller holds the lock."""
        self.version += 1
        self.cond.notify_all()

    def snapshot(self):
        with self.lock:
            return {
                "version": self.version,
                "upstream": f"{UPS.default.url}",
                "proxy_public": PROXY_PUBLIC,
                "apps": json.loads(json.dumps(self.apps)),
                "inflight": sorted(self.inflight.values(), key=lambda r: r["started"]),
                "noCredit": json.loads(json.dumps(self.no_credit)),
                "events": self.events[-60:][::-1],
                "server_time": time.time(),
            }

    def credit(self, service, said=None, site=""):
        """A model service's answer about the account's credit: `said`, its words, when it has none; None when it
        answered a call, which ends it."""
        with self.lock:
            if said is None:
                if self.no_credit.pop(service, None) is not None:
                    self.touch()
                return
            was = self.no_credit.get(service) or {}
            self.no_credit[service] = {"said": said[:300], "site": site, "since": was.get("since") or time.time()}
            self.touch()

    def open_request(self, app, path, stream):
        with self.lock:
            self._next_rid += 1
            rid = self._next_rid
            self.inflight[rid] = {"id": rid, "app": app, "path": path,
                                  "started": time.time(), "chunks": 0,
                                  "stream": bool(stream)}
            self.touch()
            return rid

    def bump(self, rid, n=1):
        """Chunk counter for a stream in flight. Deliberately does NOT bump the
        version — thousands of chunks a minute would be a firehose. The live
        feed polls faster instead while anything is open."""
        with self.lock:
            r = self.inflight.get(rid)
            if r:
                r["chunks"] += n

    def close_request(self, rid):
        with self.lock:
            self.inflight.pop(rid, None)
            self.touch()

    def upgrade(self):
        """Fill the fields this fork added for app records saved by the original broker."""
        with self.lock:
            for app in self.apps.values():
                app.setdefault("budget_usd", 0.0)
                app.setdefault("period_start", _period_start())
                app.setdefault("used", {}).setdefault("cost", 0.0)
                app["used"].setdefault("since_checkpoint", 0.0)
                app.setdefault("hold", None)

    def add_app(self, name, budget=0):
        with self.lock:
            if name in self.apps:
                return None
            self.apps[name] = _new_app(name, budget)
            self._save_locked()
            self.touch()
            return self.apps[name]

    def crowded(self, name):
        """Whether the calls in flight, at this application's mean cost a call, may reach the day's limit: the limit
        is checked before a call and spent after it, so N calls at once could each take what is left."""
        with self.lock:
            app = self.apps.get(name) or {}
            usd = float(app.get("budget_usd") or 0)
            u = app.get("used") or {}
            n = sum(1 for r in self.inflight.values() if r["app"] == name)
            mean = float(u.get("cost", 0.0)) / max(1, int(u.get("requests", 0)))
            kb = KEY.status(SPENDING.get())
            if kb is not None:                  # the weekly budget: what is left in this part
                return n > 0 and n * mean >= kb["left"]
            return usd > 0 and n > 0 and float(u.get("cost", 0.0)) + n * mean >= usd

    def wait_uncrowded(self, name, *, clock=time.monotonic, sleep=time.sleep, wall=CROWD_WAIT_S):
        """Hold this call until the ones in flight have been counted. A wait and not a 402: a 402 ends the agents' session, and
        the calls ahead may leave money for this one. Then the ordinary check decides."""
        end = clock() + wall
        while self.crowded(name) and clock() < end:
            sleep(0.2)

    def over_budget(self, app):
        with self.lock:
            _roll_if_new_day(app)
        b = app.get("budget_tokens") or 0
        usd = float(app.get("budget_usd") or 0)
        u = app["used"]
        if b > 0 and u["total"] >= b:
            return f"{b} tokens"
        if usd > 0 and float(u.get("cost", 0.0)) >= usd and not KEY.weekly():   # the weekly budget holds instead (423)
            return f"${usd:.2f} today"
        return False

    def record(self, name, usage, *, error=False, unmetered=False, blocked=False, path=""):
        with self.lock:
            app = self.apps.get(name)
            if not app:
                return
            _roll_if_new_day(app)
            u = app["used"]
            u.setdefault("cost", 0.0)
            u["cost"] += float(usage.get("cost", 0.0)) if usage else 0.0
            KEY.spent(float(usage.get("cost", 0.0)) if usage else 0.0)
            u["since_checkpoint"] = float(u.get("since_checkpoint", 0.0)) + (float(usage.get("cost", 0.0)) if usage else 0.0)
            u["requests"] += 1
            if error:
                u["errors"] += 1
            if blocked:
                u["blocked"] += 1
            if unmetered:
                u["unmetered"] += 1
            i = int(usage.get("input", 0)) if usage else 0
            o = int(usage.get("output", 0)) if usage else 0
            u["input"] += i
            u["output"] += o
            u["total"] += int(usage.get("total", i + o)) if usage else 0
            u["cached"] += int(usage.get("cached", 0)) if usage else 0
            u["cache_write"] = u.get("cache_write", 0) + (int(usage.get("cache_write", 0)) if usage else 0)
            app["last_seen"] = time.time()
            self.events.append({
                "t": time.time(), "app": name, "path": path,
                "in": i, "out": o, "error": error,
                "unmetered": unmetered, "blocked": blocked,
            })
            del self.events[:-EVENT_LIMIT]
            self._save_locked()
            self.touch()

    # --- the hold (Stevin) ---
    def daily_of(self, app, settings):
        """The daily limit in force: config/spending.toml's, else the budget the admin API set; 0 = none."""
        return settings["daily_usd"] if settings["daily_usd"] else float(app.get("budget_usd") or 0)

    def hold_check(self, name, settings):
        """The hold in force for this application, set here when a line is crossed; None when calls may go."""
        with self.lock:
            app = self.apps.get(name)
            if not app:
                return None
            _roll_if_new_day(app)
            if settings["daily_usd"] and float(app.get("budget_usd") or 0) != settings["daily_usd"]:
                app["budget_usd"] = settings["daily_usd"]           # one limit: the file's, shown by the admin API too
            kb = KEY.status(settings)
            if kb is not None:
                return self._hold_weekly(app, kb, settings)
            if app.get("hold"):
                return app["hold"]
            u, daily = app["used"], self.daily_of(app, settings)
            spent, since = float(u.get("cost", 0.0)), float(u.get("since_checkpoint", 0.0))
            reason = None
            if daily > 0 and spent >= daily:
                reason = "daily"
            elif settings["hold"] and daily > 0 and since >= settings["hold_percent"] / 100 * daily:
                reason = "share"
            if reason:
                app["hold"] = {"reason": reason, "at": time.time(), "since_checkpoint": round(since, 6), "spent_today": round(spent, 6)}
                self._save_locked()
                self.touch()
            return app.get("hold")

    def _hold_weekly(self, app, kb, settings):
        """The weekly budget's holds: `part` when this part's money is spent, `week` when the key's or the
        wallet's is, `cap` when this installation has spent its share of the part (PART_SHARE), `share` at the share of
        today's allowance since the last action. A part, week or cap hold whose part has passed becomes `past_part`: only
        continue lifts a hold. Caller holds the lock."""
        h = app.get("hold")
        if h:
            if h.get("reason") in ("part", "week", "cap") and h.get("part_start") != kb["part_start"]:
                app["hold"] = {**h, "reason": "past_part"}
                self._save_locked()
                self.touch()
            return app["hold"]
        since = float(app["used"].get("since_checkpoint", 0.0))
        reason = None
        if kb["key_left"] <= 0 or (kb["wallet"] is not None and kb["wallet"] <= 0):
            reason = "week"
        elif "own_usd" in kb and kb["own_spent"] >= kb["own_usd"]:
            reason = "cap"
        elif kb["left"] <= 0:
            reason = "part"
        elif settings["hold"] and since >= settings["hold_percent"] / 100 * kb["day_usd"]:
            reason = "share"
        if reason:
            app["hold"] = {"reason": reason, "at": time.time(), "since_checkpoint": round(since, 6),
                           "spent_today": kb["spent_day"], "part_start": kb["part_start"]}
            self._save_locked()
            self.touch()
        return app.get("hold")

    def checkpoint(self, name):
        """The mathematician acted: the count since then starts at zero. A hold is not lifted by it, only by `release`."""
        with self.lock:
            app = self.apps.get(name)
            if not app or app.get("hold"):
                return app
            app["used"]["since_checkpoint"] = 0.0
            self._save_locked()
            self.touch()
            return app

    def release(self, name):
        """Continue: the hold is lifted and the count starts at zero (the answer is itself a checkpoint)."""
        with self.lock:
            app = self.apps.get(name)
            if not app:
                return None
            app["hold"] = None
            app["used"]["since_checkpoint"] = 0.0
            self._save_locked()
            self.touch()
            return app

    def hold_for(self, name, reason):
        """Stevin: a hold the workspace asks for (the storage budget); lifted by `release` like any."""
        with self.lock:
            app = self.apps.get(name)
            if not app:
                return None
            if not app.get("hold"):
                u = app["used"]
                app["hold"] = {"reason": str(reason)[:40], "at": time.time(), "since_checkpoint": round(float(u.get("since_checkpoint", 0.0)), 6),
                               "spent_today": round(float(u.get("cost", 0.0)), 6)}
                self._save_locked()
                self.touch()
            return app

    def hold_report(self, name, settings):
        h = self.hold_check(name, settings)
        kb = KEY.status(settings)
        if kb is not None:
            with self.lock:
                u = (self.apps.get(name) or {}).get("used") or {}
                since = float(u.get("since_checkpoint", 0.0))
                line = settings["hold_percent"] / 100 * kb["day_usd"] if settings["hold"] else None
                # daily_usd, spent_today and left_today keep their meaning for the agents and the page: today's allowance,
                # what today spent, what may be spent now (this part's left)
                return {"held": h, "mode": "weekly", "weekly": kb, "daily_usd": kb["day_usd"], "spent_today": kb["spent_day"],
                        "since_checkpoint": round(since, 6), "hold": settings["hold"], "hold_percent": settings["hold_percent"],
                        "left_today": kb["left"],
                        "left_before_hold": round(max(0.0, line - since), 6) if line is not None else None}
        with self.lock:
            app = self.apps.get(name) or {}
            u = app.get("used") or {}
            daily = self.daily_of(app, settings) if app else 0.0
            spent, since = float(u.get("cost", 0.0)), float(u.get("since_checkpoint", 0.0))
            line = settings["hold_percent"] / 100 * daily if settings["hold"] and daily > 0 else None
            return {"held": h, "daily_usd": daily, "spent_today": round(spent, 6), "since_checkpoint": round(since, 6),
                    "hold": settings["hold"], "hold_percent": settings["hold_percent"],
                    "left_today": round(max(0.0, daily - spent), 6) if daily > 0 else None,
                    "left_before_hold": round(max(0.0, line - since), 6) if line is not None else None, "mode": "daily",
                    "key_error": KEY.error}

    def mutate(self, name, fn):
        with self.lock:
            app = self.apps.get(name)
            if not app:
                return None
            fn(app)
            self._save_locked()
            self.touch()
            return app

    def delete(self, name):
        with self.lock:
            gone = self.apps.pop(name, None)
            if gone:
                self._save_locked()
                self.touch()
            return gone


STATE = State(STATE_PATH)


# --- usage extraction ---------------------------------------------------------

_PRICES = {}                    # upstream name -> {model: (input, output)} per token, from its catalogue
_CATALOGUE = {}                 # upstream name -> (monotonic time read, [entries])
CATALOGUE_S = 3600.0
_PRICES_LOCK = threading.Lock()


def catalogue(up):
    """Stevin: the upstream's /v1/models entries, read at most once an hour; [] when it does not answer."""
    with _PRICES_LOCK:
        hit = _CATALOGUE.get(up.name)
        if hit and time.monotonic() - hit[0] < CATALOGUE_S:
            return hit[1]
    entries = []
    try:
        conn = connect(up, 20)
        # Anthropic's list comes in pages of 20 unless a limit is asked for
        query = "?limit=1000" if up.kind == "anthropic" else ""
        conn.request("GET", f"{up.prefix}/v1/models{query}", headers={**_ups.list_headers(up.kind, up.token), "Host": up.host})
        r = conn.getresponse()
        data = json.loads(r.read() or b"{}") if r.status == 200 else {}
        entries = [m for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
    except Exception:  # noqa: BLE001
        entries = []
    with _PRICES_LOCK:
        if entries or up.name not in _CATALOGUE:
            _CATALOGUE[up.name] = (time.monotonic(), entries)
        return _CATALOGUE[up.name][1]


def model_prices(up=None):
    """Stevin: an upstream's catalogue prices per token, {model: (input, output)}, fetched once, for a reply that
    reports tokens and a cost of 0. {} if the catalogue cannot be read or lists no prices."""
    up = up or UPS.default
    with _PRICES_LOCK:
        if _PRICES.get(up.name):
            return _PRICES[up.name]
    prices = {}
    for m in catalogue(up):
        p = m.get("pricing") or {}
        if p.get("prompt") in (None, "") and p.get("completion") in (None, ""):
            continue
        try:
            prices[m["id"]] = (float(p.get("prompt") or 0), float(p.get("completion") or 0))
        except (KeyError, TypeError, ValueError):
            continue
    with _PRICES_LOCK:
        _PRICES[up.name] = prices
    return prices


def price_for(up, model):
    """The price per token (input, output) a call of this model through this upstream is charged when its reply reports
    no cost: the installation's stated price, else the catalogue's; None when there is neither."""
    return up.stated_price(model) or model_prices(up).get(model)


# Where an account's credit is added, by the kind of model service, for the sentence that says it has none
CREDIT_SITES = {"openrouter": "openrouter.ai", "openai": "platform.openai.com", "anthropic": "console.anthropic.com"}


def no_credit(up, status, blob):
    """The model service's words when its answer says the account has no credit, else None: OpenRouter's 402 (the
    broker's own 402 for the daily limit never reaches here), OpenAI's 429 `insufficient_quota`, Anthropic's 400 "credit
    balance is too low". A key the service takes can belong to an account without credit, so only a call shows it."""
    text = (blob or b"").decode("utf-8", "replace")
    low = text.lower()
    hit = ((up.kind == "openrouter" and status == 402) or (status == 429 and "insufficient_quota" in low)
           or (status == 400 and "credit balance is too low" in low))
    if not hit:
        return None
    try:
        e = json.loads(text).get("error")
        m = e.get("message") if isinstance(e, dict) else e
    except (ValueError, AttributeError):
        m = None
    return str(m or text or f"HTTP {status}").strip()


def unpriced(up, model):
    """Why a call cannot be metered, or None (R-50): an upstream whose replies report no cost, and a model with no
    stated price and none in the upstream's catalogue."""
    if up.caps["cost"] or price_for(up, model):
        return None
    listed = {m["id"] for m in catalogue(up)}
    if listed and model not in listed:          # a model of another service (a page's choice from before a switch)
        return (f"the model service {up.name!r} does not offer the model {model!r}: choose the page's models again "
                f"(the Agents, Prover and Critic buttons on the toolbar), or the defaults with ./stevinctl models")
    return (f"no price for the model {model!r} through the model service {up.name!r}: its replies report no cost, so the "
            f"daily limit could not count this call. State its price in config/endpoints.local.toml, "
            f"[upstream.{up.name}.prices] \"{model}\" = [input, output] in dollars per million tokens "
            f"(or `default = [0, 0]` for a model on your own machine)")


def usage_from(obj, up=None, model=None):
    """Normalise an OpenAI/DeepSeek `usage` record. None if there isn't one. Stevin: a record with tokens and no
    cost is charged at the installation's stated price for the model (proxy/upstreams.py), else at the upstream's
    listed prices, marked `estimated`."""
    if not isinstance(obj, dict):
        return None
    us = obj.get("usage")
    if not isinstance(us, dict):
        return None
    inp = int(us.get("prompt_tokens") or us.get("input_tokens") or 0)
    out = int(us.get("completion_tokens") or us.get("output_tokens") or 0)
    total = int(us.get("total_tokens") or (inp + out))
    cached = us.get("prompt_cache_hit_tokens")
    # Chat Completions says prompt_tokens_details, the Responses API input_tokens_details
    det = us.get("prompt_tokens_details") or us.get("input_tokens_details") or {}
    if cached is None:
        cached = det.get("cached_tokens", 0)
    written = det.get("cache_write_tokens") if det.get("cache_write_tokens") is not None else us.get("cache_write_tokens")
    cost = us.get("cost")
    try:
        cost = float(cost) if cost is not None else 0.0
    except (TypeError, ValueError):
        cost = 0.0
    estimated = False
    model = model or (obj.get("model") if isinstance(obj.get("model"), str) else None)
    if not cost and (inp or out) and model:
        up = up or UPS.default
        stated = up.stated_price(model)
        price = stated or model_prices(up).get(model)
        if price:
            cost, estimated = inp * price[0] + out * price[1], not stated
    return {"input": inp, "output": out, "total": total, "cached": int(cached or 0), "cache_write": int(written or 0), "cost": cost, **({"estimated": True} if estimated else {})}


# --- shared HTTP helpers ------------------------------------------------------

def one_line(text: str) -> str:
    """A header's name or value on one line: a fold's line break becomes a space, as RFC 9112 §5.2 asks of a proxy."""
    return text.replace("\r", "").replace("\n", " ")


def relayed_headers(resp) -> list[tuple[str, str]]:
    """The upstream's response headers the caller gets: not the hop-by-hop ones, `Server` or `Date`, and each on one
    line (http.client keeps a folded value's line break), so the upstream never writes a header line of its own into
    this reply."""
    return [(one_line(k), one_line(v)) for k, v in resp.getheaders() if k.lower() not in DROP_FROM_UPSTREAM]


class Base(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "stevin-broker"
    sys_version = ""

    def log_message(self, fmt, *args):
        # Default logging would put the request line in the container log. Paths
        # are fine; headers are not, and this handler never sees a reason to log
        # either. Silence by default, opt in with BROKER_ACCESS_LOG=1.
        if os.environ.get("BROKER_ACCESS_LOG") == "1":
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def send_json(self, code, obj, extra=None):
        blob = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(blob)

    def send_bytes(self, code, blob, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(blob)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(blob)


# --- the proxy ----------------------------------------------------------------

class ProxyHandler(Base):
    """`/<app>/v1/...` -> upstream `/v1/...`, metered. Everything else: no."""

    def do_POST(self):
        self._proxy("POST")

    def do_GET(self):
        self._proxy("GET")

    def _deny(self, code, msg, **typed):
        self.send_json(code, {"error": {"message": f"broker: {msg}", "type": "broker_error", **typed}})

    def _deny_consent(self, component, what):
        """403, typed (R-107): the component that is off, and whether a zone's lock forbids it, so that the caller is told
        why and the Chair's notice is written from it (server/consent.refused). 403, not 402: a consent is not a
        ceiling, and a 402 ends the agents' whole session (agents/llm.py)."""
        locked = component in zone_locked()
        self._deny(403, f"consent: {what} may not leave this computer; "
                        + ("this network zone forbids it" if locked else "turn it on in the gear's panel (invariant 6)"),
                   type="consent", component=component, reason="zone" if locked else "consent")

    def _route(self):
        parts = urllib.parse.urlsplit(self.path)
        segs = parts.path.lstrip("/").split("/", 1)
        if len(segs) != 2 or not segs[1].startswith("v1/"):
            return None, None, None
        app_name, rest = segs[0], segs[1]
        if not APP_RE.match(app_name):
            return None, None, None
        target = f"/{rest}"                # the upstream's own prefix is put in front once the call's upstream is known
        if parts.query:
            target += "?" + parts.query
        return app_name, rest, target

    def _hold_for_app(self):
        """GET /<application>/hold with the application's token: where the agents read how much a call may spend."""
        segs = urllib.parse.urlsplit(self.path).path.strip("/").split("/")
        if len(segs) != 2 or segs[1] != "hold":
            return False
        with STATE.lock:
            app = STATE.apps.get(segs[0])
            token = app["token"] if app else None
        presented = (self.headers.get("Authorization") or "").split(" ", 1)[-1].strip()
        if not token or not secrets.compare_digest(presented, token):
            self._deny(401, "application token needed")
        else:
            self.send_json(200, STATE.hold_report(segs[0], SPENDING.get()))
        return True

    def _proxy(self, method):
        if method == "GET" and self._hold_for_app():
            return
        app_name, rest, target = self._route()
        if not app_name:
            self._deny(404, "path must be /<application>/v1/... — see the dashboard "
                            "for the registered applications")
            return

        with STATE.lock:
            app = STATE.apps.get(app_name)
            app = json.loads(json.dumps(app)) if app else None

        if not app:
            self._deny(404, f"no application {app_name!r} is registered")
            return
        if not app.get("enabled", True):
            self._deny(403, f"application {app_name!r} is disabled")
            return

        presented = (self.headers.get("Authorization") or "").split(" ", 1)[-1].strip()
        if not secrets.compare_digest(presented, app["token"]):
            self._deny(401, f"wrong application token for {app_name!r}")
            return

        if method == "GET" and rest.rstrip("/") == "v1/stevin/upstreams":
            self.send_json(200, {"data": [u.public() for u in UPS]})
            return
        if method == "GET" and rest.rstrip("/") == "v1/models" and "?" not in target:
            self._models()
            return

        # The call's upstream, from its model id (proxy/upstreams.py); a call without a body goes to the default one
        body = self._body()
        try:
            obj = json.loads(body) if body else None
        except ValueError:
            obj = None
        obj = obj if isinstance(obj, dict) else None
        up, model = UPS.route(obj.get("model")) if obj is not None else (UPS.default, None)
        if up is None:
            self._deny(400, model)
            return

        comp = component_of(rest)
        if not up.controlled and not CONSENT.allows(comp):
            STATE.record(app_name, None, blocked=True, path=rest)
            self._deny_consent(comp, comp)
            return

        h = STATE.hold_check(app_name, SPENDING.get())
        if h:
            STATE.record(app_name, None, blocked=True, path=rest)
            # 423, not 402: a hold waits for the mathematician's answer; nothing above may end a job on it
            self.send_json(423, {"error": {"message": f"broker: held ({h['reason']}): waiting for the mathematician to continue or cancel",
                                           "type": "held"}, "hold": STATE.hold_report(app_name, SPENDING.get())})
            return
        STATE.wait_uncrowded(app_name)
        with STATE.lock:                       # the check may have set the day's limit from the file: read the app again
            app = json.loads(json.dumps(STATE.apps.get(app_name)))

        # Budget is checked before the call, not during it: usage is only known
        # once the response has been read, so the ceiling can be crossed by at
        # most one request. Documented, not hidden.
        if STATE.over_budget(app):
            STATE.record(app_name, None, blocked=True, path=rest)
            # 402, not 429, and the wording is load-bearing. A refusal here is
            # permanent until a human raises the budget, so nothing should retry
            # it — but both layers above decide that from the *shape* of the
            # refusal, and 429 tells them the opposite:
            #   * the OpenAI client auto-retries 429 (408/409/429/5xx) and does
            #     not retry 402, so a 429 spends the ceiling two more times;
            #   * Harbor classifies by regex over the error text
            #     (agents/installed/base.py ERROR_PATTERNS) and a 429 surfaces
            #     as "RateLimitError", matching r"rate.?limit" ->
            #     ApiRateLimitError, which its default retry policy retries.
            #     Its ApiUsageLimitError *is* in the default exclude list, and
            #     r"You've hit your usage limit" is one of the phrases that
            #     selects it. The classifier keeps the match ending latest in
            #     the output, so this phrase — which appears after the status
            #     prefix — wins over any earlier rate-limit wording.
            # Getting this wrong cost a transcript: Harbor retries under the
            # same trial name, and the second attempt overwrites the first
            # attempt's agent/ directory.
            self._deny(402, f"application {app_name!r} is over its budget of "
                            f"{STATE.over_budget(app)}. You've hit your usage "
                            f"limit — raise it in the dashboard to continue.")
            return

        if asks_web(body) and not CONSENT.allows("web_research"):
            STATE.record(app_name, None, blocked=True, path=rest)
            self._deny_consent("web_research", "web search")
            return
        if obj is not None:
            why = _ups.refusal(up, obj, rest)
            if why:
                STATE.record(app_name, None, blocked=True, path=rest)
                self._deny(400, why)
                return
            if model and not rest.startswith("v1/audio/"):
                why = unpriced(up, model)
                if why:
                    STATE.record(app_name, None, blocked=True, path=rest)
                    # 402: nothing changes until the author states a price; a caller must not retry it
                    self._deny(402, why)
                    return
            body = json.dumps(_ups.adapt(up, obj, model)).encode()
        streaming, body = self._prepare(body, rest)

        rid = STATE.open_request(app_name, rest, streaming)
        try:
            try:
                resp = self._upstream(method, up.prefix + target, body, up)
            except Exception as exc:                  # noqa: BLE001
                STATE.record(app_name, None, error=True, path=rest)
                self._deny(502, f"upstream {up.name!r} unreachable ({type(exc).__name__})")
                return

            if streaming and resp.status < 400:      # an error is one JSON body, read whole (no_credit reads it)
                self._relay_stream(app_name, rest, resp, rid,
                                   strip_usage=streaming == "injected", body=body, up=up, model=model)
            else:
                self._relay_plain(app_name, rest, resp, up=up, model=model)
        finally:
            STATE.close_request(rid)

    def _models(self):
        """GET /<app>/v1/models: every upstream's catalogue as one, the default's ids as they are and every other's with
        its name in front (`local:Qwen/Qwen3-32B`), each entry naming its upstream in `stevin`, and an upstream's
        stated prices where its catalogue lists none. An upstream not on the author's machines is asked only with the
        consent to the models (invariant 6); one that does not answer is left out."""
        data = []
        asked = False
        for up in UPS:
            if not up.controlled and not CONSENT.allows("models"):
                continue
            asked = True
            data += [_ups.stevin_entry(up, e) for e in catalogue(up)]
        if not asked:
            self._deny(403, "consent: models may not leave this computer; turn it on in the gear's panel (invariant 6)")
            return
        self.send_json(200, {"object": "list", "data": data})

    def _prepare(self, body, rest=""):
        """Ask for usage on streamed calls. Returns ('injected'|'asked'|False, body). A Responses stream (/v1/responses)
        always ends with `response.completed`, which carries the usage: nothing is asked and nothing stripped."""
        if not body:
            return False, body
        try:
            obj = json.loads(body)
        except ValueError:
            return False, body
        if not isinstance(obj, dict) or not obj.get("stream"):
            return False, body
        if rest.rstrip("/").endswith("/responses"):
            return "asked", body
        opts = obj.get("stream_options")
        if isinstance(opts, dict) and opts.get("include_usage"):
            return "asked", body            # the client wants it; leave it alone
        obj["stream_options"] = {**(opts if isinstance(opts, dict) else {}),
                                 "include_usage": True}
        return "injected", json.dumps(obj).encode()

    def _upstream(self, method, target, body, up):
        conn = connect(up, UPSTREAM_TIMEOUT)
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in HOP_BY_HOP or k.lower() in ("authorization", "host", "accept-encoding"):
                continue
            headers[k] = v
        if up.token:
            headers["Authorization"] = "Bearer " + up.token   # the one substitution
        headers["Host"] = up.host
        # Stevin: the meter reads the body, so the upstream must not compress it. Clients such as
        # aiohttp ask for gzip by default; with it forwarded, a reply cannot be read and goes unmetered.
        headers["Accept-Encoding"] = "identity"
        if body:
            headers["Content-Length"] = str(len(body))
        conn.request(method, target, body=body or None, headers=headers)
        return conn.getresponse()

    def _out_headers(self, resp, chunked):
        self.send_response(resp.status)
        for k, v in relayed_headers(resp):
            self.send_header(k, v)
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def _relay_plain(self, app_name, rest, resp, up=None, model=None):
        """Charge the call, then send the reply: a caller holding the reply finds its cost already counted (R-50)."""
        blob = resp.read()
        usage = None
        try:
            usage = usage_from(json.loads(blob), up, model)
        except ValueError:
            pass
        STATE.record(app_name, usage, error=resp.status >= 400,
                     unmetered=usage is None and resp.status < 400, path=rest)
        if up is not None:
            said = no_credit(up, resp.status, blob) if resp.status >= 400 else None
            if said:
                site = CREDIT_SITES.get(up.kind, urllib.parse.urlsplit(up.url).hostname or up.name)
                STATE.credit(up.name, said, site)
                # the caller's failure says it in plain words, with where to add credit, and the service's own after
                blob = json.dumps({"error": {"type": "no_credit", "message": (
                    f"broker: the model service {up.name!r} says the account has no credit: add credit at {site}, "
                    f"then ask again. It said: {said[:300]}")}}).encode()
            elif resp.status < 400:
                STATE.credit(up.name)

        self.send_response(resp.status)
        for k, v in relayed_headers(resp):
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def _relay_stream(self, app_name, rest, resp, rid, strip_usage, body=None, up=None, model=None):
        """Forward SSE line by line, keeping the usage chunk we asked for. Stevin: a stream the caller
        closes before the usage comes (the Chair's stop button) is charged at an estimate, from the characters written so far
        and the request's size, at the listed prices, marked `estimated`, not as unmetered and free.

        The call is charged once, before whatever ends the reply for its caller is written (`data: [DONE]`, a Responses
        `response.completed` event, the last chunk): a caller holding the whole reply finds its cost already counted
        (R-50)."""
        self._out_headers(resp, chunked=True)
        usage = None
        written = 0
        charged = False
        try:
            req = json.loads(body or b"{}")
            model, asked = model or req.get("model"), len(json.dumps(req.get("messages") or req.get("input") or []))
        except ValueError:
            asked = len(body or b"")

        def charge():
            nonlocal charged, usage
            if charged:
                return
            charged = True
            if usage is None and written and resp.status < 400:
                price = price_for(up or UPS.default, model or "")
                if price:
                    tin, tout = asked // 4, written // 4
                    usage = {"input": tin, "output": tout, "total": tin + tout, "cached": 0,
                             "cost": tin * price[0] + tout * price[1], "estimated": True}
            STATE.record(app_name, usage, error=resp.status >= 400,
                         unmetered=usage is None and resp.status < 400, path=rest)
            if up is not None and resp.status < 400:
                STATE.credit(up.name)

        try:
            for raw in resp:
                if raw.startswith(b"data: "):
                    payload = raw[6:].strip()
                    if payload == b"[DONE]":
                        charge()
                    elif payload:
                        try:
                            obj = json.loads(payload)
                        except ValueError:
                            obj = None
                        if isinstance(obj, dict):
                            for ch in obj.get("choices") or []:
                                d = ch.get("delta") or {}
                                written += len(d.get("content") or "") + len(d.get("reasoning") or d.get("reasoning_content") or "")
                            if isinstance(obj.get("delta"), str):           # a Responses event's piece of text or arguments
                                written += len(obj["delta"])
                        # a Responses stream's usage is in its last event, response.completed, not in a usage chunk
                        completed = isinstance(obj, dict) and obj.get("type") == "response.completed"
                        inner = obj.get("response") if isinstance(obj, dict) and isinstance(obj.get("response"), dict) else None
                        found = (usage_from(inner, up, model) if inner is not None and completed
                                 else usage_from(obj, up, model))
                        if found:
                            usage = found
                            # Metering must be invisible to the caller. Where the
                            # record arrives depends on the provider: OpenAI sends
                            # a final chunk with no choices, DeepSeek attaches it
                            # to the last content chunk. Drop the whole chunk in
                            # the first case, just the field in the second — but
                            # only when we are the reason it is there at all.
                            if strip_usage:
                                if not obj.get("choices"):
                                    continue
                                obj.pop("usage", None)
                                raw = b"data: " + json.dumps(obj).encode() + b"\n\n"
                        if completed:
                            charge()
                self._write_chunk(raw)
                STATE.bump(rid)
            charge()
            self._write_chunk(b"")
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            charge()

    def _write_chunk(self, blob):
        self.wfile.write(b"%X\r\n%s\r\n" % (len(blob), blob))
        if not blob:
            self.wfile.write(b"")
        self.wfile.flush()


# --- the dashboard ------------------------------------------------------------

class AdminHandler(Base):

    def _authorised(self):
        peer = self.client_address[0]
        try:
            ip = ipaddress.ip_address(peer)
            for net in CONFINED_CIDRS:
                if ip in net:
                    return False, "the agent network cannot reach the admin plane"
        except ValueError:
            pass
        presented = ""
        auth = self.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            presented = auth[7:].strip()
        if not presented:
            cookie = self.headers.get("Cookie") or ""
            for bit in cookie.split(";"):
                k, _, v = bit.strip().partition("=")
                if k == "broker_admin":
                    presented = urllib.parse.unquote(v)
        if not presented:
            presented = urllib.parse.parse_qs(
                urllib.parse.urlsplit(self.path).query).get("t", [""])[0]
        if secrets.compare_digest(presented, ADMIN_TOKEN):
            return True, ""
        return False, "admin token required"

    def do_GET(self):
        ok, why = self._authorised()
        path = urllib.parse.urlsplit(self.path).path
        if not ok:
            self.send_bytes(403, f"broker: {why}\n".encode(), "text/plain")
            return

        if path == "/":
            # Landing with ?t=… drops the token into a cookie and reloads clean,
            # so the token stops travelling in the URL bar and in screenshots.
            tok = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("t", [""])[0]
            with open(os.path.join(HERE, "dashboard.html"), "rb") as fh:
                page = fh.read()
            extra = {}
            if tok and secrets.compare_digest(tok, ADMIN_TOKEN):        # the token itself, never what else `t` held
                extra["Set-Cookie"] = (f"broker_admin={urllib.parse.quote(ADMIN_TOKEN)}; "
                                       "Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(page)
        elif path == "/api/state":
            self.send_json(200, STATE.snapshot())
        elif path == "/api/stream":
            self._stream()
        elif path.startswith("/api/apps/") and path.endswith("/hold") and len(path.strip("/").split("/")) == 4:
            name = path.strip("/").split("/")[2]
            if name not in STATE.apps:
                self.send_json(404, {"error": f"no application {name!r}"})
            else:
                self.send_json(200, STATE.hold_report(name, SPENDING.get()))
        else:
            self.send_json(404, {"error": "no such endpoint"})

    def do_POST(self):
        ok, why = self._authorised()
        if not ok:
            self.send_json(403, {"error": why})
            return
        path = urllib.parse.urlsplit(self.path).path
        try:
            payload = json.loads(self._body() or b"{}")
        except ValueError:
            self.send_json(400, {"error": "bad json"})
            return

        parts = path.strip("/").split("/")
        if path == "/api/apps":
            name = (payload.get("name") or "").strip().lower()
            if not APP_RE.match(name):
                self.send_json(400, {"error": "name must be lowercase [a-z0-9._-], 1-64 chars"})
                return
            app = STATE.add_app(name, int(payload.get("budget_tokens") or 0))
            if app is None:
                self.send_json(409, {"error": f"{name} already exists"})
                return
            self.send_json(201, app)
            return

        if len(parts) == 4 and parts[0] == "api" and parts[1] == "apps":
            name, verb = parts[2], parts[3]
            if verb == "budget":
                app = STATE.mutate(name, lambda a: a.update(
                    budget_tokens=max(0, int(payload.get("budget_tokens") or 0))))
            elif verb == "budget_usd":
                app = STATE.mutate(name, lambda a: a.update(
                    budget_usd=max(0.0, float(payload.get("budget_usd") or 0))))
            elif verb == "prices":
                app = STATE.mutate(name, lambda a: a.update(
                    price_in_per_m=float(payload.get("price_in_per_m") or 0),
                    price_out_per_m=float(payload.get("price_out_per_m") or 0)))
            elif verb == "enabled":
                app = STATE.mutate(name, lambda a: a.update(
                    enabled=bool(payload.get("enabled"))))
            elif verb == "reset":
                app = STATE.mutate(name, lambda a: (a["used"].update(
                    input=0, output=0, total=0, cached=0,
                    requests=0, errors=0, unmetered=0, blocked=0, cost=0.0, since_checkpoint=0.0), a.update(hold=None)))
            elif verb == "rotate":
                app = STATE.mutate(name, lambda a: a.update(
                    token="app-" + secrets.token_urlsafe(24)))
            elif verb == "delete":
                app = STATE.delete(name)
            elif verb == "checkpoint":          # Stevin: the mathematician acted
                app = STATE.checkpoint(name)
            elif verb == "release":             # Stevin: continue after a hold
                app = STATE.release(name)
            elif verb == "take":                # Stevin: more for this part, from the rest of the week
                kb = KEY.status(SPENDING.get())
                if kb is None:
                    self.send_json(409, {"error": "the key has no weekly limit"})
                    return
                KEY.take(kb["part_start"], float(payload.get("usd") or 0))
                app = STATE.apps.get(name)
            elif verb == "hold":                # Stevin: a hold the workspace asks for (the storage budget)
                app = STATE.hold_for(name, payload.get("reason") or "workspace")
            else:
                self.send_json(404, {"error": "no such action"})
                return
            if app is None:
                self.send_json(404, {"error": f"no application {name!r}"})
                return
            self.send_json(200, app)
            return

        self.send_json(404, {"error": "no such endpoint"})

    def _stream(self):
        """Server-sent events: one message per state change, so the page is live
        rather than polling."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        seen = -1
        try:
            while True:
                with STATE.lock:
                    if STATE.version == seen:
                        # Timed wait doubles as the keep-alive tick. While a
                        # request is open its chunk count changes without a
                        # version bump, so tick fast enough to animate it.
                        STATE.cond.wait(1.0 if STATE.inflight else 15.0)
                    seen = STATE.version
                blob = ("data: " + json.dumps(STATE.snapshot()) + "\n\n").encode()
                self.wfile.write(b"%X\r\n%s\r\n" % (len(blob), blob))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


# --- boot ---------------------------------------------------------------------

def say(*parts, flush=True) -> None:
    """A line of logs/proxy.log, dated, as every process's line in the central log is."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *parts, flush=True)


# A client that hangs up (a stopped job, a closed tab, a health check's probe) is the client's business: the request it
# left is gone and nothing on this side failed. socketserver prints a traceback for it, which buried the proxy's own
# errors in its log; it is dropped here, and anything else is one dated line with its traceback.
HUNG_UP = (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        err = sys.exc_info()[1]
        if isinstance(err, HUNG_UP):
            return
        say(f"broker: error while serving {client_address[0]}: {type(err).__name__}: {err}")
        traceback.print_exc(file=sys.stdout)
        sys.stdout.flush()


def main():
    STATE.upgrade()
    for name in (n.strip() for n in os.environ.get("APPS", "").split(",")):
        if name and APP_RE.match(name):
            STATE.add_app(name)

    proxy = Server((BIND, PROXY_PORT), ProxyHandler)
    admin = Server((BIND, ADMIN_PORT), AdminHandler)

    for up in UPS:
        say(f"broker: model service {up.name} ({up.kind}{', default' if up.default else ''}"
              f"{', on the author’s machines' if up.controlled else ''}): {up.url}", flush=True)
    say(f"broker: proxy on :{PROXY_PORT}, admin on :{ADMIN_PORT}", flush=True)
    # a token never goes into the log, which a person may attach to an issue: only where it is kept
    if ADMIN_TOKEN_GIVEN:
        say("broker: admin token as given (ADMIN_TOKEN)", flush=True)
    else:
        held = os.path.join(os.path.dirname(STATE_PATH) or ".", "admin-token")
        os.makedirs(os.path.dirname(held), exist_ok=True)
        with os.fdopen(os.open(held, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(ADMIN_TOKEN + "\n")
        say(f"broker: admin token made for this run, in {held} (mode 600)", flush=True)
    if CONFINED_CIDRS:
        say("broker: admin refused from " +
              ", ".join(str(c) for c in CONFINED_CIDRS), flush=True)
    with STATE.lock:
        for name, app in STATE.apps.items():
            say(f"broker: app {name}, its token in {STATE_PATH}", flush=True)

    threading.Thread(target=admin.serve_forever, daemon=True).start()
    if os.environ.get("KEY_BUDGET", "1") != "0":   # an upstream other than OpenRouter has no key to read (./stevinctl)
        threading.Thread(target=poll_key, daemon=True).start()
    proxy.serve_forever()


if __name__ == "__main__":
    main()
