"""The Prove forecast, pure (agents/forecast.py). Fixed rates, a fixed seed."""

from agents import forecast as F
from agents import forecast_rates as R

OPUS, SONNET, DS, ASTRA = "anthropic/claude-opus-5.5", "anthropic/claude-sonnet-5.5", "deepseek/deepseek-v4.1-flash", "openai/gpt-6-astra"
PRICES = {OPUS: {"in_price": 4e-6, "out_price": 20e-6, "cache_read": 0.2e-6, "cache_write": 5e-6},
          SONNET: {"in_price": 2e-6, "out_price": 10e-6, "cache_read": 0.1e-6, "cache_write": 2.5e-6},
          DS: {"in_price": 0.045e-6, "out_price": 0.5e-6, "cache_read": 0.018e-6},
          ASTRA: {"in_price": 10e-6, "out_price": 50e-6, "cache_read": 1e-6, "cache_write": 12.5e-6}}
MODELS = {"model": OPUS, "prover": DS, "critic": ASTRA}
HOLD = F.Limits(hold=5.41, part=13.52, day=27.04)


def sample(cost, *, sheet_out=0, prover_out=1000, seconds=60.0):
    """A node's money with its tokens: an attack on Astra, the prover on DeepSeek, a sheet on Opus when it had one."""
    tags = {"critic.attack": {"cost": 0.03, "in": 3000, "cached": 0, "cacheWrite": 0, "out": 0, "model": ASTRA},
            "prover": {"cost": 0.002, "in": 16000, "cached": 0, "cacheWrite": 0, "out": prover_out, "model": DS}}
    if sheet_out:
        tags["planner.sheet"] = {"cost": round(sheet_out * 20e-6 + 14000 * 4e-6, 5), "in": 14000, "cached": 0, "cacheWrite": 0,
                                 "out": sheet_out, "model": OPUS}
    rest = cost - sum(t["cost"] for t in tags.values())
    if rest > 0:
        tags["planner.toolkit"] = {"cost": round(rest, 5), "in": int(rest / 4e-6), "cached": 0, "cacheWrite": 0, "out": 0, "model": OPUS}
    return {"cost": cost, "seconds": seconds, "tags": tags, "page": "t/1"}


def rates(q1=0.05, splits=True):
    P = {"leaf": {"round1-closed": 80, "round2-closed": 12, "round2-open": 7},
         "q": {"1": [int(q1 * 100), 100], "2": [int(q1 * 100), 100], "3": [0, 50]},
         "b": [6, 6, 6] if splits else [],
         "nodes": {"round1-closed": [sample(0.04), sample(0.03), sample(0.05)],
                   "round2-closed": [sample(0.45, sheet_out=19000), sample(0.40, sheet_out=17000)],
                   "round2-open": [sample(1.40, sheet_out=19000), sample(1.20, sheet_out=18000)]},
         "splitOwn": [sample(1.1, sheet_out=19000)] if splits else [], "closedFromKids": [2, 12], "coverage": {}}
    fixed = [{"cost": 1.8, "seconds": 120.0, "tags": None, "page": "t/1", "byTag": True}]
    return {"pools": {"cheap": P, f"{OPUS}|{DS}": P}, "fixed": {"cheap": fixed, f"{OPUS}|{DS}": fixed}}


def fc(steps, *, r=None, lim=HOLD, models=MODELS, cheap=True, **kw):
    return F.forecast(steps, r or rates(), models=models, prices=PRICES, lim=lim, cheap=cheap, depends=kw.pop("depends", False), **kw)


def test_a_fixed_ledger_and_plan_give_a_fixed_verdict():
    steps = [F.Step(f"s{i}") for i in range(1, 6)]
    a, b = fc(steps), fc(steps)
    assert a == b and a["verdict"] and a["line"]
    assert a["p10"] <= a["p50"] <= a["p90"]


def test_a_plan_with_no_steps_fits():
    out = fc([], fixed_spent=10.0)
    assert out["verdict"] == "fits before the hold" and out["p90"] == 0 and out["sign"] is None


def test_a_censored_node_enters_no_class():
    evs = [{"type": "subgoal", "node": "n1", "level": 1, "state": "open", "why": "stopped while in its first search", "claimId": "c"},
           {"type": "subgoal", "node": "n2", "level": 1, "state": "closed", "claimId": "c"}]
    P = R.page_rates("t/1", evs)["pools"]["same"]
    assert P["leaf"] == {"round1-closed": 1} and len(P["nodes"]["censored"]) == 1 and P["q"]["1"] == [0, 1]


