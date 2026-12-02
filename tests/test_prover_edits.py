"""The prover's edit turns: with `edits`, a compile turn may change the
current file with the edit tool instead of writing it whole; code applies the edits, and the turn goes on as a whole file
would (restored header, compile, the page's `prover turn N` record of the whole file). A refused edit is a spent turn and
compiles nothing; a fence is a whole file as before; without `edits` nothing is offered. Fast: FakeLLM, a fake kernel."""

import asyncio

from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.search import EDIT_NOTE, EDIT_TOOL, apply_edits, search

from tests.test_prover_briefing import STATEMENT, STMT, Bus, NameKernel, file


class Recording(FakeLLM):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.offered = []

    async def chat(self, messages, **kw):
        self.offered.append(kw.get("tools"))
        self.last_messages = messages
        return await super().chat(messages, **kw)


def run(llm, kernel, *, edits=True, turns=6):
    bus = Bus()
    cert = asyncio.run(search(bus, llm, kernel, Ledger(max_turns_per_claim=turns), {"id": "c-1", "short": "arc"}, STATEMENT,
                              max_turns=turns, log=lambda *a: None, edits=edits))
    return cert, bus


def test_an_edit_turn_compiles_the_current_file_with_the_edits_applied():
    llm = Recording([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg"), "once": True},
                     {"tag": "prover", "match": "Instead of the whole file", "reply": "",
                      "calls": [{"name": "str_replace", "args": {"old_str": "exact hf.prod hg", "new_str": "exact hf.prodMk hg"}}]}], Ledger())
    k = NameKernel()
    cert, bus = run(llm, k)
    assert cert and cert["accepted"] and cert["turns"] == 2
    assert "exact hf.prodMk hg" in k.calls[-1] and "hf.prod hg" not in k.calls[-1].replace("prodMk", "")
    turns = [e for e in bus.events if e["type"] == "output" and str(e.get("tool", "")).startswith("prover turn")]
    assert turns[-1]["tool"] == "prover turn 2 (1 edits)" and "exact hf.prodMk hg" in turns[-1]["text"]     # kept whole
    assert llm.offered[0] == [EDIT_TOOL] and EDIT_NOTE.strip()[:30] in str(llm.last_messages[-1]["content"])
    # turn 1 may edit the statement's file itself: it is the current file then


def test_a_refused_edit_is_a_spent_turn_and_compiles_nothing():
    llm = Recording([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg"), "once": True},
                     {"tag": "prover", "match": "not applied", "reply": file("exact hf.prodMk hg")},
                     {"tag": "prover", "match": "Instead of the whole file", "reply": "",
                      "calls": [{"name": "str_replace", "args": {"old_str": "exact hf.fst hg", "new_str": "x"}}]}], Ledger())
    k = NameKernel()
    cert, bus = run(llm, k)
    assert cert and cert["turns"] == 3 and len(k.calls) == 2          # turn 2 compiled nothing
    notes = [e.get("note") or "" for e in bus.events if e["type"] == "search"]
    assert any("edit not applied" in n for n in notes)
    # the tool result went back to the model before the user's word, as the API requires
    roles = [m["role"] for m in llm.last_messages]
    assert "tool" in roles and roles[roles.index("tool") - 1] == "assistant"


def test_without_edits_nothing_is_offered():
    llm = Recording([{"tag": "prover", "match": "", "reply": file("exact hf.prodMk hg")}], Ledger())
    cert, _ = run(llm, NameKernel(), edits=False)
    assert cert and llm.offered == [None]


def test_several_edits_apply_in_order_and_one_that_fails_applies_none():
    base = "a\nb\nc\n"
    calls = [{"name": "str_replace", "arguments": '{"old_str": "a", "new_str": "A"}'},
             {"name": "str_replace", "arguments": '{"old_str": "A\\nb", "new_str": "A\\nB"}'}]
    out, answers = apply_edits(base, calls)
    assert out == "A\nB\nc\n" and answers == ["Applied.", "Applied."]
    out, answers = apply_edits(base, [calls[0], {"name": "str_replace", "arguments": '{"old_str": "z", "new_str": "Z"}'}, calls[1]])
    assert out is None and answers[0] == "Applied." and "not found" in answers[1] and "earlier edit" in answers[2]
    out, _ = apply_edits(base, [{"name": "apply_patch", "arguments": '{"type": "update_file", "path": "current", "diff": "@@\\n-b\\n+bee\\n"}'}])
    assert out == "a\nbee\nc\n"


# ---- the model's own view: edits and line numbers relative to what it wrote --------------------

from agents import page_lean as pl
from agents.edits import CODE_ADDED

PAGE_ST = pl.page_file([], "def c_s_M : ℕ := 3\n\ndef c_s_N : ℕ := c_s_M + 1\n\ntheorem c_s : c_s_N = 4 := by sorry")
PAGE_STATEMENT = {"id": "st-p", "name": "CS", "theorem": "c_s", "lean": PAGE_ST}
# the model leaves the page's definitions out, as it is told it may; code puts them back between its lines
OWN = pl.page_file([], "theorem c_s_h : c_s_M = 3 := by\n  simp\n\ntheorem c_s : c_s_N = 4 := by\n  rfl")


