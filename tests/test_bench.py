"""scripts/bench.py: the statements as pages, the fixed order, the budget's stop, the statistics and the report."""
import importlib.util
import json
from pathlib import Path

from server.store import fold, validate

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("bench", ROOT / "scripts" / "bench.py")
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

PUTNAM = """import Mathlib

open Metric Set

abbrev putnam_1970_a3_solution : ℕ × ℕ := sorry
-- (3, 1444)
/--
Find the length of the longest run of equal nonzero digits a square can end in.
-/
theorem putnam_1970_a3
(L : ℕ → ℕ) :
L 0 = 0 :=
sorry
"""

MINIF2F = """import Mathlib
set_option maxHeartbeats 400000

open BigOperators Real Nat Topology Rat

theorem amc12_2000_p6 (p q : ℕ) (h₀ : Nat.Prime p ∧ Nat.Prime q) : p * q - (p + q) ≠ 194 := by sorry
"""


def test_a_putnam_file_is_wrapped_with_its_answer_filled():
    lean, thm = bench.wrap(PUTNAM)
    assert thm == "putnam_1970_a3"
    assert "abbrev putnam_1970_a3_solution : ℕ × ℕ := (3, 1444)\n" in lean
    assert lean.startswith("import Mathlib\n\nnamespace Page\n\nopen Metric Set\n")
    assert lean.rstrip().endswith("L 0 = 0 := by sorry\n\nend Page")
    assert lean.count("sorry") == 1
    assert bench.informal(lean).startswith("Find the length of the longest run")


def test_a_minif2f_file_loses_its_heartbeat_option():
    lean, thm = bench.wrap(MINIF2F)
    assert thm == "amc12_2000_p6"
    assert "set_option" not in lean
    assert lean.startswith("import Mathlib\n\nnamespace Page\n\nopen BigOperators")
    assert lean.rstrip().endswith("≠ 194 := by sorry\n\nend Page")


def test_the_page_is_one_valid_row_with_its_statement_not_yet_signed():
    lean, thm = bench.wrap(MINIF2F)
    evs = bench.page_log({"id": "amc12_2000_p6", "theorem": thm, "lean": lean, "informal": ""}, "Bench1", "3", 1_000)
    assert evs[0] == {"type": "format", "id": "format", "version": evs[0]["version"]}
    for e in evs[1:]:
        assert validate(e) is None, e
    st = fold([dict(e, seq=i) for i, e in enumerate(evs[1:], 1)])
    [row] = st["claims"]
    assert row["short"] == "amc12-2000-p6" and row["statementId"] == evs[-1]["id"]
    assert not row.get("signedStatementId")
    assert evs[-1]["name"] == "CAmc122000P6V1" and evs[-1]["theorem"] == "amc12_2000_p6"


def test_every_short_name_is_one_the_store_takes():
    import re
    for sid in ("mathd_numbertheory_221", "numbertheory_4x3m7y3neq2003", "putnam_1962_a2", "2020_p1",
                "amc12a_2021_p8_and_a_name_much_longer_than_thirty_one"):
        assert re.match(r"^[a-z][a-z0-9-]{0,30}$", bench.short_of(sid)), sid


def test_proved_means_an_accepted_certificate_of_that_statement():
    sid = "st-1"
    evs = [{"type": "certificate", "statementId": "st-0", "accepted": True, "seconds": {"comparator": 9.0}},
           {"type": "certificate", "statementId": sid, "accepted": False, "seconds": {"comparator": 5.0}}]
    assert bench.outcome(evs, sid)["proved"] is False
    evs.append({"type": "certificate", "statementId": sid, "accepted": True, "seconds": {"comparator": 40.2, "lean4lean": 41.0}})
    got = bench.outcome(evs, sid)
    assert got["proved"] is True and got["certificates"] == 2 and got["certificate_s"] == 41.0


def test_the_order_is_fixed_by_its_seed():
    ids = [f"p{i}" for i in range(50)]
    a = bench.make_order(ids, 0)
    assert a == bench.make_order(list(reversed(ids)), 0)
    assert a != bench.make_order(ids, 1)
    assert sorted(a) == sorted(ids)


def test_the_run_stops_starting_statements_before_the_budget_is_spent():
    # $9 spent, two running at $0.40 each on average: $9.80 expected, under $10
    assert bench.stop_reason(9.0, 100, 2, 0.4, 30, 10.0, 3600) is None
    # three running would reach it
    assert bench.stop_reason(9.0, 100, 3, 0.4, 30, 10.0, 3600).startswith("money")
    assert bench.stop_reason(1.0, 3500, 1, 0.1, 120, 10.0, 3600).startswith("CPU")


def test_the_report_counts_the_prefix_without_a_gap():
    recs = [{"i": 0, "id": "a", "proved": True}, {"i": 1, "id": "b", "proved": False}, {"i": 3, "id": "d", "proved": True}]
    assert [r["id"] for r in bench.prefix(recs)] == ["a", "b"]


def test_wilson_and_mcnemar_against_known_values():
    lo, hi = bench.wilson(7, 10)
    assert round(lo, 3) == 0.397 and round(hi, 3) == 0.892
    assert bench.wilson(0, 0) == (0.0, 1.0)
    assert bench.mcnemar(0, 0) == 1.0
    assert round(bench.mcnemar(1, 9), 4) == 0.0215          # 2 · (1 + 10) / 1024
    assert bench.mcnemar(5, 5) == 1.0


