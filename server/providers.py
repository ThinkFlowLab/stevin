"""Which providers a model's calls go to: who is left out, by kind of call, with the reason, and how far each of the
others is trusted (doc/spec/6-runtime/providers.md).

A model goes to any provider OpenRouter has for it except those excluded here. Everything is kept for one model, one
provider and one kind of call (`text`, or `image`: the call carries an image), since a provider can serve one kind well
and fail the other. Four files:

- `config/providers.json`, tracked: the provider scan's result an installation starts with;
- `config/providers.scan.local.json`: the result of a scan run on this installation (agents/provider_scan.py). A model
  scanned here is read from this file and not from the tracked one;
- `config/providers.local.json`: what this installation learned from its own calls and probes, and what its author
  put back;
- `config/providers.prompts.local.json`: the call that convicted a provider, kept to probe it with.

The two scan files hold {"format": 1, "models": {model: {"scanned": date, "probes": [...], "providers": {slug:
{"name": …, kind: {"asked", "answered", "failed", "why", "verdict"}}}}}}; a verdict is `passed`, `excluded` or
`unmeasured`.

Three ways a provider is left out, and how it comes back:

- by a scan (`verdict: excluded`): until a later scan, a passed probe, or the author's `restore`;
- convicted in a trial (`convict`): its reasoning looped on a call that the most trusted provider then answered. It
  comes back only by a passed probe, or the author's `restore`;
- by two passing failures (`failed`): no answer, an empty reply or a reply cut mid-thought, LEARN_FROM times within
  LEARN_WINDOW_S with no answer of that kind between. These are taken for outages: it comes back after EXPIRES_S.

Trust (`trust`) is a number from 0 to 1: the share of its measured samples a provider answered, pulled towards 0.5,
the trust of a provider nobody measured, the fewer the samples and the older the measurement, plus what its live calls
added or took (`adjust`), which fades with time. It orders the providers a call asks first (`preferred`) and names the
one a trial is held before (`best_ranked`); it never excludes.

Every change of the learned file is one line in `logs/providers.jsonl`. Every process reads the files again when one
changes, so a scan, an exclusion and a provider put back take effect at the next call with no restart.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import time
from pathlib import Path

from server.filelock import held

ROOT = Path(__file__).resolve().parent.parent
KINDS = ("text", "image")
FORMAT = 1
LEARN_FROM = 2                   # passing failures of one kind, with no answer between, that exclude: one may be an outage
LEARN_WINDOW_S = 7 * 86400       # within a week; an older failure belongs to another episode
EXPIRES_S = 14 * 86400           # an exclusion for passing failures ends after two weeks: providers change their serving
# Trust. A provider's measured samples count as that many answers and failures on top of PRIOR_SAMPLES imagined ones,
# half of them answered: 30 of 30 gives 0.94, 3 of 3 gives 0.71, none gives 0.5. The samples lose half their weight
# every MEASURED_HALF_LIFE_S, so that an old measurement says less. What live calls add or take loses half every
# ADJUST_HALF_LIFE_S, and never moves trust by more than ADJUST_MOST.
PRIOR_SAMPLES = 4.0
UNMEASURED = 0.5
MEASURED_HALF_LIFE_S = 60 * 86400
ADJUST_HALF_LIFE_S = 14 * 86400
ADJUST_MOST = 0.4
TIER = 0.05                      # providers within this of the most trusted are asked first, in turn
PROBE_EVERY_S = 3600.0           # at most one probe asking in this long, and only while the installation is used
PROBE_FAILURES = 2               # a probe run that fails this often is over: the provider stays out
_seen: dict = {}                 # (root, which) -> (mtimes, what was read)


def shipped_file(root: Path | None = None) -> Path:
    return (root or ROOT) / "config" / "providers.json"


def scan_file(root: Path | None = None) -> Path:
    return (root or ROOT) / "config" / "providers.scan.local.json"


def local_file(root: Path | None = None) -> Path:
    return (root or ROOT) / "config" / "providers.local.json"


def prompts_file(root: Path | None = None) -> Path:
    return (root or ROOT) / "config" / "providers.prompts.local.json"


def log_file(root: Path | None = None) -> Path:
    return (root or ROOT) / "logs" / "providers.jsonl"


def slug(provider: str) -> str:
    """A provider as OpenRouter's routing names it: "Atlas Cloud" and "atlas-cloud" are one."""
    return "-".join(str(provider).lower().split())


