"""Pure tests for the agents' gates: schemas, ledger, preamble counter, frozen header, helper cache,
and the proof-search loop with a fake model and a fake kernel. No network, no Lean."""

import asyncio
import json

import pytest

from agents.ledger import Budget, Ledger
from agents.llm import FakeLLM
from agents.schemas import (extract_json, extract_lean, forbidden_tokens, parse_claims, parse_pick, theorem_names)
from agents.search import MODEL_ERRORS, compiled_helpers, frozen_header, helper_lemmas, restore_header, search

STMT = "import Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  sorry\n"


def test_parse_claims_and_pick():
    txt = 'Sure:\n```json\n{"reading": "r", "agrees_with_record": false, "disagreement": "Are vs Arc", "claims": [{"short": "Arc Sum Free", "prose": "p", "symbols": {"θ": "angle"}, "depends_on": ["x"], "kind": "claim"}]}\n```'
    d = parse_claims(txt)
    assert d["agrees"] is False and d["disagreement"] == "Are vs Arc"
    c = d["claims"][0]
    assert c["short"] == "arc-sum-free" and c["kind"] == "claim" and "formalise" in c["buttons"] and c["dependsOn"] == ["x"]
    from agents.schemas import BUTTONS
    assert not {"right", "wrong reading", "more"} & {b for bs in BUTTONS.values() for b in bs}
    for kind in ("question", "diagram"):                      # only claims, worked examples and definitions are formalised
        assert not {"formalise", "prove"} & set(BUTTONS[kind]), kind
    assert "formalise" in BUTTONS["definition"] and "prove" not in BUTTONS["definition"]      # its Lean, never a proof (R-155)
    assert {"formalise", "prove"} <= set(BUTTONS["example"]) and {"formalise", "prove"} <= set(BUTTONS["claim"])


def test_trivial_copy_and_the_split_of_compiler_messages():
    from agents.formaliser import TRIVIAL_TACTICS, split_messages, trivial_copy, with_trivial_copy
    own_line = "import Mathlib\n\ntheorem claim_c (r : ℝ) : 2 * r = 2 * r := by\n  sorry\n"
    inline = "import Mathlib\n\ntheorem claim_c (r : ℝ) :\n    2 * r = 2 * r := by sorry\n"
    for src in (own_line, inline):
        copy = trivial_copy(src, "claim_c")
        assert copy.startswith("theorem claim_c_trivial : type_of% @claim_c := by") and "sorry" not in copy     # Lean's type
        assert all(t in copy for t in TRIVIAL_TACTICS)
        full, line = with_trivial_copy(src, "claim_c")
        assert full.startswith(src.rstrip()) and full.splitlines()[line[0] - 1].startswith("theorem claim_c_trivial")
        assert full.splitlines()[line[1] - 1].strip() == TRIVIAL_TACTICS[-1]
    # the copy reads nothing of the file: written whatever it holds, and judged by Lean (no theorem: an unknown identifier)
    assert trivial_copy("", "claim_c") is None and with_trivial_copy("", "x") == ("", None)
    msgs = [{"severity": "error", "line": 3, "text": "unknown identifier"}, {"severity": "warning", "line": 3, "text": "sorry"},
            {"severity": "error", "line": 7, "text": "Tactic `assumption` failed"}]
    assert split_messages(msgs, 6) == ([msgs[0]], [msgs[2]])
    assert split_messages(msgs[1:2], 6) == ([], [])                        # nothing failed: the copy proved it, trivial
    assert split_messages(msgs, None) == ([msgs[0], msgs[2]], [])
    with pytest.raises(ValueError):
        parse_claims("no json here")
    assert parse_pick('{"paragraph": 3, "quote": "verbatim text", "polarity": "states"}') == {"paragraph": 3, "quote": "verbatim text", "polarity": "states", "restated": None}
    assert parse_pick('{"paragraph": 3, "quote": "q", "polarity": "states", "restated": " Every $A$ has \\\\(B\\\\). "}')["restated"].startswith("Every $A$")
    assert parse_pick('{"paragraph": null}') is None and parse_pick('{"paragraph": 1, "quote": "x", "polarity": "maybe"}') is None
    assert extract_json("[1, 2]") == [1, 2]


def test_lean_gates():
    src = "import Mathlib\n\nopen Real\n\ndef foo := 1\n\nlemma helper : True := trivial\n\ntheorem claim_arc : True := by\n  sorry\n"
    assert theorem_names(src) == ["claim_arc"]
    assert forbidden_tokens("by native_decide\n sorry") == ["native_decide", "sorry"]
    assert extract_lean("text\n```lean\nimport Mathlib\n```\nmore") == "import Mathlib\n"


def test_frozen_header_and_restore():
    import asyncio
    h = frozen_header(STMT, "claim_arc")
    assert h.startswith("theorem claim_arc") and h.endswith(":= by")
    cand = "import Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 2 := by\n  linarith\n"   # statement changed
    fixed, modified = asyncio.run(restore_header(None, cand, STMT, "claim_arc"))
    assert modified and " ".join(h.removesuffix(" := by").split()) in " ".join(fixed.split()) and "linarith" in fixed
    same, modified = asyncio.run(restore_header(None, STMT.replace("sorry", "linarith"), STMT, "claim_arc"))
    assert not modified
    gone, modified = asyncio.run(restore_header(None, "import Mathlib\n\nlemma l : True := trivial\n", STMT, "claim_arc"))
    assert modified and h in gone and "sorry" in gone


LAGRANGE = ("import Mathlib\n\nnamespace Page\n\n-- the statement\n"
            "theorem claim_axiom_of_choice_mltt.{u, v, w} (A : Type u) (B : Type v) (R : A → B → Type w)\n"
            "    (h4 : Nonempty ((x : A) → Σ y : B, R x y)) :\n    Nonempty (Σ f : A → B, (x : A) → R x (f x)) := by sorry\n\n"
            "end Page\n")


def test_the_header_is_the_one_lean_reads_whatever_its_shape():
    """A universe list on the name, a term `sorry`, `let … :=` in the type, a header kept in a
    comment while the real one changed, `lemma` for `theorem`: each read as Lean reads it."""
    import asyncio
    from agents.search import theorem_parts
    pre, h, post = theorem_parts(LAGRANGE, "claim_axiom_of_choice_mltt")
    assert h.startswith("theorem claim_axiom_of_choice_mltt.{u, v, w} (A : Type u)") and h.endswith("(f x)) := by")
    assert pre.endswith("-- the statement\n") and post.strip() == "end Page"
    term = "import Mathlib\n\ntheorem claim_t (n : ℕ) : let m := n + 1; m > n := sorry\n"
    assert frozen_header(term, "claim_t") == "theorem claim_t (n : ℕ) : let m := n + 1; m > n := by"
    sneaky = ("import Mathlib\n\n-- theorem claim_t (n : ℕ) : let m := n + 1; m > n := by\n"
              "theorem claim_t (n : ℕ) (h : False) : let m := n + 1; m > n := by\n  exact h.elim\n")
    fixed, modified = asyncio.run(restore_header(None, sneaky, term, "claim_t"))
    assert modified and "(h : False)" not in fixed.split("\n", 3)[3] and "exact h.elim" in fixed
    as_lemma = "import Mathlib\n\nlemma claim_t (n : ℕ) : let m := n + 1; m > n := by\n  intro m; omega\n"
    _, modified = asyncio.run(restore_header(None, as_lemma, term, "claim_t"))
    assert modified                                   # `lemma` written back as the frozen `theorem`, the proof kept


