"""The prover looks things up (R-79): the name check by code after every compile, the
briefing turn with tools at the start and after each restart, and the stop when a restart does not change the error.
The case: forty turns guessing Mathlib's names, the last twenty all "Invalid field `prod`"."""

import asyncio
import sqlite3

import pytest

from agents.lean_tools import missing_names, repair_names
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.search import IDLE_RESTART, search
from agents.tools import Tool
from kernel import mathlib_index as mi

STMT = "import Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  sorry\n"
STATEMENT = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
FIELD = ("Invalid field `prod`: The environment does not contain `HasFDerivAtFilter.prod`, so it is not possible to project "
         "the field `prod` from an expression\n  hf\nof type\n  HasFDerivAtFilter f (ContinuousLinearMap.toSpanSingleton ℝ f') (nhds x ×ˢ pure x)")
DECLS = {
    "HasFDerivAtFilter.prodMk": "theorem HasFDerivAtFilter.prodMk (hf₁ : HasFDerivAtFilter f₁ f₁' x L) (hf₂ : HasFDerivAtFilter f₂ f₂' x L) : …",
    "HasDerivAt.prodMk": "theorem HasDerivAt.prodMk (hf₁ : HasDerivAt f₁ f₁' x) (hf₂ : HasDerivAt f₂ f₂' x) : …",
    "ContinuousLinearMap.smulRight": "def ContinuousLinearMap.smulRight (c : M₁ →L[R] S) (f : M₂) : M₁ →L[R] M₂",
    "Path.coe_mk'": "theorem Path.coe_mk' (f : C(I, X)) (h₁ h₂) : ⇑(Path.mk f h₁ h₂) = f",
    "integral_pow": "theorem integral_pow (n : ℕ) : ∫ x in a..b, x ^ n = (b ^ (n + 1) - a ^ (n + 1)) / (n + 1)",
    "intervalIntegral.integral_add": "theorem intervalIntegral.integral_add …",
    "Set.prod": "def Set.prod (s : Set α) (t : Set β) : Set (α × β)",
}


