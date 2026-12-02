"""The shared tool loop and the page tools (agents/tools.py) against a scripted model and a stub of the bus. Fast."""

import asyncio
import json

import pytest

from agents import formaliser
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.told import Counting, Told
from agents.tools import NO_CALLS_LEFT, NO_PAGE_LEFT, NO_TOOLS_LEFT, Tool, page_tools, params, parse_call, run_with_tools, search_lines

PAGE1 = [{"id": "d", "ref": "d1", "short": "def-b", "kind": "definition", "prose": "$B_\\theta$ is the set of $a$ with $\\{a\\theta\\} \\in (1/3, 2/3)$", "marks": ["open"], "record": {}},
         {"id": "c", "ref": "c1", "short": "arc", "kind": "claim", "prose": "the arc is sum-free", "marks": ["proved"],
          "record": {"statement": {"id": "st", "lean": "theorem arc : True := by\n  sorry\n", "readback": "true"}, "signature": {"statementId": "st"}}}]
PAGE2 = [{"id": "q", "ref": "q1", "short": "why", "kind": "question", "prose": "why is the arc sum-free?", "marks": ["open"], "record": {}}]


class Bus:
    """The reads the page tools make, over two pages of one board."""
    page = "1"

    def __init__(self, fail=False):
        self.fail = fail

    async def state(self):
        if self.fail:
            raise RuntimeError("server down")
        return {"claims": PAGE1}

    async def state_of(self, page):
        return {"claims": {"1": PAGE1, "2": PAGE2}[page]}

    async def pages(self):
        return ["1", "2"]


def test_parse_call_reads_a_call_and_nothing_else():
    assert parse_call('{"tool": "page.get", "args": {"ref": " c3 ", "n": 2}}', ("page.get",)) == {"tool": "page.get", "args": {"ref": "c3", "n": 2}}
    assert parse_call('{"outcome": "answered", "short": "x"}', ("page.get",)) is None and parse_call("prose", ("page.get",)) is None
    assert parse_call('```python\nprint(1)\n# RESULT {"status": "value"}\n```', ("page.get",)) is None      # a program is not a call
    for bad in ('{"tool": "shell", "args": {"query": "rm"}}', '{"tool": "page.get", "args": "c3"}'):
        with pytest.raises(ValueError):
            parse_call(bad, ("page.get",))


def test_the_loop_counts_tools_against_their_own_caps_and_records_every_pull():
    ledger = Ledger()
    get = json.dumps({"tool": "page.get", "args": {"ref": "c1"}})
    count = json.dumps({"tool": "count", "args": {"n": "3"}})
    script = [{"tag": "t", "match": NO_PAGE_LEFT, "reply": count, "once": True},        # after the page cap: one counted call
              {"tag": "t", "match": NO_CALLS_LEFT, "reply": "FINAL", "once": True},       # after the tool cap: the final reply
              {"tag": "t", "match": "", "reply": get}]                                    # otherwise: pull the page, again and again
    told = Told()
    llm = Counting(FakeLLM(script, ledger), told)
    seen = []

    async def counted(args):
        seen.append(args)
        return {"n": args["n"]}
    tools = [*page_tools(Bus()), Tool("count", counted)]
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    used = []
    r, why = asyncio.run(run_with_tools(llm, messages, tools, tag="t", tool_calls=0, page_calls=2, used=used))
    assert r["content"] == "FINAL" and why is None
    assert [p["tool"] for p in told.pulled] == ["page.get", "page.get"] and told.pulled[0]["args"] == '{"ref": "c1"}'   # the third pull was refused
    assert seen == [] and [u["tool"] for u in used] == ["page.get", "page.get"]              # tool_calls=0: the counted call never ran
    assert "Result of page.get:\nc1 (claim) [proved]: the arc is sum-free" in messages[3]["content"]
    # tool_calls=0: past the page cap no pool has a call left, and the model is told plainly to answer
    assert told.calls == 5 and messages[-1]["content"] == f"{NO_CALLS_LEFT} {NO_TOOLS_LEFT}" and told.prompt.startswith("[system]\ns")