def _read(path: Path, key: str = "models") -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    got = data.get(key) if isinstance(data, dict) and data.get("format") == FORMAT else None
    return got if isinstance(got, dict) else {}


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0.0


def load(root: Path | None = None) -> dict:
    """{model: its scan}: the tracked result, with every model scanned on this installation from the local one."""
    root = root or ROOT
    stamp = (_mtime(shipped_file(root)), _mtime(scan_file(root)))
    seen = _seen.get((root, "scan"))
    if seen is None or seen[0] != stamp:
        seen = _seen[(root, "scan")] = (stamp, {**_read(shipped_file(root)), **_read(scan_file(root))})
    return seen[1]


def learned(root: Path | None = None) -> dict:
    """{model: {slug: {kind: {"failures": [{"at", "why"}], "ok": at, "excluded": {"at", "until"?, "why", "source"},
    "restored": at, "adjust": {"by", "at"}, "probe": {"asked": [outcome…], "since": at}, "probed": {"at", "asked",
    "failed"}}}}}: what this installation learned and put back; times in seconds since the epoch."""
    root = root or ROOT
    stamp = _mtime(local_file(root))
    seen = _seen.get((root, "local"))
    if seen is None or seen[0] != stamp:
        seen = _seen[(root, "local")] = (stamp, _read(local_file(root), "providers"))
    return seen[1]


def _day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))


def _at(day: str) -> float:
    try:
        return time.mktime(time.strptime(str(day), "%Y-%m-%d"))
    except ValueError:
        return 0.0


def excluded(model: str, kind: str, root: Path | None = None, now: float | None = None) -> dict[str, dict]:
    """{provider slug: why it is left out} for this model's calls of `kind`: a scan's record with "source": "scan" and
    its date, or a learned one with its source ("trial": convicted; "probe": it failed a probe; "learned": two passing
    failures, with the day it ends)."""
    now = time.time() if now is None else now
    scan = load(root).get(model) or {}
    mine = learned(root).get(model) or {}
    out: dict[str, dict] = {}
    for p, v in (scan.get("providers") or {}).items():
        rec = v.get(kind) if isinstance(v, dict) else None
        if isinstance(rec, dict) and rec.get("verdict") == "excluded":
            back = ((mine.get(p) or {}).get(kind) or {}).get("restored")
            if not (back and _day(back) >= str(scan.get("scanned") or "")):      # put back since that scan
                out[p] = {**rec, "source": "scan", "since": scan.get("scanned")}
    for p, kinds in mine.items():
        ex = (kinds.get(kind) or {}).get("excluded")
        if ex and (ex.get("until") is None or now < float(ex["until"])):
            out[p] = {"why": ex.get("why"), "source": ex.get("source") or "learned", "since": _day(float(ex.get("at") or 0)),
                      **({"until": _day(float(ex["until"]))} if ex.get("until") is not None else {})}
    return out


def ignored(model: str, kind: str, root: Path | None = None, now: float | None = None) -> list[str]:
    """The provider slugs to leave out of a call of this model and kind, sorted."""
    return sorted(excluded(model, kind, root, now))


def measured(model: str, provider: str, kind: str, root: Path | None = None) -> tuple[float, float, float]:
    """(asked, failed, when) of the provider's latest measurement of this kind: a probe run on this installation when
    it is the later one, else the scan; (0, 0, 0) for a provider nobody measured."""
    scan = load(root).get(model) or {}
    rec = ((scan.get("providers") or {}).get(slug(provider)) or {}).get(kind) or {}
    got = (float(rec.get("asked") or 0), float(rec.get("failed") or 0), _at(scan.get("scanned") or "")) if rec else (0.0, 0.0, 0.0)
    probed_ = (((learned(root).get(model) or {}).get(slug(provider)) or {}).get(kind) or {}).get("probed")
    if probed_ and float(probed_.get("at") or 0) >= got[2]:
        got = (float(probed_.get("asked") or 0), float(probed_.get("failed") or 0), float(probed_["at"]))
    return got