@pytest.fixture
def index(tmp_path, monkeypatch):
    db = tmp_path / "mathlib.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table decls(name text primary key, kind text, module text, line integer, statement text, doc text);
        create virtual table fts using fts5(words, doc, statement, content='', tokenize="unicode61 remove_diacritics 2");
        create table named(norm_title text, title text, decl text);
        create table meta(key text primary key, value text);""")
    for name, st in DECLS.items():
        cur = con.execute("insert into decls values (?,?,?,?,?,?)", (name, "theorem", "M", 1, st, ""))
        con.execute("insert into fts(rowid, words, doc, statement) values (?,?,?,?)", (cur.lastrowid, mi.name_words(name), "", st))
    con.commit()
    con.close()
    monkeypatch.setattr(mi, "DB", db)
    return db


def test_near_names_come_from_the_namespace_the_spelling_and_the_top_level(index):
    assert [d["name"] for d in mi.near("HasFDerivAtFilter.prod")][0] == "HasFDerivAtFilter.prodMk"
    assert [d["name"] for d in mi.near("ContinuousLinearMap.smul_right")][0] == "ContinuousLinearMap.smulRight"
    assert [d["name"] for d in mi.near("Path.coe_mk")][0] == "Path.coe_mk'"
    assert [d["name"] for d in mi.near("intervalIntegral.integral_pow")][0] == "integral_pow"
    assert mi.near("HasFDerivAtFilter.prodMk") and "HasFDerivAtFilter.prodMk" not in [d["name"] for d in mi.near("HasFDerivAtFilter.prodMk")]


def test_without_an_index_nothing_is_said(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    # without the index a name cannot be told missing: the compiler's own message stands, and nothing is added
    assert repair_names([{"text": "Unknown identifier `deriv_prod`"}]) == ("", [])
    assert repair_names([{"text": "unsolved goals\n⊢ 0 < t"}]) == ("", [])


def test_the_files_own_names_are_not_repaired():
    errs = [{"text": "Unknown constant `claim_arc_gam_extend`"}, {"text": "Unknown identifier `gam.extend`"},
            {"text": "Unknown identifier `deriv_prod`"}, {"text": "Unknown identifier `deriv_prod`"}]
    assert missing_names(errs, {"claim_arc", "gam"}) == ["deriv_prod"]


def test_an_invalid_field_gets_the_real_field_and_says_where_it_was_looked_up(index):
    text, record = repair_names([{"text": FIELD}])
    assert "`HasFDerivAtFilter.prod` is not in the pinned Mathlib" in text and "HasFDerivAtFilter.prodMk :" in text
    assert "unfolds to" in text and record[0]["near"][0] == "HasFDerivAtFilter.prodMk"


class NameKernel:
    """Every file fails on the same missing field, unless it uses prodMk."""

    def __init__(self):
        self.calls = []

    async def compile(self, source, names=None, **kw):
        self.calls.append(source)
        if "prodMk" in source:
            return {"ok": True, "messages": [], "axioms": {n: ["propext"] for n in (names or [])}, "seconds": 0.1}
        return {"ok": False, "messages": [{"severity": "error", "line": 4, "col": 2, "text": FIELD}], "axioms": {}, "seconds": 0.1}

    async def certify(self, name, solution, theorem_names, challenge=None):
        return {"accepted": True, "steps": [{"name": "build_solution", "ok": True}], "seconds": {}, "log": "", "env": {}}


class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = dict(ev, seq=len(self.events) + 1)
        self.events.append(ev)
        return ev


def file(body: str) -> str:
    return "```lean\n" + STMT.replace("sorry", body) + "```"


def test_the_name_check_reaches_the_next_turn_and_the_record(index):
    ledger = Ledger(max_turns_per_claim=10)
    llm = FakeLLM([{"tag": "prover", "match": "prodMk", "reply": file("exact hf.prodMk hg")},
                   {"tag": "prover", "match": "", "reply": file("exact hf.prod hg")}], ledger)
    bus = Bus()
    cert = asyncio.run(search(bus, llm, NameKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=10, log=lambda *a: None))
    assert cert and cert["accepted"] and cert["turns"] == 2, "the second turn read the name the check gave"
    named = [e for e in bus.events if e["type"] == "search" and e.get("names")]
    assert named and named[0]["names"][0]["near"][0] == "HasFDerivAtFilter.prodMk"


def test_a_restart_that_does_not_change_the_error_stops_the_search(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=40)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg")}], ledger)
    bus = Bus()
    cert = asyncio.run(search(bus, llm, NameKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=40, log=lambda *a: None))
    assert cert is None
    last = bus.events[-1]
    assert last["status"] == "stopped" and "the same error after a restart" in last["note"]
    assert last["turn"] == 2 * IDLE_RESTART + 1 <= 20, "Calculus page 1 ran to 40 (turn 1 sets the best count, then two idle runs)"


def test_one_context_stops_where_it_would_restart_and_past_its_money(tmp_path, monkeypatch):
    """`restart` off (a row's or a step's context, driver.row_contexts): no restart; the next context is the caller's."""
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=40)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg")}], ledger)
    bus = Bus()
    assert asyncio.run(search(bus, llm, NameKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=40,
                              log=lambda *a: None, restart=False)) is None
    last = bus.events[-1]
    assert last["status"] == "stopped" and last["note"].startswith(f"no progress in {IDLE_RESTART} turns") and last["turn"] == IDLE_RESTART + 1
    bus = Bus()
    assert asyncio.run(search(bus, FakeLLM([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg"), "cost": 0.4}], ledger),
                              NameKernel(), ledger, {"id": "c-2", "short": "arc"}, STATEMENT, max_turns=40, log=lambda *a: None,
                              max_cost=1.0)) is None
    last = bus.events[-1]
    assert last["status"] == "stopped" and last["note"].startswith("this context's money") and last["turn"] == 3


class MovingKernel(NameKernel):
    """The same message every turn, at a line that moves with each restart: "omega could not prove the goal:", as
    in a search restarted twice on that text, at lines 63-69 and 78, then proved."""

    def __init__(self, lines):
        super().__init__()
        self.lines = lines

    async def compile(self, source, names=None, **kw):
        self.calls.append(source)
        line = self.lines(len(self.calls))
        return {"ok": False, "messages": [{"severity": "error", "line": line, "col": 6, "text": "omega could not prove the goal:\n…"}],
                "axioms": {}, "seconds": 0.1}


def test_the_same_text_at_another_place_after_a_restart_does_not_stop_the_search(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=40)
    # a file of its own each turn: the same file is compiled once a search (`search.Once`), and Lean says the same of it
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file(f"omega -- {n}"), "once": True} for n in range(30)], ledger)
    bus = Bus()
    kernel = MovingKernel(lambda n: 60 + 10 * ((n - 1) // (IDLE_RESTART + 1)))     # a new line after each restart
    asyncio.run(search(bus, llm, kernel, ledger, {"id": "c-1", "short": "s10"}, STATEMENT, max_turns=30, log=lambda *a: None))
    last = bus.events[-1]
    assert last["status"] == "stopped" and "no proof in its 30 turns; last error: omega" in last["note"], "it ran to its turn limit"


def test_the_same_text_at_the_same_place_after_a_restart_stops_and_says_where(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=40)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file("omega")}], ledger)
    bus = Bus()
    asyncio.run(search(bus, llm, MovingKernel(lambda n: 63), ledger, {"id": "c-1", "short": "s10"}, STATEMENT, max_turns=30,
                       log=lambda *a: None))
    last = bus.events[-1]
    assert last["status"] == "stopped" and "the same error after a restart (line 63)" in last["note"]
    assert last["turn"] == 2 * IDLE_RESTART + 1


