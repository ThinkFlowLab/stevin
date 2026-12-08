"""What the records say about the cost of a Prove, for its forecast (doc/spec/4-proof/forecast.md): each node's
cost class, and from every page of this installation the rates the forecast draws from: the class shares, how often a
step splits and into how many, the token profile of each stage, the host factor per model, and what a coverage call
said about the class. Pure but for `load`, which reads the pages and keeps the result for an hour."""

from __future__ import annotations

CLASSES = ("round1-closed", "round2-closed", "round1-open", "round2-open", "split", "false", "superseded", "censored")
LEAVES = ("round1-closed", "round2-closed", "round1-open", "round2-open")


def node_class(e: dict, kids: int, had_round2: bool) -> str:
    """A node's class from its last event (a node records its round). A node a stop or a cancel cut is censored: what
    it cost is a lower bound for a class it never reached."""
    why = (e.get("why") or "").lower()
    if e.get("state") == "superseded":
        return "superseded"
    if kids:
        return "split"
    if e.get("state") == "closed":
        return "round2-closed" if had_round2 else "round1-closed"
    if e.get("state") in ("false", "dead"):
        return "false"
    # a node a failure left open after its rounds counts as open (a step whose split failed at a 402 has spent its two
    # rounds); one cut by a stop, or still live, is censored
    if "stop" in why or "cancel" in why or e.get("state") in ("searching", "stated", "attacking", "planning", "restating"):
        return "censored"
    return "round2-open" if had_round2 else "round1-open"


# ---------------------------------------------------------------- the rates

import glob
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "logs" / "forecast-rates.json"
CACHE_S = 3600
# the per-job stages: whatever a node's own job did not spend, on these tags
FIXED_TAGS = ("formaliser.tree", "formaliser", "readback", "verifier.steps", "librarian", "planner.plan_file", "prover",
              "planner", "planner.toolkit", "planner.adapt")


def events_of(path: str) -> list[dict]:
    out = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _sample(told: dict | None, cost: float, page: str) -> dict:
    """A node's (or a stage's) money as the forecast reprices it: per tag its paid cost, tokens and model, when recorded."""
    tags = {}
    for k, v in ((told or {}).get("byPurpose") or {}).items():
        v = v or {}
        models = v.get("models") or {}
        tags[k] = {"cost": float(v.get("cost") or 0), "in": int(v.get("in") or 0), "cached": int(v.get("cached") or 0),
                   "cacheWrite": int(v.get("cacheWrite") or 0), "out": int(v.get("out") or 0),
                   "model": next(iter(models)) if len(models) == 1 else None}
    return {"cost": round(float(cost or 0), 5), "seconds": float((told or {}).get("seconds") or 0), "tags": tags or None, "page": page}


def pool_key(model: str | None, prover: str | None) -> str:
    """Which pool a node's rates go in: `cheap` when the prover runs on another model than the planner, else `same`."""
    return "cheap" if prover and prover != model else "same"


def _empty_pool() -> dict:
    return {"leaf": {}, "q": {}, "b": [], "nodes": {}, "splitOwn": [], "closedFromKids": [0, 0], "coverage": {}}


