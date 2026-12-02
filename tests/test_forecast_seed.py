"""The Prove forecast for every account: too few records, the seed of rates, the automatic calibration
outside the driver, and the line in a user's words."""

import asyncio
import json
import time

from agents import forecast as F
from agents import forecast_rates as R
from agents import forecast_refresh as FR
from tests.test_forecast import HOLD, MODELS, PRICES, fc, rates


def _pool(n_closed):
    r = rates(q1=0.0, splits=False)
    P = r["pools"]["cheap"]
    P["leaf"] = {"round1-closed": n_closed}
    return r


# ---- too few records ----

def test_no_records_is_too_few_records_not_zero_dollars():
    out = F.forecast([F.Step(f"s{i}") for i in range(1, 6)], {"pools": {}, "fixed": {}}, models=MODELS, prices=PRICES, lim=HOLD,
                     cheap=True, depends=False)
    assert out["verdict"] == "too few records" and out["sign"] is None and out["p50"] is None
    assert out["line"] == "Too few finished proofs on these models to forecast yet (0 of the 20 needed)"


def test_nineteen_finished_steps_are_too_few_and_twenty_are_enough():
    assert fc([F.Step("s1")], r=_pool(19))["verdict"] == "too few records"
    assert "(19 of the 20 needed)" in fc([F.Step("s1")], r=_pool(19))["line"]
    assert fc([F.Step("s1")], r=_pool(20))["verdict"] != "too few records"


def test_no_fixed_sample_at_the_plan_is_too_few_but_a_spent_one_is_known():
    r = rates()
    r["fixed"] = {}
    assert fc([F.Step("s1")], r=r)["verdict"] == "too few records"
    assert fc([F.Step("s1")], r=r, fixed_spent=1.0)["verdict"] != "too few records"


def test_a_fact_still_shows_with_too_few_records():
    got = F.costly_steps([{"node": "a", "level": 1, "item": "s1", "state": "closed", "round": 2, "cost": 0.4}])
    assert got["s1"]["why"] == "its first proof attempt failed"


# ---- the seed ----

def test_the_seed_leaves_this_accounts_own_pages_out_and_merges_the_others(tmp_path):
    part = R.page_rates("x/1", [{"type": "subgoal", "node": "n1", "level": 1, "state": "closed", "claimId": "c"}])
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"parts": {"me/A/1": R.scrub(part), "user3/B/2": R.scrub(part)}, "backtest": {"jobs": 3, "passes": True}}))
    assert list(R.seed_parts(seed, me="me")) == ["user3/B/2"]
    assert R.seed_backtest(seed) == {"jobs": 3, "passes": True}


def test_the_seed_names_no_account():
    parts = {"zoe/Calculus/1": {"pools": {}}, "ann/Algebra/2": {"pools": {}}, "zoe/Algebra/3": {"pools": {}}}
    assert R.neutral(parts) == {"user2/Calculus/1": {"pools": {}}, "user1/Algebra/2": {"pools": {}},
                                "user2/Algebra/3": {"pools": {}}}


def test_the_seed_carries_numbers_only():
    evs = [{"type": "subgoal", "node": "n1", "level": 1, "state": "closed", "claimId": "c", "title": "secret title",
            "lean": "theorem secret : True", "why": "a private why"},
           {"type": "told", "verb": "node", "node": "n1", "cost": 0.1, "seconds": 3.0, "prompt": "a private prompt",
            "byPurpose": {"prover": {"calls": 1, "cost": 0.1, "in": 10, "out": 5, "models": {"m": 1}}}}]
    text = json.dumps(R.scrub(R.page_rates("p/1", evs)))
    assert "secret" not in text and "private" not in text and '"page"' not in text


def test_an_account_without_pages_gets_a_forecast_from_the_seed(tmp_path, monkeypatch):
    r = rates()
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"parts": {"user2/P/1": {"pools": r["pools"], "fixed": r["fixed"]}}}))
    monkeypatch.setattr(R, "SEED", seed)
    monkeypatch.setattr(R, "account", lambda: "user3")
    got = R.from_pages(str(tmp_path / "none" / "*" / "*.jsonl"))
    out = F.forecast([F.Step("s1")], got, models=MODELS, prices=PRICES, lim=HOLD, cheap=True, depends=False)
    assert out["verdict"] != "too few records" and out["p50"] is not None