def test_the_briefing_turn_looks_up_then_the_compile_turns_have_no_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    asked = []

    async def lookup(args):
        asked.append(args)
        return "HasDerivAt.prodMk (index; M)\n  theorem HasDerivAt.prodMk …"
    tools = [Tool("mathlib.search", lookup, pool="lean", kind="search")]
    ledger = Ledger(max_turns_per_claim=10)
    llm = FakeLLM([
        {"tag": "prover", "match": "HasDerivAt.prodMk (index", "reply": file("exact hf.prodMk hg")},
        {"tag": "prover", "match": "", "reply": '{"tool": "mathlib.search", "args": {"query": "HasDerivAt prod"}}'},
    ], ledger)
    bus = Bus()
    cert = asyncio.run(search(bus, llm, NameKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=10,
                              log=lambda *a: None, briefing={"tools": tools, "calls": 2}))
    assert cert and cert["accepted"] and cert["turns"] == 1
    assert asked == [{"query": "HasDerivAt prod"}]
    assert [c["tools"] for c in llm.calls] == [["mathlib_search"], ["mathlib_search"]], "both calls of the briefing offer its tools"
    assert all(c["reasoning"] == {"enabled": False} for c in llm.calls)


def test_the_briefing_is_capped_and_later_turns_are_plain_compile_turns(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    asked = []

    async def lookup(args):
        asked.append(args)
        return "nothing useful"
    tools = [Tool("mathlib.search", lookup, pool="lean", kind="search")]
    ledger = Ledger(max_turns_per_claim=10)
    llm = FakeLLM([
        {"tag": "prover", "match": "No Lean or Mathlib calls are left", "reply": file("exact hf.prod hg"), "once": True},
        {"tag": "prover", "match": "Compiler errors", "reply": file("exact hf.prodMk hg")},
        {"tag": "prover", "match": "", "reply": '{"tool": "mathlib.search", "args": {"query": "again"}}'},
    ], ledger)
    bus = Bus()
    cert = asyncio.run(search(bus, llm, NameKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=10,
                              log=lambda *a: None, briefing={"tools": tools, "calls": 2}))
    assert cert and cert["turns"] == 2
    assert len(asked) == 2, "two lookups, then the cap"
    offered = [c["tools"] for c in llm.calls]
    # two lookups, a third refused, the file; then a compile turn without the lookups (R-79), offered only the edit tool on
    # the prover's own file, which looks nothing up
    assert [bool(o) for o in offered[:4]] == [True] * 4 and offered[4] == ["str_replace"], offered


def test_two_searches_on_one_row_each_get_their_own_turns(tmp_path, monkeypatch):
    """A second search has its own turns: counted per row for the driver's life, a later Prove stops at turn 0 with
    "budget: 40 turns for claim c-rp-…"."""
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=5)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file("omega")}], ledger)
    for run in ("se-1", "se-2"):
        bus = Bus()
        asyncio.run(search(bus, llm, MovingKernel(lambda n: n), ledger, {"id": "c-1", "short": "c1"}, STATEMENT, max_turns=5,
                           log=lambda *a: None, turn_key=f"c-1#{run}"))
        last = bus.events[-1]
        assert last["turn"] == 5 and last["note"].startswith("no proof in its 5 turns"), last["note"]


