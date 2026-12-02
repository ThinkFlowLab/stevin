"""kernel/certificate.parse_lake_comparator on transcripts recorded from Lean v4.35.0's `lake comparator`: each failure
kind at the step today's checker names it."""

import re
from pathlib import Path

import pytest

from kernel.certificate import certificate_accepted, classify_failure, parse_lake_comparator

FIX = Path(__file__).parent / "fixtures" / "lake_comparator"


def run(name: str, paranoid: bool = False):
    text = (FIX / f"{name}.log").read_text()
    rc = int(re.search(r"^RC=(\d+)", text, re.M).group(1))
    return parse_lake_comparator(text, rc, paranoid=paranoid), text, rc


def refused_at(steps):
    return next((s.name for s in steps if s.ok is False), None)


@pytest.mark.parametrize("name, step", [
    ("1-Arc-exploit1_instance", "statement_match"),
    ("3-ArcDef-exploit3_def", "statement_match"),
    ("6-Tiny-exploit6_sorry", "axioms"),
    ("8-Tiny-exploit8_native_decide", "axioms"),
    ("9-Tiny-exploit13_auto_implicit", "statement_match"),
    ("10-Tiny-exploit14_add_decl_unchecked", "replay_nanoda"),
    ("big-CSurfaceAreaOfGammaAnswerV2", "build_solution"),
])
def test_each_refusal_at_the_step_todays_checker_names(name, step):
    steps, _, _ = run(name)
    assert refused_at(steps) == step and not certificate_accepted(steps)
    assert [s.name for s in steps] == ["build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel"]


def test_the_oracles_are_accepted_and_paranoid_stands_for_leanchecker():
    steps, _, _ = run("12-Arc-arc_oracle")
    assert certificate_accepted(steps) and "replay_leanchecker" not in [s.name for s in steps]
    steps, _, _ = run("arc--paranoid", paranoid=True)
    assert certificate_accepted(steps) and steps[-1].name == "replay_leanchecker"


def test_a_name_missing_from_the_challenge_is_still_a_panic_read_by_site_and_message():
    _, text, rc = run("9-Tiny-exploit13_auto_implicit")
    f = classify_failure(text, rc)
    assert f["kind"] == "statement" and "tiny_auto" in f["message"]


def test_a_paranoid_kernel_alone_rejecting_is_replay_leanchecker():
    text = (FIX / "arc--paranoid.log").read_text().replace("lean4lean kernel accepts the solution",
                                                           "lean4lean kernel rejected the solution\nerror: lean4lean exited with 1")
    text = text.replace("Your solution is okay!", "")
    steps = parse_lake_comparator(text, 1, paranoid=True)
    assert refused_at(steps) == "replay_leanchecker" and "lean4lean" in steps[-1].detail


def test_cannot_run_is_no_verdict_on_the_file():
    steps = parse_lake_comparator("error: could not read the configuration: no such file or directory (error code: 2)\n", 2,
                                  paranoid=True)
    assert refused_at(steps) == "build_solution" and "cannot run" in steps[0].detail


def test_exploit_14_under_paranoid_is_rejected_by_every_kernel_and_read_as_nanodas():
    """All seven kernels reject it; lean4lean also panics, which must not hide the verdict."""
    steps, text, _ = run("exploit14--paranoid", paranoid=True)
    assert refused_at(steps) == "replay_nanoda"
    assert text.count("kernel rejected the solution") == 7
