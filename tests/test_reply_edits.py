"""Edits everywhere a model revises its own text (edits as reliable as whole files, the whole
still allowed): the Formaliser's attempts, the Experimenter's fixes and Sage's corrector may change their last text with
`file.edit` instead of writing it again; the prover's compile turns offer edits by default. Fast: FakeLLM, fakes."""

import asyncio
import inspect
import json

from agents import edits, experimenter, formaliser, search
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.responses_api import NOT_APPLIED

from tests.fake_agents import program
from tests.test_experimenter import OK, sandbox
from tests.test_refute import FIXED, SOLUTION, V6

OLD = "(hn : 1 ≤ n) (hc :"
NEW = "(hn : 1 ≤ n) (ha : 0 < a 1) (hc :"


def test_a_formaliser_attempt_after_a_refusal_may_change_its_lean_with_an_edit():
    class K:
        async def compile(self, source, names, **kw):
            copy = next((i for i, l in enumerate(source.splitlines(), 1) if "_trivial" in l), None)
            if names and names[0].endswith("_neg"):              # the old counterexample on the new negation
                flawed = "0 < a 1" not in source
                return {"messages": [] if flawed else [{"severity": "error", "line": 5, "col": 0, "text": "no"}],
                        "axioms": {names[0]: ["propext"]}, "seconds": 0.1}
            return {"messages": [{"severity": "error", "line": copy + 2, "col": 0, "text": "no"}] if copy else [],
                    "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}
    llm = FakeLLM([{"tag": "formaliser", "match": "Applied: your lean", "reply": json.dumps({"audit": []})},
                   {"tag": "formaliser", "match": "refutes this statement too", "reply": "",
                    "calls": [{"name": "file.edit", "args": {"old_str": OLD, "new_str": NEW}}]},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"lean": V6, "audit": []})}], Ledger())
    claim = {"id": "c12", "ref": "c12", "short": "s1", "kind": "claim", "prose": "c = a1 > 0", "symbols": {}}
    out = asyncio.run(formaliser._one_statement(llm, K(), claim, "(index)", "claim_s1", temperature=0.2, log=lambda *a: None,
                                                refuters=[formaliser.labelled_body("c1", SOLUTION)]))
    assert out and "0 < a 1" in out["lean"] and out["attempts"] == 2, out
    assert "file_edit" in llm.calls[1]["tools"] and "file.edit" in llm.calls[1]["last"]
    assert len(llm.calls) == 3                                                   # the statement, the edit, the JSON: never resent whole
    assert FIXED.strip()  # the fixture the edit reproduces


async def test_an_experimenter_fix_may_change_its_program_with_an_edit():
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter.fix", "match": "Applied: your program", "reply": "Changed."},
                       {"tag": "experimenter.fix", "match": "", "reply": "",
                        "calls": [{"name": "file.edit", "args": {"old_str": "# FAIL_ONCE\n", "new_str": ""}}]},
                       {"tag": "experimenter", "match": "", "reply": program(OK, marker="# FAIL_ONCE")}], Ledger())

        async def progress(t):
            pass
        res = await experimenter.experiment(llm, sb, "Statement to test: …", purpose="examples", progress=progress)
        assert res["status"] == "no counterexample" and res["turns"] == 2, res
        assert [c["tag"] for c in llm.calls] == ["experimenter", "experimenter.fix", "experimenter.fix"]
    finally:
        await srv.close()


def test_the_text_tool_changes_the_last_text_and_refuses_what_does_not_match():
    holder = {"text": "a\nb\n"}
    tool = edits.text_tool(holder, what="program")
    assert asyncio.run(tool.handler({"old_str": "z", "new_str": "y"})).startswith(NOT_APPLIED) and holder["text"] == "a\nb\n"
    assert asyncio.run(tool.handler({"old_str": "b", "new_str": "c"})).startswith("Applied") and holder["text"] == "a\nc\n"
    assert asyncio.run(tool.handler({"diff": "@@\n-a\n+A\n"})).startswith("Applied") and holder["text"] == "A\nc\n"
    assert edits.with_edit({"audit": []}, "lean", {"text": "new"}, "old") == {"audit": [], "lean": "new"}
    assert edits.with_edit({"lean": "sent whole"}, "lean", {"text": "new"}, "old") == {"lean": "sent whole"}
    assert edits.with_edit({"audit": []}, "lean", {"text": "old"}, "old") == {"audit": []}       # nothing edited


def test_the_prover_offers_edits_by_default_and_sages_corrector_its_edit_tool():
    assert inspect.signature(search.search).parameters["edits"].default is True
    from agents import sage
    src = inspect.getsource(sage)
    assert "extra=[edits.text_tool(holder" in src and "edits.with_edit(corr" in src
