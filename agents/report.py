"""The numbers of a session from a page's record: counts, the timings the specification asks for (pen
latency, lasso to reading, kernel time per claim), the searches, the proofs found and the ones left
open, tokens and dollars per agent from the driver's report, and a recognition section for the hand
judgement of errors per line. Pure over the events; the CLI reads the export or a file.

    uv run python -m agents.report --board <board> --page <page> [--date YYYY-MM-DD | --driver logs/drivers/<board>-<page>-<when>.json] [--out …]

A developer's tool, for a pull request's *Seen live*: not a command of `./stevinctl`, which is the mathematician's.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

from server.store import fold, parse_log, reading as ink_reading   # `reading` here means the Conjecturer's, seconds after the ink

ROOT = Path(__file__).resolve().parent.parent
READING_BUDGET_S = 2.0          # R-21: a lasso reading SHOULD appear within 2 s


def _t(e: dict) -> int | None:
    v = e.get("ts") if e.get("ts") is not None else e.get("t0")
    return int(v) if v is not None else None


def _sec(a: dict | None, b: dict | None) -> float | None:
    """Seconds from a to b on the record's clock; None when either is missing."""
    if not a or not b or _t(a) is None or _t(b) is None:
        return None
    return round((_t(b) - _t(a)) / 1000, 2)