def trust(model: str, provider: str, kind: str, root: Path | None = None, now: float | None = None) -> float:
    """How far this provider is trusted with this model's calls of `kind`, from 0 to 1; 0.5 for one nobody measured."""
    now = time.time() if now is None else now
    asked, bad, when = measured(model, provider, kind, root)
    weight = 0.5 ** (max(0.0, now - when) / MEASURED_HALF_LIFE_S) if asked else 0.0
    base = ((asked - bad) * weight + PRIOR_SAMPLES * UNMEASURED) / (asked * weight + PRIOR_SAMPLES)
    adj = (((learned(root).get(model) or {}).get(slug(provider)) or {}).get(kind) or {}).get("adjust") or {}
    moved = float(adj.get("by") or 0.0) * 0.5 ** (max(0.0, now - float(adj.get("at") or now)) / ADJUST_HALF_LIFE_S)
    return min(1.0, max(0.0, base + moved))


def known(model: str, kind: str, root: Path | None = None) -> list[str]:
    """Every provider slug this installation knows of for the model and kind: scanned, or met by a call."""
    scan = (load(root).get(model) or {}).get("providers") or {}
    mine = learned(root).get(model) or {}
    return sorted({p for p, v in scan.items() if isinstance(v, dict) and isinstance(v.get(kind), dict)}
                  | {p for p, kinds in mine.items() if isinstance(kinds.get(kind), dict)})


def ranked(model: str, kind: str, root: Path | None = None, now: float | None = None) -> list[tuple[str, float]]:
    """[(slug, trust)] of the known providers not left out, the most trusted first."""
    now = time.time() if now is None else now
    out = excluded(model, kind, root, now)
    return sorted(((p, trust(model, p, kind, root, now)) for p in known(model, kind, root) if p not in out),
                  key=lambda pt: (-pt[1], pt[0]))


def preferred(model: str, kind: str, root: Path | None = None, now: float | None = None) -> list[str]:
    """The provider slugs to ask first for a call of this model and kind, sorted by name: those trusted above a
    provider nobody measured and within TIER of the most trusted. None when that is every known provider in use: there
    is nobody to put them before, and the call's own routing sort decides."""
    order = ranked(model, kind, root, now)
    if not order or order[0][1] <= UNMEASURED:
        return []
    top = sorted(p for p, t in order if t > UNMEASURED and t >= order[0][1] - TIER)
    return top if len(top) < len(order) else []


def best_ranked(model: str, kind: str, but: tuple = (), root: Path | None = None, now: float | None = None) -> str | None:
    """The provider a trial is held before: the most trusted one that is not among `but`, if it is trusted above a
    provider nobody measured; None when there is no such provider. It returns a provider's public name, which is
    logged and stored as it stands; "trusted" is the specification's word for a provider's measured reliability
    (R-250), not a secret."""
    skip = {slug(b) for b in but if b}
    for p, t in ranked(model, kind, root, now):
        if p not in skip:
            return p if t > UNMEASURED else None
    return None


def write_scan(models: dict, root: Path | None = None) -> Path:
    """Put the scans of `models` into this installation's result, each replacing that model's earlier scan; the file
    is written whole and put in place at once, so a reader never sees half of it."""
    path = scan_file(root)
    _put(path, "models", {**_read(path), **models})
    return path


def _put(path: Path, key: str, data: dict) -> None:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"format": FORMAT, key: data}, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, path)


def _change(root: Path | None, change, said: dict) -> bool:
    """Read, change and write the learned file as one step across processes (several page drivers learn at once); the
    change is logged when `change(data)` names it, and written without a line when it answers "quiet"."""
    path = local_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with held(path.with_name("providers.lock")):
        data = _read(path, "providers")
        what = change(data)
        if not what:
            return False
        _put(path, "providers", data)
        if what != "quiet":
            log = log_file(root)
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "what": what, **said}, ensure_ascii=False) + "\n")
    return True


def _rec(data: dict, model: str, provider: str, kind: str) -> dict:
    return data.setdefault(model, {}).setdefault(slug(provider), {}).setdefault(kind, {})


def _moved(rec: dict, by: float, now: float) -> None:
    """Add `by` to what the provider's live calls added to or took from its trust, the earlier part faded to `now`."""
    adj = rec.get("adjust") or {}
    was = float(adj.get("by") or 0.0) * 0.5 ** (max(0.0, now - float(adj.get("at") or now)) / ADJUST_HALF_LIFE_S)
    rec["adjust"] = {"by": round(min(ADJUST_MOST, max(-ADJUST_MOST, was + by)), 4), "at": now}