def test_helper_cache():
    src = ("import Mathlib\n\nlemma a1 : 1 = 1 := rfl\n\nlemma a2 : 2 = 3 := rfl\n\n"
           "theorem claim_arc : True := by\n  trivial\n\nlemma after : True := trivial\n")
    from agents import lean_read
    cmds = asyncio.run(lean_read.outlines(None, [src]))[0]
    hs = helper_lemmas(src, "claim_arc", cmds)
    assert [h[0] for h in hs] == ["a1", "a2"]
    cached = compiled_helpers(src, "claim_arc", [{"line": 5, "col": 0, "text": "type mismatch"}], cmds=cmds)
    assert list(cached) == ["a1"]


def test_the_ledger_is_an_account_and_the_turns_per_claim_a_limit_of_shape():
    """No money or time limit in the ledger; the prover's turns per claim stay."""
    l = Ledger(max_turns_per_claim=2)
    l.allow_turn("c"); l.allow_turn("c")
    with pytest.raises(Budget):
        l.allow_turn("c")
    assert l.charge({"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.004, "completion_tokens_details": {"reasoning_tokens": 3}}) == 0.004
    assert l.tokens_reasoning == 3 and l.calls == 1
    l.charge({"cost": 7.0})
    assert l.summary()["cost_usd"] == 7.004 and "stopped" not in l.summary()


class FakeKernel:
    """Compiles by script: a file containing 'GOOD' has no errors; certify accepts anything named."""

    def __init__(self):
        self.calls = []

    async def compile(self, source, names=None, **kw):
        self.calls.append(("compile", source))
        ok = "GOOD" in source
        msgs = [] if ok else [{"severity": "error", "line": 4, "col": 2, "text": "unsolved goals\n⊢ 0 < x + 1"}]
        return {"ok": ok, "messages": msgs, "axioms": {n: ["propext", "Classical.choice", "Quot.sound"] for n in (names or [])}, "seconds": 0.1}

    async def certify(self, name, solution, theorem_names, challenge=None, background=False):
        self.calls.append(("certify", name))
        steps = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_kernel", "replay_leanchecker")]
        return {"accepted": True, "steps": steps, "seconds": {"comparator": 1.0, "leanchecker": 0.5}, "log": "", "env": {"toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib": "fake"}}


class FakeBus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = dict(ev, seq=len(self.events) + 1)
        self.events.append(ev)
        return ev


def test_search_loop_finds_proof_with_gates():
    ledger = Ledger(max_turns_per_claim=10)
    bad_then_good = [
        {"tag": "prover", "match": "", "reply": "```lean\nimport Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 2 := by\n  sorry\n```", "once": True},
        {"tag": "prover", "match": "", "reply": "```lean\nimport Mathlib\n\nlemma helper : True := trivial\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  positivity\n```", "once": True},
        {"tag": "prover", "match": "", "reply": "```lean\nimport Mathlib\n\nlemma helper : True := trivial\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  GOOD\n```"},
    ]
    llm = FakeLLM(bad_then_good, ledger)
    kernel, bus = FakeKernel(), FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, kernel, ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))
    assert cert and cert["type"] == "certificate" and cert["accepted"] and cert["turns"] == 3
    kinds = [e["type"] for e in bus.events]
    assert kinds.count("search") >= 3 and kinds[-1] == "certificate"
    # turn 1: the header restored, compiled with sorry (compiled, never certified); turn 2: an error; turn 3: clean
    compiles = [c for c in kernel.calls if c[0] == "compile"]
    assert len(compiles) == 3 and "0 < x + 1" in compiles[0][1] and "sorry" in compiles[0][1]
    assert [c for c in kernel.calls if c[0] == "certify"] == [("certify", "CArcV1")], "only the clean file was certified"
    assert sum(e["type"] == "output" and e["kind"] == "prover" for e in bus.events) == 3, "every turn's file is kept"


# ---- code mends a tactic with no goal left, and a file sent again is not compiled again (test2/1) ----

def test_no_goals_repair_deletes_what_lean_located():
    from agents.search import no_goals_repair, spanned
    t7 = "    rw [show a = b by\n      rw [← Real.exp_neg]; ring_nf]\n    rw [div_inv_eq_mul]\n"
    e = spanned({"severity": "error", "line": 2, "col": 27, "end_line": 2, "end_col": 34, "text": "No goals to be solved"})
    assert e["width"] == 7
    text, removed = no_goals_repair(t7, [e])
    assert text.splitlines()[1] == "      rw [← Real.exp_neg]]" and removed == ["`ring_nf` (line 2)"]
    # alone on its line: the line goes; after `<;>`: the separator goes with it
    alone = "  simp\n  ring\n  done\n"
    assert no_goals_repair(alone, [{"line": 2, "col": 2, "width": 4, "text": "no goals to be proved"}])[0] == "  simp\n  done\n"
    assert no_goals_repair("  cases h <;> simp <;> rfl\n", [{"line": 1, "col": 23, "width": 3, "text": "No goals to be solved"}])[0] \
        == "  cases h <;> simp\n"
    # another error, or one without its span, or a span that is not on the line: nothing to repair
    assert no_goals_repair(alone, [{"line": 2, "col": 2, "width": 4, "text": "unsolved goals"}]) is None
    assert no_goals_repair(alone, [{"line": 2, "col": 2, "text": "No goals to be solved"}]) is None
    assert no_goals_repair(alone, [{"line": 9, "col": 2, "width": 4, "text": "No goals to be solved"}]) is None
    assert "width" not in spanned({"line": 2, "col": 2, "end_line": 3, "end_col": 1})


class NoGoalsKernel(FakeKernel):
    """'EXTRA' after a closed goal is Lean's "No goals to be solved" at its span; without it the file compiles."""

    async def compile(self, source, names=None, **kw):
        self.calls.append(("compile", source))
        lines = source.split("\n")
        at = next((i for i, x in enumerate(lines) if "EXTRA" in x), None)
        msgs = [] if at is None else [{"severity": "error", "line": at + 1, "col": lines[at].index("EXTRA"), "end_line": at + 1,
                                       "end_col": lines[at].index("EXTRA") + 5, "text": "No goals to be solved"}]
        return {"ok": not msgs, "messages": msgs, "axioms": {n: ["propext"] for n in (names or [])}, "seconds": 0.1}


def test_a_tactic_with_no_goal_left_is_removed_by_code_and_the_file_certified_without_a_model_call():
    ledger = Ledger(max_turns_per_claim=10)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\n" + STMT.replace("sorry", "positivity; EXTRA") + "```"}], ledger)
    kernel, bus = NoGoalsKernel(), FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, kernel, ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))
    assert cert and cert["accepted"] and cert["turns"] == 2
    assert len(llm.calls) == 1, "the repair's turn asked no model"
    assert "EXTRA" not in cert["solution"] and "positivity" in cert["solution"]
    assert any("code's repair" in str(e.get("tool")) for e in bus.events if e["type"] == "output")


def test_a_file_sent_again_is_not_compiled_and_the_prover_is_told_which_turn():
    ledger = Ledger(max_turns_per_claim=10)
    same = "```lean\n" + STMT.replace("sorry", "linarith") + "```"
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": same, "once": True},
                   {"tag": "prover", "match": "", "reply": same, "once": True},
                   {"tag": "prover", "match": "", "reply": "```lean\n" + STMT.replace("sorry", "GOOD") + "```"}], ledger)
    kernel, bus = FakeKernel(), FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, kernel, ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))
    assert cert and cert["accepted"] and cert["turns"] == 3
    assert len([c for c in kernel.calls if c[0] == "compile"]) == 2, "turn 2 repeated turn 1 and was not compiled"
    told = llm.calls[2]["last"]
    assert "same as the one you sent at turn 1" in told and "unsolved goals" in told
    assert any(e.get("note", "").endswith("the same file as turn 1") for e in bus.events if e["type"] == "search")


def test_a_prover_that_only_resends_is_compiled_once_and_stopped_by_the_restart_rule():
    ledger = Ledger(max_turns_per_claim=40)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\n" + STMT.replace("sorry", "linarith") + "```"}], ledger)
    kernel, bus = FakeKernel(), FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, kernel, ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=40, log=lambda *a: None))
    assert cert is None and len([c for c in kernel.calls if c[0] == "compile"]) == 1
    assert bus.events[-1]["status"] == "stopped" and "the same error after a restart" in bus.events[-1]["note"]
    assert all(c["reasoning"] == {"enabled": False} for c in llm.calls)