def test_a_second_search_is_told_where_the_first_stopped():
    from agents.driver import earlier_search_note
    searches = [{"status": "running", "turn": 39, "file": "out-a"},
                {"status": "stopped", "turn": 40, "note": "no proof in its 40 turns; last error: Invalid field `prod`",
                 "lastMessage": "Invalid field `prod`: …", "file": "out-b"}]
    note = earlier_search_note(searches, {"out-b": "theorem claim_arc_h : True := trivial\n\ntheorem claim_arc : … := by\n  exact hf.prod hg\n"})
    assert "stopped after 40 turns" in note and "Invalid field `prod`" in note and "exact hf.prod hg" in note
    assert earlier_search_note([{"status": "running", "turn": 3}], {}) == ""
    # the file as code kept it, framed: shown without the frame, as the statement is
    from agents import page_lean
    kept = page_lean.page_file([{"names": ["c_M"], "decl": "def c_M : ℕ := 3"}], "theorem claim_t : c_M = 3 := by\n  simp")
    note = earlier_search_note(searches, {"out-b": kept})
    assert "Its last proof file:\n```lean\ntheorem claim_t : c_M = 3 := by\n  simp\n```" in note
    assert "namespace Page" not in note and "end Page" not in note and "def c_M" not in note


class SayingKernel(NameKernel):
    """Every file fails on one error, and Lean also says what a #check shows and what exact? found."""

    async def compile(self, source, names=None, **kw):
        self.calls.append(source)
        line = next(i for i, l in enumerate(source.splitlines(), 1) if "exact?" in l)
        return {"ok": False, "axioms": {}, "seconds": 0.1, "messages": [
            {"severity": "information", "line": 1, "col": 0, "text": "HasDerivAt.prodMk : HasDerivAt f₁ f₁' x → …"},
            {"severity": "error", "line": line + 1, "col": 2, "text": "unsolved goals\n⊢ 0 < x + 1"},
            {"severity": "information", "line": line, "col": 2, "text": "Try this: exact lt_add_one_of_lt h"},
            {"severity": "information", "line": 1, "col": 0, "text": "'claim_arc' depends on axioms: [propext]"}]}


def test_the_prover_reads_what_lean_said_besides_the_errors(tmp_path, monkeypatch):
    """What Lean says besides the errors (`logInfo`, `exact?`) reaches the prover; given nothing back, a prover turns its
    lookups into errors for the rest of the search."""
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=3)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file("exact?\n  linarith")}], ledger)
    bus = Bus()
    asyncio.run(search(bus, llm, SayingKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=2, log=lambda *a: None))
    fed = llm.calls[1]["last"]
    assert fed.index("unsolved goals") < fed.index("What Lean said besides the errors"), "the errors come first"
    assert "Try this: exact lt_add_one_of_lt h" in fed and "HasDerivAt.prodMk :" in fed
    assert "depends on axioms" not in fed


class CleanKernel(NameKernel):
    async def compile(self, source, names=None, **kw):
        self.calls.append(source)
        return {"ok": True, "messages": [{"severity": "information", "line": 4, "col": 2, "text": "Try this: exact lt_add_one_of_lt h"}],
                "axioms": {n: ["propext"] for n in (names or [])}, "seconds": 0.1}

    async def certify(self, *a, **k):
        raise AssertionError("a file with exact? in it is not certified")


def test_a_file_that_compiles_with_exact_question_mark_in_it_is_not_certified(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, "DB", tmp_path / "none.sqlite")
    ledger = Ledger(max_turns_per_claim=3)
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": file("exact?")}], ledger)
    bus = Bus()
    asyncio.run(search(bus, llm, CleanKernel(), ledger, {"id": "c-1", "short": "arc"}, STATEMENT, max_turns=2, log=lambda *a: None))
    fed = llm.calls[1]["last"]
    assert "still has exact?: replace each by the term or tactic Lean suggested" in fed and "Try this: exact lt_add_one_of_lt h" in fed


def test_the_goal_at_a_sorry_comes_back():
    from agents.search import untraced, with_traces
    f = "import Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  sorry\n"
    sent, at, extra = with_traces(f)
    assert "(trace_state; sorry)" in sent and extra == 3
    traced = next(i for i, l in enumerate(sent.splitlines(), 1) if "trace_state" in l)
    assert untraced([{"line": traced, "severity": "information", "text": "x : ℝ\n⊢ 0 < x + 1"}], at, extra)[0]["line"] == 4