def test_f_by_tag_is_the_sum_of_its_tags_less_what_its_nodes_spent():
    bp = {"formaliser.tree": {"cost": 1.06}, "readback": {"cost": 0.32}, "verifier.steps": {"cost": 0.26},
          "planner.toolkit": {"cost": 0.80}, "planner.sheet": {"cost": 3.0}, "critic.attack": {"cost": 2.0}, "prover": {"cost": 0.4}}
    node_bp = {"planner.toolkit": {"cost": 0.65}, "planner.sheet": {"cost": 3.0}, "critic.attack": {"cost": 2.0}, "prover": {"cost": 0.4}}
    evs = [{"type": "subgoal", "node": "n1", "level": 1, "state": "closed", "claimId": "c", "ts": 1500},
           {"type": "told", "verb": "node", "node": "n1", "cost": 6.05, "byPurpose": node_bp, "claimId": "c", "ts": 1900},
           {"type": "told", "verb": "prove", "claimId": "c", "cost": 7.84, "seconds": 1.0, "ts": 2000, "byPurpose": bp}]
    f = R.page_rates("t/1", evs)["fixed"]["same"][0]
    assert round(f["cost"], 2) == round(1.06 + 0.32 + 0.26 + 0.15, 2) and f["byTag"]


def test_after_the_first_round_four_closed_steps_on_a_small_f_fit_before_the_hold():
    out = fc([F.Step(f"s{i}", state="done") for i in range(1, 5)], fixed_spent=0.3)
    assert out["verdict"] == "fits before the hold"
    assert out["line"].startswith("likely finishes unattended: 10 out of 10 runs like this finish before the automatic spending hold")


def test_groups3_c1_after_its_first_round_is_likely_past_the_hold_with_a_p10_within_it():
    steps = [F.Step("s1", state="done"), F.Step("s2", state="done")] + [F.Step(f"s{i}", state="failed1") for i in range(3, 8)]
    # $1.88 spent already (F and two first rounds): what is left before the hold is the hold less that
    lim = F.Limits(hold=5.41 - 1.88, part=13.52 - 1.88, day=27.04 - 1.88)
    out = fc(steps, r=rates(q1=0.0, splits=False), fixed_spent=1.8, lim=lim)
    assert out["verdict"] == "likely past the hold" and out["sign"] == "warn"
    assert out["p10"] <= lim.hold < out["p50"]
    assert "certainly" not in out["line"] and "runs like this" in out["line"]


def test_a_p10_above_what_is_left_today_is_not_today():
    steps = [F.Step(f"s{i}", state="failed1") for i in range(1, 8)]
    out = fc(steps, lim=F.Limits(hold=0.5, part=1.0, day=2.0), r=rates(q1=0.0, splits=False))
    assert out["verdict"] == "not today" and out["sign"] == "cross"


def test_a_step_closed_by_the_free_evidence_costs_nothing():
    a = fc([F.Step("s1", state="done")], fixed_spent=5.0)
    assert a["p90"] == 0


def test_sonnet_for_opus_halves_every_opus_stage():
    steps = [F.Step(f"s{i}", state="failed1") for i in range(1, 4)]
    r = rates(q1=0.0, splits=False)
    r["fixed"] = {}
    opus = fc(steps, r=r, fixed_spent=0.0)
    sonnet = fc(steps, r=r, models={**MODELS, "model": SONNET}, fixed_spent=0.0)
    assert 0.45 < sonnet["p50"] / opus["p50"] < 0.62            # the Opus stages halve; the attack and the prover stay
    # a longer output profile shows in the range
    long = rates(q1=0.0, splits=False)
    long["fixed"] = {}
    P = long["pools"]["cheap"]
    P["nodes"]["round2-open"] = [sample(2.5, sheet_out=60000)]
    P["nodes"]["round2-closed"] = [sample(1.5, sheet_out=50000)]
    assert fc(steps, r=long, fixed_spent=0.0)["p50"] > opus["p50"]


def test_one_model_for_planner_and_prover_drops_the_sheet_stage():
    m = F.Model(rates()["pools"]["cheap"], F.Pricing(MODELS, PRICES), False, __import__("random").Random(0))
    assert "round2-closed" not in dict(m.classes(1, "pending", None))


def test_a_controlled_prover_costs_no_money_and_shows_in_minutes():
    r = rates(q1=0.0, splits=False)
    r["fixed"] = {}
    steps = [F.Step("s1")]
    paid = fc(steps, r=r, fixed_spent=0.0)
    own = fc(steps, r=r, models={**MODELS, "prover": "local/qwen"}, controlled={"local/qwen"}, fixed_spent=0.0)
    assert own["p50"] <= paid["p50"] and own["minutes"][1] > 0
    s = r["pools"]["cheap"]["nodes"]["round1-closed"][0]
    usd_paid = F.Pricing(MODELS, PRICES).sample(s)[0]
    usd_own, secs, toks = F.Pricing({**MODELS, "prover": "local/qwen"}, PRICES, controlled=frozenset({"local/qwen"})).sample(s)
    assert round(usd_paid - usd_own, 4) == 0.002 and secs == 60.0 and toks["local/qwen"] == 17000


def test_a_model_with_no_record_falls_back_to_the_pool_and_says_so():
    out = fc([F.Step("s1")], models={**MODELS, "model": SONNET})
    assert "estimated from other models' records" in out["line"]