def test_search_stops_at_turn_cap_and_budget():
    ledger = Ledger(max_turns_per_claim=3)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": "```lean\n" + STMT.replace("sorry", "linarith") + "```"}], ledger)
    bus = FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, FakeKernel(), ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))
    assert cert is None
    last = bus.events[-1]
    assert last["type"] == "search" and last["status"] == "stopped" and "budget" in last["note"]


# ---- a call that came back without a reply is not a verdict ----

class Stalling:
    """A model whose first `n` calls time out, as a provider stall looks from here."""

    def __init__(self, n, reply, ledger):
        self.left, self.reply, self.ledger, self.calls = n, reply, ledger, []

    async def chat(self, messages, *, reasoning=None, temperature=0.2, image_png=None, tag="", cache=True):
        self.calls.append(tag)
        if self.left > 0:
            self.left -= 1
            return {"content": None, "error": "TimeoutError: no reply within 180 s", "seconds": 180.0, "usage": None, "cost": 0.0}
        return {"content": self.reply, "usage": {"prompt_tokens": 10, "completion_tokens": 20}, "cost": 0.0, "seconds": 1.0, "model": "fake"}


@pytest.fixture
def no_backoff(monkeypatch):
    """The waits between retries are real seconds; the test wants the loop, not the clock."""
    slept, real = [], asyncio.sleep

    async def fake(seconds):
        slept.append(seconds)
        await real(0)
    monkeypatch.setattr(asyncio, "sleep", fake)
    return slept


def test_a_stalled_prover_turn_is_asked_again_instead_of_ending_the_search(no_backoff):
    ledger = Ledger(max_turns_per_claim=10)
    good = "```lean\n" + STMT.replace("sorry", "GOOD") + "```"
    llm = Stalling(2, good, ledger)
    bus, statement = FakeBus(), {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, FakeKernel(), ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))
    assert cert and cert["accepted"]                                  # two stalls did not end it
    notes = [e["note"] for e in bus.events if e["type"] == "search"]
    assert any("asking again (1 of 3)" in n for n in notes) and any("asking again (2 of 3)" in n for n in notes)
    assert not any(e.get("status") == "stopped" for e in bus.events)
    assert no_backoff == [5.0, 10.0]                                  # it waits longer each time before asking again