def test_a_call_that_cannot_be_read_is_asked_once_more_then_given_up():
    ledger = Ledger()
    llm = FakeLLM([{"tag": "t", "match": "could not be read", "reply": "FINAL", "once": True}, {"tag": "t", "match": "", "reply": '{"tool": "shell", "args": {}}'}], ledger)
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "u"}], page_tools(Bus()), tag="t"))
    assert r["content"] == "FINAL"
    llm = FakeLLM([{"tag": "t", "match": "", "reply": '{"tool": "page.get", "args": {}}'}], ledger)      # a call without its ref, twice
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "u"}], page_tools(Bus()), tag="t"))
    assert r is None and "needs a ref" in why
    llm = FakeLLM([{"tag": "t", "match": "", "reply": '{"tool": "shell", "args": {}}'}], ledger)
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "u"}], page_tools(Bus()), tag="t", retries=0))
    assert r is None and "could not be read" in why


def txt(out):
    """A tool's reply as the model would read it whole: a row's record or search results come as views.Out."""
    return out.text if hasattr(out, "text") else out


def test_page_get_and_page_search_answer_in_sentences_never_exceptions():
    tools = page_tools(Bus(), page="1")
    get0, search0 = tools[0], tools[1]

    class T:                                     # the handlers, their replies unwrapped
        def __init__(self, t):
            self.t, self.counted = t, t.counted

        async def _h(self, a):
            return txt(await self.t.handler(a))

        @property
        def handler(self):
            return self._h
    get, search = T(get0), T(search0)
    assert asyncio.run(get.handler({"ref": "d1"})).startswith("d1 (definition) [open]: $B_\\theta$")
    assert asyncio.run(get.handler({"ref": "p2/q1"})).startswith("p2/q1 (question) [open]: why is the arc sum-free?")
    assert asyncio.run(get.handler({"ref": "q1", "page": "2"})).startswith("p2/q1")
    assert asyncio.run(get.handler({"ref": "c9"})) == "No row c9 on this page of this board."
    with pytest.raises(ValueError):
        asyncio.run(get.handler({"ref": "arc"}))
    assert asyncio.run(search.handler({"query": "arc sum-free"})) == "p1/c1 [proved] (claim) the arc is sum-free\np2/q1 [open] (question) why is the arc sum-free?"
    assert asyncio.run(search.handler({"query": "zebra"})) == "No row on this board mentions “zebra”."
    assert txt(asyncio.run(page_tools(Bus(fail=True), page="1")[0].handler({"ref": "c1"}))).startswith("The page could not be read: RuntimeError")
    assert search_lines("", {"1": PAGE1}) == [] and len(search_lines("the", {"1": PAGE1 * 30})) == 21 and search_lines("the", {"1": PAGE1 * 30})[-1].startswith("… and ")
    assert not get.counted and not search.counted


class Kernel:
    async def compile(self, source, names, **kw):
        return {"messages": [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1,
                    **({"inspect": {n: {"typeHash": __import__("tests.fake_agents", fromlist=["x"]).fake_type_hash(source, n)}
                                    for n in names or []}} if kw.get("inspect") else {})}


def test_the_formaliser_may_pull_a_row_before_it_writes_the_statement():
    ledger = Ledger()
    stmt = json.dumps({"lean": "import Mathlib\n\ntheorem claim_ex : (2 : ℕ) + 2 = 4 := by\n  sorry\n", "audit": [], "gaps": []})
    llm = FakeLLM([{"tag": "formaliser", "match": "Result of page.get", "reply": stmt},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"tool": "page.get", "args": {"ref": "d1"}})}], ledger)
    claim = {"id": "e", "ref": "e1", "short": "ex", "kind": "example", "prose": "$2 + 2 = 4$", "symbols": {}}
    out = asyncio.run(formaliser._one_statement(llm, Kernel(), claim, "Definitions on the page:\n(none)", "claim_ex", temperature=0.2, log=print,
                                                tools=page_tools(Bus(), page="1"), page_calls=3))
    assert out and out["lean"].startswith("import Mathlib") and out["attempts"] == 1
    assert [c["tag"] for c in llm.calls] == ["formaliser", "formaliser"] and "d1 (definition) [open]" in llm.calls[1]["last"]


class _Row:
    page = "1"

    async def state(self):
        return {"claims": [{"id": "c", "ref": "c1", "short": "s", "kind": "claim", "prose": "the claim", "marks": ["open"],
                            "record": {"statement": {"id": "st", "lean": "theorem OLD_LEAN : True := by\n  sorry\n", "readback": "old"},
                                       "signature": {"statementId": "st"}}}]}