def adjust(model: str, provider: str, kind: str, by: float, why: str, *, root: Path | None = None, now: float | None = None) -> None:
    """A provider's trust moved by what its live calls showed (soft evidence): never an exclusion."""
    now = time.time() if now is None else now

    def change(data: dict):
        _moved(_rec(data, model, provider, kind), by, now)
        return "trust"
    _change(root, change, {"model": model, "provider": slug(provider), "kind": kind, "by": by, "why": why})


def _another_serves(data: dict, model: str, provider: str, kind: str, root: Path | None, now: float) -> bool:
    """Is a provider other than this one known to serve this kind of call: it passed the scan, or answered here, and
    is not left out?"""
    out = excluded(model, kind, root, now)
    for p, v in ((load(root).get(model) or {}).get("providers") or {}).items():
        if p != slug(provider) and p not in out and ((v.get(kind) or {}).get("verdict") == "passed"):
            return True
    return any(p != slug(provider) and p not in out and (kinds.get(kind) or {}).get("ok") for p, kinds in (data.get(model) or {}).items())


def failed(model: str, provider: str, kind: str, why: str, *, root: Path | None = None, now: float | None = None,
           where: str = "") -> bool:
    """A call of `kind` that this provider failed in passing (`why`: "no answer for 120 s", "an empty reply", …). True
    when the failure makes it excluded, which it does for EXPIRES_S when it is the LEARN_FROM-th within LEARN_WINDOW_S
    with no answer between and another provider is known to serve that kind."""
    now = time.time() if now is None else now
    learnt = []

    def change(data: dict):
        rec = _rec(data, model, provider, kind)
        ex = rec.get("excluded")
        if ex and (ex.get("until") is None or now < float(ex["until"])):
            return None                          # left out already: a call that reached it all the same teaches nothing new
        fails = [f for f in rec.get("failures") or [] if now - float(f.get("at") or 0) <= LEARN_WINDOW_S] + [{"at": now, "why": why}]
        rec["failures"] = fails[-8:]
        rec.pop("excluded", None)
        if len(fails) >= LEARN_FROM and _another_serves(data, model, provider, kind, root, now):
            whys = sorted({f["why"] for f in fails})
            rec["excluded"] = {"at": now, "until": now + EXPIRES_S, "source": "learned",
                               "why": f"{'; '.join(whys)}: {len(fails)} times from {_day(float(fails[0]['at']))} to {_day(now)}"}
            rec["failures"] = []
            rec.pop("restored", None)
            learnt.append(rec["excluded"]["why"])
            return "excluded"
        return "failed"
    _change(root, change, {"model": model, "provider": slug(provider), "kind": kind, "why": why, **({"where": where} if where else {})})
    return bool(learnt)


def served(model: str, provider: str, kind: str, *, root: Path | None = None, now: float | None = None) -> None:
    """A call of `kind` that this provider answered: its earlier failures of that kind are a passing outage. Written
    only when it changes something, so that a call costs no write."""
    rec = ((learned(root).get(model) or {}).get(slug(provider)) or {}).get(kind) or {}
    if rec.get("ok") and not rec.get("failures"):
        return
    now = time.time() if now is None else now

    def change(data: dict):
        r = _rec(data, model, provider, kind)
        had = bool(r.get("failures"))
        r["ok"], r["failures"] = now, []
        return "answered after a failure" if had else "quiet"
    _change(root, change, {"model": model, "provider": slug(provider), "kind": kind})


def convict(model: str, provider: str, kind: str, why: str, *, before: str | None, prompt: dict | None = None,
            root: Path | None = None, now: float | None = None, where: str = "") -> None:
    """The provider is left out of this model's calls of `kind` until it passes a probe: its reasoning looped on a
    call that `before`, the provider the trial was held before, then answered, which gains a little trust by it.
    `prompt`, the call as it was asked, is kept to probe the convicted provider with."""
    now = time.time() if now is None else now

    def change(data: dict):
        rec = _rec(data, model, provider, kind)
        rec["excluded"] = {"at": now, "source": "trial", "why": f"{why}; {before or 'another provider'} answered the same call"}
        rec["failures"] = []
        rec.pop("restored", None)
        rec.pop("probe", None)
        if before:
            _moved(_rec(data, model, before, kind), 0.02, now)
        return "convicted"
    _change(root, change, {"model": model, "provider": slug(provider), "kind": kind, "why": why, "before": before,
                           **({"where": where} if where else {})})
    if prompt:
        keep_prompt(model, provider, kind, prompt, root)


