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
    (tmp_path / "new" / "header.json").write_text(json.dumps({**h, "lean_threads": 4, "slots": 4}))
    assert "Lean on 4 threads, 4 cold Lean runs at once" in bench.report_text([tmp_path / "new"])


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


# ---- simulated machines and memory ----------------------------------------------------------------------------------

def test_a_machine_caps_its_slice_and_no_machine_opens_it_again():
    assert bench.slice_properties(bench.MACHINES["16gb"]) == ["MemoryMax=15G", "MemorySwapMax=0", "CPUQuota=800%"]
    assert bench.slice_properties(bench.MACHINES["32gb"]) == ["MemoryMax=31G", "MemorySwapMax=0", "CPUQuota=800%"]
    assert bench.slice_properties(None) == ["MemoryMax=infinity", "MemorySwapMax=infinity", "CPUQuota="]
    assert (bench.MACHINES["16gb"]["repls"], bench.MACHINES["32gb"]["repls"]) == (1, 2)


def test_a_machine_kernel_reads_its_own_copies_and_is_asked_for_its_pool(tmp_path):
    files = {"lean": tmp_path / "lean", "mathlib": tmp_path / "mathlib", "elan": tmp_path / "elan"}
    env = bench.Worker(0, 1, "s-bench0.slice", tmp_path / "log", bench.MACHINES["32gb"], files).env()
    assert env["STEVIN_KERNEL_SLICE"] == "s-bench0.slice"
    assert env["STEVIN_KERNEL_PROJECT"] == str(tmp_path / "lean")
    assert env["STEVIN_MATHLIB_PROJECT"] == str(tmp_path / "mathlib")
    assert env["ELAN_HOME"] == str(tmp_path / "elan")
    assert env["STEVIN_KERNEL_DERIVE"] == "1", "its numbers from the machine alone, never the account's"
    plain = bench.Worker(0, 1, "s-bench0.slice", tmp_path / "log").env()
    assert "STEVIN_KERNEL_PROJECT" not in plain and "STEVIN_KERNEL_DERIVE" not in plain


def test_the_header_records_the_kernels_numbers_of_its_machine():
    assert bench.kernel_numbers(bench.MACHINES["16gb"], {"slots": 32}) == \
        {"slots": 4, "lean_threads": 4, "repl_threads": 4, "alone": False}
    assert bench.kernel_numbers(bench.MACHINES["32gb"], {})["slots"] == 5
    assert bench.kernel_numbers(None, {"slots": 32, "lean_threads": 2})["slots"] == 32, "the server's own, set by hand"


def test_elan_names_a_toolchains_folder_so():
    assert bench.toolchain_dir("leanprover/lean4:v4.35.0\n") == "leanprover--lean4---v4.35.0"


def test_a_slices_memory_is_read_from_its_cgroup_files(tmp_path):
    (tmp_path / "memory.current").write_text(str(3 * 2 ** 30) + "\n")
    (tmp_path / "memory.peak").write_text(str(5 * 2 ** 30) + "\n")
    (tmp_path / "memory.stat").write_text("anon 1073741824\nfile 2147483648\nkernel 1000\n")
    (tmp_path / "memory.pressure").write_text("some avg10=0.00 avg60=0.00 avg300=0.00 total=2500000\n"
                                              "full avg10=0.00 avg60=0.00 avg300=0.00 total=1000000\n")
    m = bench.memory_sample(tmp_path)
    assert (m["cur"], m["anon"], m["file"], m["peak"], m["stall_us"]) == (3 * 2 ** 30, 2 ** 30, 2 * 2 ** 30, 5 * 2 ** 30, 2_500_000)
    assert bench.memory_sample(None) is None
    assert bench.memory_sample(tmp_path / "gone") is None


def test_a_statements_memory_fields_come_from_its_samples():
    g = 2 ** 30
    # 2 GiB for an hour, then 4 GiB for an hour (linear between samples); 90 s stalled in all
    s = [{"t": 0, "cur": 2 * g, "anon": g, "stall_us": 0}, {"t": 3600, "cur": 2 * g, "anon": g, "stall_us": 30_000_000},
         {"t": 3600, "cur": 4 * g, "anon": 3 * g, "stall_us": 30_000_000},
         {"t": 7200, "cur": 4 * g, "anon": 2 * g, "stall_us": 90_000_000}, None]
    f = bench.memory_fields(s)
    assert f == {"mem_peak_gib": 4.0, "mem_mean_gib": 3.0, "mem_gib_h": 6.0, "mem_anon_peak_gib": 3.0, "mem_stall_s": 90.0}
    assert bench.memory_fields([s[0]]) == {}
    assert "mem_stall_s" not in bench.memory_fields([{"t": 0, "cur": g}, {"t": 1, "cur": g}])