def test_a_re_formalization_is_shown_the_rejected_statement_and_may_not_write_it_again():
    """Re-formalize taps may copy the row's own signed Lean. Withholding it from page.get makes the model write the same
    flaw in a shape the gate does not know; the statement is shown, labelled
    rejected, and a copy is refused by the gate."""
    assert "OLD_LEAN" in txt(asyncio.run(page_tools(_Row(), page="1")[0].handler({"ref": "c1"})))
    old ="import Mathlib\n\ntheorem claim_ex (n : ℕ) (hn : 1 ≤ n) : 0 < n := by\n  sorry\n"
    new = "import Mathlib\n\ntheorem claim_ex (n : ℕ) (hn : 2 ≤ n) : 0 < n := by\n  sorry\n"
    llm = FakeLLM([{"tag": "formaliser", "match": "rejected", "once": True, "reply": json.dumps({"lean": old, "audit": []})},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"lean": new, "audit": []})}], Ledger())

    class K:
        async def compile(self, source, names, **kw):
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1,
                    **({"inspect": {n: {"typeHash": __import__("tests.fake_agents", fromlist=["x"]).fake_type_hash(source, n)}
                                    for n in names or []}} if kw.get("inspect") else {})}
    claim = {"id": "c", "ref": "c1", "short": "ex", "kind": "claim", "prose": "n is positive", "symbols": {}}
    out = asyncio.run(formaliser._one_statement(llm, K(), claim, "Definitions on the page:\n(none)", "claim_ex", temperature=0.7, log=print,
                                                rejected=[old + "\n"]))
    assert out and "2 ≤ n" in out["lean"] and out["attempts"] == 2
    assert "rejected the earlier statement" in llm.calls[0]["last"] and "the statement the mathematician rejected" in llm.calls[1]["last"]
    first = llm.calls[0]["last"]
    assert "which the mathematician rejected" in first and "hn : 1 ≤ n" in first
    assert first.index("which the mathematician rejected") < first.index("Symbols as used")     # under the claim


def test_the_rejected_statements_are_shown_once_each():
    """A version rejected twice is shown once; a reordered one is another statement, shown too."""
    a = "import Mathlib\n\ntheorem claim_ex (n : ℕ) (hn : 1 ≤ n) (hm : n ≤ 5) : 0 < n := by\n  sorry\n"
    b = "import Mathlib\n\ntheorem claim_ex (n : ℕ) (h2 : n ≤ 5) (h1 : 1 ≤ n) : 0 < n := by\n  sorry\n"
    good = "import Mathlib\n\ntheorem claim_ex (n : ℕ) (hn : 2 ≤ n) : 0 < n := by\n  sorry\n"
    llm = FakeLLM([{"tag": "formaliser", "match": "", "reply": json.dumps({"lean": good, "audit": []})}], Ledger())

    class K:
        async def compile(self, source, names, **kw):
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1,
                    **({"inspect": {n: {"typeHash": __import__("tests.fake_agents", fromlist=["x"]).fake_type_hash(source, n)}
                                    for n in names or []}} if kw.get("inspect") else {})}
    claim = {"id": "c", "ref": "c1", "short": "ex", "kind": "claim", "prose": "n is positive", "symbols": {}}
    asyncio.run(formaliser._one_statement(llm, K(), claim, "Definitions on the page:\n(none)", "claim_ex", temperature=0.7, log=print,
                                          rejected=[a, a, b]))
    assert llm.calls[0]["last"].count("```lean") == 2


def test_rows_reach_the_agents_in_the_page_order_not_the_log_order():
    """A definition written above two others but logged after them is read above them; given the log's order, the Genius
    would propose to move it up. The fold places rows as the margin does: ordered rows first, then by ink."""
    from agents.context import page_context
    from server.store import reading_order
    strokes = {"s1": {"points": [[0, 300, 0.5]]}, "s2": {"points": [[0, 100, 0.5], [5, 90, 0.5]]}, "s3": {"points": [[0, 500, 0.5]]}}
    d6 = {"id": "d6", "ref": "d6", "short": "i-j", "kind": "definition", "prose": "i, j : ℕ → [1, N]", "strokeIds": ["s1"]}
    d13 = {"id": "d13", "ref": "d13", "short": "n", "kind": "definition", "prose": "Let N = 2026.", "strokeIds": ["s2"]}
    gone = {"id": "d9", "ref": "d9", "short": "gone", "kind": "definition", "prose": "erased", "strokeIds": ["sx"]}
    c1 = {"id": "c1", "ref": "c1", "short": "claim", "kind": "claim", "prose": "M occurs once", "strokeIds": ["s3"]}
    assert [c["id"] for c in reading_order([gone, d6, c1, d13], strokes, [])] == ["d13", "d6", "c1", "d9"]
    assert [c["id"] for c in reading_order([gone, d6, c1, d13], strokes, ["c1"])] == ["c1", "d13", "d6", "d9"]
    placed = [{**c, "place": i} for i, c in enumerate(reading_order([d6, d13, c1], strokes, []))]
    text = page_context(c1, [c for c in placed if c["id"] != "c1"] + [c1])
    assert text.index("d13 n:") < text.index("d6 i-j:") and "in the page's order" in text