def released(model: str, provider: str, kind: str, before: str | None, why: str, *, root: Path | None = None,
             now: float | None = None) -> None:
    """The trial was lost by both: `before` looped on the same call, so the call is taken for the cause. The provider
    stays in use, and both lose a little trust."""
    now = time.time() if now is None else now

    def change(data: dict):
        _moved(_rec(data, model, provider, kind), -0.05, now)
        if before:
            _moved(_rec(data, model, before, kind), -0.05, now)
        return "released"
    _change(root, change, {"model": model, "provider": slug(provider), "kind": kind, "why": why, "before": before})


def restore(model: str, provider: str, kind: str, *, who: str, root: Path | None = None, now: float | None = None) -> bool:
    """Put a provider back for this model and kind of call, whoever excluded it; False when it was not left out."""
    now = time.time() if now is None else now
    if slug(provider) not in excluded(model, kind, root, now):
        return False

    def change(data: dict):
        r = _rec(data, model, provider, kind)
        r.pop("excluded", None)
        r.pop("probe", None)
        r["failures"], r["restored"] = [], now
        return "used again"
    return _change(root, change, {"model": model, "provider": slug(provider), "kind": kind, "who": who})


# -- the call that convicted a provider ----------------------------------------------------------------------------

def _key(model: str, provider: str, kind: str) -> str:
    return hashlib.sha256(f"{model}\0{slug(provider)}\0{kind}".encode()).hexdigest()[:24]


def keep_prompt(model: str, provider: str, kind: str, prompt: dict, root: Path | None = None) -> None:
    """Keep the call a provider was convicted on, one for each model, provider and kind: {"messages", "tools"?,
    "reasoning", "temperature"}. It stays on this installation and goes only where the model's calls go."""
    path = prompts_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with held(path.with_name("providers.lock")):
        data = _read(path, "prompts")
        data[_key(model, provider, kind)] = {"model": model, "provider": slug(provider), "kind": kind, "at": time.time(), **prompt}
        _put(path, "prompts", data)


def kept_prompt(model: str, provider: str, kind: str, root: Path | None = None) -> dict | None:
    got = _read(prompts_file(root), "prompts").get(_key(model, provider, kind))
    return got if isinstance(got, dict) and got.get("messages") else None


# -- probes ----------------------------------------------------------------------------------------------------------

def probe_due(root: Path | None = None, now: float | None = None) -> bool:
    """May a probe asking be made now? True at most once in PROBE_EVERY_S over all the installation's processes: the
    one that is answered True has taken the turn."""
    now = time.time() if now is None else now
    path = local_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with held(path.with_name("providers.lock")):
        stamp = path.with_name("providers.probed.local.json")
        try:
            last = float(json.loads(stamp.read_text())["at"])
        except (OSError, ValueError, KeyError, TypeError):
            last = 0.0
        if now - last < PROBE_EVERY_S:
            return False
        stamp.write_text(json.dumps({"at": now}) + "\n")
        return True


def probe_state(model: str, provider: str, kind: str, root: Path | None = None) -> dict:
    """{"asked": [outcome…], "since": at} of the provider's probe run in progress, or {}."""
    return dict((((learned(root).get(model) or {}).get(slug(provider)) or {}).get(kind) or {}).get("probe") or {})


