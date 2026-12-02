"""Whole files, kept on the page. A whole-file argument such as `lean.try`'s source is not cut at ARG_CHARS before the
handler runs: a cut file would be compiled with the cut's marker in it ("`end Pag` … [cut: 1 more characters]",
"Expected `Page`"); and the files themselves are kept whole, so the planner's, the toolkit's and the tree's resends can
be measured. Fast: a fake kernel."""

import asyncio
import json

from agents import lean_tools as lt
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.tools import ARG_CHARS, Tool, native_args, parse_call, parse_calls, run_with_tools
from agents.views import handle_of
from server.store import validate

from tests.test_lean_tools import Kernel

LONG = "theorem t : True := by\n" + "".join(f"  have h{i} : {i} = {i} := rfl\n" for i in range(800)) + "  trivial\n"


def test_a_long_lean_file_reaches_lean_try_whole_by_every_protocol():
    assert len(LONG) > 2 * ARG_CHARS
    raw = json.dumps({"source": LONG})
    assert native_args(raw, "lean.try")["source"] == LONG
    assert parse_call(json.dumps({"tool": "lean.try", "args": {"source": LONG}}), ("lean.try",))["args"]["source"] == LONG
    two = json.dumps({"tool": "lean.try", "args": {"source": LONG}}) + "\n" + json.dumps({"tool": "lean.try", "args": {"source": "#check 1"}})
    assert parse_calls(two, ("lean.try",))[0]["args"]["source"] == LONG
    # any other argument is still cut, and says so
    assert "[cut:" in native_args(json.dumps({"text": LONG}), "page.write")["text"]


def test_the_loop_hands_lean_try_the_whole_file():
    got = []

    async def handler(args):
        got.append(args["source"])
        return "ok"
    call = json.dumps({"tool": "lean.try", "args": {"source": LONG}})
    script = [{"tag": "t", "match": "Result of lean.try", "reply": "FINAL", "once": True}, {"tag": "t", "match": "", "reply": call, "once": True}]
    r, why = asyncio.run(run_with_tools(FakeLLM(script, Ledger()), [{"role": "user", "content": "go"}],
                                        [Tool("lean.try", handler, pool="lean")], tag="t", lean_calls=3))
    assert why is None and got == [LONG]


def test_every_file_sent_to_lean_try_is_kept_on_the_page_once_as_a_source():
    kept = []

    async def keep(ev):
        kept.append(ev)
    tools = {t.name: t for t in lt.lean_tools(Kernel(), log=lambda *_: None, keep=keep, claim_id="c1")}
    for src in (LONG, "theorem u : 1 = 1 := rfl", LONG):          # the third is a resend of the first
        asyncio.run(tools["lean.try"].handler({"source": src}))
    assert [e["id"] for e in kept] == [handle_of(LONG.strip()), handle_of("theorem u : 1 = 1 := rfl")]
    for e in kept:
        assert e["kind"] == "source" and e["claimId"] == "c1" and e["tool"] == "lean.try"
        assert validate(e) is None, validate(e)                  # the server takes it
    assert kept[0]["text"] == LONG.strip()                       # whole, as the model sent it (one_arg strips the ends)


def test_without_a_page_nothing_is_kept_and_the_compile_goes_on():
    k = Kernel()
    tools = {t.name: t for t in lt.lean_tools(k, log=lambda *_: None)}
    asyncio.run(tools["lean.try"].handler({"source": "#check 1"}))
    assert len(k.asked) == 1


# ---- labels and lean.edit -----------------------------------------------------------------------------------------

import pytest

from agents.responses_api import APPLY_PATCH, NOT_APPLIED
from agents.tools import specs

SMALL = "theorem t (a b : ℝ) : a ^ 2 + b ^ 2 ≥ 2 * a * b := by\n  nlinarith [sq_nonneg (a + b)]\n"


def tools_with(keep=None):
    k = Kernel()
    return k, {t.name: t for t in lt.lean_tools(k, log=lambda *_: None, keep=keep, claim_id="c1")}


def test_every_compiled_file_is_labelled_and_an_edit_compiles_the_changed_file_under_a_new_label():
    k, tools = tools_with()
    out = asyncio.run(tools["lean.try"].handler({"source": SMALL}))
    assert out.text.startswith("File f1 (2 lines).")
    out = asyncio.run(tools["lean.edit"].handler({"path": "f1", "old_str": "sq_nonneg (a + b)", "new_str": "sq_nonneg (a - b)"}))
    assert out.text.startswith("File f2 (2 lines).")
    assert "sq_nonneg (a - b)" in k.asked[-1][0] and "sq_nonneg (a + b)" not in k.asked[-1][0]
    # f1 is unchanged: an edit of it again starts from it, not from f2
    out = asyncio.run(tools["lean.edit"].handler({"path": "f1", "old_str": "nlinarith", "new_str": "positivity"}))
    assert out.text.startswith("File f3") and "sq_nonneg (a + b)" in k.asked[-1][0]


def test_an_edit_that_does_not_apply_compiles_nothing_and_says_so():
    k, tools = tools_with()
    asyncio.run(tools["lean.try"].handler({"source": SMALL}))
    n = len(k.asked)
    out = asyncio.run(tools["lean.edit"].handler({"path": "f1", "old_str": "simp", "new_str": "rfl"}))
    assert out.startswith(NOT_APPLIED) and "not found" in out and len(k.asked) == n
    out = asyncio.run(tools["lean.edit"].handler({"path": "f7", "old_str": "x", "new_str": "y"}))
    assert out.startswith(NOT_APPLIED) and "f1" in out and "no file f7" in out