class LineKernel:
    """Fails at the line of `simp` (or of the second definition, `def c_s_N`, when asked to) until `simp` is gone."""

    def __init__(self, at="  simp"):
        self.calls, self.at = [], at

    async def compile(self, source, names=None, **kw):
        self.calls.append(source)
        lines = source.split("\n")
        if self.at in lines:
            return {"ok": False, "messages": [{"severity": "error", "line": lines.index(self.at) + 1, "col": 2, "text": "simp made no progress"}],
                    "axioms": {}, "seconds": 0.1}
        return {"ok": True, "messages": [], "axioms": {n: ["propext"] for n in (names or [])}, "seconds": 0.1}

    async def certify(self, name, solution, theorem_names, challenge=None):
        return {"accepted": True, "steps": [{"name": "build_solution", "ok": True}], "seconds": {}, "log": "", "env": {}}


def page_run(llm, kernel, turns=4):
    bus = Bus()
    cert = asyncio.run(search(bus, llm, kernel, Ledger(max_turns_per_claim=turns), {"id": "c-p", "short": "cs"}, PAGE_STATEMENT,
                              max_turns=turns, log=lambda *a: None, edits=True))
    return cert, bus


def test_an_edit_is_applied_to_the_file_the_model_wrote_not_to_the_one_code_restored():
    # consecutive in the model's own file, split by the restored definitions in code's: accepted
    old = "-- the statement\ntheorem c_s_h : c_s_M = 3 := by\n  simp"
    llm = Recording([{"tag": "prover", "match": "", "reply": "```lean\n" + OWN + "```", "once": True},
                     {"tag": "prover", "match": "Instead of the whole file", "reply": "",
                      "calls": [{"name": "str_replace", "args": {"old_str": old, "new_str": "-- the statement\ntheorem c_s_h : c_s_M = 3 := by\n  rfl"}}]}],
                    Ledger())
    k = LineKernel()
    cert, bus = page_run(llm, k)
    assert cert and cert["accepted"] and cert["turns"] == 2
    assert "def c_s_M : ℕ := 3" in k.calls[-1] and "  simp" not in k.calls[-1]           # code still restored the definitions
    written = [e for e in bus.events if e["type"] == "output" and e.get("kind") == "source"]
    assert written and "def c_s_M" not in written[0]["text"]                            # what the model wrote, kept beside


def test_the_compilers_lines_are_the_lines_of_the_models_own_file():
    llm = Recording([{"tag": "prover", "match": "", "reply": "```lean\n" + OWN + "```", "once": True},
                     {"tag": "prover", "match": "", "reply": "```lean\n" + OWN.replace("  simp", "  rfl") + "```"}], Ledger())
    page_run(llm, LineKernel())
    feedback = [m["content"] for m in llm.last_messages if m["role"] == "user"][-1]
    mine = OWN.strip("\n").split("\n").index("  simp") + 1
    assert f"line {mine}:2: simp made no progress" in feedback, feedback[:300]


def test_an_error_in_what_code_put_back_says_so():
    llm = Recording([{"tag": "prover", "match": "", "reply": "```lean\n" + OWN + "```", "once": True},
                     {"tag": "prover", "match": "", "reply": "```lean\n" + OWN + "```"}], Ledger())
    page_run(llm, LineKernel(at="def c_s_N : ℕ := c_s_M + 1"), turns=2)
    feedback = [m["content"] for m in llm.last_messages if m["role"] == "user"][-1]
    assert "line 0:2: " + CODE_ADDED in feedback


def test_with_whole_after_refusal_the_turn_after_a_refused_edit_is_offered_no_edit_and_asked_for_the_whole_file():
    # whole_after_refusal, a variant that is not the default: after a refused edit, the next turn asks for the whole file
    llm = Recording([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg"), "once": True},
                     {"tag": "prover", "match": "Send the whole file now", "reply": file("exact hf.prodMk hg")},
                     {"tag": "prover", "match": "Instead of the whole file", "reply": "",
                      "calls": [{"name": "str_replace", "args": {"old_str": "exact hf.fst hg", "new_str": "x"}}]}], Ledger())
    k = NameKernel()
    bus = Bus()
    cert = asyncio.run(search(bus, llm, k, Ledger(max_turns_per_claim=6), {"id": "c-1", "short": "arc"}, STATEMENT,
                              max_turns=6, log=lambda *a: None, edits=True, whole_after_refusal=True))
    assert cert and cert["accepted"] and cert["turns"] == 3
    assert llm.offered[1] == [EDIT_TOOL] and llm.offered[2] is None, "no edit tool on the turn after the refusal"