def test_a_run_of_stalls_does_stop_the_search(no_backoff):
    ledger = Ledger(max_turns_per_claim=10)
    llm = Stalling(99, "", ledger)
    bus, statement = FakeBus(), {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    cert = asyncio.run(search(bus, llm, FakeKernel(), ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))
    assert cert is None
    last = bus.events[-1]
    assert last["status"] == "stopped" and "no reply within 180 s" in last["note"]      # the wall it hit, not "TimeoutError:"
    assert len(llm.calls) == MODEL_ERRORS + 1                                           # three retries, then it gives up


def test_every_wait_of_a_search_has_a_note_on_the_page():
    """Invariant 8: a compile, the certificate check and a model call are waits, and each must be visible with the agent
    and the stage. The lane's own `search` record ends its note (marks.LANE_ENDS), so a note is opened before each wait."""
    from server.marks import LANE_ENDS, active_notes
    ledger = Ledger(max_turns_per_claim=10)
    good = "```lean\n" + STMT.replace("sorry", "GOOD") + "```"
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": good}], ledger)
    bus, statement = FakeBus(), {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    asyncio.run(search(bus, llm, FakeKernel(), ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10, log=lambda *a: None))

    notes = [e for e in bus.events if e["type"] == "progress"]
    assert [n["text"].split(" · ")[-1] for n in notes] == ["writing the next proof", "at the kernel", "the certificate check"]
    assert all(n["lane"] == "formal" and n["agent"] == "Formaliser" for n in notes)
    assert "search" in LANE_ENDS["formal"]        # which is why each wait needs its own note

    # at every point where the search was waiting, the fold has a note to show
    by_type: dict = {}
    for e in bus.events:
        by_type.setdefault(e["type"], []).append(e)
        if e["type"] == "progress":
            assert active_notes("c-1", by_type), f"no note in force after {e['text']}"


# ---- what the page has already proved goes with the next search ----

ACCEPTED = ("import Mathlib\n\nlemma step_pos (x : \u211d) (h : 0 < x) : 0 < x + 1 := by positivity\n\n"
            "theorem claim_s2 (x : \u211d) (h : 0 < x) : 0 < x + 2 := by linarith [step_pos x h]\n")


def page(*claims):
    return [{"id": i, "short": sh, "marks": marks,
             "record": {"statement": {"theorem": thm} if thm else None,
                        "certificate": {"solution": sol, "t0": t0} if sol else None}}
            for i, sh, marks, thm, sol, t0 in claims]


def test_only_kernel_accepted_siblings_are_offered_and_newest_first():
    from agents.search import proved_on_page
    claims = page(
        ("c1", "s1", ["proved"], "claim_s1", "import Mathlib\n\ntheorem claim_s1 : True := trivial\n", 10),
        ("c2", "s2", ["proved"], "claim_s2", ACCEPTED, 20),
        ("c3", "s3", ["open"], "claim_s3", None, 0),                      # no certificate: not offered
        ("c4", "s4", ["known"], "claim_s4", "import Mathlib\n", 30),     # a passage is not a proof
        ("c5", "me", ["proved"], "claim_me", ACCEPTED, 40),
    )
    got = proved_on_page(claims, exclude="c5")
    assert [d["short"] for d in got] == ["s2", "s1"]                      # newest first, and never the claim being proved
    assert got[0]["theorem"] == "claim_s2"


def test_the_block_carries_the_accepted_file_without_its_imports():
    from agents.search import PROVED_CHARS, proved_block, proved_on_page
    block = proved_block(proved_on_page(page(("c2", "s2", ["proved"], "claim_s2", ACCEPTED, 20))))
    assert "import Mathlib" not in block                                  # the frozen header has its own
    assert "lemma step_pos" in block and "theorem claim_s2" in block      # helpers travel with the theorem they served
    assert "`claim_s2`" in block and "re-checked with your proof" in block
    assert proved_block([]) == ""
    big = [{"short": f"c{i}", "theorem": "t", "solution": "import Mathlib\n" + "x" * (PROVED_CHARS + 1), "t0": i} for i in range(3)]
    assert proved_block(big) == ""                                       # nothing that would not fit is half-included
    fits = [{"short": "a", "theorem": "t", "solution": "import Mathlib\ntheorem t : True := trivial", "t0": 1}]
    assert proved_block(fits + big).count("accepted by the kernel on this page") == 1


DEF_M = {"names": ["c_M"], "decl": "def c_M : ℕ := 3"}


def _proved_with_def():
    """A proved row accepted under the page's definition `c_M`: its file as code writes it, frame and section marker
    included, and the searched row's statement under the same definition."""
    from agents import page_lean
    sol = page_lean.page_file([DEF_M], "lemma c_h : c_M = 3 := by\n  rfl\n\ntheorem claim_s2 : c_M + 1 = 4 := by\n  rw [c_h]")
    lean = page_lean.page_file([DEF_M], "theorem claim_s2 : c_M + 1 = 4 := by\n  sorry")
    own = page_lean.page_file([DEF_M], "theorem claim_s3 : c_M + 2 = 5 := by\n  sorry")
    return {"short": "s2", "claimId": "a2", "ref": "c2", "theorem": "claim_s2", "lean": lean, "solution": sol, "t0": 1}, own


def test_a_proved_row_is_shown_as_its_own_declarations_without_the_page_s_frame():
    """What the prover is told to paste is what code keeps of it: the row's helpers and its theorem with the proof, never
    the page's frame or the page's definitions, which code writes around the prover's file (R-235)."""
    from agents import leanfile, search as S
    d, own = _proved_with_def()
    try:
        for part in (False, True):
            if part:                                        # read by Lean as a Part: the Part's declarations
                leanfile.remember(d["solution"], leanfile.Part("claim_s2", [
                    leanfile.Decl("c_h", "declaration", "lemma c_h : c_M = 3 := by\n  rfl", [], "theorem"),
                    leanfile.Decl("claim_s2", "declaration", "theorem claim_s2 : c_M + 1 = 4 := by\n  rw [c_h]", ["Nat"], "theorem")],
                    {"maxHeartbeats": "400000"}, [DEF_M]))
            block = S.proved_block([d])
            for frame in ("namespace Page", "end Page", "-- page definition", "def c_M", "-- the statement", "import Mathlib"):
                assert frame not in block, (part, frame)
            assert "lemma c_h : c_M = 3 := by\n  rfl" in block and "theorem claim_s2 : c_M + 1 = 4 := by\n  rw [c_h]" in block
            pasted, by_statement, left = S.split_proved([d], own=own)
            assert pasted == [d] and by_statement == [] and left == []
            # the length counted is the text shown
            assert S.split_proved([d], own=own, chars=len(S.proved_text(d)))[0] == [d]
            assert S.split_proved([d], own=own, chars=len(S.proved_text(d)) - 1)[0] == []
        assert "set_option maxHeartbeats 400000" in block and "section\nopen Nat\ntheorem claim_s2" in block
    finally:
        leanfile.CACHE.pop(leanfile.sha(d["solution"]), None)


def test_a_proved_row_resting_on_a_definition_the_row_lacks_goes_by_its_statement():
    """Without the frame, a pasted proof that names a page definition the searched statement does not sign has nothing
    to name: it goes by its statement, whose definition sections the turn's `Defs` module carries (`compose_modules`)."""
    from agents import assemble, page_lean, search as S
    d, _ = _proved_with_def()
    own = page_lean.page_file([], "theorem claim_s3 : 2 + 3 = 5 := by\n  sorry")
    pasted, by_statement, left = S.split_proved([d], own=own)
    assert pasted == [] and left == [] and [s["theorem"] for s in by_statement] == ["claim_s2"]
    # a definition of the same name worded otherwise: by statement too, and `compatible` leaves it out with its name
    other = page_lean.page_file([{"names": ["c_M"], "decl": "def c_M : ℕ := 1 + 2"}], "theorem claim_s3 : c_M = 3 := by\n  sorry")
    _, by_statement, _ = S.split_proved([d], own=other)
    assert [s["theorem"] for s in by_statement] == ["claim_s2"]
    assert assemble.compatible(by_statement, other)[1][0]["names"] == ["c_M"]


def test_the_prover_is_shown_the_page_s_proofs_and_they_are_still_re_checked():
    from agents.search import proved_block

    class Spy(FakeLLM):
        sent: list = []

        async def chat(self, messages, **kw):
            Spy.sent.append(messages[-1]["content"])
            return await super().chat(messages, **kw)

    Spy.sent = []
    ledger = Ledger(max_turns_per_claim=10)
    good = "```lean\n" + STMT.replace("sorry", "GOOD") + "```"
    llm = Spy([{"tag": "prover", "match": "", "reply": good}], ledger)
    kernel, bus = FakeKernel(), FakeBus()
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    block = proved_block([{"short": "s2", "theorem": "claim_s2", "solution": ACCEPTED, "t0": 1}])
    asyncio.run(search(bus, llm, kernel, ledger, {"id": "c-1", "short": "arc"}, statement, max_turns=10,
                       log=lambda *a: None, proved=block))
    assert "lemma step_pos" in Spy.sent[0] and "Already proved on this page" in Spy.sent[0]
    # it is offered, never assumed: the file the prover returned is what went to the kernel, unchanged
    assert [c[0] for c in kernel.calls] == ["compile", "certify"] and "GOOD" in kernel.calls[0][1]


def test_card_buttons_are_request_verbs():
    """Every button the Conjecturer may put on a row is a verb the store accepts as a request (plan M5)."""
    from agents.schemas import BUTTONS
    from server.store import REQUEST_VERBS
    assert {v for vs in BUTTONS.values() for v in vs} <= set(REQUEST_VERBS)


def test_request_done_when_a_later_search_or_certificate_exists():
    from agents.driver import request_done
    rq = {"id": "rq", "verb": "prove", "t0": 100}
    assert not request_done(rq, {"search": None, "certificate": None})
    again = {"verb": "reformalise", "t0": 100}                                # a re-formalisation is done by a newer statement
    assert not request_done(again, {"statement": {"t0": 50}}) and request_done(again, {"statement": {"t0": 120}})
    assert request_done(again, {"statement": {"t0": 50}, "gap": {"t0": 120}})           # or by a newer gap
    assert not request_done(again, {"statement": {"t0": 50}, "gap": {"t0": 80}})
    assert request_done(rq, {"search": None, "certificate": None, "gap": {"t0": 100}})  # a gap answers a formalise or prove tap too
    form = {"id": "rq-f", "verb": "formalise", "t0": 100}                     # a formalise tap asks for a statement and no more
    assert request_done(form, {"statement": {"t0": 120}}) and not request_done(form, {"statement": {"t0": 50}})
    assert not request_done(rq, {"statement": {"t0": 120}, "search": None, "certificate": None})   # a prove tap waits for the search
    assert not request_done(rq, {"search": {"t0": 50, "status": "stopped"}, "certificate": None})
    assert request_done(rq, {"search": {"t0": 100, "status": "stopped"}, "certificate": None})
    assert request_done(rq, {"search": {"t0": 100, "status": "skipped"}, "certificate": None})
    assert not request_done(rq, {"search": {"t0": 100, "status": "running"}, "certificate": None})   # the driver died mid-search
    assert not request_done(rq, {"search": {"t0": 100, "status": "ready"}, "certificate": None})
    assert request_done(rq, {"search": None, "certificate": {"t0": 200}})


def test_ledger_keeps_per_agent_totals():
    led = Ledger()
    led.charge({"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.001}, "prover")
    led.charge({"prompt_tokens": 50, "completion_tokens": 5, "cost": 0.0005}, "prover")
    led.charge({"prompt_tokens": 20, "completion_tokens": 2, "cost": 0.0001}, "critic")
    led.charge(None)
    s = led.summary()
    assert s["calls"] == 4 and s["tokens_in"] == 170 and round(s["cost_usd"], 4) == 0.0016
    assert {k: s["by_tag"]["prover"][k] for k in ("calls", "tokens_in", "tokens_out", "tokens_reasoning", "cost_usd")} == {
        "calls": 2, "tokens_in": 150, "tokens_out": 15, "tokens_reasoning": 0, "cost_usd": 0.0015}
    assert s["by_tag"]["critic"]["calls"] == 1 and s["by_tag"]["untagged"]["calls"] == 1


def test_ledger_keeps_response_times():
    """Every model call's seconds, per agent: the number that says whether a model may move (R-21, R-27)."""
    led = Ledger()
    led.charge({"cost": 0.001}, "conjecturer", 1.0)
    led.charge({"cost": 0.001}, "conjecturer", 3.0)
    led.charge({"cost": 0.001}, "conjecturer", 2.0)
    led.failed("conjecturer", 30.0)                 # a timeout is a wait like any other and counts
    led.charge({"cost": 0.0}, "critic")             # a call without a time does not spoil the median
    s = led.summary()
    assert led.seconds("conjecturer") == {"n": 4, "median": 2.5, "p90": 30.0, "max": 30.0, "total": 36.0}
    assert s["by_tag"]["conjecturer"]["errors"] == 1 and s["by_tag"]["conjecturer"]["calls"] == 4
    assert s["errors"] == 1 and s["seconds"]["n"] == 4 and s["by_tag"]["critic"]["seconds"]["n"] == 0
    assert Ledger().seconds() == {"n": 0, "median": None, "p90": None, "max": None, "total": 0.0}


def test_bus_releases_waiters_when_the_page_closes():
    """Nothing blocks (invariant 8): a socket that ends resolves wait_for and append instead of hanging."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from agents.bus import PageBus

    async def ws_handler(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "hello", "seq": 0})
        await ws.send_json({"type": "closed", "reason": "page deleted"})
        await ws.close()
        return ws

    async def scenario():
        app = web.Application(); app.router.add_get("/ws", ws_handler)
        srv = TestServer(app); await srv.start_server()
        try:
            async with PageBus(f"http://127.0.0.1:{srv.port}", "t", "1") as bus:
                m = await bus.wait_for(lambda m: m.get("type") == "signature", 5)
                assert m == {"type": "closed", "reason": "page deleted"} and bus.closed == "page deleted"
                with pytest.raises(RuntimeError):
                    await bus.append({"type": "request", "id": "rq", "claimId": "c", "verb": "prove"})
        finally:
            await srv.close()
    asyncio.run(scenario())



INDEX_PAGE = [
    {"id": "a", "ref": "d1", "short": "def-a", "kind": "definition", "prose": "let $a$ be odd", "symbols": {"a": "an integer"}, "marks": ["open"], "record": {}},
    {"id": "b", "ref": "c1", "short": "b", "kind": "claim", "prose": "$a^2$ is odd", "marks": ["open"], "record": {}},
    {"id": "c", "ref": "q1", "short": "why", "kind": "question", "prose": "why is that? " * 30, "marks": ["open"], "dependsOn": ["c1"],
     "record": {"replies": {"answer": {"id": "rp", "outcome": "answered", "short": "Because.", "steps": [{"item": "s1", "label": "derived", "text": "odd times odd"}],
                                       "further": [], "objections": []}}}},
    {"id": "d", "ref": "c2", "short": "sq", "kind": "claim", "prose": "$(2k+1)^2 = 4k^2 + 4k + 1$", "marks": ["proved"],
     "record": {"statement": {"id": "st", "lean": "import Mathlib\n\ntheorem sq : True := by\n  sorry\n", "readback": "true", "t0": 5},
                "signature": {"statementId": "st"}, "certificate": {"axioms": ["propext"]}, "breakdown": {"text": "ring"},
                "evidence": [{"purpose": "examples", "status": "no counterexample", "text": "no counterexample: k ≤ 100 · evidence", "bound": "k ≤ 100"}],
                "citations": [{"label": "Euclid", "passage": "the square of an odd number is odd", "polarity": "states"}],
                "requests": [{"verb": "prove"}, {"verb": "prove"}]}},
]


def test_page_context_is_an_index_by_ref_with_a_word_for_what_stands_behind_a_row():
    from agents.context import page_context, row_text
    from agents.told import Told
    told = Told()
    text = page_context(INDEX_PAGE[1], INDEX_PAGE, told=told)
    assert "- d1 def-a: let $a$ be odd (symbols: a: an integer)" in text
    others = text.split("Other rows")[1]
    assert "c1" not in others and "- c2 [proved] (claim) $(2k+1)^2 = 4k^2 + 4k + 1$ · signed · evidence" in others
    # no page tools: every row's prose whole (R-111); with them, its start, page.get reading the rest
    assert "- q1 [open] (question) " + " ".join(["why is that?"] * 30) + " · answered · depends on this row" in others
    tooled = page_context(INDEX_PAGE[1], INDEX_PAGE, tools=True).split("Other rows")[1]
    assert "- q1 [open] (question) why is that? why is that?" in tooled and "… · answered · depends on this row" in tooled
    assert "page.get" not in text and "page.get" in page_context(INDEX_PAGE[1], INDEX_PAGE, tools=True)
    assert told.index == ["q1", "c2"] and told.definitions == ["d1"] and told.notes == []
    assert page_context(INDEX_PAGE[1], INDEX_PAGE, limit=80, tools=True).endswith("(the page holds more)")
    assert "(the page holds more)" not in page_context(INDEX_PAGE[1], INDEX_PAGE, limit=80), "no page tools: whole"
    row = row_text(INDEX_PAGE[3], page="2")
    assert row.startswith("p2/c2 (claim) [proved]: $(2k+1)^2") and "signed statement, read back: true" in row and "theorem sq : True" in row
    assert "kernel: accepted, axioms propext" in row and "breakdown by the Critic: ring" in row and "bound k ≤ 100" in row
    assert "cited passage, Euclid (verbatim): “the square of an odd number is odd”" in row and "tapped: prove ×2" in row
    q = row_text(INDEX_PAGE[2])
    assert "the Genius's answer (answered, open, unproved): Because." in q and "  s1 [derived] odd times odd" in q


def test_counting_keeps_the_first_prompt_and_every_call():
    from agents.told import Counting, Told
    told = Told()
    fake = FakeLLM([{"tag": "x", "match": "", "reply": "ok"}], Ledger())
    llm = Counting(fake, told)
    asyncio.run(llm.chat([{"role": "system", "content": "sys"}, {"role": "user", "content": "first"}], tag="x"))
    asyncio.run(llm.chat([{"role": "user", "content": "second"}], tag="x"))
    assert told.prompt == "[system]\nsys\n\n[user]\nfirst" and told.chars == len(told.prompt) and told.calls == 2 and len(fake.calls) == 2
    told.pull("page.get", {"ref": "c3", "marks": ["proved"]}, "some text")
    assert told.pulled == [{"tool": "page.get", "args": '{"ref": "c3", "marks": ["proved"]}', "chars": 9}]
    assert told.event()["told"] == {"index": [], "definitions": [], "notes": [], "chars": told.chars} and "pulled" in told.line()


def test_a_note_parses_with_the_rows_it_names_and_offers_no_verb():
    from server.refs import REF_PREFIX
    from agents.schemas import BUTTONS, KINDS_OF_INK
    assert "note" in KINDS_OF_INK and BUTTONS["note"] == [] and REF_PREFIX["note"] == "n"
    txt = '{"reading": "r", "agrees_with_record": true, "disagreement": null, "claims": [{"short": "hint", "prose": "use induction on n", "kind": "note", "about": ["c3", "p1/d1", "nope", 7]}]}'
    c = parse_claims(txt)["claims"][0]
    assert c["kind"] == "note" and c["buttons"] == [] and c["about"] == ["c3", "p1/d1"]
    assert "about" not in parse_claims('{"reading": "r", "claims": [{"short": "x", "prose": "p", "kind": "claim", "about": ["c1"]}]}')["claims"][0]


def test_the_kind_is_settled_by_rules_in_code_whatever_the_model_called_it():
    from agents.schemas import BUTTONS
    def kind(prose, k="claim"):
        return parse_claims(json.dumps({"reading": "r", "claims": [{"short": "x", "prose": prose, "kind": k}]}))["claims"][0]
    c = kind(r"Let $a$, $b$, $x$, $y$ be positive real numbers such that $ab \ge xa + yb$.")
    # a setup that only fixes objects and assumes something of them is an assumption; one that
    # names a notion or gives a value is a definition, whatever the model called it
    assert c["kind"] == "assumption" and c["buttons"] == BUTTONS["assumption"]
    for p in ("Assume $f$ is continuous on $[0, 1]$.", "Suppose $n$ is odd.", "Fix a prime $p$.", r"Let $a, b \in \mathbb{N}$ with $a, b > 0$.",
              r"Let $p$ be a prime with $p \ge 5$.", r"Assume $p^3$ divides $N$."):
        for k in ("claim", "definition", "assumption"):
            assert kind(p, k)["kind"] == "assumption", (p, k)
    for p in (r"Define $S_n = \sum_{k \le n} k$.", "We say $A$ is sum-free if no $a + b = c$ in $A$.", "Let $f(n) = n^2 + 1$.",
              r"Let $n \ge 1$. For integers $a, b$ we write $a \equiv b \pmod n$ if $n \mid a - b$."):
        for k in ("claim", "definition", "assumption"):
            assert kind(p, k)["kind"] == "definition", (p, k)
    assert kind("Let $F$ be a field; then $F[x]$ is a PID.", "assumption")["kind"] == "claim"
    assert parse_claims(json.dumps({"reading": "r", "claims": [{"short": "x", "prose": "Let $a, b > 0$.", "kind": "assumption",
                                                                "fixes": ["$a$", "$b$"]}]}))["claims"][0]["fixes"] == ["$a$", "$b$"]
    for p in ("Let $n$ be odd. Then $n^2$ is odd.", r"Let $x > 0$; it follows that $x^2 > 0$.", r"Assume $x > 0 \implies y > 0$.",
              "Every set of $n$ positive integers has a sum-free subset of size at least $n/3$.", "Letting $n \\to \\infty$ gives the bound."):
        assert kind(p)["kind"] == "claim", p
    assert kind("Let $x$ be real. Is $x^2 \\ge 0$?", "question")["kind"] == "question"      # a question stays one
    # "Prove that" / "Show that" is a claim, whatever the model called it (it may come back a question)
    for k in ("question", "claim", "example"):
        assert kind("Prove that $ab \\ge 4xy$.", k)["kind"] == "claim", k
    assert kind("Let $a, b > 0$ with $ab \\ge a + b$. Show that $ab \\ge 4$.", "question")["kind"] == "claim"
    assert kind("Can one show that the constant $1/3$ is sharp?", "question")["kind"] == "question"
    # a directive that asks for an answer is a question, whatever the model called it, even beside "Prove that"
    for p in ("Find all $n$ such that $n^2 + 1$ is prime.", "Solve $x^2 = 2x + 3$.", "Compute $\\int_0^1 \\sin x \\, dx$.",
              "Determine the largest $c$ with $|B| \\ge cn$.", "Let $a, b > 0$ with $ab \\ge a + b$. Find the minimum of $a + b$.",
              "(a) Evaluate $S_{10}$.", "Prove that $f$ is injective, and hence find $f^{-1}(2)$.", "Prove that $f$ is injective. Then find $f^{-1}(2)$.",
              "Given $a$ and $b$, determine $\\gcd(a, b)$."):
        for k in ("claim", "definition", "example", "question"):
            assert kind(p, k)["kind"] == "question", (p, k)
    for p in ("We find that $n^2$ is odd.", "Solutions of $x^2 = 2$ are irrational.", "Let $F$ be a field; then $F[x]$ is a PID.",
              "The sides $a$, $b$, $c$ determine the triangle."):
        assert kind(p)["kind"] == "claim", p
    assert kind("Find all $n$ ...", "note")["kind"] == "note"
    # a request for a figure is a question, a note included: the Genius draws it (it may come back a note)
    for p in ("Draw a setup satisfying defs d21-d31", "Draw a setup satisfying definitions d21–d31.", "Sketch the triangle $ABC$.",
              "Plot $f(x) = x \\sin(1/x)$ on $[-1, 1]$.", "(b) Draw the circumcircle of $AKL$.", "Please draw $K$ and $L$.",
              "Make a diagram of the configuration.", "Illustrate the case $n = 5$."):
        for k in ("note", "other", "claim", "definition", "example", "question"):
            assert kind(p, k)["kind"] == "question", (p, k)
    for p in ("Sketch of proof: induct on $n$.", "Sketch: by induction on $n$.", "Draw two cards at random; the probability both are aces is $1/221$."):
        assert kind(p, "note")["kind"] == "note" and kind(p)["kind"] == "claim", p
    # a note that changes a figure already drawn steers its Redraw: it names the figure, or is lassoed with the drawing
    assert kind("Draw f2 again with the labels larger", "note")["kind"] == "note"
    beside = parse_claims(json.dumps({"reading": "r", "claims": [{"short": "fig", "prose": "a triangle", "kind": "diagram"},
                                                                 {"short": "x", "prose": "draw it with $O$ in the middle", "kind": "note"}]}))["claims"]
    assert [c["kind"] for c in beside] == ["diagram", "note"]
    # an example is only what "For example", "Example" or "E.g." leads in; a concrete choice of objects is a definition
    for p in ("For example, $6 = 1 + 2 + 3$ is perfect.", "Example: $A = \\{1, 2, 4\\}$ is not sum-free.", "E.g. $n = 7$."):
        assert kind(p)["kind"] == "example" and kind(p, "example")["kind"] == "example", p
    for p in ("Let $A = \\{1, 2, 3, 5, 8, 13\\}$.", "Take $A = \\{1, 2, 3, 4, 5\\}$."):
        assert kind(p, "example")["kind"] == "definition", p
    # the setup rule reads the first word only: a setup behind a phrase is left to the prompt
    assert kind("For the test, take $A = \\{1, 2, 3, 4, 5\\}$.", "example")["kind"] == "claim"
    assert kind("$2 + 2 = 4$", "example")["kind"] == "claim"
    # `computation` is withdrawn: a reply that names it is read as a claim, and formalised like one
    from agents.schemas import KINDS_OF_INK
    assert "computation" not in KINDS_OF_INK and "computation" not in BUTTONS
    c = kind("$\\int_0^1 \\sin x \\, dx = \\cos 1 - 1$", "computation")
    assert c["kind"] == "claim" and "formalise" in c["buttons"]


def test_the_notes_reach_every_prompt_of_a_job():
    from agents.context import note_block, page_context
    from agents.search import fresh_context
    from agents.experimenter import task_for
    from agents.told import Told
    note = {"id": "n", "ref": "n1", "short": "hint", "kind": "note", "prose": "use induction on $n$", "appliesTo": ["c1"], "marks": ["open"], "record": {}}
    claim = {"id": "b", "ref": "c1", "short": "b", "kind": "claim", "prose": "$a^2$ is odd", "marks": ["open"],
             "record": {"brief": [{"id": "n", "ref": "n1", "prose": "use induction on $n$", "appliesTo": "c1", "t0": 1}]}}
    page = [claim, note]
    nb = note_block(claim, page)
    assert nb == "The mathematician's notes for this row (instructions to you; they prove nothing and unlock nothing):\n- n1 (applies to c1): use induction on $n$"
    told = Told()
    text = page_context(claim, page, told=told)
    assert nb in text and "n1" not in text.split("Other rows")[1] and told.notes == ["n1"] and told.index == []
    assert nb in task_for(claim, page, purpose="examples")
    msgs = fresh_context({"lean": "theorem t : True := by\n  sorry\n"}, {}, None, None, "", "", nb)
    assert msgs[1]["content"].startswith(nb) and "Return the whole file" in msgs[1]["content"]
    assert note_block(note, page) == ""


def _disagreement(choice: int):
    """An R-29 question: the record reads "BVC" in item e), the Conjecturer "BNC"; answered by `choice`."""
    from agents.conjecturer import Answers, read

    record = "Let\n" + "\n".join(f"{c}) point {c.upper()} inside triangle ABC" for c in "abcd") + "\ne) L point inside triangle BVC"
    mine = record.replace("BVC", "BNC")
    reply = json.dumps({"reading": mine, "agrees_with_record": False, "disagreement": "BVC against BNC in e)",
                        "claims": [{"short": "setup", "prose": "$L$ inside $BNC$", "kind": "definition"}]})
    again = json.dumps({"reading": record, "agrees_with_record": True, "disagreement": None,
                        "claims": [{"short": "setup", "prose": "$L$ inside $BVC$", "kind": "definition"}]})

    class Bus:
        def __init__(self):
            self.events = []

        async def render(self, ids):
            return b"\x89PNG"

        async def append(self, ev):
            self.events.append(ev)
            return ev

    bus = Bus()
    llm = FakeLLM([{"tag": "conjecturer", "match": "", "reply": reply}, {"tag": "conjecturer.record", "match": "", "reply": again}], Ledger())
    rec = {"id": "r1", "strokeIds": ["s1"], "text": record}
    asyncio.run(read(bus, llm, rec, [], Answers({"default_choice": choice}), log=lambda *_: None))
    return bus.events, llm.calls, record, mine


def test_disagreement_options_are_whole():
    """R-29: the question carries both readings whole. Cut at 120 characters, both options would stop before
    item e), the one place where they differ."""
    events, _, _, _ = _disagreement(1)
    q = next(e for e in events if e["type"] == "question")
    assert q["options"][0].endswith("triangle BVC") and q["options"][1].endswith("triangle BNC")


def test_disagreement_the_conjecturers_reading_keeps_its_rows():
    events, calls, _, mine = _disagreement(1)
    assert [e["type"] for e in events] == ["question", "answer", "claim"]
    assert events[2]["prose"] == "$L$ inside $BNC$" and events[2]["reading"] == mine
    assert [c["tag"] for c in calls] == ["conjecturer"]


def test_disagreement_the_transcription_writes_rows_from_it():
    """R-29: the transcription chosen, the rows come from the transcription, never from the
    Conjecturer's reading of the image the mathematician has just said was misread."""
    events, calls, record, _ = _disagreement(0)
    assert [e["type"] for e in events] == ["question", "answer", "claim"]
    assert events[2]["prose"] == "$L$ inside $BVC$" and events[2]["reading"] == record
    assert [(c["tag"], c["image"]) for c in calls] == [("conjecturer", True), ("conjecturer.record", False)]
    assert "BVC against BNC" in calls[1]["last"] and "triangle BVC" in calls[1]["last"]


def test_disagreement_neither_writes_nothing():
    events, calls, _, _ = _disagreement(2)
    assert [e["type"] for e in events] == ["question", "answer"] and len(calls) == 1


def test_a_read_back_cut_at_the_models_limit_says_so():
    """A read-back that stops mid-formula at the model's cap of tokens says so."""
    import asyncio
    from agents import formaliser

    class L:
        def __init__(self, finish):
            self.finish, self.kw = finish, None

        async def chat(self, messages, **kw):
            self.kw = kw
            return {"content": "For all $x$, $\\|x-U_1\\|^2", **({"finish": self.finish} if self.finish else {})}
    cut, whole = L("length"), L(None)
    assert "incomplete: do not sign it" in asyncio.run(formaliser.readback(cut, "theorem t : True := by sorry"))
    assert asyncio.run(formaliser.readback(whole, "theorem t : True := by sorry")) == "For all $x$, $\\|x-U_1\\|^2"
    assert "max_tokens" not in cut.kw                                  # no limit of our own (R-109)


def test_the_prover_is_asked_for_its_declarations_only_and_never_for_the_page_s_frame():
    """The page's frame (`import Mathlib`, `namespace Page`, the signed definitions, `end Page`) is code's (R-235): the
    prover's context says so, as `scope_note` does when code drops frame lines the model wrote, and asks for no part of
    it, so a file the model returns is never half a frame (an `end Page` with no `namespace Page` above it)."""
    from agents import page_lean
    from agents.search import fresh_context, scope_note
    st = {"lean": "import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem claim_t : True := by\n  sorry\n\nend Page\n"}
    told = "\n".join(str(m["content"]) for m in fresh_context(st, {}, None, None))
    assert "Code writes the page's frame" in told and "your declarations only" in told
    assert "keep `end Page`" not in told and "end Page` last" not in told
    assert "Code writes `namespace Page`, `end Page`" in scope_note(["end Page"])
    # a file of declarations only comes back whole, with the page's frame code writes
    mine = "theorem claim_t : True := by\n  trivial\n"
    assert page_lean.scope_lines(mine, st["lean"]) == []


def test_the_provers_rules_say_of_sorry_and_of_a_changed_header_what_the_search_does():
    """R-114 as the prover is told it: a file with `sorry` is compiled, `admit`, `axiom` and `opaque` are what is refused
    before compiling, and the turns in a row that stop a search are the search's own count; a changed header is
    restored and the file compiled, so no rule calls that turn wasted. The feedback after a reply with no Lean asks for
    `sorry` where the proof stops, which the rules must not call refused."""
    import re
    from agents import search as S
    from agents.prompts import PROVER_RULES
    refused = re.search(r"([^.]*) are refused before compiling", PROVER_RULES).group(1)
    assert set(re.findall(r"`(\w+)`", refused)) == {"admit", "axiom", "opaque"}
    assert "A file with `sorry` is compiled" in PROVER_RULES and "wasted" not in PROVER_RULES
    assert S.GAVE_UP == 5 and "after five\n   turns in a row" in PROVER_RULES


def test_what_stands_above_a_skeleton_is_told_by_what_it_is_and_used_by_name(monkeypatch):
    """The planner's rules say to state a closed fact as a lemma; what stands above its skeleton is never stated again,
    and `page.closed_facts` leaves it out, so the rules need no exception. Each group is told under its own head, an
    empty one not at all, and a declaration two groups share is shown once."""
    from agents import assemble, planner
    from agents.prompts import PLANNER
    monkeypatch.setattr(assemble, "_commands", lambda lean, cmds, signed=None: [({"name": n}, f"theorem {n} : True := by\n  sorry", [])
                                                                              for n in lean.split()])
    monkeypatch.setattr("agents.lean_read.cached", lambda text, preludes=(): [])
    told = planner.stubs_told([{"claimId": "n1", "theorem": "claim_s1", "lean": "claim_s1 shared"},
                               {"claimId": "l1", "theorem": "claim_l1", "lean": "claim_l1 shared", "lastPlan": True},
                               {"claimId": "toolkit", "theorem": "tk", "lean": "tk", "toolkit": True, "proved": True}])
    assert "stands above your skeleton already" not in PLANNER and "Never prove again what is closed." in PLANNER
    heads = ["Steps of the plan the mathematician adopted, each a signed statement of its own row, searched there:",
             "Lemmas of your last plan that the kernel closed:", "The plan's toolkit:"]
    at = [told.index(h) for h in heads]
    assert at == sorted(at) and told.count("theorem shared") == 1 and told.index("theorem shared") < at[1]
    assert "never state one of them again as a lemma of yours" in told and "page.closed_facts" not in told
    only = planner.stubs_told([{"claimId": "l1", "theorem": "claim_l1", "lean": "claim_l1", "lastPlan": True}])
    assert heads[1] in only and heads[0] not in only and heads[2] not in only


def test_a_row_of_a_plan_is_told_the_one_limit_on_its_helpers_names(monkeypatch):
    """`assemble.name_problems` refuses a helper under a name Mathlib has; the note that leaves the names to the
    prover says so."""
    from agents import assemble
    from agents import search as S
    cmds = [{"kind": "declaration", "keyword": "theorem", "name": "add_comm"},
            {"kind": "declaration", "keyword": "theorem", "name": "claim_p"}]
    why = assemble.name_problems("", "claim_p", [], in_mathlib=lambda n: n == "add_comm", cmds=cmds)
    assert why and "Mathlib's own" in why
    monkeypatch.setattr(assemble, "stub_block", lambda stubs: "theorem claim_s1 : True := by\n  sorry")
    note = S.stubs_note([{"claimId": "a1", "theorem": "claim_s1", "lean": "…"}], "claim_p")
    assert "as you like, except by a name Mathlib already has" in note


def test_the_frozen_statement_is_shown_without_the_page_s_frame():
    """The prover copies the frame it is shown (`import Mathlib`, `namespace Page`, `end Page`): a statement in the
    page's namespace is shown as its signed definitions and its theorem, and said to be so; one from before the
    namespace stays the file as given."""
    from agents import page_lean
    from agents.search import fresh_context
    lean = page_lean.page_file([{"names": ["c_M"], "decl": "def c_M : ℕ := 3"}], "theorem claim_t : c_M = 3 := by\n  sorry")
    sys_msg = fresh_context({"lean": lean, "theorem": "claim_t"}, {}, None, None)[0]["content"]
    for frame in ("import Mathlib", "namespace Page", "end Page", "-- page definition", "noncomputable section"):
        assert frame not in sys_msg, frame
    assert ("The frozen statement: the page's definitions as signed, then the theorem. Code writes the definitions and the "
            "page's frame around every file you return:\n```lean\ndef c_M : ℕ := 3\n\n"
            "theorem claim_t : c_M = 3 := by\n  sorry\n```") in sys_msg
    old = "import Mathlib\n\ntheorem t : True := by\n  sorry\n"
    assert "The frozen statement (file as given):\n```lean\n" + old + "```" in fresh_context({"lean": old}, {}, None, None)[0]["content"]


def test_the_prover_is_asked_for_its_proof_as_far_as_it_goes_as_its_rules_allow():
    """Rule 2 compiles a file with `sorry`, and the feedback after a reply with no file asks for `sorry` where the
    proof stops: the context's last line does not ask for a complete proof beside them."""
    from agents.search import fresh_context
    user = fresh_context({"lean": "import Mathlib\n\ntheorem t : True := by\n  sorry\n"}, {}, None, None)[1]["content"]
    assert user.endswith("Return the whole file, the proof as far as you can take it.") and "complete proof" not in user


def test_the_first_decline_ends_a_hidden_step_s_search_and_only_where_asked():
    """A hidden step's prover is told to say a false step is false in words, and that this ends its search: with
    `decline_ends` the first reply with no Lean stops it, its words kept as the stop's `declined`; without, the search
    asks for a file again as before."""
    from tests.test_prover_briefing import STATEMENT, Bus, NameKernel
    prose = "The step is false as stated: at x = 0 the conclusion fails."
    for ends in (True, False):
        llm = FakeLLM([{"tag": "prover", "match": "", "reply": prose}], Ledger())
        bus = Bus()
        got = asyncio.run(search(bus, llm, NameKernel(), Ledger(max_turns_per_claim=3), {"id": "c-1", "short": "arc"}, STATEMENT,
                                 max_turns=3, log=lambda *a: None, certify=False, decline_ends=ends))
        stopped = [e for e in bus.events if e["type"] == "search" and e["status"] == "stopped"]
        asked_again = any("That reply had no Lean file" in str(m) for c in llm.calls for m in [c.get("last")])
        assert len(stopped) == 1 and got == (stopped[0] if ends else None)       # the tree reads the words from its stop
        if ends:
            assert len(llm.calls) == 1 and not asked_again and stopped[0]["declined"] == prose and stopped[0]["file"]
        else:
            assert len(llm.calls) == 3 and asked_again and "declined" not in stopped[0]


def test_an_output_kept_whole_crosses_the_drivers_socket_and_a_larger_event_is_refused_before_it_is_sent(tmp_path, monkeypatch):
    """The largest event a driver sends is an output kept whole (`views.OUTPUT_MAX`); the server's socket takes it. An
    event past `origin.DRIVER_MSG_MAX` is refused by the bus before it is sent, so the socket stays open and the
    driver lives: only the job that wrote it fails."""
    from aiohttp.test_utils import TestServer
    from agents import views
    from agents.bus import PageBus
    from server import origin
    from server.app import make_app
    assert origin.DRIVER_MSG_MAX >= 4 * views.OUTPUT_MAX

    async def scenario():
        app = make_app(pages_root=tmp_path, recogniser={})
        token = "t" * 32
        app["agent_token"] = token
        monkeypatch.setattr("server.bearer.agents_headers", lambda: {"Authorization": f"Bearer {token}"})
        srv = TestServer(app); await srv.start_server()
        try:
            async with PageBus(f"http://127.0.0.1:{srv.port}", "t", "1") as bus:
                big = await bus.append(views.output_event("x" * (5 * 2**20), "prover", "c"))      # past the library's 4 MiB
                assert big["seq"] and not bus.closed
                with pytest.raises(ValueError, match="not sent"):
                    await bus.append({"type": "output", "id": "out-huge", "kind": "prover", "claimId": "c",
                                      "text": "x" * (origin.DRIVER_MSG_MAX + 1)})
                after = await bus.append(views.output_event("small", "prover", "c"))
                assert after["seq"] > big["seq"] and not bus.closed
        finally:
            await srv.close()
    asyncio.run(scenario())
