"""The Mathlib coverage spike's scoring and extraction (agents/coverage_spike.py)."""

from pathlib import Path

import pytest

from agents import coverage_spike as cs


def step(node, page, costly, plan="p", split=False, cheap=False):
    return {"node": node, "page": page, "plan": plan, "costly": costly, "split": split, "cheap": cheap}


def test_auc_orders_and_ties():
    assert cs.auc([(2, True), (0, False)]) == 1.0
    assert cs.auc([(0, True), (2, False)]) == 0.0
    assert cs.auc([(1, True), (1, False)]) == 0.5
    assert cs.auc([(1, True)]) is None


def test_within_plan_auc_ignores_pairs_across_plans():
    # across plans the call is perfect, within each plan it says nothing
    xs = [(2, True, "a"), (2, False, "a"), (0, True, "b"), (0, False, "b")]
    assert cs.within_auc(xs) == (0.5, 2)


def test_kappa():
    assert cs.kappa(["present", "missing"], ["present", "missing"]) == 1.0
    assert cs.kappa(["present"] * 4, ["present"] * 4) == 1.0
    assert abs(cs.kappa(["present", "missing", "present", "missing"], ["missing", "present", "present", "missing"])) < 1e-9


def test_lopo_brier_beats_the_base_rate_only_when_the_call_predicts():
    good = [("missing", True, f"g{i}") for i in range(6)] + [("present", False, f"g{i}") for i in range(6)]
    b, base = cs.lopo_brier(good)
    assert b < base
    useless = [("present", i % 2 == 0, f"g{i}") for i in range(12)]
    b, base = cs.lopo_brier(useless)
    assert b == pytest.approx(base, abs=0.01)


def test_tertiles_leave_the_page_out():
    steps = [step(f"n{i}", f"P{i % 3}", False) for i in range(9)]
    rows = {f"n{i}": {"score": i / 10} for i in range(9)}
    calls = cs.tertile_calls(steps, rows)
    assert calls["n8"] == "present" and calls["n0"] == "missing"


def test_reliable_needs_auc_interval_and_brier():
    steps = [step(f"m{i}", f"P{i}", True) for i in range(10)] + [step(f"c{i}", f"P{i}", False) for i in range(10)]
    calls = {**{f"m{i}": "missing" for i in range(10)}, **{f"c{i}": "present" for i in range(10)}}
    r = cs.score_one(steps, calls)
    assert r["auc"] == 1.0 and cs.reliable(r)
    flat = {s["node"]: "present" for s in steps}
    assert not cs.reliable(cs.score_one(steps, flat))


def test_node_class_as_tree_costs():
    assert cs.node_class({"state": "closed"}, 0, False) == "round1-closed"
    assert cs.node_class({"state": "closed"}, 0, True) == "round2-closed"
    assert cs.node_class({"state": "open"}, 3, True) == "split"
    assert cs.node_class({"state": "open", "why": "search stopped"}, 0, False) == "censored"
    assert cs.node_class({"state": "searching"}, 0, False) == "censored"
    assert cs.node_class({"state": "open"}, 0, False) == "round1-open"
    assert cs.node_class({"state": "superseded"}, 0, False) == "superseded"


def test_exact_source_and_statement():
    lean = "import Mathlib\nnamespace Page\ndef d := 1\ntheorem t_s1 (x : Nat) : x = x := by sorry\nend Page\n"
    assert "by exact?" in cs.exact_source(lean) and "sorry" not in cs.exact_source(lean)
    assert cs.exact_source("theorem t : True := trivial") is None
    assert cs.statement_of(lean, "t_s1") == "theorem t_s1 (x : Nat) : x = x"


def test_parse_call():
    assert cs.parse_call('{"coverage": "near", "declarations": ["A.b"], "why": "w"}')["call"] == "near"
    assert cs.parse_call("I think it is missing.")["call"] == "missing"
    assert cs.parse_call("no idea")["call"] is None


@pytest.mark.slow
def test_scores_over_the_recorded_calls():
    """The spike's tables from the recorded call files, written to the measurement file (no model, no kernel)."""
    d = cs.DIR
    if not (d / "steps.jsonl").exists() or not list((d / "calls").glob("*.jsonl")):
        pytest.skip("no recorded spike in this checkout")
    text = cs.score(d)
    (d / "score.tsv").write_text(text)
    assert "A-deepseek" in text and "AUC" in text