def probed(model: str, provider: str, kind: str, outcome: str, of: int, *, root: Path | None = None,
           now: float | None = None, who: str = "probe") -> str:
    """One asking of a provider's probe run came back with `outcome` ("answered", or a failure's name); the run has
    `of` askings in all. Returns what the run has come to: "running"; "failed", when it is the PROBE_FAILURES-th
    failure (the run is over: the provider stays out, or is left out if it was in use); "passed", when every asking is
    made (the provider is used again, and its measurement is this run)."""
    now = time.time() if now is None else now
    came: list[str] = []

    def change(data: dict):
        rec = _rec(data, model, provider, kind)
        run = dict(rec.get("probe") or {"asked": [], "since": now})
        run["asked"] = [*run["asked"], outcome]
        bad = sum(o != "answered" for o in run["asked"])
        if bad >= PROBE_FAILURES:
            rec.pop("probe", None)
            fails = [o for o in run["asked"] if o != "answered"]
            rec["probed"] = {"at": now, "asked": len(run["asked"]), "failed": bad,     # worded as a scan's reason is
                             "why": f"{', '.join(f'{o} {fails.count(o)}' for o in dict.fromkeys(fails))} of {len(run['asked'])}"}
            if slug(provider) not in excluded(model, kind, root, now):
                rec["excluded"] = {"at": now, "source": "probe", "why": f"failed {bad} of {len(run['asked'])} probe askings"}
                rec.pop("restored", None)
            came.append("failed")
            return "probe failed"
        if len(run["asked"]) >= of:
            rec.pop("probe", None)
            rec.pop("excluded", None)
            rec.pop("adjust", None)
            rec["failures"], rec["restored"] = [], now
            rec["probed"] = {"at": now, "asked": len(run["asked"]), "failed": bad}
            came.append("passed")
            return "probe passed"
        rec["probe"] = run
        came.append("running")
        return "quiet"
    _change(root, change, {"model": model, "provider": slug(provider), "kind": kind, "who": who})
    return came[0] if came else "running"


def view(root: Path | None = None, now: float | None = None) -> dict:
    """What the gear shows: {"models": [{"model", "scanned", "kinds": {kind: {"used": [{provider, name, trust, asked,
    answered, putBack?, was?, probe?}], "excluded": [{provider, why, source, since, until?, probe?, probed?}]}}}]}, for
    every model scanned or learned about. `used` are the providers known for the kind and not left out, the most trusted
    first; `probe` is a probe run in progress, {"asked", "failed"}; `probed` is the last probe run that ended with the
    provider still left out, {"at": its local day and minute, "asked", "failed", "why": as a scan words it}: the reason of a row stays the one
    that excluded the provider, so without it a probe that failed would leave the row as it was."""
    now = time.time() if now is None else now
    scans, mine = load(root), learned(root)
    out = []
    for model in sorted({*scans, *mine}):
        scan = scans.get(model) or {}
        kinds = {}
        for kind in KINDS:
            left = excluded(model, kind, root, now)

            def run(p, kind=kind, model=model):
                st = probe_state(model, p, kind, root)
                return {"probe": {"asked": len(st["asked"]), "failed": sum(o != "answered" for o in st["asked"])}} if st.get("asked") else {}

            def last(p, kind=kind, model=model):
                done = (((mine.get(model) or {}).get(p) or {}).get(kind) or {}).get("probed") or {}
                return {"probed": {"at": time.strftime("%Y-%m-%d %H:%M", time.localtime(float(done["at"]))),
                                   "asked": int(done.get("asked") or 0), "failed": int(done.get("failed") or 0),
                                   "why": done.get("why") or f"failed {int(done.get('failed') or 0)} of {int(done.get('asked') or 0)}"}} if done.get("at") else {}
            used = []
            for p, t in ranked(model, kind, root, now):
                v = (scan.get("providers") or {}).get(p) or {}
                rec = v.get(kind) if isinstance(v.get(kind), dict) else {}
                asked, bad, _when = measured(model, p, kind, root)
                entry = {"provider": p, "name": v.get("name") or p, "trust": round(t, 2),
                         **({"asked": int(asked), "answered": int(asked - bad)} if asked else {}), **run(p)}
                if rec.get("verdict") == "excluded":
                    # the scan excluded it and it was put back: in use, and said so with the scan's reason
                    back = ((mine.get(model) or {}).get(p) or {}).get(kind) or {}
                    entry.update(putBack=_day(float(back.get("restored") or now)), was=rec.get("why"))
                used.append(entry)
            kinds[kind] = {"used": used,
                           "excluded": [{"provider": p, **{k: v[k] for k in ("why", "source", "since", "until") if v.get(k)}, **run(p), **last(p)}
                                        for p, v in sorted(left.items())]}
        out.append({"model": model, "scanned": scan.get("scanned"), "kinds": kinds})
    return {"models": out}