def test_old_records_without_by_purpose_are_priced_as_paid():
    r = rates()
    P = r["pools"]["cheap"]
    P["nodes"]["round1-closed"] = [{"cost": 0.07, "seconds": 10.0, "tags": None, "page": "old"}]
    p = F.Pricing({**MODELS, "model": SONNET}, PRICES)
    assert p.sample(P["nodes"]["round1-closed"][0])[0] == 0.07


def test_the_same_plan_under_10_and_100_dollars_a_day():
    steps = [F.Step(f"s{i}") for i in range(1, 8)]
    small = fc(steps, lim=F.Limits(hold=2.0, part=5.0, day=10.0))
    big = fc(steps, lim=F.Limits(hold=20.0, part=50.0, day=100.0))
    assert small["verdict"] != big["verdict"] and big["verdict"] == "fits before the hold"


def test_without_a_hold_the_bands_are_the_part_and_the_day():
    lim = F.limits({"hold": False, "left_before_hold": None, "weekly": {"left": 6.0, "day_usd": 27.0, "taken_usd": 0, "spent_day": 7.0,
                                                                       "part_end": 2000.0}}, now_s=1400.0)
    assert lim.hold is None and [b[0] for b in lim.bands()] == ["part", "day"] and lim.minutes == 10.0
    out = fc([F.Step("s1")], lim=lim)
    assert "hold" not in out["verdict"]


def test_a_token_quota_that_binds_is_named():
    lim = F.Limits(hold=50.0, part=100.0, day=200.0, tokens={DS: 1000})
    out = fc([F.Step(f"s{i}") for i in range(1, 4)], lim=lim)
    assert out["binding"] == f"{DS}'s token quota" and f"limited by {DS}'s token quota" in out["line"]


def test_a_part_ending_in_ten_minutes_moves_the_band():
    steps = [F.Step(f"s{i}", state="failed1") for i in range(1, 6)]
    r = rates(q1=0.0, splits=False)
    for xs in r["pools"]["cheap"]["nodes"].values():
        for s in xs:
            s["seconds"] = 900.0
    plenty = fc(steps, r=r, lim=F.Limits(hold=50.0, part=100.0, day=200.0, minutes=600.0))
    short = fc(steps, r=r, lim=F.Limits(hold=50.0, part=100.0, day=200.0, minutes=10.0))
    assert plenty["verdict"] == "fits before the hold" and short["verdict"] == "likely past the half day's end"
    assert short["binding"] == "the end of this half day"
    assert short["line"].startswith("likely does not finish before this half day ends")


def test_limits_from_the_daily_report():
    lim = F.limits({"hold": True, "left_before_hold": 3.0, "left_today": 20.0, "mode": "daily"})
    assert (lim.hold, lim.part, lim.day) == (3.0, 20.0, 20.0) and [b[0] for b in lim.bands()] == ["hold", "part"]


def test_the_steps_the_verdict_rests_on_and_what_the_tree_can_grow_to():
    steps = [F.Step("s1", state="done"), F.Step("s2", state="failed1"), F.Step("s3")]
    out = fc(steps, r=rates(q1=0.3), fixed_spent=1.8, depends=True, lim=F.Limits(hold=2.5, part=13.52, day=27.04))
    assert out["growth"] == 36 and "and up to 36 more if steps prove too hard to prove in one go" in out["line"]
    assert "this proof plan likely needs about" in out["line"] and "split" not in out["line"]
    assert set(out["depends"]) <= {"s2", "s3"}


def test_costly_steps_are_the_ones_facts_show():
    nodes = [{"node": "a", "level": 1, "item": "s1", "state": "closed", "cost": 0.04},
             {"node": "b", "level": 1, "item": "s2", "state": "closed", "round": 2, "cost": 0.45},
             {"node": "c", "level": 1, "item": "s3", "state": "planned", "cost": 1.1},
             {"node": "d", "level": 2, "parentNode": "c", "state": "searching"},
             {"node": "e", "level": 1, "item": "s4", "state": "searching", "coverage": {"call": "missing"}},
             {"node": "f", "level": 1, "item": "s5", "state": "searching", "coverage": {"call": "present"}}]
    got = F.costly_steps(nodes)
    assert set(got) == {"s2", "s3", "s4"} and got["s3"]["why"] == "broken into 1 smaller steps" and got["s4"]["predicted"]
    assert not got["s2"]["predicted"]


def test_without_limits_the_range_alone():
    out = fc([F.Step("s1")], lim=F.Limits())
    assert out["verdict"] == "no limit read" and out["sign"] is None and out["line"].startswith("no budget could be read · likely $")


@__import__("pytest").mark.slow
def test_the_backtest_over_the_recorded_pages_writes_its_tables(tmp_path):
    import glob
    import pytest
    from agents import forecast_backtest as B
    if not glob.glob(str(B.ROOT / "server" / "pages" / "*" / "*.jsonl")):
        pytest.skip("no recorded pages in this checkout (a copy of the slow suite)")
    s = B.write(B.run(draws=200), tmp_path)
    assert (tmp_path / "jobs.tsv").exists() and (tmp_path / "summary.json").exists()
    assert s["jobs"] >= 0 and set(s["first"]["calibration"]) == {10, 50, 90} and "passes" in s["gate"]
