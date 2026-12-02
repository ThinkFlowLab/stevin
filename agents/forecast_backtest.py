"""The Prove forecast's backtest (doc/spec/4-proof/forecast.md): every recorded Prove with a tree,
re-folded at its three stages (at the plan, at the Prove, after the first rounds) with the rates of every other page
(leave one page out), its verdict set against where the job ended. Writes the band table, the calibration of P10, P50
and P90, the chance of a proof against what happened, round 2 with a sheet, and the `hard` flag against the classes.

    uv run python -m agents.forecast_backtest [--out <dir>]

The limits are one day's, fixed (the hold $5.41, the half day $13.52, the day $27.04): the records do not say what was
left before the hold when a job began, so a band here is a share of that day's allowance."""

from __future__ import annotations

import argparse
import glob
import json
import time
from pathlib import Path

from agents import forecast as F
from agents import forecast_rates as R

ROOT = Path(__file__).resolve().parent.parent
PRICES_TSV = ROOT / "config" / "model-prices.tsv"       # the catalogue's prices the backtest charges at
LIMITS = F.Limits(hold=5.41, part=13.52, day=27.04)
GATE_JOBS = (("Groups/1", 36.81), ("Groups/1", 28.90), ("Groups/3", 14.06))


def prices_of(path: Path = PRICES_TSV) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        if line.startswith("#") and out:
            break                       # the first table only: the ledger's re-pricing follows
        if line.startswith("#") or line.startswith("model\t") or not line.strip() or "/" not in line.split("\t")[0]:
            continue
        p = line.split("\t")
        num = lambda x: None if x.strip() in ("-", "") else float(x) / 1e6
        out[p[0]] = {"in_price": num(p[1]), "cache_read": num(p[2]), "cache_write": num(p[3]), "out_price": num(p[4])}
    return out


def jobs_of(name: str, evs: list[dict]) -> list[dict]:
    """Every Prove job of a page that ran a tree: its nodes as they ended, its cost (with the automatic Ideas call charged
    to it), its models, and how it ended."""
    model = prover = critic = None
    last, models_at, first_ts, round2, tolds = {}, {}, {}, set(), {}
    jobs, tolds_by_req, requests = [], {}, {}
    for e in evs:
        t = e.get("type")
        if t == "setting" and e.get("key") in ("model", "prover_model", "critic_model"):
            v = e.get("value")
            model, prover, critic = (v, prover, critic) if e["key"] == "model" else (model, v, critic) if e["key"] == "prover_model" else (model, prover, v)
        elif t == "subgoal" and e.get("node"):
            n = e["node"]
            last[n] = e
            models_at.setdefault(n, (model, prover, critic))
            first_ts.setdefault(n, int(e.get("ts") or 0))
            if e.get("sheet") or e.get("round") == 2:
                round2.add(n)
        elif t == "told" and e.get("verb") == "node" and e.get("node"):
            tolds[e["node"]] = e
        elif t == "told" and e.get("verb") == "prove":
            jobs.append(e)
        elif t == "told" and e.get("requestId"):
            tolds_by_req[e["requestId"]] = e
        elif t == "request":
            requests[e.get("id")] = e
    kids: dict[str, list[str]] = {}
    for n, e in last.items():
        if e.get("parentNode"):
            kids.setdefault(e["parentNode"], []).append(n)
    out = []
    for j in jobs:
        end = int(j.get("ts") or 0)
        start = end - int(float(j.get("seconds") or 0) * 1000)
        mine = [n for n, ts in first_ts.items() if last[n].get("claimId") == j.get("claimId") and start <= ts <= end]
        level1 = [n for n in mine if last[n].get("level") == 1 and last[n].get("state") not in ("superseded",)]
        if not level1:
            continue
        m, p, c = models_at[level1[0]]
        extra = sum(float(t.get("cost") or 0) for rid, t in tolds_by_req.items()
                    if (requests.get(rid) or {}).get("forJob") and (requests.get(rid) or {}).get("forJob") == j.get("job"))
        cls = {n: R.node_class(last[n], len(kids.get(n, [])), n in round2) for n in mine}
        out.append({"page": name, "claimId": j.get("claimId"), "cost": float(j.get("cost") or 0) + extra, "status": j.get("status"),
                    "models": {"model": m, "prover": p or m, "critic": c or m}, "cheap": bool(p and p != m),
                    "level1": [{"node": n, "item": last[n].get("item"), "state": last[n].get("state"), "class": cls[n],
                                "unused": last[n].get("state") == "unused", "hard": None} for n in level1],
                    "nodes_cost": sum(float((tolds.get(n) or {}).get("cost") or 0) for n in mine),
                    "proved": str(j.get("status") or "").startswith("proved")})
    return out


def steps_at(job: dict, stage: str) -> list[F.Step]:
    """The job's plan as the forecast would have seen it at a stage, from what the records say happened by then."""
    out = []
    for s in job["level1"]:
        if s["unused"]:
            continue
        if stage == "plan" or stage == "prove":
            out.append(F.Step(s["item"] or s["node"]))
        elif s["class"] == "round1-closed":
            out.append(F.Step(s["item"] or s["node"], state="done"))
        elif s["class"] == "censored":
            out.append(F.Step(s["item"] or s["node"]))
        else:
            out.append(F.Step(s["item"] or s["node"], state="failed1"))
    return out


def fixed_spent_at(job: dict, stage: str, rates: dict) -> float | None:
    if stage == "plan":
        return None
    return max(0.0, job["cost"] - job["nodes_cost"]) if stage == "first" else 0.0