def page_rates(name: str, evs: list[dict]) -> dict:
    """One page's contribution: per pool and per model pair, the nodes' classes, splits and samples; the Prove jobs' fixed
    parts. Merged over pages by `merge`, so that a backtest can leave one page out."""
    model = prover = None
    last: dict[str, dict] = {}
    models_at: dict[str, tuple] = {}
    kids: dict[str, int] = {}
    round2: set[str] = set()
    tolds: dict[str, dict] = {}
    first_ts: dict[str, int] = {}
    jobs, toolkits = [], []
    for e in evs:
        t = e.get("type")
        if t == "setting" and e.get("key") in ("model", "prover_model"):
            if e["key"] == "model":
                model = e.get("value")
            else:
                prover = e.get("value")
        elif t == "subgoal" and e.get("node"):
            n = e["node"]
            last[n] = e
            models_at.setdefault(n, (model, prover))
            first_ts.setdefault(n, int(e.get("ts") or 0))
            if e.get("sheet") or e.get("round") == 2:
                round2.add(n)
            if e.get("parentNode") and n not in kids:
                kids[n] = 0
        elif t == "told" and e.get("verb") == "node" and e.get("node"):
            tolds[e["node"]] = e
        elif t == "told" and e.get("verb") == "prove":
            jobs.append(e)
        elif t == "toolkit":
            toolkits.append(e)
    children: dict[str, int] = {}
    for n, e in last.items():
        if e.get("parentNode"):
            children[e["parentNode"]] = children.get(e["parentNode"], 0) + 1
    out = {"pools": {}, "fixed": {}}

    def pools_of(n: str) -> list[dict]:
        m, p = models_at[n]
        keys = (pool_key(m, p), f"{m}|{p or m}")
        return [out["pools"].setdefault(k, _empty_pool()) for k in keys]
    for n, e in last.items():
        cls = e.get("costClass") if e.get("state") not in ("searching", "stated", "attacking", "planning", "restating") else None
        cls = cls or node_class(e, children.get(n, 0), n in round2)
        if cls in ("superseded",):
            continue
        told = tolds.get(n)
        smp = _sample(told, float((told or {}).get("cost") or e.get("cost") or 0), name)
        level = str(e.get("level") or 1)
        for P in pools_of(n):
            if cls == "censored":
                P["nodes"].setdefault("censored", []).append(smp)
                continue
            P["q"].setdefault(level, [0, 0])
            P["q"][level][1] += 1
            if cls == "split":
                P["q"][level][0] += 1
                P["b"].append(children.get(n, 0))
                P["splitOwn"].append(smp)
                P["closedFromKids"][1] += 1
                P["closedFromKids"][0] += e.get("state") == "closed"
            elif cls in LEAVES:
                P["leaf"][cls] = P["leaf"].get(cls, 0) + 1
                P["nodes"].setdefault(cls, []).append(smp)
            elif cls == "false":
                P["leaf"]["false"] = P["leaf"].get("false", 0) + 1
                P["nodes"].setdefault("false", []).append(smp)
            call = (e.get("coverage") or {}).get("call") if isinstance(e.get("coverage"), dict) else None
            if call:
                c = P["coverage"].setdefault(call, {})
                c[cls] = c.get(cls, 0) + 1
    # each Prove job's fixed part, by tag: what its own nodes did not spend
    for j in jobs:
        end = int(j.get("ts") or 0)
        start = end - int(float(j.get("seconds") or 0) * 1000)
        mine = [n for n, ts in first_ts.items() if last[n].get("claimId") == j.get("claimId") and start <= ts <= end]
        if not mine:
            continue
        m, p = models_at[mine[0]]
        bp = j.get("byPurpose")
        node_bp: dict[str, float] = {}
        any_toolkit_on_nodes = False
        for n in mine:
            for k, v in ((tolds.get(n) or {}).get("byPurpose") or {}).items():
                node_bp[k] = node_bp.get(k, 0.0) + float((v or {}).get("cost") or 0)
                any_toolkit_on_nodes |= k == "planner.toolkit"
        if isinstance(bp, dict):
            f = 0.0
            for k in FIXED_TAGS:
                if k == "planner.toolkit" and not any_toolkit_on_nodes:
                    continue
                f += max(0.0, float((bp.get(k) or {}).get("cost") or 0) - node_bp.get(k, 0.0))
            if not any_toolkit_on_nodes:        # in old records the additions are on no node: only the first toolkit
                f += sum(float(tk.get("cost") or 0) for tk in toolkits if tk.get("claimId") == j.get("claimId")
                         and not tk.get("added") and start <= int(tk.get("ts") or 0) <= end)
            byTag = True
        else:
            if any(tk.get("added") and tk.get("claimId") == j.get("claimId") and start <= int(tk.get("ts") or 0) <= end for tk in toolkits):
                # in old records a toolkit addition is on no node, and its event counts only its last reply: the job
                # minus its nodes is not its fixed part (it can be three times the fixed part by tag), so no sample
                continue
            f = max(0.0, float(j.get("cost") or 0) - sum(float((tolds.get(n) or {}).get("cost") or 0) for n in mine))
            byTag = False
        for k in (pool_key(m, p), f"{m}|{p or m}"):
            out["fixed"].setdefault(k, []).append({"cost": round(f, 5), "seconds": float(j.get("seconds") or 0) / 4,
                                                   "byTag": byTag, "page": name, "tags": None})
    return out


def merge(parts: list[dict]) -> dict:
    """Pages' rates merged into one table."""
    out = {"pools": {}, "fixed": {}, "pages": len(parts), "at": int(time.time())}
    for part in parts:
        for k, P in part["pools"].items():
            Q = out["pools"].setdefault(k, _empty_pool())
            for cls, n in P["leaf"].items():
                Q["leaf"][cls] = Q["leaf"].get(cls, 0) + n
            for lv, (a, b) in P["q"].items():
                x = Q["q"].setdefault(lv, [0, 0])
                x[0] += a
                x[1] += b
            Q["b"] += P["b"]
            Q["splitOwn"] += P["splitOwn"]
            for cls, xs in P["nodes"].items():
                Q["nodes"].setdefault(cls, []).extend(xs)
            Q["closedFromKids"] = [Q["closedFromKids"][0] + P["closedFromKids"][0], Q["closedFromKids"][1] + P["closedFromKids"][1]]
            for call, d in P["coverage"].items():
                c = Q["coverage"].setdefault(call, {})
                for cls, n in d.items():
                    c[cls] = c.get(cls, 0) + n
        for k, xs in part["fixed"].items():
            out["fixed"].setdefault(k, []).extend(xs)
    return out


SEED = ROOT / "config" / "forecast-seed.json"
BACKUP = Path.home() / "stevin-backup"          # the worker's nightly copy of every account (hosted/backup.sh)


def account() -> str:
    """This installation's account: on a hosted installation's worker each user's own."""
    import getpass
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return ""