# -- soft evidence: how a provider's replies compare with others' on the same task --------------------------------------

BUCKET_KEEP = 200                # the latest replies kept for each model and task, to compare a new one with
BUCKET_FROM = 20                 # a model and task says nothing before this many replies of it are kept
HEALTHY_REPEATS = 16             # the most a healthy reasoning was seen to repeat one passage
SOFT_DOWN, SOFT_UP = 0.01, 0.002  # what a reply in a bad tail takes from its provider's trust, and an ordinary one adds
FLUSH_AT, FLUSH_S = 20, 60.0     # observations are written together: this many, or after this long
_pending: list[dict] = []
_flushed = [0.0]


def stats_file(root: Path | None = None) -> Path:
    return (root or ROOT) / "config" / "providers.stats.local.json"


def _tail(values: list[float], share: float) -> float:
    """The value below which `share` of the values lie."""
    xs = sorted(values)
    return xs[min(len(xs) - 1, int(share * len(xs)))]


def observed(model: str, provider: str, kind: str, task: str, *, repeats: int, ratio: float | None, tokens: int,
             root: Path | None = None, now: float | None = None, flush: bool = False) -> None:
    """One reply's soft evidence: how often its reasoning repeated a passage, how far it compresses (None for a short
    one) and how long it reasoned. It is compared with the replies kept for the same model and task (`flush_observed`);
    it moves its provider's trust a little and never excludes."""
    now = time.time() if now is None else now
    _pending.append({"model": model, "provider": slug(provider), "kind": kind, "task": task or "untagged", "repeats": int(repeats),
                     "ratio": ratio, "tokens": int(tokens), "root": root})
    if flush or len(_pending) >= FLUSH_AT or now - _flushed[0] >= FLUSH_S:
        flush_observed(now)


def flush_observed(now: float | None = None) -> None:
    """Write what this process observed: each reply is judged against its model's and task's kept replies, over all
    providers, once BUCKET_FROM of them are kept, then kept itself. A reply that repeats more than 19 in 20 of them
    (and more than a healthy reasoning does), compresses further than 19 in 20, or reasons longer than 19 in 20, takes
    SOFT_DOWN from its provider's trust for each; one that does none of these adds SOFT_UP. The tails are relative to
    the task: a proof search's reasoning is long and full of Lean, an image's reading is neither."""
    now = time.time() if now is None else now
    todo, _pending[:] = list(_pending), []
    _flushed[0] = now
    by_root: dict = {}
    for o in todo:
        by_root.setdefault(o.pop("root"), []).append(o)
    for root, obs in by_root.items():
        moved: dict[tuple, float] = {}
        path = stats_file(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with held(path.with_name("providers.lock")):
            buckets = _read(path, "buckets")
            for o in obs:
                b = buckets.setdefault(f"{o['model']}\t{o['task']}", {"repeats": [], "ratio": [], "tokens": []})
                if len(b["tokens"]) >= BUCKET_FROM:
                    hits = int(o["repeats"] > max(HEALTHY_REPEATS, _tail(b["repeats"], 0.95))) + int(o["tokens"] > _tail(b["tokens"], 0.95)) \
                        + int(o["ratio"] is not None and len(b["ratio"]) >= BUCKET_FROM and o["ratio"] < _tail(b["ratio"], 0.05))
                    key = (o["model"], o["provider"], o["kind"])
                    moved[key] = moved.get(key, 0.0) + (-SOFT_DOWN * hits if hits else SOFT_UP)
                b["repeats"] = [*b["repeats"], o["repeats"]][-BUCKET_KEEP:]
                b["tokens"] = [*b["tokens"], o["tokens"]][-BUCKET_KEEP:]
                if o["ratio"] is not None:
                    b["ratio"] = [*b["ratio"], round(o["ratio"], 4)][-BUCKET_KEEP:]
            _put(path, "buckets", buckets)
        for (model, provider, kind), by in moved.items():
            def change(data: dict, model=model, provider=provider, kind=kind, by=by):
                _moved(_rec(data, model, provider, kind), by, now)
                return "trust" if by < 0 else "quiet"
            _change(root, change, {"model": model, "provider": provider, "kind": kind, "by": round(by, 4), "why": "its replies beside others' on the same task"})


atexit.register(flush_observed)          # what a process observed and had not yet written
