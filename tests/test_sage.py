"""Sage (Hirtz, Jafarrahmani, Sagueni, Zhou, Deng, Zhang, arXiv:2609.35790), the experimental statement stage
(agents/sage.py): the stages chain, the loop exits only on Compile ∧ Sage-SM and stops
at T, the Rater's draft is compiled before the Corrector sees it, the prior attempts are kept, only the first k errors go
to the Corrector, a gate's refusal counts as a compile error, a note's Lean goes first, and the gear chooses. Fast: a
scripted model, a fake kernel."""

import asyncio
import json

from agents import sage
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import pipeline

CLAIM = {"id": "c1", "short": "pos", "kind": "claim", "prose": "For every real $x > 0$, $x + 1 > 0$.", "symbols": {}}
def stated_of(lean: str) -> str:
    """The theorem of a file, as the page's assembled file holds it (inside `namespace Page`, after its definitions)."""
    return lean.replace("import Mathlib", "").strip()


def stated(got: dict) -> str:
    from agents.formaliser import statement_part
    return statement_part(got["lean"]).replace("-- the statement", "").strip()


GOOD = "import Mathlib\n\ntheorem claim_pos (x : ℝ) (hx : 0 < x) : 0 < x + 1 := by\n  sorry\n"
WEAK = "import Mathlib\n\ntheorem claim_pos (x : ℝ) : 0 < x + 1 := by\n  sorry\n"          # drops x > 0: compiles, means less
BROKEN = "import Mathlib\n\ntheorem claim_pos (x : ℝ) (hx : 0 < x) : 0 < x + one := by\n  sorry\n"
PASS = {"missing": [], "wrong": [], "extra": [], "semantic_match": 10, "exactness": 9, "naturality": 9, "descriptive_precision": 9,
        "rationales": {}, "draft": ""}
MISSING = {**PASS, "missing": ["the hypothesis x > 0"], "semantic_match": 4, "rationales": {"missing": "x > 0 is dropped"}, "draft": GOOD}