def _run_dir(d, proved):
    d.mkdir(parents=True)
    (d / "header.json").write_text(json.dumps({"name": "miniF2F (test)", "commit": "0123456789ab", "started": "today", "usd": 10,
                                               "cpu_h": 1, "at_once": 4, "cap_usd": 0.5, "cap_cpu_min": 10, "cap_wall_min": 30,
                                               "stop": "money", "models": {"prover": {"model": "m"}}}))
    rows = [{"i": i, "id": f"p{i}", "proved": bool(p), "usd": 0.6, "wall_s": 60, "proving_cpu_s": 400.0,
             "certificate_cpu_s": 50.0 * p} for i, p in enumerate(proved)]
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_runs_of_one_benchmark_are_told_apart_by_their_run(tmp_path):
    _run_dir(tmp_path / "main" / "minif2f", [1, 0])
    _run_dir(tmp_path / "pr" / "minif2f", [1, 1])
    text = bench.report_text([tmp_path / "main" / "minif2f", tmp_path / "pr" / "minif2f"])
    assert "## miniF2F (test): main/minif2f" in text
    assert "| | main/minif2f | pr/minif2f |" in text
    assert "only main/minif2f 0, only pr/minif2f 1" in text
    assert bench.run_labels([tmp_path / "x" / "a", tmp_path / "x" / "b"]) == ["a", "b"]
    assert bench.run_labels([tmp_path / "a"]) == ["a"]


def test_the_report_says_how_many_threads_lean_ran_on(tmp_path):
    _run_dir(tmp_path / "old", [1])
    _run_dir(tmp_path / "new", [1])
    h = json.loads((tmp_path / "new" / "header.json").read_text())
    (tmp_path / "new" / "header.json").write_text(json.dumps({**h, "lean_threads": 2}))
    text = bench.report_text([tmp_path / "old", tmp_path / "new"])
    assert "Lean on every hardware thread (a run from before `[kernel] lean_threads`)" in text
    assert "Lean on 2 threads" in text


def test_the_report_renders_one_run_and_a_comparison(tmp_path):
    for name, proved in (("a", [1, 0, 1, 1, 0]), ("b", [1, 1, 1, 0, 0])):
        d = tmp_path / name
        d.mkdir()
        (d / "header.json").write_text(json.dumps({"name": "miniF2F (test)", "commit": "0123456789ab", "started": "today", "usd": 10,
                                                   "cpu_h": 1, "at_once": 4, "cap_usd": 0.5, "cap_cpu_min": 10, "cap_wall_min": 30,
                                                   "stop": "money",
                                                   "models": {"prover": {"model": "m"}}}))
        rows = [{"i": i, "id": f"p{i}", "proved": bool(p), "usd": 0.6, "wall_s": 60, "proving_cpu_s": 400.0,
                 "certificate_cpu_s": 50.0 * p} for i, p in enumerate(proved)]
        (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    text = bench.report_text([tmp_path / "a", tmp_path / "b"])
    assert "| 5 | 3 | 60% |" in text
    assert "| 0.60 | 1 |" in text and "| 1.80 | 2 |" in text      # the anytime table: proved after $0.60 and after $1.80
    assert "| 0.50 | 3 |" in text                                  # 0.5 CPU-h is reached at the fifth statement of 400 CPU-s
    assert "| 0.56 | 3 |" in text                                  # the end: 2000 CPU-s, three proved
    assert "| 0.56 | 0.04 |" in text                               # 2000 proving CPU-s; 150 of certificates
    assert "Compared on the common prefix of 5 statements" in text
    assert "Both 2, only a 1, only b 1, neither 1; exact McNemar p = 1.000." in text


def test_a_slice_is_found_where_systemd_nests_it(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "_user_cgroup", lambda: tmp_path)
    d = tmp_path / "stevin.slice" / "stevin-wt5.slice" / "stevin-wt5-kernel.slice" / "stevin-wt5-kernel-bench3.slice"
    d.mkdir(parents=True)
    assert bench._cgroup_of_slice("stevin-wt5-kernel-bench3.slice") == d
    assert bench._cgroup_of_slice("stevin-wt5-kernel-bench4.slice") is None


def test_a_run_is_cut_to_a_smaller_budget_in_order():
    recs = [{"i": i, "usd": 1.0, "proving_cpu_s": 1800.0} for i in range(6)]
    assert len(bench.within(recs, usd=3.5)) == 3
    assert len(bench.within(recs, cpu_h=2)) == 4
    assert len(bench.within(recs, usd=10, cpu_h=1)) == 2
    assert bench.within(recs) == recs


def test_a_unit_on_many_cores_is_a_burst(tmp_path, monkeypatch):
    unit = tmp_path / "stevin-k-1.service"
    unit.mkdir()
    (unit / "cgroup.procs").write_text("")
    clock, used = [0.0], [0]
    monkeypatch.setattr(bench, "_cgroup_of_slice", lambda name: tmp_path)
    monkeypatch.setattr(bench, "_usage_us", lambda p: used[0])
    monkeypatch.setattr(bench.time, "monotonic", lambda: clock[0])
    m = bench.SliceMeter("x.slice")
    for dt, cpu in [(1, 1.0), (1, 1.0), (1, 14.0), (1, 14.0), (1, 0.5), (1, 12.0), (1, 1.0)]:
        clock[0] += dt
        used[0] += int(cpu * 1e6)
        m.sample()
    assert m.bursts() == (2, 40.0)                 # two stretches above four cores: 14 + 14, then 12
