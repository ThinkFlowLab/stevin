import pytest

from pathlib import Path

from kernel.certificate import (Message, certificate_accepted, classify_failure, comparator_config, parse_axioms,
                                parse_comparator, parse_lean_json, valid_decl_name, valid_module_name)

FIXTURES = Path(__file__).parent / "fixtures" / "comparator"

OK_TRANSCRIPT = """Building Challenges.Arc
Exporting #[Nat, String, arc_sumfree, propext] from Challenges.Arc
Building Solutions.Arc
Exporting #[Nat, String, arc_sumfree, propext] from Solutions.Arc
Running nanoda kernel on solution
Nanoda kernel accepts the solution
Running Lean default kernel on solution.
Lean default kernel accepts the solution
Your solution is okay!
"""


def test_config():
    c = comparator_config("Arc", ["arc_sumfree"])
    assert c == {"challenge_module": "Challenges.Arc", "solution_module": "Solutions.Arc",
                 "theorem_names": ["arc_sumfree"], "permitted_axioms": ["propext", "Quot.sound", "Classical.choice"],
                 "enable_nanoda": True}
    with pytest.raises(ValueError):
        comparator_config("../etc", ["t"])
    with pytest.raises(ValueError):
        comparator_config("Arc", ["bad name"])


def test_names():
    assert valid_module_name("Arc") and valid_module_name("ArcDef2")
    assert not valid_module_name("arc") and not valid_module_name("A/B") and not valid_module_name("")
    assert valid_decl_name("Foo.bar_baz'") and not valid_decl_name("a..b") and not valid_decl_name("1x")


def test_all_ok():
    steps = parse_comparator(OK_TRANSCRIPT, 0)
    assert [s.name for s in steps] == ["build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel"]
    assert all(s.ok for s in steps)
    assert certificate_accepted(steps)


def test_statement_mismatch():
    t = OK_TRANSCRIPT.split("Running nanoda")[0] + \
        "uncaught exception: Challenge and solution theorem statement do not match: 'arc_sumfree'\n"
    steps = {s.name: s for s in parse_comparator(t, 1)}
    assert steps["build_solution"].ok is True
    assert steps["statement_match"].ok is False and "do not match" in steps["statement_match"].detail
    assert steps["axioms"].ok is None and steps["replay_kernel"].ok is None
    assert not certificate_accepted(list(steps.values()))


def test_illegal_axiom():
    t = OK_TRANSCRIPT.split("Running nanoda")[0] + "uncaught exception: Illegal axiom detected: 'sorryAx'\n"
    steps = {s.name: s for s in parse_comparator(t, 1)}
    assert steps["statement_match"].ok is True
    assert steps["axioms"].ok is False and "sorryAx" in steps["axioms"].detail


def test_build_failure():
    t = "Building Challenges.Tiny\nExporting #[tiny] from Challenges.Tiny\nBuilding Solutions.Tiny\n" \
        "error: Solutions/Tiny.lean:3:2: unknown tactic\nuncaught exception: Child exited with 1\n"
    steps = {s.name: s for s in parse_comparator(t, 1)}
    assert steps["build_solution"].ok is False and "Child exited" in steps["build_solution"].detail
    assert steps["statement_match"].ok is None


def test_nanoda_rejects():
    t = OK_TRANSCRIPT.split("Nanoda kernel accepts")[0] + "uncaught exception: Child exited with 1\n"
    steps = {s.name: s for s in parse_comparator(t, 1)}
    assert steps["axioms"].ok is True and steps["replay_nanoda"].ok is False and steps["replay_kernel"].ok is None


def test_nanoda_disabled_has_no_step():
    t = OK_TRANSCRIPT.replace("Running nanoda kernel on solution\nNanoda kernel accepts the solution\n", "")
    steps = parse_comparator(t, 0, nanoda_enabled=False)
    assert [s.name for s in steps] == ["build_solution", "statement_match", "axioms", "replay_kernel"]
    assert certificate_accepted(steps)