def _median(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def report(events: list[dict], driver: dict | None = None) -> dict:
    by: dict[str, list[dict]] = {}
    for e in events:
        by.setdefault(e.get("type", "?"), []).append(e)
    state = fold(events)
    clock = "server ts" if all("ts" in e for e in events) else ("sender t0 only (old log: browser and agent clocks differ)" if not any("ts" in e for e in events)
                                                                 else "server ts where present, sender t0 otherwise")
    flags: list[str] = []
    not_measured: list[str] = []

    # counts
    counts = {"events": len(events), "strokes_written": len(by.get("stroke", [])),
              "strokes_erased": sum(len(e.get("strokeIds", [])) for e in by.get("erase", [])),
              "strokes_restored": sum(len(e.get("strokeIds", [])) for e in by.get("restore", [])),
              "strokes_surviving": len(state["strokes"]), "lassos": len(by.get("lasso", [])), "recognitions": len(by.get("recognition", [])),
              "claims": len(state["claims"]), "questions": len(by.get("question", [])), "answers": len(by.get("answer", [])),
              "requests": len(by.get("request", [])), "signatures": len(by.get("signature", [])), "certificates": len(by.get("certificate", []))}

    # pen latency and lasso to reading, from the client's timing events
    pen = [e for e in by.get("timing", []) if e.get("kind") == "pen"]
    lasso_t = [e for e in by.get("timing", []) if e.get("kind") == "lasso"]
    pen_out = {"medianMs": _median([e.get("medianMs") for e in pen]), "maxP90Ms": max((e.get("p90Ms", 0) for e in pen), default=None),
               "maxMs": max((e.get("maxMs", 0) for e in pen), default=None), "samples": sum(e.get("samples", 0) for e in pen),
               "reports": len(pen), "zoom": sorted({round(e.get("zoom", 1), 2) for e in pen}), "dpr": sorted({e.get("dpr", 1) for e in pen}),
               "pointerTypes": sorted({e.get("pointerType", "?") for e in pen})} if pen else None
    if not pen:
        not_measured.append("pen-to-ink latency (no timing events in the log; the strip shows it live)")

    # recognitions: per kind, and lasso -> recognition -> reading
    recs = []
    lasso_by_id = {e["id"]: e for e in by.get("lasso", [])}
    timing_by_rec = {e.get("recognitionId"): e for e in lasso_t}
    for r in by.get("recognition", []):
        tm = timing_by_rec.get(r["id"])
        lasso = lasso_by_id.get(tm.get("lassoId")) if tm else next((l for l in reversed(by.get("lasso", [])) if set(l.get("strokeIds", [])) == set(r.get("strokeIds", []))
                                                                 and (_t(l) or 0) <= (_t(r) or 0)), None)      # the latest such lasso before it
        first = next((e for e in events if e.get("recognitionId") == r["id"] and e.get("type") in ("claim", "question")), None)
        reading = _sec(r, first)
        recs.append({"id": r["id"], "kind": r.get("kind"), "model": r.get("model"), "strokes": len(r.get("strokeIds", [])), "modelSeconds": r.get("seconds"),
                     "serverSeconds": r.get("total_seconds"), "lassoToRecognitionS": _sec(lasso, r), "lassoToReadingMs": tm.get("lassoToRecognitionMs") if tm else None,   # pen-up to the reading on the page
                     "recognitionToReadingS": reading, "readingWithin2s": (reading is not None and reading <= READING_BUDGET_S) if reading is not None else None,
                     "readBy": first.get("type") if first else None, "prompt": r.get("prompt"), "text": ink_reading(r), "errors_by_line": {}})
    per_kind: dict[str, dict] = {}
    for r in recs:
        k = per_kind.setdefault(r["kind"] or "?", {"count": 0, "modelSeconds": [], "lassoToReadingMs": []})
        k["count"] += 1; k["modelSeconds"].append(r["modelSeconds"]); k["lassoToReadingMs"].append(r["lassoToReadingMs"])
    per_kind = {k: {"count": v["count"], "modelSecondsMedian": _median(v["modelSeconds"]), "lassoToReadingMsMedian": _median(v["lassoToReadingMs"])} for k, v in per_kind.items()}
    if recs and not lasso_t:
        not_measured.append("lasso to reading in the browser (no lasso timing events)")

    # per claim: the pipeline's timings and the search
    claims_out = []
    for c in state["claims"]:
        cid = c["id"]
        mine = lambda t: [e for e in by.get(t, []) if e.get("claimId") == cid]
        req = next((e for e in mine("request") if e.get("verb") in ("formalise", "prove")), None)
        st = mine("statement")[0] if mine("statement") else None
        ag = next((e for e in mine("agreement") if st and e.get("statementId") == st["id"]), None)
        sg = mine("signature")[-1] if mine("signature") else None
        ready = next((e for e in mine("search") if e.get("status") == "ready"), None)
        running = [e for e in mine("search") if e.get("status") == "running"]
        stopped = [e for e in mine("search") if e.get("status") in ("stopped", "skipped")]
        certs = mine("certificate")
        acc = next((e for e in reversed(certs) if all(s.get("ok") is True for s in (e.get("steps") or [])) and e.get("steps")), None)
        last_search = mine("search")[-1] if mine("search") else None
        rec = c.get("record") or {}
        out = {"ref": c.get("ref"), "short": c.get("short"), "kind": c.get("kind"), "marks": c["marks"], "smallPrint": c["smallPrint"],
               "requestToStatementS": _sec(req or c, st), "statementToAgreementS": _sec(st, ag), "compileSeconds": st.get("compileSeconds") if st else None,
               "statementAttempts": st.get("attempts") if st else None, "agree": (rec.get("statement") or {}).get("agree") if st else None,
               "mathematicianS_statementToSignature": _sec(st, sg), "signatureToReadyS": _sec(sg, ready),
               "search": None, "kernel": None}
        if running or stopped or acc:
            out["search"] = {"turns": max([e.get("turn", 0) for e in running + stopped] + [acc.get("turns", 0) if acc else 0]),
                             "wallS": _sec(running[0] if running else None, acc or (stopped[-1] if stopped else None)),
                             "status": "proved" if acc else (stopped[-1].get("status") if stopped else "running"),
                             "note": (stopped[-1].get("note") if stopped and not acc else None),
                             "tokens": last_search.get("tokens") if last_search else None, "cost": last_search.get("cost") if last_search else None}
        if acc:
            secs = acc.get("seconds") or {}
            out["kernel"] = {"comparator": secs.get("comparator"), "leanchecker": secs.get("leanchecker"),
                             "sum": round(sum(v for v in secs.values() if isinstance(v, (int, float))), 1), "axioms": acc.get("axioms"), "oracle": bool(acc.get("oracle"))}
        out["told"] = [{"lane": t.get("lane"), "verb": t.get("verb"), "calls": t.get("calls"), "cost": t.get("cost"), "seconds": t.get("seconds"),
                        "chars": (t.get("told") or {}).get("chars"), "index": len((t.get("told") or {}).get("index") or []),
                        "notes": len((t.get("told") or {}).get("notes") or []), "pulled": len(t.get("pulled") or []), "status": t.get("status")}
                       for t in mine("told")]
        for k in ("requestToStatementS", "statementToAgreementS", "mathematicianS_statementToSignature", "signatureToReadyS"):
            if out[k] is not None and out[k] < 0:
                flags.append(f"{c.get('short')}: {k} negative ({out[k]} s): clocks disagree")
        claims_out.append(out)
    proofs = {"proved": [c["short"] for c in claims_out if "proved" in c["marks"]], "refuted": [c["short"] for c in claims_out if "refuted" in c["marks"]],
              "known": [c["short"] for c in claims_out if "known" in c["marks"]],
              "open": [{"short": c["short"], "kind": c["kind"], "smallPrint": c["smallPrint"]} for c in claims_out if c["marks"] == ["open"]],
              "searched": [c["short"] for c in claims_out if c["search"]]}

    # jobs: what each was told and pulled (the `told` events)
    told_all = [t for c in claims_out for t in c["told"]]
    jobs = {"count": len(told_all), "toldCharsMedian": _median([t["chars"] for t in told_all if t["chars"] is not None]),
            "callsMedian": _median([t["calls"] for t in told_all if t["calls"] is not None]),
            "costUsd": round(sum(t["cost"] or 0 for t in told_all), 4), "pulled": sum(t["pulled"] for t in told_all),
            "withNotes": sum(1 for t in told_all if t["notes"]), "byLane": {}}
    for t in told_all:
        jobs["byLane"][t["lane"]] = jobs["byLane"].get(t["lane"], 0) + 1

    # cuts (R-111): per kind of output, how often the model read only part of a pull, and
    # how often a job then read further with more or grep: the evidence for changing a limit of config/budgets.toml [view]
    cuts: dict[str, dict] = {}
    for t in by.get("told", []):
        pulls = t.get("pulled") or []
        further = sum(1 for p in pulls if p.get("tool") in ("more", "grep"))
        for p in pulls:
            if p.get("tool") in ("more", "grep") or not isinstance(p.get("read"), int):
                continue
            k = cuts.setdefault(p.get("kind") or "other", {"pulls": 0, "cut": 0, "readFurther": 0, "charsMax": 0})
            k["pulls"] += 1
            k["charsMax"] = max(k["charsMax"], p.get("chars") or 0)
            if p["read"] < (p.get("chars") or 0):
                k["cut"] += 1
                k["readFurther"] += 1 if further else 0
    jobs["cuts"] = cuts

    # agents: dollars and tokens per agent from the driver, the log's search costs as a cross-check
    ledger = (driver or {}).get("ledger") or {}
    agents = {"byAgent": ledger.get("by_tag"), "byProvider": ledger.get("by_provider"),
              "calls": ledger.get("calls"), "errors": ledger.get("errors"),
              "tokens_in": ledger.get("tokens_in"), "tokens_out": ledger.get("tokens_out"),
              "tokens_cached": ledger.get("tokens_cached"), "tokens_cache_write": ledger.get("tokens_cache_write"),
              "cost_usd": ledger.get("cost_usd"), "minutes": ledger.get("minutes"), "seconds": ledger.get("seconds"),
              "stopped": (driver or {}).get("stopped"),
              "searchCostFromLog": round(sum(c["search"]["cost"] or 0 for c in claims_out if c["search"]), 4)}
    if driver and not ledger.get("seconds"):
        not_measured.append("model response times per agent (this session's ledger carries none: it ran before response times were kept)")
    if not driver:
        not_measured.append("tokens and dollars per agent (no driver report given; only the searches' own costs are in the log)")
    if not recs:
        not_measured.append("recognition errors (no recognitions)")
    else:
        not_measured.append("recognition errors per line: fill recognition[*].errors_by_line by hand against the intended lines (M3 method)")
    not_measured.append("the second formalisation's comparator run (not in the log; only its verdict is)")

    return {"date": time.strftime("%Y-%m-%d %H:%M"), "what": "plan M6: the numbers of a session, computed from the page's record",
            "clock": clock, "flags": flags, "counts": counts, "pen": pen_out, "recognitionsByKind": per_kind, "claims": claims_out,
            "proofs": proofs, "jobs": jobs, "agents": agents, "recognition": recs, "not_measured": not_measured}


def table(rep: dict) -> str:
    c = rep["counts"]
    lines = [f"clock: {rep['clock']}", f"strokes {c['strokes_written']} written, {c['strokes_erased']} erased, {c['strokes_surviving']} on the page · "
             f"{c['lassos']} lassos · {c['recognitions']} recognitions · {c['claims']} claims · {c['requests']} taps · {c['signatures']} signatures"]
    if rep["pen"]:
        p = rep["pen"]
        lines.append(f"pen latency: median {p['medianMs']} ms, p90 up to {p['maxP90Ms']} ms over {p['samples']} samples ({', '.join(p['pointerTypes'])})")
    for k, v in rep["recognitionsByKind"].items():
        lines.append(f"recognition {k}: {v['count']} · model {v['modelSecondsMedian']} s · lasso to reading {v['lassoToReadingMsMedian']} ms (medians)")
    for r in rep["recognition"]:
        lines.append(f"  {r['id']}: {r['kind']} {r['strokes']} strokes · lasso→recognition {r['lassoToRecognitionS']} s · →reading {r['recognitionToReadingS']} s"
                     f"{' (within 2 s)' if r['readingWithin2s'] else ' (over 2 s)' if r['readingWithin2s'] is False else ''}")
    for cl in rep["claims"]:
        s = f"  {(cl.get('ref') or ''):4s} {cl['short']:28s} {' + '.join(cl['marks']):16s}"
        if cl["requestToStatementS"] is not None:
            s += f" · tap→statement {cl['requestToStatementS']} s"
        if cl["mathematicianS_statementToSignature"] is not None:
            s += f" · signed after {cl['mathematicianS_statementToSignature']} s"
        if cl["search"]:
            s += f" · search {cl['search']['status']} in {cl['search']['turns']} turns" + (f", {cl['search']['wallS']} s" if cl['search']['wallS'] is not None else "")
        if cl["kernel"]:
            s += f" · kernel {cl['kernel']['sum']} s"
        lines.append(s)
    a = rep["agents"]
    if a.get("byAgent"):
        def _t(v):
            sec = v.get("seconds") or {}
            cache = (f", cached {v.get('tokens_cached') or 0} of {v.get('tokens_in') or 0} in, written {v.get('tokens_cache_write') or 0}"
                     if v.get("tokens_cached") or v.get("tokens_cache_write") else "")
            return ((f" {sec['median']} s median, {sec['max']} s max" if sec.get("n") else "") + (f", {v['errors']} failed" if v.get("errors") else "")
                    + cache)
        lines.append("agents: " + " · ".join(f"{k} {v['calls']} calls ${v['cost_usd']:.4f}{_t(v)}" for k, v in a["byAgent"].items()) + f" · total ${a['cost_usd']}")
    if (a.get("seconds") or {}).get("n"):
        sec = a["seconds"]
        lines.append(f"model response time: median {sec['median']} s, p90 {sec['p90']} s, max {sec['max']} s over {sec['n']} calls ({sec['total']} s of model wait)")
    j = rep.get("jobs") or {}
    if j.get("count"):
        lines.append(f"jobs: {j['count']} ({', '.join(f'{k} {v}' for k, v in j['byLane'].items())}) · told {j['toldCharsMedian']} chars median · "
                     f"{j['callsMedian']} calls median · pulled {j['pulled']} rows · {j['withNotes']} with notes · ${j['costUsd']}")
    if j.get("cuts"):
        lines.append("cuts: " + " · ".join(f"{k} {v['cut']} of {v['pulls']} cut, {v['readFurther']} read further, longest {v['charsMax']}"
                                         for k, v in j["cuts"].items()))
    lines.append(f"proved: {rep['proofs']['proved']} · open claims: {[o['short'] for o in rep['proofs']['open']]}")
    if rep["flags"]:
        lines.append("flags: " + "; ".join(rep["flags"]))
    lines.append("not measured: " + "; ".join(rep["not_measured"]))
    return "\n".join(lines)


DRIVERS = ROOT / "logs" / "drivers"


def driver_reports(board: str, page: str, day: str, where: Path = DRIVERS) -> list[Path]:
    """Every driver report of a page on a day (YYYY-MM-DD), oldest first: a session cut by a restart had two drivers."""
    return sorted(where.glob(f"{board}-{page}-{day.replace('-', '')}-*.json"))


def merged(reports: list[dict]) -> dict | None:
    """One driver report from several of the same page and day: their ledgers added up, per agent too. The medians and
    p90s of the response times cannot be added; the counts, totals and maxima can."""
    if not reports:
        return None
    if len(reports) == 1:
        return reports[0]
    keys = ("calls", "errors", "tokens_in", "tokens_out", "tokens_reasoning", "tokens_cached", "tokens_cache_write", "cost_usd", "minutes")
    ledgers = [r.get("ledger") or {} for r in reports]
    total = {k: round(sum(l.get(k) or 0 for l in ledgers), 6) for k in keys}
    by_tag: dict[str, dict] = {}
    for l in ledgers:
        for tag, v in (l.get("by_tag") or {}).items():
            t = by_tag.setdefault(tag, {})
            for k, x in v.items():
                if isinstance(x, (int, float)):
                    t[k] = round(t.get(k, 0) + x, 6)
    by_provider: dict[str, dict] = {}
    for l in ledgers:
        for model, providers in (l.get("by_provider") or {}).items():
            for provider, v in providers.items():
                p = by_provider.setdefault(model, {}).setdefault(provider, {"calls": 0, "errors": 0})
                p["calls"] += v.get("calls") or 0
                p["errors"] += v.get("errors") or 0
    secs = [l.get("seconds") or {} for l in ledgers]
    total["by_tag"] = by_tag
    total["by_provider"] = by_provider
    total["seconds"] = {"n": sum(s.get("n") or 0 for s in secs), "total": round(sum(s.get("total") or 0 for s in secs), 1),
                        "max": max((s.get("max") or 0 for s in secs), default=None), "median": None, "p90": None}
    return {"date": reports[0].get("date"), "board": reports[0].get("board"), "page": reports[0].get("page"),
            "claims": [c for r in reports for c in r.get("claims") or []], "ledger": total, "drivers": len(reports),
            "stopped": reports[-1].get("stopped")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agents.report", description="The numbers of one page's session, from its record.")
    ap.add_argument("--board", required=True)
    ap.add_argument("--page", required=True)
    ap.add_argument("--log", help="an events.jsonl instead of the running server")
    ap.add_argument("--server")
    ap.add_argument("--driver", help="one driver's report; by default every report of the page on --date, added up")
    ap.add_argument("--date", default=time.strftime("%Y-%m-%d"), help="the day whose driver reports are added up (YYYY-MM-DD, today)")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if args.log:
        text = Path(args.log).read_text(encoding="utf-8")
    else:
        from server.config import load_config        # with endpoints.local.toml and the offset: a worktree slot's own
        port = load_config(ROOT)["server"]["port"]
        server = args.server or f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{server}/api/pages/{args.board}/{args.page}/export", timeout=30) as r:
            text = r.read().decode("utf-8")
    events = parse_log(text)
    if args.driver:
        driver = json.loads(Path(args.driver).read_text())
    else:
        found = driver_reports(args.board, str(args.page), args.date)
        driver = merged([json.loads(p.read_text()) for p in found])
        print(f"driver reports of {args.board}/{args.page} on {args.date}: {len(found)}")
    rep = {"page": f"{args.board}/{args.page}", **report(events, driver)}
    out = Path(args.out or ROOT / "doc" / "measurements" / f"m6-{args.board}-{args.page}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    print(table(rep))
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