# ---- calibration, outside the driver ----

def _refresh(tmp_path, monkeypatch, own_jobs, own_passes, seed_passes):
    from agents import forecast_backtest as B
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"parts": {}, "backtest": {"jobs": 30, "passes": seed_passes, "p90_exceeded": 0.3}}))
    monkeypatch.setattr(B, "run", lambda **kw: {"rows": []})
    monkeypatch.setattr(B, "summary", lambda res: {"jobs": own_jobs, "gate": {"passes": own_passes, "p90_exceeded": 0.1}})
    return FR.refresh(rates_path=tmp_path / "r.json", calibration_path=tmp_path / "c.json", pattern=str(tmp_path / "*.jsonl"),
                      seed_path=seed)


def test_with_twenty_own_proves_the_own_backtest_decides(tmp_path, monkeypatch):
    cal = _refresh(tmp_path, monkeypatch, 25, False, True)
    assert cal["source"] == "own" and cal["passes"] is False
    assert json.loads((tmp_path / "c.json").read_text())["passes"] is False and (tmp_path / "r.json").exists()


def test_with_fewer_own_proves_the_seeds_backtest_decides(tmp_path, monkeypatch):
    cal = _refresh(tmp_path, monkeypatch, 5, False, True)
    assert cal["source"] == "seed" and cal["passes"] is True and cal["ownJobs"] == 5


def test_without_a_calibration_file_the_seed_decides(tmp_path):
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"backtest": {"jobs": 19, "passes": False}}))
    assert FR.calibration(tmp_path / "missing.json", seed) == {"source": "seed", "jobs": 19, "passes": False}


def test_an_unreliable_forecast_with_enough_records_says_it_is_uncertain():
    out = fc([F.Step("s1")], calibrated=False)
    assert out["line"].endswith("· this prediction is uncertain") and "calibrated" not in out["line"]
    assert "uncertain" not in fc([F.Step("s1")])["line"]


def test_the_refresh_starts_only_when_stale_and_never_twice(tmp_path, monkeypatch):
    started = []

    async def fake_exec(*args, **kw):
        started.append(args)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    fresh, lock = tmp_path / "rates.json", tmp_path / "lock"
    fresh.write_text("{}")
    assert asyncio.run(FR.start_if_stale(lambda *a: None, rates_path=fresh, lock=lock)) is False
    old = tmp_path / "old.json"
    old.write_text("{}")
    import os
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    lock.write_text("1")
    assert asyncio.run(FR.start_if_stale(lambda *a: None, rates_path=old, lock=lock)) is False      # one is running
    lock.unlink()
    assert asyncio.run(FR.start_if_stale(lambda *a: None, rates_path=old, lock=lock)) is True
    assert started and started[0][:3] == ("nice", "-n", "10") and "agents.forecast_refresh" in started[0]
    assert FR.take_lock(lock) and not FR.take_lock(lock)


def test_the_driver_reads_files_and_never_runs_the_backtest():
    import subprocess
    import sys
    code = ("import sys, agents.forecast_live, agents.driver; "
            "print('agents.forecast_backtest' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(R.ROOT))
    assert out.stdout.strip() == "False", out.stderr[-400:]


# ---- in a user's words ----

def test_the_line_has_no_jargon():
    lines = [fc([F.Step(f"s{i}", state="failed1") for i in range(1, 8)], r=rates(q1=0.0, splits=False), fixed_spent=1.8,
                lim=F.Limits(hold=1.0, part=13.52, day=27.04))["line"],
             fc([F.Step("s1", state="done")], fixed_spent=0.3)["line"],
             fc([F.Step(f"s{i}") for i in range(1, 4)], r=rates(q1=0.3))["line"]]
    assert lines[0].startswith("this run likely does not finish unattended: ") and \
        "out of 10 runs like this trigger the automatic spending hold" in lines[0]
    assert lines[1].startswith("likely finishes unattended: 10 out of 10 runs like this finish before the automatic spending hold")
    assert "this proof plan likely needs about" in lines[2]
    for line in lines:
        for word in ("past the hold", "binds", "rests on", "split", "to come", "calibrated", "pooled"):
            assert word not in line, (word, line)
