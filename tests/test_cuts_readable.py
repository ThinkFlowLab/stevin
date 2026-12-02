"""A cut of what a model reads only where the call can read past it, and a gate in code that says when not.
R-111: a marker names a handle that `more`/`grep` read, or a tool the call has; a call without one reads the text whole."""
import asyncio
import json

from agents import llm as llm_mod
from agents.context import outcome_block, page_context, row_out
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.tools import Tool, run_with_tools, search_lines
from agents.views import READERS, unreadable_cuts, view

LONG = "word " * 3000


def test_a_marker_is_readable_only_with_a_tool_the_call_has():
    handle_cut = view(LONG, "other", "out-0123456789ab")
    lost = view(LONG, "other", None)
    assert "more(\"out-0123456789ab\"" in handle_cut and "the rest was not kept" in lost
    user = lambda t: [{"role": "user", "content": t}]                  # noqa: E731
    assert unreadable_cuts(user(handle_cut), frozenset({"more", "grep"})) == []
    assert unreadable_cuts(user(handle_cut), frozenset({"page.get"})), "more(…) named, but the call has no more"
    assert unreadable_cuts(user(lost), frozenset({"more", "grep", "page.get"})), "nothing kept: never readable"
    named = "x … [cut: 12 more characters; page.get c3 reads it whole]"
    assert unreadable_cuts(user(named), frozenset({"page.get"})) == [] and unreadable_cuts(user(named), frozenset())
    assert unreadable_cuts(user("y … [cut: 12 more characters]"), frozenset({"more", "page.get"})), "a cut that names nothing"
    assert unreadable_cuts(user("x\n… (the page holds more)"), frozenset()) and not unreadable_cuts(user("x\n… (the page holds more)"), frozenset({"page.get"}))
    assert unreadable_cuts([{"role": "assistant", "content": named}], frozenset()) == [], "a model's own turn is its own"


def test_the_gate_reports_to_the_central_log(monkeypatch):
    lines = []
    monkeypatch.setattr("server.stevinlog.write", lambda msg, **kw: lines.append((msg, kw)))
    bad = llm_mod.report_unreadable([{"role": "user", "content": "x … [cut: 5 more characters]"}], "genius.hint", "m")
    assert bad and lines and lines[0][0].startswith("cut-unreadable m genius.hint") and lines[0][1]["level"] == "warning"


def test_a_tool_reply_is_cut_only_for_a_call_that_can_read_on():
    async def big(_args):
        return LONG

    kept = []

    async def keep(ev):
        kept.append(ev)

    async def more(_args):
        return "more of it"

    def run(tools):
        llm = FakeLLM([{"tag": "t", "match": "", "reply": json.dumps({"tool": "mathlib.search", "args": {"query": "q"}}), "once": True},
                       {"tag": "t", "match": "", "reply": "done"}], Ledger())
        msgs = [{"role": "user", "content": "go"}]
        asyncio.run(run_with_tools(llm, msgs, tools, tag="t", lean_calls=2, page_calls=2, log=lambda *a: None))
        return llm, msgs

    # the Lean tools alone (planner.toolkit, the tree planner, coverage): nothing to read on with, so whole
    llm, msgs = run([Tool("mathlib.search", big, kind="search", pool="lean")])
    assert any(LONG in str(m["content"]) for m in msgs) and llm.unreadable == []
    # with `more` and a place to keep it: cut, the marker names the handle, and the gate is content
    llm, msgs = run([Tool("mathlib.search", big, kind="search", pool="lean", keep=keep), Tool("more", more, counted=False, kind="view", keep=keep)])
    assert not any(LONG in str(m["content"]) for m in msgs) and kept and llm.unreadable == []
    assert READERS.get() == frozenset(), "the call's readers do not outlive it"


def test_the_page_s_own_views_are_whole_where_they_cannot_be_read_on():
    rows = [{"id": f"c-{i}", "ref": f"c{i}", "kind": "claim", "prose": f"row {i}: " + "w " * 300, "place": i} for i in range(40)]
    me = {"id": "c-x", "ref": "c99", "kind": "claim", "prose": "p"}
    whole = page_context(me, rows + [me])
    assert "(the page holds more)" not in whole, "no page tools: the index whole"
    assert "(the page holds more)" in page_context(me, rows + [me], tools=True, limit=2000)
    passage = "a verbatim passage " * 200
    cited = {"id": "c-1", "ref": "c1", "kind": "claim", "prose": "p",
             "record": {"citations": [{"label": "Hardy 1934, p. 3", "polarity": "states", "passage": passage}]}}
    assert passage in row_out(cited, claims=[cited]).text
    lines = search_lines("row", {"1": rows})
    assert lines[-1].startswith("… and 20 more rows"), "a selection says how many it left out"


def test_ideas_reads_a_dead_tree_whole():
    c = {"id": "c-1", "ref": "c1", "kind": "claim", "prose": "p", "record": {}}
    nodes = [{"node": f"n{i}", "title": f"step {i}", "state": "closed", "lean": f"theorem s{i} : True := by sorry", "level": 1}
             for i in range(20)] + [{"node": f"f{i}", "title": f"fail {i}", "state": "false", "lean": "theorem f : False := by sorry"}
                                     for i in range(15)]
    text = outcome_block(c, [c], nodes)
    assert "step 19" in text and "fail 14" in text and "[cut:" not in text


def test_page_get_reads_an_experimenter_result_whole():
    """The evidence line's summary is cut for the margin; the counterexample, the notes and the output's handle follow
    it whole, so a model that reads the row can read the result (R-111)."""
    witness = "a=2, p=2, b=1, S=" + ", ".join(f"({i},{i + 1})" for i in range(60))
    notes = "Reading the claim as: for prime p > 5 " + "and so on " * 20
    ev = {"purpose": "refute", "status": "counterexample", "text": f"counterexample {witness[:89]}… · not kernel-checked",
          "counterexample": witness, "notes": notes, "outputId": "out-0123456789ab"}
    row = {"id": "c-1", "ref": "c1", "kind": "claim", "prose": "p", "record": {"evidence": [ev]}}
    text = row_out(row, claims=[row]).text
    assert witness in text and notes in text and 'more("out-0123456789ab")' in text
    tree = outcome_block(row, [row], [{"node": "n1", "level": 1, "item": "1", "theorem": "s1", "state": "open"}],
                         evidence=[{**ev, "node": "n1", "purpose": "examples"}])
    assert "The Experimenter's checks on the steps" in tree and witness in tree and notes in tree


def test_the_definitions_read_whole_where_no_tool_reads_on():
    import asyncio
    from agents.definitions import told_block
    from agents.retriever import page_definitions
    readback = "A set is sum-free when " + "no two of its elements sum to a third " * 20
    block = told_block([{"ref": "d1", "signed": True, "names": ["SumFree"], "decl": "def SumFree (A : Set ℕ) : Prop := True",
                         "readback": readback, "shadows": [], "tokens": []}])
    assert readback.strip() in block
    prose = "Let $B_\\theta$ be " + "the set of those a in A whose fractional part lies in the middle third " * 10

    class B:
        async def state(self):
            return {"claims": [{"ref": f"d{i}", "kind": "definition", "prose": prose} for i in range(8)]}
    got = asyncio.run(page_definitions(B()))
    assert got.count(prose.strip()) == 8