def test_a_re_formalization_after_a_definition_changed_may_state_the_same_lean_again():
    """d3 replaces d1 and the signed statement already fits d3: the gate does not refuse it as a rejected statement, nor
    leave the row flagged. A page that changed is not a rejection."""
    from agents import driver
    old = "import Mathlib\n\ntheorem claim_ex (n : ℕ) (hn : 1 ≤ n) : 0 < n := by\n  sorry\n"
    reason = driver.stale_reason([{"ref": "d1", "why": "replaced by d3"}], [{"id": "st", "lean": old}])
    assert "d1 replaced by d3" in reason and "hn : 1 ≤ n" in reason
    llm = FakeLLM([{"tag": "formaliser", "match": "", "reply": json.dumps({"lean": old, "audit": []})}], Ledger())

    class K:
        async def compile(self, source, names, **kw):
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [], "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1,
                    **({"inspect": {n: {"typeHash": __import__("tests.fake_agents", fromlist=["x"]).fake_type_hash(source, n)}
                                    for n in names or []}} if kw.get("inspect") else {})}
    claim = {"id": "c", "ref": "c1", "short": "ex", "kind": "claim", "prose": "n is positive", "symbols": {}}
    out = asyncio.run(formaliser._one_statement(llm, K(), claim, "Definitions on the page:\n(none)", "claim_ex", temperature=0.7, log=print,
                                                reason=reason))
    assert out and out["attempts"] == 1 and "1 ≤ n" in out["lean"]
    first = llm.calls[0]["last"]
    assert "Why this claim is formalised again" in first and "rejected" not in first


def test_a_model_that_keeps_asking_after_its_lookups_are_spent_is_given_up_on():
    # a model asking for a row again and again after its page lookups are spent would go on for minutes
    from agents.tools import REFUSED_MAX
    native = FakeLLM([{"tag": "t", "match": "", "calls": [{"name": "page.get", "args": {"ref": "c1"}}]}], Ledger())
    text = FakeLLM([{"tag": "t", "match": "", "reply": json.dumps({"tool": "page.get", "args": {"ref": "c1"}})}], Ledger())
    text.native_tools = False
    for llm in (native, text):
        r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "u"}], page_tools(Bus()), tag="t", page_calls=2))
        assert r is None and "ran nothing" in why
        assert len(llm.calls) == 2 + REFUSED_MAX, "two lookups, then REFUSED_MAX refused replies, and no more"


def test_a_model_that_repeats_a_call_its_tool_refuses_is_given_up_on_and_one_with_nothing_left_is_told_to_answer():
    """A call whose handler refuses its arguments runs nothing, as a call past its pool's cap does: a model that keeps
    making it is given up on after REFUSED_MAX replies, in the native form, the text form and several calls in one reply.
    When no pool has a call left, the model is told plainly to answer."""
    from agents.tools import REFUSED_MAX

    async def refuse(args):
        raise ValueError("no such row")
    bad = [Tool("page.get", refuse, counted=False, kind="view", parameters=params(("ref",)), description="d")]
    native = FakeLLM([{"tag": "t", "match": "", "calls": [{"name": "page.get", "args": {"ref": "c9"}}]}], Ledger())
    one = json.dumps({"tool": "page.get", "args": {"ref": "c9"}})
    many = FakeLLM([{"tag": "t", "match": "", "reply": one + "\n" + one}], Ledger())
    many.native_tools = False
    for llm in (native, many):
        r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "u"}], bad, tag="t", page_calls=8))
        assert r is None and "ran nothing" in why and len(llm.calls) == REFUSED_MAX, (llm, why)
    spent = FakeLLM([{"tag": "t", "match": NO_TOOLS_LEFT, "reply": "FINAL", "once": True},
                     {"tag": "t", "match": "", "calls": [{"name": "page.get", "args": {"ref": "c1"}}]}], Ledger())
    r, why = asyncio.run(run_with_tools(spent, [{"role": "user", "content": "u"}], page_tools(Bus()), tag="t", page_calls=1))
    assert r and r["content"] == "FINAL"