def run(pattern: str | None = None, draws: int = 1000, *, pages: dict | None = None, parts: dict | None = None,
        extra: list | None = None) -> dict:
    """`pages` {name: events} (else this installation's), `parts` their rates when already read, `extra` other pages'
    rates every job is also given (the seed's other accounts)."""
    if pages is None:
        pattern = pattern or str(ROOT / "server" / "pages" / "*" / "*.jsonl")
        pages = {f"{Path(f).parent.name}/{Path(f).stem}": R.events_of(f) for f in sorted(glob.glob(pattern))}
    parts = parts or {name: R.page_rates(name, evs) for name, evs in pages.items()}
    extra = list(extra or [])
    prices = prices_of()
    rows = []
    for name, evs in pages.items():
        jobs = jobs_of(name, evs)
        if not jobs:
            continue
        rates = R.merge([p for k, p in parts.items() if k != name] + extra)         # leave this page out
        for j in jobs:
            r = {"page": name, "claimId": j["claimId"], "cost": round(j["cost"], 2), "steps": len(j["level1"]),
                 "proved": j["proved"], "cheap": j["cheap"],
                 "ended": F.band_name(j["cost"], LIMITS.bands())}
            for stage in ("plan", "prove", "first"):
                steps = steps_at(j, stage)
                fs = fixed_spent_at(j, stage, rates)
                # what is left at the stage: the limits less what the job had spent by then (first: F and the first rounds)
                spent = 0.0 if stage != "first" else (fs or 0.0) + sum(0.05 for s in steps if s.state != "pending")
                lim = F.Limits(hold=max(0.0, LIMITS.hold - spent), part=max(0.0, LIMITS.part - spent), day=max(0.0, LIMITS.day - spent))
                got = F.forecast(steps, rates, models=j["models"], prices=prices, lim=lim, cheap=j["cheap"], fixed_spent=fs,
                                 draws=draws, depends=False)
                remaining = max(0.0, j["cost"] - spent)
                r[stage] = {"verdict": got["verdict"], "sign": got["sign"], "p10": got["p10"], "p50": got["p50"], "p90": got["p90"],
                            "band": F.band_name(spent + got["p50"], LIMITS.bands()), "remaining": round(remaining, 2),
                            "within10": remaining <= got["p10"], "within50": remaining <= got["p50"], "within90": remaining <= got["p90"]}
            rows.append(r)
    return {"rows": rows, "pages": len(pages), "at": time.strftime("%Y-%m-%d %H:%M"), "limits": LIMITS.__dict__}


def summary(res: dict) -> dict:
    rows = res["rows"]
    out = {"jobs": len(rows)}
    for stage in ("plan", "prove", "first"):
        n = len(rows) or 1
        cal = {q: round(sum(r[stage][f"within{q}"] for r in rows) / n, 2) for q in (10, 50, 90)}
        hit = sum(r[stage]["band"] == r["ended"] for r in rows)
        last = [r for r in rows if r["ended"] != "hold"]
        called = sum(r[stage]["band"] != "hold" or r[stage]["sign"] is not None for r in last)
        out[stage] = {"calibration": cal, "band_hit": f"{hit} of {len(rows)}",
                      "past_hold_called": f"{called} of {len(last)}",
                      "false_alarms": sum(1 for r in rows if r["ended"] == "hold" and r[stage]["sign"] is not None)}
    gate = []
    for page, cost in GATE_JOBS:
        r = min((x for x in rows if x["page"] == page), key=lambda x: abs(x["cost"] - cost), default=None)
        if r and abs(r["cost"] - cost) < 0.5:
            gate.append({"page": page, "cost": r["cost"], **{s: r[s]["band"] + (f" ({r[s]['sign']})" if r[s]["sign"] else "") for s in ("plan", "prove", "first")}})
        else:
            gate.append({"page": page, "cost": cost, "missing": "no tree job at this cost in the records"})
    out["gate_jobs"] = gate
    # the gate, for any account's records: the jobs that ended past the hold called at the Prove or after the
    # first rounds in most cases, and the P90 exceeded at most 2 times in 10 after the first rounds
    costly = [r for r in rows if r["ended"] != "hold"]
    called = [r for r in costly if any(r[s]["band"] != "hold" or r[s]["sign"] for s in ("prove", "first"))]
    exceed = 1 - out["first"]["calibration"][90] if rows else 1.0
    out["gate"] = {"costly_jobs_called": f"{len(called)} of {len(costly)}", "p90_exceeded": round(exceed, 2),
                   "passes": bool(rows) and (not costly or len(called) * 2 > len(costly)) and exceed <= 0.2}
    return out


def write(res: dict, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    s = summary(res)
    cols = ["page", "claimId", "steps", "cheap", "cost", "ended", "proved"]
    lines = ["\t".join(cols + [f"{st}_{k}" for st in ("plan", "prove", "first") for k in ("verdict", "band", "p10", "p50", "p90")])]
    for r in res["rows"]:
        lines.append("\t".join([str(r[c]) for c in cols] + [str(r[st][k]) for st in ("plan", "prove", "first")
                                                             for k in ("verdict", "band", "p10", "p50", "p90")]))
    (out / "jobs.tsv").write_text("\n".join(lines) + "\n")
    (out / "summary.json").write_text(json.dumps(s, indent=1) + "\n")
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "logs" / "benches" / f"{time.strftime('%Y-%m-%d')}-forecast-backtest"))
    ap.add_argument("--draws", type=int, default=1000)
    a = ap.parse_args(argv)
    s = write(run(draws=a.draws), Path(a.out))
    print(json.dumps(s, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