def test_a_machine_run_stops_before_its_machine_time_is_spent():
    # 7 machine-h done, two running 0.4 h each on average: 7.8 h expected, under 8
    assert bench.stop_reason(1.0, 0, 2, 0.1, 0, 10.0, None, 7 * 3600, 0.4 * 3600, 8 * 3600) is None
    assert bench.stop_reason(1.0, 0, 3, 0.1, 0, 10.0, None, 7 * 3600, 0.4 * 3600, 8 * 3600).startswith("machine time")
    # no CPU budget on a machine: CPU spent never stops it
    assert bench.stop_reason(1.0, 10 ** 9, 1, 0.1, 10 ** 6, 10.0, None, 0, 0, 8 * 3600) is None


def test_a_run_is_cut_to_a_smaller_machine_time_in_order():
    recs = [{"i": i, "usd": 0.1, "proving_cpu_s": 100.0, "wall_s": 1800.0} for i in range(6)]
    assert len(bench.within(recs, machine_h=1.6)) == 3
    assert len(bench.within(recs, machine_h=10, usd=0.25)) == 2


def test_a_run_needs_the_budget_of_its_kind(monkeypatch):
    import pytest
    monkeypatch.setattr(bench, "_run", lambda a: _done(a))
    with pytest.raises(SystemExit):
        bench.main(["run", "--machine", "none", "--usd", "1", "--out", "x"])                      # no --cpu-h
    with pytest.raises(SystemExit):
        bench.main(["run", "--machine", "none", "--cpu-h", "1", "--machine-h", "1", "--out", "x"])
    with pytest.raises(SystemExit):
        bench.main(["run", "--machine", "none", "--machine", "16gb", "--cpu-h", "1", "--out", "x"])
    with pytest.raises(SystemExit):
        bench.main(["run", "--cpu-h", "1", "--memory-gib", "200", "--out", "x"])                   # CPU budget on machines
    with pytest.raises(SystemExit):
        bench.main(["run", "--memory-gib", "10", "--out", "x"])                                    # no machine fits
    with pytest.raises(SystemExit):
        bench.main(["run", "--memory-gib", "200", "--wall-h", "0.2", "--out", "x"])               # less than one cap


async def _done(a):
    _seen.append(a)
    return 0

_seen: list = []


def test_by_default_both_machines_and_both_benchmarks_run_side_by_side_with_the_default_caps(monkeypatch):
    monkeypatch.setattr(bench, "_run", lambda a: _done(a))
    monkeypatch.setattr(bench.os, "cpu_count", lambda: 128)
    _seen.clear()
    assert bench.main(["run", "--memory-gib", "190", "--out", "x"]) == 0
    a = _seen[-1]
    assert (a.cap_usd, a.cap_wall_min, a.wall_h, a.cap_cpu_min) == (None, 12, 1.0, None)
    assert [[(t["machine"], t["bench"], t["n"]) for t in w] for w in a.waves] == \
        [[("16gb", "minif2f", 2), ("32gb", "minif2f", 2), ("16gb", "putnam", 2), ("32gb", "putnam", 2)]]
    t = bench.track_args(a, "32gb", "putnam", 2, ["16gb/minif2f"])
    assert (t.usd, t.machine_h, t.at_once) == (4.0, 1.6, 2)          # 2 machines × (60 − 12) min
    assert bench.track_args(a, "16gb", "minif2f", 2).usd == 2.0
    monkeypatch.setattr(bench, "_host_available", lambda: 100 * 2 ** 30)
    assert bench.main(["run", "--out", "x"]) == 0                     # 90 GiB of the host's 100: under one of each
    assert len(_seen[-1].waves) == 2