def test_lean_json_and_axioms():
    out = ('{"severity":"error","pos":{"line":3,"column":2},"endPos":null,"data":"unsolved goals\\n⊢ 2 + 2 = 4","fileName":"x"}\n'
           '{"severity":"information","pos":{"line":5,"column":0},"data":"\'tiny\' depends on axioms: [propext, Classical.choice, Quot.sound]"}\n'
           '{"severity":"information","pos":{"line":6,"column":0},"data":"\'tiny2\' does not depend on any axioms"}\n')
    msgs = parse_lean_json(out)
    assert [m.severity for m in msgs] == ["error", "information", "information"]
    assert msgs[0].line == 3 and "unsolved goals" in msgs[0].text
    assert parse_axioms(msgs) == {"tiny": ["propext", "Classical.choice", "Quot.sound"], "tiny2": []}
    assert parse_axioms([Message("information", 1, 0, "'s' depends on axioms: [sorryAx]")]) == {"s": ["sorryAx"]}
    # where Lean's span ends is kept when it gives one, and said only then
    assert "end_line" not in msgs[0].as_dict()
    spanned = parse_lean_json('{"severity":"error","pos":{"line":47,"column":27},"endPos":{"line":47,"column":34},'
                              '"data":"No goals to be solved"}')[0]
    assert (spanned.end_line, spanned.end_col) == (47, 34) and spanned.as_dict()["end_col"] == 34


# ---- a checker's failure classified ----
# lean4export aborts on a constant it cannot find (comparator runs it with LEAN_ABORT_ON_PANIC=1): exit 134, and the
# PANIC line says which constant and, by the export line above it, on which side.

def test_a_solution_without_the_theorem_is_a_verdict_on_the_file():
    t = (FIXTURES / "wavelets1-solution-nested-namespace.txt").read_text()
    f = classify_failure(t, 1)
    assert f["kind"] == "solution" and f["site"] == "dumpConstant"
    assert f["message"] == "the solution does not declare Page.claim_partition_of_unity"
    steps = {s.name: s for s in parse_comparator(t, 1)}
    assert steps["build_solution"].ok is True
    assert steps["statement_match"].ok is False and steps["statement_match"].detail == f["message"]
    assert steps["axioms"].ok is None


def test_a_statement_the_challenge_does_not_declare_is_a_verdict_on_the_statement():
    t = (FIXTURES / "problem1-9-challenge-namespace.txt").read_text()
    f = classify_failure(t, 1)
    assert f["kind"] == "statement"
    assert f["message"].startswith("the signed statement does not declare claim_claim_1_inequality_s4")
    steps = {s.name: s for s in parse_comparator(t, 1)}
    # the challenge's export comes before the solution is built: not a build failure of the solution
    assert steps["build_solution"].ok is True
    assert steps["statement_match"].ok is False and "does not declare" in steps["statement_match"].detail


def test_a_panic_inside_lean_s_library_is_the_tool_s_bug():
    t = ("Exporting #[foo] from Solutions.Foo\n"
         "PANIC at Option.get! Init.Data.Option.BasicAux:22:14: value is none\nbacktrace:\n"
         "uncaught exception: Child exited with 134\n")
    f = classify_failure(t, 1)
    assert f["kind"] == "tool" and f["site"] == "Option.get!" and "value is none" in f["message"]


def test_a_stack_overflow_or_a_signal_is_the_runtime():
    assert classify_failure("Building Solutions.Foo\nStack overflow detected. Aborting.\n"
                            "uncaught exception: Child exited with 134\n", 1)["kind"] == "runtime"
    assert classify_failure("Building Solutions.Foo\nuncaught exception: Child exited with 137\n", 1)["kind"] == "runtime"


def test_an_ordinary_refusal_is_not_classified_and_its_steps_are_as_before():
    t = OK_TRANSCRIPT.split("Running nanoda")[0] + \
        "uncaught exception: Challenge and solution theorem statement do not match: 'arc_sumfree'\n"
    assert classify_failure(t, 1) is None
    assert classify_failure(OK_TRANSCRIPT, 0) is None
    build = ("Building Challenges.Tiny\nExporting #[tiny] from Challenges.Tiny\nBuilding Solutions.Tiny\n"
             "error: Solutions/Tiny.lean:3:2: unknown tactic\nuncaught exception: Child exited with 1\n")
    assert classify_failure(build, 1) is None