def page_files(pattern: str | None = None) -> dict[str, str]:
    """{<board>/<page>: path} of this installation's pages."""
    pattern = pattern or str(ROOT / "server" / "pages" / "*" / "*.jsonl")
    return {f"{Path(f).parent.name}/{Path(f).stem}": f for f in sorted(glob.glob(pattern))}


def seed_parts(path: Path = SEED, *, me: str | None = None) -> dict[str, dict]:
    """The seed's per-page parts (every account's, numbers only), less this account's own: those are read live."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    me = account() if me is None else me
    return {k: v for k, v in (data.get("parts") or {}).items() if not (me and k.startswith(f"{me}/"))}


def seed_backtest(path: Path = SEED) -> dict | None:
    """The backtest's summary over every account's Proves, as the seed was built."""
    try:
        return json.loads(path.read_text()).get("backtest")
    except (OSError, ValueError):
        return None


def from_pages(pattern: str | None = None, *, leave_out: str | None = None, seed: bool = True) -> dict:
    """The rates over every page of this installation (`server/pages/<board>/<page>.jsonl`), one page left out if asked,
    and, with `seed`, every other account's pages as the seed holds them (an account without records of its own would
    read "$0.00, fits in 10 of 10")."""
    parts = [page_rates(name, events_of(f)) for name, f in page_files(pattern).items() if name != leave_out]
    if seed:
        parts += list(seed_parts().values())
    return merge(parts)


def scrub(part: dict) -> dict:
    """A page's part with nothing but numbers, models and tags: what may go into the committed seed."""
    def sample(x: dict) -> dict:
        return {"cost": x.get("cost"), "seconds": x.get("seconds"), "byTag": x.get("byTag"),
                "tags": {k: {f: v.get(f) for f in ("cost", "in", "cached", "cacheWrite", "out", "model")} for k, v in (x.get("tags") or {}).items()}
                if x.get("tags") else None}
    pools = {k: {"leaf": dict(P["leaf"]), "q": dict(P["q"]), "b": list(P["b"]), "closedFromKids": list(P["closedFromKids"]),
                 "coverage": dict(P["coverage"]), "splitOwn": [sample(x) for x in P["splitOwn"]],
                 "nodes": {c: [sample(x) for x in xs] for c, xs in P["nodes"].items()}} for k, P in part["pools"].items()}
    return {"pools": pools, "fixed": {k: [sample(x) for x in xs] for k, xs in part["fixed"].items()}}


def neutral(parts: dict) -> dict:
    """The parts keyed `user<n>/<board>/<page>`, accounts numbered in sorted order: the seed is committed and names no
    one. A key no longer matches an account, so `seed_parts` keeps an account's own pages in the seed it was built
    from; the seed is a prior over pooled numbers, and the double weight moves a forecast little."""
    users = sorted({k.split("/", 1)[0] for k in parts})
    label = {u: f"user{i}" for i, u in enumerate(users, 1)}
    return {f"{label[k.split('/', 1)[0]]}/{k.split('/', 1)[1]}": v for k, v in parts.items()}


def build_seed(backup: Path = BACKUP, out: Path = SEED) -> dict:
    """The seed from every account's nightly copy (`~/stevin-backup/<user>/<board>/<page>.jsonl`): per page its part,
    numbers only, and the backtest over every account's Proves. Built on the worker's admin account, committed."""
    from agents import forecast_backtest as B
    parts, pages = {}, {}
    for user in sorted(d.name for d in backup.iterdir() if d.is_dir()):
        for name, f in page_files(str(backup / user / "*" / "*.jsonl")).items():
            evs = events_of(f)
            parts[f"{user}/{name}"] = scrub(page_rates(f"{user}/{name}", evs))
            pages[f"{user}/{name}"] = evs
    bt = B.summary(B.run(pages=pages, parts=parts, draws=500))
    data = {"built": time.strftime("%Y-%m-%d %H:%M"), "accounts": len({k.split("/")[0] for k in parts}), "pages": len(parts),
            "parts": neutral({k: v for k, v in parts.items() if v["pools"] or v["fixed"]}),
            "backtest": {"jobs": bt["jobs"], "passes": bt["gate"]["passes"], "p90_exceeded": bt["gate"]["p90_exceeded"]}}
    out.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    return data


def load(*, path: Path = CACHE) -> dict:
    """The rates as the refresh last wrote them (agents/forecast_refresh.py); without that file, the seed alone. Never
    reads the pages: the driver only reads files."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return merge(list(seed_parts().values()))


def stale(path: Path = CACHE, max_age_s: float = CACHE_S) -> bool:
    try:
        return time.time() - os.path.getmtime(path) >= max_age_s
    except OSError:
        return True


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m agents.forecast_rates", description="the Prove forecast's rates")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sb = sub.add_parser("seed", help="build config/forecast-seed.json from every account's nightly copy")
    sb.add_argument("--backup", default=str(BACKUP))
    a = ap.parse_args(argv)
    d = build_seed(Path(a.backup))
    print(f"seed: {d['accounts']} accounts, {d['pages']} pages, {len(d['parts'])} with records; backtest {d['backtest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