def test_a_cheap_prover_is_offered_no_edit_tool_unless_the_gear_allows_it(monkeypatch):
    # the gear's "Allow cheap models (< $1 / M out tokens) to edit", off by default
    from agents import llm as L
    import server.config as sc
    monkeypatch.setitem(L._LIMITS, "deepseek/cheap", {"out_price": 0.9e-6})
    allowed = {"on": False}
    monkeypatch.setattr(sc, "cheap_edits", lambda root=None: allowed["on"])
    for on, want in ((False, None), (True, [EDIT_TOOL])):
        allowed["on"] = on
        llm = Recording([{"tag": "prover", "match": "", "reply": file("exact hf.prod hg"), "once": True},
                         {"tag": "prover", "match": "", "reply": file("exact hf.prodMk hg")}], Ledger())
        llm.model = "deepseek/cheap"
        cert, _ = run(llm, NameKernel())
        assert cert and cert["accepted"] and llm.offered[1] == want, on


# ---- a statement with a definition section: the prover is shown it without the frame, and edits what it was shown ----

FRAMED_ST = pl.page_file([{"names": ["c_s_M"], "decl": "def c_s_M : ℕ := 3"}], "theorem c_s : c_s_M = 3 := by sorry")
FRAMED_STATEMENT = {"id": "st-f", "name": "CS", "theorem": "c_s", "lean": FRAMED_ST}


def framed_run(llm, kernel, turns=3, start=None):
    bus = Bus()
    cert = asyncio.run(search(bus, llm, kernel, Ledger(max_turns_per_claim=turns), {"id": "c-f", "short": "cs"}, FRAMED_STATEMENT,
                              max_turns=turns, log=lambda *a: None, edits=True, start=start))
    return cert, bus


def test_the_first_turns_edit_applies_to_the_statement_as_the_prover_was_shown_it():
    # shown: the definition, a blank line, the theorem; the frame and the section's lines are not in it, and an edit
    # across what was shown applies; what is compiled is the framed file, the definition once
    shown = pl.unframed(FRAMED_ST)
    assert shown == "def c_s_M : ℕ := 3\n\ntheorem c_s : c_s_M = 3 := by sorry\n"
    old = "def c_s_M : ℕ := 3\n\ntheorem c_s : c_s_M = 3 := by sorry"
    llm = Recording([{"tag": "prover", "match": "Instead of the whole file", "reply": "",
                      "calls": [{"name": "str_replace", "args": {"old_str": old, "new_str": old.replace(" sorry", "\n  rfl")}}]}],
                    Ledger())
    k = LineKernel()
    cert, bus = framed_run(llm, k)
    assert shown in llm.last_messages[0]["content"] and "namespace Page" not in llm.last_messages[0]["content"]
    assert cert and cert["accepted"] and cert["turns"] == 1, [e.get("note") for e in bus.events if e["type"] == "search"]
    assert k.calls[-1].count("def c_s_M : ℕ := 3") == 1 and k.calls[-1].count("namespace Page") == 1 and "  rfl" in k.calls[-1]


def test_a_file_code_wrote_to_start_from_is_shown_and_edited_without_the_frame():
    start = pl.page_file([{"names": ["c_s_M"], "decl": "def c_s_M : ℕ := 3"}], "theorem c_s : c_s_M = 3 := by\n  simp")
    llm = Recording([{"tag": "prover", "match": "Instead of the whole file", "reply": "",
                      "calls": [{"name": "str_replace", "args": {"old_str": "  simp", "new_str": "  rfl"}}]}], Ledger())
    k = LineKernel()
    cert, _ = framed_run(llm, k, start=start)
    told = llm.last_messages[1]["content"]
    current = told.split("Current proof file:\n```lean\n", 1)[1].split("```", 1)[0]
    assert current == "theorem c_s : c_s_M = 3 := by\n  simp\n"
    assert cert and cert["accepted"] and k.calls[-1].count("namespace Page") == 1 and "def c_s_M" in k.calls[-1]


def test_the_genius_and_the_chair_are_told_of_the_edit_tool_only_where_they_are_offered_it(monkeypatch):
    """`run_with_tools` offers no edit tool to a cheap model the gear does not allow to edit; its prompt does not list
    `lean.edit` or the edit tool either, in the text form or the native one."""
    from agents import llm as L
    from agents.prompts import CHAIR, GENIUS
    import server.config as sc
    monkeypatch.setitem(L._LIMITS, "deepseek/cheap", {"out_price": 0.9e-6})
    monkeypatch.setattr(sc, "cheap_edits", lambda root=None: False)
    for prompt in (GENIUS, CHAIR):
        for model, may in (("deepseek/cheap", False), (None, True)):
            for tools in (None, [{"type": "function", "function": {"name": "lean_try"}}]):
                llm = FakeLLM([{"tag": "", "match": "", "reply": "ok"}], Ledger())
                llm.model = model
                asyncio.run(llm.chat([{"role": "system", "content": prompt}, {"role": "user", "content": "q"}], tools=tools))
                told = llm.prompts[-1]
                said = ("lean.edit" in told) if tools is None else ("edit tool" in told)
                assert said is may, (model, bool(tools))
                assert "⟦" not in told