def test_the_schedule_goes_over_the_machines_then_the_benchmarks_then_the_statements():
    both, two = ["16gb", "32gb"], ["minif2f", "putnam"]
    shape = lambda ws: [[(t["machine"], t["bench"], t["n"]) for t in w] for w in ws]   # noqa: E731
    # one of each takes 2 × 15 + 2 × 31 = 92 GiB; another round would need 184, a third 276
    assert shape(bench.schedule(both, two, 100, 128)) == \
        [[("16gb", "minif2f", 1), ("32gb", "minif2f", 1), ("16gb", "putnam", 1), ("32gb", "putnam", 1)]]
    assert shape(bench.schedule(both, two, 250, 128)) == \
        [[("16gb", "minif2f", 3), ("32gb", "minif2f", 3), ("16gb", "putnam", 3), ("32gb", "putnam", 2)]]
    assert shape(bench.schedule(both, two, 250, 128, at_most=2))[0][0][2] == 2
    # 60 GiB: not all four, but both machine sizes at once, one benchmark after the other
    assert shape(bench.schedule(both, two, 60, 128)) == [[("16gb", "minif2f", 1), ("32gb", "minif2f", 1)],
                                                        [("16gb", "putnam", 1), ("32gb", "putnam", 1)]]
    # 40 GiB: one track at a time, the 16gb ones on two machines
    assert shape(bench.schedule(both, two, 40, 128)) == [[("16gb", "minif2f", 2)], [("32gb", "minif2f", 1)],
                                                        [("16gb", "putnam", 2)], [("32gb", "putnam", 1)]]
    # the cores bound it too: 16 cores are two machines
    assert len(bench.schedule(both, two, 1000, 16)) == 2
    import pytest
    with pytest.raises(ValueError):
        bench.schedule(both, two, 20, 128)


def test_tracks_started_in_the_same_second_count_their_own_calls_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(bench.time, "strftime", lambda *a: "1217172814")
    boards = [bench.board_name(m, b) for m in ("16gb", "32gb", None) for b in ("minif2f", "putnam")]
    assert len(set(boards)) == 6
    calls_of, log = bench._cache_run().calls_of, tmp_path / "stevin.jsonl"
    line = "prover prover: 10 in, 5 out (0 reasoning), $0.0100, 2.0 s"
    log.write_text("".join(json.dumps({"board": b, "page": "1", "ts": 1000 + i, "msg": line}) + "\n" for i, b in enumerate(boards)))
    assert [len(calls_of(b, "1", 0, log)) for b in boards] == [1] * 6


def test_a_tracks_machine_time_ends_it_within_its_wave():
    assert bench.track_machine_h(2, 1.0, 1, 12) == 1.6
    assert bench.track_machine_h(3, 1.0, 2, 12) == 0.9                # half an hour each wave, less the cap


def _machine_run(d, proved, machine="16gb"):
    _run_dir(d, proved)
    h = json.loads((d / "header.json").read_text())
    (d / "header.json").write_text(json.dumps({**h, "cpu_h": None, "cap_cpu_min": None, "machine_h": 2,
                                               "machine": bench.MACHINES[machine], "kernel_repls": None}))
    rows = [{"i": i, "id": f"p{i}", "proved": bool(p), "usd": 0.1, "wall_s": 900.0, "proving_cpu_s": 400.0,
             "certificate_cpu_s": 0.0, "mem_peak_gib": 5.0 + i, "mem_mean_gib": 4.0, "mem_gib_h": 1.0,
             "mem_anon_peak_gib": 4.5, "mem_stall_s": 9.0, "repls": {"started": i + 1, "reused": i}} for i, p in enumerate(proved)]
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_the_report_renders_a_machine_run_with_its_memory_and_an_old_run_without(tmp_path):
    _machine_run(tmp_path / "m" / "minif2f", [1, 0, 1, 1])
    _run_dir(tmp_path / "old" / "minif2f", [1, 0])
    m = bench.report_text([tmp_path / "m" / "minif2f"])
    assert "budget $10 and 2 machine-h" in m
    assert "each a 16gb machine (15 GiB for its Lean, no swap, 8 cores" in m
    assert "(the kernel has no REPL pool yet" in m
    assert "| 1.00 | 8.00 | 4.50 | 4.00 | 4.00 | 1.33 | 1.0% |" in m   # 4 × 900 s; peak 8, own 4.5; 4 GiB-h; 3 proved; 36 s of 3600
    assert "| machine-h | proved |\n|---|---|\n| 0.25 | 1 |\n| 0.50 | 1 |\n| 0.75 | 2 |\n| 1.00 | 3 |" in m
    assert "started 4; reused 3" in m
    assert "Wall-clock time includes the model services' latency" in m
    assert "CPU-min and" not in m                                       # no CPU cap per statement on a machine
    old = bench.report_text([tmp_path / "old" / "minif2f"])
    assert "budget $10 and 1 CPU-h" in old
    assert "Memory: not measured" in old
    assert "no simulated machine" in old
    assert "| machine-h | proved |" not in old
    # a machine run cut to the old budget by its CPU: 400 CPU-s each, 0.25 CPU-h buys two
    cut = bench.report_text([tmp_path / "m" / "minif2f"], usd=5, cpu_h=0.25)
    assert "| 2 | 1 | 50% |" in cut and "cut to $5 and 0.25 CPU-h and 2 machine-h by the report" in cut


