"""The session report over hand-timed events: exact durations on the server clock, the search
and kernel numbers, proofs found and open, per-agent cost from the driver, the not-measured list."""

import json
from pathlib import Path

from agents.report import report, table

ROOT = Path(__file__).resolve().parent.parent
BASE = {"board": "t", "page": "1", "author": "x"}


def ev(t, ts, **kw):
    return {"type": t, "ts": ts, "t0": ts, **BASE, **kw}


def events():
    s = [ev("stroke", 1000, id=f"s-{i}", points=[[i, 5.0, 0.5, 0, 0, 0], [i + 1, 6.0, 0.5, 0, 0, 10]], seq=i) for i in range(3)]
    return s + [
        ev("timing", 1500, id="tm-1", kind="pen", medianMs=5.2, p90Ms=9.0, maxMs=14.0, samples=60, zoom=1, dpr=1.5, pointerType="pen"),
        ev("timing", 1600, id="tm-2", kind="pen", medianMs=6.0, p90Ms=11.0, maxMs=12.0, samples=40, zoom=1, dpr=1.5, pointerType="pen"),
        ev("lasso", 2000, id="l-1", strokeIds=["s-0", "s-1"], polygon=[[0, 0], [9, 0], [9, 9]]),
        ev("recognition", 2400, id="r-1", strokeIds=["s-0", "s-1"], kind="group", text="arc", model="qwen", machine="gpu", seconds=0.31, total_seconds=0.38),
        ev("timing", 2450, id="tm-3", kind="lasso", lassoId="l-1", recognitionId="r-1", recognitionKind="group", strokes=2, modelSeconds=0.31, lassoToRecognitionMs=470),
        ev("progress", 2500, id="pg-0", claimId="", recognitionId="r-1", agent="Conjecturer", text="reading"),
        ev("claim", 3900, id="c-1", strokeIds=["s-0", "s-1"], recognitionId="r-1", short="arc", prose="the arc is sum-free", kind="claim"),
        ev("claim", 3901, id="c-2", strokeIds=["s-2"], recognitionId="r-1", short="side", prose="a side remark", kind="other"),
        ev("request", 10000, id="rq-1", claimId="c-1", verb="prove"),
        ev("statement", 70000, id="st-1", claimId="c-1", name="CArcV1", theorem="arc", lean="theorem arc : True := by\n  sorry\n", readback="true",
           compileSeconds=9.5, attempts=1, agree=None, agreeHow="checking"),
        ev("agreement", 130000, id="ag-1", claimId="c-1", statementId="st-1", agree=True, how="same"),
        ev("signature", 100000, id="sg-1", claimId="c-1", statementId="st-1", signer="author1"),
        ev("search", 100040, id="se-0", claimId="c-1", statementId="st-1", status="ready", turn=0, maxTurns=40),
        ev("search", 101000, id="se-1", claimId="c-1", statementId="st-1", status="running", turn=1, maxTurns=40, tokens=1200, cost=0.001),
        ev("search", 180000, id="se-2", claimId="c-1", statementId="st-1", status="running", turn=2, maxTurns=40, tokens=2500, cost=0.002),
        ev("certificate", 240000, id="ce-1", claimId="c-1", statementId="st-1", turns=2, seconds={"comparator": 50.0, "leanchecker": 5.0},
           axioms=["propext"], solution="theorem arc : True := trivial",
           steps=[{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_kernel", "replay_leanchecker")]),
        ev("breakdown", 245000, id="b-1", claimId="c-1", certificateId="ce-1", text="trivial"),
        ev("told", 245100, id="td-1", claimId="c-1", lane="formal", verb="prove", agent="Formaliser", status="proved", seconds=145.0, calls=3, cost=0.003,
           told={"index": ["o1"], "definitions": [], "notes": [], "chars": 2800}, pulled=[{"tool": "page.get", "args": "o1", "chars": 90}], prompt="p"),
    ]


def test_report_numbers():
    driver = {"ledger": {"calls": 9, "tokens_in": 5000, "tokens_out": 400, "cost_usd": 0.0123, "minutes": 4.0,
                         "by_tag": {"prover": {"calls": 2, "tokens_in": 3000, "tokens_out": 300, "tokens_reasoning": 0, "cost_usd": 0.003}}}, "stopped": "idle"}
    rep = report(events(), driver)
    assert rep["clock"] == "server ts" and rep["flags"] == []
    c = rep["counts"]
    assert (c["strokes_written"], c["lassos"], c["recognitions"], c["claims"], c["requests"], c["signatures"]) == (3, 1, 1, 2, 1, 1)
    assert rep["pen"]["medianMs"] == 5.6 and rep["pen"]["maxP90Ms"] == 11.0 and rep["pen"]["samples"] == 100 and rep["pen"]["pointerTypes"] == ["pen"]
    r = rep["recognition"][0]
    assert r["lassoToRecognitionS"] == 0.4 and r["lassoToReadingMs"] == 470 and r["recognitionToReadingS"] == 1.5 and r["readingWithin2s"] is True and r["errors_by_line"] == {}
    assert rep["recognitionsByKind"]["group"] == {"count": 1, "modelSecondsMedian": 0.31, "lassoToReadingMsMedian": 470}
    arc = next(x for x in rep["claims"] if x["short"] == "arc")
    assert arc["ref"] == "c1" and next(x for x in rep["claims"] if x["short"] == "side")["ref"] == "o1"
    assert arc["requestToStatementS"] == 60.0 and arc["statementToAgreementS"] == 60.0 and arc["mathematicianS_statementToSignature"] == 30.0
    assert arc["signatureToReadyS"] == 0.04 and arc["agree"] is True and arc["compileSeconds"] == 9.5
    assert arc["search"] == {"turns": 2, "wallS": 139.0, "status": "proved", "note": None, "tokens": 2500, "cost": 0.002}
    assert arc["kernel"] == {"comparator": 50.0, "leanchecker": 5.0, "sum": 55.0, "axioms": ["propext"], "oracle": False}
    assert rep["proofs"]["proved"] == ["arc"] and rep["proofs"]["searched"] == ["arc"]
    assert rep["proofs"]["open"] == [{"short": "side", "kind": "other", "smallPrint": "no evidence yet"}]
    assert rep["agents"]["byAgent"]["prover"]["calls"] == 2 and rep["agents"]["cost_usd"] == 0.0123 and rep["agents"]["searchCostFromLog"] == 0.002
    assert not any("driver" in n for n in rep["not_measured"]) and any("errors_by_line" in n for n in rep["not_measured"])
    assert arc["told"] == [{"lane": "formal", "verb": "prove", "calls": 3, "cost": 0.003, "seconds": 145.0, "chars": 2800, "index": 1, "notes": 0, "pulled": 1, "status": "proved"}]
    assert rep["jobs"] == {"count": 1, "toldCharsMedian": 2800, "callsMedian": 3, "costUsd": 0.003, "pulled": 1, "withNotes": 0, "byLane": {"formal": 1}, "cuts": {}}
    t = table(rep)
    assert "pen latency: median 5.6 ms" in t and "arc" in t and "kernel 55.0 s" in t and "prover 2 calls $0.0030" in t
    assert "jobs: 1 (formal 1) · told 2800 chars median" in t


def test_report_old_log_and_open_claims():
    evs = [{k: v for k, v in e.items() if k != "ts"} for e in events()[:11]]     # strokes … claims, no ts, no driver
    rep = report(evs, None)
    assert rep["clock"].startswith("sender t0 only")
    assert rep["proofs"]["open"] == [{"short": "arc", "kind": "claim", "smallPrint": "no evidence yet"}, {"short": "side", "kind": "other", "smallPrint": "no evidence yet"}]
    assert any("tokens and dollars" in n for n in rep["not_measured"]) and rep["agents"]["byAgent"] is None
    # clocks that disagree are flagged, not hidden
    bad = events()
    for e in bad:
        if e["type"] == "signature":
            e["ts"] = 50000
    assert any("negative" in f for f in report(bad, None)["flags"])


def test_two_drivers_on_one_page_leave_two_reports_and_the_report_adds_them(tmp_path):
    """One file per driver, so that a later short run on the same page never overwrites an earlier ledger; the day's files
    are added up."""
    from agents.report import driver_reports, merged
    a = {"date": "2026-10-12 20:00", "board": "Calculus", "page": "2", "claims": [{"ref": "c1"}],
         "ledger": {"calls": 40, "cost_usd": 3.7, "tokens_in": 100, "tokens_out": 50, "by_tag": {"planner": {"calls": 10, "cost_usd": 1.06}},
                    "seconds": {"n": 40, "total": 900.0, "max": 120.0, "median": 3.0, "p90": 30.0}}}
    b = {"date": "2026-10-12 22:00", "board": "Calculus", "page": "2", "claims": [{"ref": "c2"}], "stopped": "SIGTERM",
         "ledger": {"calls": 2, "cost_usd": 0.0015, "tokens_in": 10, "tokens_out": 5, "by_tag": {"planner": {"calls": 2, "cost_usd": 0.0015}},
                    "seconds": {"n": 2, "total": 3.0, "max": 2.0, "median": 1.5, "p90": 2.0}}}
    for name, r in (("Calculus-2-20261012-200000.json", a), ("Calculus-2-20261012-220000.json", b),
                    ("Calculus-2-20261013-112500.json", b), ("Calculus-1-20261012-200000.json", a)):
        (tmp_path / name).write_text(json.dumps(r))
    found = driver_reports("Calculus", "2", "2026-10-12", where=tmp_path)
    assert [p.name for p in found] == ["Calculus-2-20261012-200000.json", "Calculus-2-20261012-220000.json"]
    m = merged([json.loads(p.read_text()) for p in found])
    assert m["ledger"]["calls"] == 42 and abs(m["ledger"]["cost_usd"] - 3.7015) < 1e-9 and m["drivers"] == 2
    assert m["ledger"]["by_tag"]["planner"] == {"calls": 12, "cost_usd": 1.0615}
    assert m["ledger"]["seconds"]["n"] == 42 and m["ledger"]["seconds"]["max"] == 120.0 and m["ledger"]["seconds"]["median"] is None
    assert [c["ref"] for c in m["claims"]] == ["c1", "c2"] and m["stopped"] == "SIGTERM"
    assert merged([a]) is a and merged([]) is None


def test_the_session_report_is_a_developer_s_module_that_needs_its_board_and_page(capsys):
    """It answers about the page asked for, never a default one, and is not among the mathematician's commands."""
    import pytest
    from agents.report import main
    for argv in ([], ["--board", "t"], ["--page", "1"]):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == 2
    assert "required" in capsys.readouterr().err
    stevinctl = (ROOT / "stevinctl").read_text()
    assert "\n  report)" not in stevinctl and "./stevinctl report" not in stevinctl