def test_an_apply_patch_operation_is_an_edit_too():
    k, tools = tools_with()
    asyncio.run(tools["lean.try"].handler({"source": SMALL}))
    op = {"type": "update_file", "path": "/f1", "diff": "@@\n-  nlinarith [sq_nonneg (a + b)]\n+  nlinarith [sq_nonneg (a - b)]\n"}
    out = asyncio.run(tools["lean.edit"].handler(op))
    assert out.text.startswith("File f2") and "sq_nonneg (a - b)" in k.asked[-1][0]
    assert asyncio.run(tools["lean.edit"].handler({"type": "delete_file", "path": "f1"})).startswith(NOT_APPLIED)


def test_two_forks_editing_one_file_get_files_of_their_own():
    k, tools = tools_with()
    asyncio.run(tools["lean.try"].handler({"source": SMALL}))
    a = asyncio.run(tools["lean.edit"].handler({"path": "f1", "old_str": "(a + b)", "new_str": "(a - b)"}))
    b = asyncio.run(tools["lean.edit"].handler({"path": "f1", "old_str": "nlinarith", "new_str": "positivity"}))
    assert a.text.startswith("File f2") and b.text.startswith("File f3")
    assert "(a + b)" in k.asked[-1][0] and "positivity" in k.asked[-1][0]


def test_the_page_keeps_each_edit_as_sent_and_every_file_can_be_rebuilt_from_it():
    from agents.edits import apply_v4a, str_replace
    kept = []

    async def keep(ev):
        kept.append(ev)
    k, tools = tools_with(keep)
    asyncio.run(tools["lean.try"].handler({"source": SMALL}))
    asyncio.run(tools["lean.edit"].handler({"path": "f1", "old_str": "(a + b)", "new_str": "(a - b)"}))
    asyncio.run(tools["lean.edit"].handler({"path": "f2", "diff": "@@\n-  nlinarith [sq_nonneg (a - b)]\n+  nlinarith [sq_nonneg (a - b), sq_nonneg a]\n"}))
    assert [e["tool"] for e in kept] == ["lean.try", "lean.edit", "lean.edit"]
    by_hash = {kept[0]["id"]: kept[0]["text"]}
    for e in kept[1:]:
        rec = json.loads(e["text"])
        base = by_hash[rec["base"]]
        ed = rec["edit"]
        new = (str_replace(base, ed["old_str"], ed["new_str"]) if "old_str" in ed else apply_v4a(base, ed["diff"]))[0]
        assert handle_of(new.strip()) == rec["result"]
        by_hash[rec["result"]] = new
    assert "sq_nonneg a]" in list(by_hash.values())[-1]


def test_on_the_responses_api_lean_edit_is_offered_as_apply_patch_and_its_calls_come_back_to_it():
    _, tools = tools_with()
    ts = list(tools.values())
    chat, resp = specs(ts), specs(ts, responses=True)
    assert any(s.get("function", {}).get("name") == "lean_edit" for s in chat)
    assert {"type": "openrouter:apply_patch"} in resp and not any(s.get("function", {}).get("name") == "lean_edit" for s in resp)

    class Responses:
        native_tools = True

        def __init__(self):
            self.asked = []

        def responses(self):
            return True

        async def chat(self, messages, **kw):
            self.asked.append(kw.get("tools"))
            if len(self.asked) == 1:
                return {"content": "", "tool_calls": [{"id": "c0", "name": "lean_try", "arguments": json.dumps({"source": SMALL})}],
                        "message": {"role": "assistant", "content": None}}
            if len(self.asked) == 2:
                op = {"type": "update_file", "path": "f1", "diff": "@@\n-  nlinarith [sq_nonneg (a + b)]\n+  nlinarith [sq_nonneg (a - b)]\n"}
                return {"content": "", "tool_calls": [{"id": "c1", "name": APPLY_PATCH, "arguments": json.dumps(op)}],
                        "message": {"role": "assistant", "content": None}}
            return {"content": "done"}
    m = Responses()
    msgs = [{"role": "user", "content": "go"}]
    r, why = asyncio.run(run_with_tools(m, msgs, ts, tag="t", lean_calls=5))
    assert why is None and r["content"] == "done"
    assert msgs[-1]["role"] == "tool" and msgs[-1]["content"].startswith("File f2")
    assert {"type": "openrouter:apply_patch"} in m.asked[0]


def test_lean_try_numbers_and_quotes_the_models_own_lines():
    """The report numbers and quotes the model's own lines, not the prepared file (import, linter options, trace_state put
    in) shown whole."""
    class At:
        async def compile(self, source, names=None, **kw):
            lines = source.split("\n")
            at = next(i for i, l in enumerate(lines, 1) if "nlinarith" in l)
            return {"ok": False, "messages": [{"severity": "error", "line": at, "col": 2, "text": "linarith failed"},
                                              {"severity": "error", "line": 1, "col": 0, "text": "about the import"}],
                    "axioms": {}, "seconds": 1.0}
    tools = {t.name: t for t in lt.lean_tools(At(), log=lambda *_: None)}
    out = asyncio.run(tools["lean.try"].handler({"source": SMALL})).text
    assert "line 2 error:  ⟵ nlinarith [sq_nonneg (a + b)]" in out              # line 2 of the model's file (5 or more prepared)
    assert "line 0 error:" in out and "in what code added" in out
    assert "set_option linter" not in out and "trace_state; sorry" not in out    # code's lines are not shown as the model's