class Kernel:
    """Compiles what has no `one` in it; the trivial copy never closes; counts what it was asked."""

    def __init__(self):
        self.sources = []

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.sources.append(source)
        bad = [i for i, l in enumerate(source.splitlines(), 1) if "+ one" in l]
        msgs = [{"severity": "error", "line": n, "col": 30, "text": f"unknown identifier 'one' ({k})"} for n in bad for k in range(5)]
        copy = [i for i, l in enumerate(source.splitlines(), 1) if "first | with_reducible rfl" in l]
        msgs += [{"severity": "error", "line": copy[0], "col": 2, "text": "unsolved goals"}] if copy else []
        return {"ok": not bad, "messages": msgs, "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}


def script(*ratings, formalizer=GOOD, corrections=()):
    s = [{"tag": "sage.distiller", "reply": json.dumps({"domain": "Real Analysis", "type": "assertion", "statement": "x>0 implies x+1>0"})},
         {"tag": "sage.preprocessor", "reply": json.dumps({"dnf": "If x > 0 then x + 1 > 0", "objects": [],
                                                           "hypotheses": [{"name": "h1", "text": "x > 0"}], "goal": "x + 1 > 0"})},
         {"tag": "sage.formalizer", "reply": json.dumps({"lean": formalizer, "audit": [{"notion": "Real", "meaning": "the reals"}], "gaps": []})},
         {"tag": "sage.formatter", "reply": "```lean\n" + formalizer + "```"}]
    s += [{"tag": "sage.rater", "once": True, "reply": json.dumps(r)} for r in ratings]
    s += [{"tag": "sage.corrector", "once": True, "reply": json.dumps({"lean": c, "audit": [], "gaps": []})} for c in corrections]
    return s


def run(llm, kernel, **kw):
    return asyncio.run(sage.statement(llm, kernel, CLAIM, "", "claim_pos", log=lambda *a: None, **kw))


def test_the_stages_chain_and_a_statement_that_compiles_and_passes_the_rater_exits_at_once():
    llm, k = FakeLLM(script(PASS), Ledger()), Kernel()
    got = run(llm, k)
    assert [c["tag"] for c in llm.calls] == ["sage.distiller", "sage.preprocessor", "sage.formalizer", "sage.formatter", "sage.rater"]
    assert "If x > 0 then x + 1 > 0" in llm.calls[2]["last"], "the Formalizer reads the normal form"
    assert got["pipeline"] == "sage" and got["rounds"] == 1 and stated(got) == stated_of(GOOD) and got["rater"]["semantic_match"] == 10


def test_a_statement_that_compiles_but_drops_a_hypothesis_is_corrected_with_the_raters_compiled_draft():
    llm, k = FakeLLM(script(MISSING, PASS, formalizer=WEAK, corrections=[GOOD]), Ledger()), Kernel()
    got = run(llm, k)
    corr = next(c for c in llm.calls if c["tag"] == "sage.corrector")["last"]
    assert "missing: the hypothesis x > 0 — x > 0 is dropped" in corr and "It compiles and passes the gates." in corr
    assert "Prior failed attempts" in corr and "Round 1:" in corr
    assert got["rounds"] == 2 and stated(got) == stated_of(GOOD)


def test_only_the_first_k_errors_go_to_the_corrector_the_first_first():
    llm, k = FakeLLM(script(MISSING, PASS, formalizer=BROKEN, corrections=[GOOD]), Ledger()), Kernel()
    got = run(llm, k)
    corr = next(c for c in llm.calls if c["tag"] == "sage.corrector")["last"]
    verifier = corr.split("The Verifier: ", 1)[1].split("\n\n", 1)[0]
    assert verifier.startswith("compiler errors, the first one first:") and verifier.count("unknown identifier 'one'") == sage.K_ERRORS
    assert "(and 2 more, which may follow from these)" in corr and stated(got) == stated_of(GOOD)


def test_the_loop_stops_at_t_and_returns_the_last_compiled_statement_with_the_raters_objections():
    llm, k = FakeLLM(script(*[MISSING] * sage.ROUNDS, formalizer=WEAK, corrections=[WEAK] * sage.ROUNDS), Ledger()), Kernel()
    got = run(llm, k)
    assert sum(c["tag"] == "sage.rater" for c in llm.calls) == sage.ROUNDS
    assert sum(c["tag"] == "sage.corrector" for c in llm.calls) == sage.ROUNDS - 1
    assert stated(got) == stated_of(WEAK) and got["gaps"][-1].startswith("Sage's Rater, not satisfied: - missing: the hypothesis x > 0")


def test_a_gates_refusal_counts_as_a_compile_error_and_nothing_compiled_is_none_with_the_rounds_kept():
    two = "import Mathlib\n\ntheorem claim_pos : True := by\n  sorry\n\ntheorem other : True := by\n  sorry\n"
    llm, k = FakeLLM(script(*[PASS] * sage.ROUNDS, formalizer=two, corrections=[two] * sage.ROUNDS), Ledger()), Kernel()
    tried = []
    assert run(llm, k, tried=tried) is None
    assert len(tried) == sage.ROUNDS and tried[0]["problem"].startswith("the file must contain exactly one theorem")
    corr = next(c for c in llm.calls if c["tag"] == "sage.corrector")["last"]
    assert "The Verifier: the file must contain exactly one theorem" in corr


def test_a_lean_statement_in_a_note_is_compiled_verbatim_before_sage_runs():
    llm, k = FakeLLM([], Ledger()), Kernel()
    got = asyncio.run(sage.statement(llm, k, CLAIM, "Notes for this row:\nn1: use this\n```lean\n" + GOOD + "```", "claim_pos",
                                     log=lambda *a: None))
    assert got["fromNote"] and got["rounds"] == 0 and not llm.calls


def test_the_gear_chooses_the_pipeline_and_sage_is_the_default(tmp_path, monkeypatch):
    """Sage is the default; the Formaliser stays a choice."""
    monkeypatch.setenv("FORMALISER_FILE", str(tmp_path / "formaliser.toml"))
    assert pipeline.load() == "sage"
    assert pipeline.save("standard") == "standard" and pipeline.load() == "standard"
    assert pipeline.save("sage") == "sage" and pipeline.load() == "sage"
    try:
        pipeline.save("monolith")
        raise AssertionError("an unknown pipeline is refused")
    except ValueError:
        pass
    assert pipeline.load() == "sage"


def test_the_rater_and_the_corrector_are_told_the_theorems_name_is_not_theirs():
    """A note asking for the statement "exactly" as `theorem claim_line_integral …` against the name the workspace gives,
    `claim_chair_claim`, must not set the Rater looping between the two."""
    from agents.prompts import SAGE_CORRECTOR, SAGE_RATER
    assert "The theorem's name is given by the workspace" in SAGE_RATER and "never judge it" in SAGE_RATER
    assert "asks for its content, not its name" in SAGE_CORRECTOR


# ---- Sage reads the page ----

Q4 = ("Let $a_1,a_2,a_3,\\ldots$ be the sequence of d15: positive rationals with $a_{n+1}=\\frac{p_n+1}{q_n+1}$, where "
      "$\\frac{p_n}{q_n}$ is $a_n$ in lowest terms. Determine all $a_1$ for which there is a positive integer $k$ with "
      "$a_1a_2\\cdots a_k$ an integer.")


def test_a_row_a_stage_pulls_goes_to_every_later_stage_and_the_rater():
    """A row stated from q4's index line alone, clipped at "…Determine all…", leaves Sage guessing what q4 asks, and its
    Rater, given the same line, scores the guess full marks: the row a stage pulls goes whole to every later stage."""
    from agents.tools import Tool
    asked = []

    async def get(args):
        asked.append(args.get("ref"))
        return f"q4 (question) [open]: {Q4}"
    page = [Tool("page.get", get, counted=False, kind="row")]
    s = script(PASS)
    s.insert(0, {"tag": "sage.distiller", "once": True, "reply": json.dumps({"tool": "page.get", "args": {"ref": "q4"}})})
    llm = FakeLLM(s, Ledger())
    claim = {"id": "c7", "short": "claim7", "kind": "claim", "prose": "claim for q4: Claim 7: the statement is false if $a_1 < 1$.", "symbols": {}}
    asyncio.run(sage.statement(llm, Kernel(), claim, "Other rows on the page:\n- q4 [open] (question) Let $a_1,…", "claim_claim7",
                               log=lambda *a: None, page_tools=page, page_calls=4))
    assert asked == ["q4"]
    for tag in ("sage.preprocessor", "sage.formalizer", "sage.rater"):
        last = next(c for c in llm.calls if c["tag"] == tag)["last"]
        assert "Rows read from the page by the stages before:" in last and "$a_1a_2\\cdots a_k$ an integer" in last, tag


def test_code_gives_the_rows_a_claim_names_in_full():
    from agents.context import named_block
    q4 = {"id": "c-q4", "ref": "q4", "kind": "question", "prose": Q4, "record": {}}
    c7 = {"id": "c-7", "ref": "c7", "kind": "claim", "prose": "claim for q4: Claim 7: the statement is false if $a_1 < 1$.", "record": {}}
    block = named_block(c7, [q4, c7])
    assert block.startswith("The rows this claim names, in full:") and "$a_1a_2\\cdots a_k$ an integer" in block
    assert named_block(q4, [q4, c7]) == ""


def test_a_refusal_is_logged_by_its_first_error_not_its_header():
    """Sage's log never says "refused: compiler errors:" with the error lost."""
    from agents.formaliser import problem_line
    assert problem_line("compiler errors:\n6:7 unexpected token 'in'; expected ','\n7:2 x") == "6:7 unexpected token 'in'; expected ','"
    assert problem_line("the statement uses sorry in its hypotheses") == "the statement uses sorry in its hypotheses"
    assert problem_line("") == "" and problem_line(None) == ""