def test_runs_on_different_machines_are_not_compared(tmp_path):
    _machine_run(tmp_path / "a" / "minif2f", [1, 0], "16gb")
    _machine_run(tmp_path / "b" / "minif2f", [1, 1], "32gb")
    _machine_run(tmp_path / "c" / "minif2f", [0, 1], "32gb")
    text = bench.report_text([tmp_path / "a" / "minif2f", tmp_path / "b" / "minif2f"])
    assert "## Not compared" in text and "16gb, 32gb" in text and "McNemar" not in text
    assert "McNemar" in bench.report_text([tmp_path / "b" / "minif2f", tmp_path / "c" / "minif2f"])


def test_a_kernel_works_in_the_project_its_machine_names(tmp_path, monkeypatch):
    from kernel import service
    monkeypatch.delenv("STEVIN_KERNEL_PROJECT", raising=False)
    assert service.project_dir() == service.LEAN
    monkeypatch.setenv("STEVIN_KERNEL_PROJECT", str(tmp_path))
    assert service.project_dir() == tmp_path


def test_a_run_of_tracks_is_reported_as_its_tracks_with_an_overview(tmp_path):
    waves = [[{"machine": m, "bench": b, "n": 2} for b in ("minif2f", "putnam") for m in ("16gb", "32gb")]]
    (tmp_path / "plan.json").write_text(json.dumps({"waves": waves}))
    for k, t in enumerate(waves[0]):
        d = tmp_path / t["machine"] / t["bench"]
        _machine_run(d, [1, 0, k % 2], t["machine"])
        h = json.loads((d / "header.json").read_text())
        (d / "header.json").write_text(json.dumps({**h, "bench": t["bench"], "name": bench.BENCHES[t["bench"]]["name"],
                                                   "alongside": ["16gb/minif2f", "32gb/minif2f", "16gb/putnam", "32gb/putnam"],
                                                   "overhead_shared": True, "at_once": 2,
                                                   "started": "2026-12-17 18:00:00 +0100", "ended": "2026-12-17 18:58:00 +0100"}))
    text = bench.report_text([tmp_path])
    assert "## Overview" in text
    assert "| 16gb/minif2f | 2 | 3 | 1 | 33% |" in text and "| 32gb/putnam | 2 | 3 | 2 | 67% |" in text
    assert "| 58 min |" in text
    assert "Tracks ran side by side (16gb/minif2f, 32gb/minif2f, 16gb/putnam, 32gb/putnam)" in text
    assert "## Not compared" in text and "of different benchmarks" in text and "McNemar" not in text


def test_two_benchmarks_on_one_machine_are_not_compared(tmp_path):
    _machine_run(tmp_path / "a" / "minif2f", [1, 0])
    _machine_run(tmp_path / "a" / "putnam", [1, 1])
    for b in ("minif2f", "putnam"):
        h = json.loads((tmp_path / "a" / b / "header.json").read_text())
        (tmp_path / "a" / b / "header.json").write_text(json.dumps({**h, "bench": b}))
    text = bench.report_text([tmp_path / "a" / "minif2f", tmp_path / "a" / "putnam"])
    assert "of different benchmarks (minif2f, putnam)" in text and "McNemar" not in text


def test_a_targeted_run_takes_the_named_statements_of_its_track_in_the_fixed_order():
    from types import SimpleNamespace
    order = ["a", "b", "c", "d"]
    assert bench.chosen(order, SimpleNamespace(ids="", limit=0)) == order
    assert bench.chosen(order, SimpleNamespace(ids="d, b,putnam_x", limit=0)) == ["b", "d"]     # the fixed order kept
    assert bench.chosen(order, SimpleNamespace(ids="d,b,a", limit=2)) == ["a", "b"]
    assert bench.chosen(order, SimpleNamespace(ids="putnam_x", limit=0)) == []                  # another track's


def test_a_statement_may_spend_a_quarter_of_its_track_unless_a_cap_is_given():
    """The statement's cap guards against a runaway eating the others' budget; the track's money is the run's limit."""
    from types import SimpleNamespace
    assert bench.statement_cap(SimpleNamespace(cap_usd=None, usd=None), "minif2f") == 0.5
    assert bench.statement_cap(SimpleNamespace(cap_usd=None, usd=None), "putnam") == 1.0
    assert bench.statement_cap(SimpleNamespace(cap_usd=None, usd=1.0), "putnam") == 0.25
    assert bench.statement_cap(SimpleNamespace(cap_usd=0.15, usd=None), "putnam") == 0.15
