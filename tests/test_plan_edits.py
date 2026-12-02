"""A plan edited by its pieces instead of asked again whole (agents/plan_edits.py): a plan's
re-asks on a capable model are its largest cost. The refusal names lines of the model's own pieces, `plan.edit`
changes one piece and checks the whole plan at once, and `{"done": true}` ends it. Fast: FakeLLM and a fake kernel."""

import asyncio
import json

from agents import plan_edits, planner
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.responses_api import NOT_APPLIED

from tests.test_planner import LEMMAS, PROOF, STMT, Kernel

BAD = PROOF + "\n  BAD_TAC"


class BadKernel(Kernel):
    """Refuses a file with BAD_TAC in it, at that line."""

    async def compile(self, source, names=None, timeout_s=None, **kw):
        if "BAD_TAC" in source and "first | exact?" not in source:
            self.files.append(source)
            at = source.split("\n").index(next(l for l in source.split("\n") if "BAD_TAC" in l)) + 1
            return {"messages": [{"severity": "error", "line": at, "col": 2, "text": "unknown tactic"}], "axioms": {}}
        return await super().compile(source, names, timeout_s, **kw)


def test_a_refused_skeleton_is_fixed_by_one_edit_and_never_sent_again_whole():
    first = json.dumps({"lemmas": LEMMAS, "proof": BAD})
    llm = FakeLLM([{"tag": "planner", "match": "Applied to proof", "reply": plan_edits.DONE},
                   {"tag": "planner", "match": "was refused", "reply": "",
                    "calls": [{"name": "plan.edit", "args": {"path": "proof", "old_str": "\n  BAD_TAC", "new_str": ""}}]},
                   {"tag": "planner", "match": "", "reply": first}], Ledger())
    k = BadKernel()
    out = asyncio.run(planner.plan(llm, k, STMT, tools=[], context="The proof search stopped.", log=lambda *_: None))
    assert out.get("skeleton") and "BAD_TAC" not in out["skeleton"] and out["turns"] == 2, out
    reask = llm.calls[1]["last"]
    assert "line 2 of proof" in reask and "plan.edit" in reask                 # the line of the model's own proof
    assert "plan_edit" in llm.calls[1]["tools"]
    assert len(llm.calls) == 3                                                  # the plan, the edit, done: never resent whole


def test_the_whole_plan_may_still_be_sent_again():
    first = json.dumps({"lemmas": LEMMAS, "proof": BAD})
    good = json.dumps({"lemmas": LEMMAS, "proof": PROOF})
    llm = FakeLLM([{"tag": "planner", "match": "was refused", "reply": good}, {"tag": "planner", "match": "", "reply": first}], Ledger())
    out = asyncio.run(planner.plan(llm, BadKernel(), STMT, tools=[], context="", log=lambda *_: None))
    assert out.get("skeleton") and out["turns"] == 2


def test_an_edit_to_a_lemmas_statement_is_checked_at_once():
    lemmas = [dict(LEMMAS[0], statement=LEMMAS[0]["statement"] + " BAD_TAC"), LEMMAS[1]]
    first = json.dumps({"lemmas": lemmas, "proof": PROOF})
    llm = FakeLLM([{"tag": "planner", "match": "The skeleton compiles", "reply": plan_edits.DONE},
                   {"tag": "planner", "match": "was refused", "reply": "",
                    "calls": [{"name": "plan.edit", "args": {"path": "lemma claim_q_sq", "old_str": " BAD_TAC", "new_str": ""}}]},
                   {"tag": "planner", "match": "", "reply": first}], Ledger())
    out = asyncio.run(planner.plan(llm, BadKernel(), STMT, tools=[], context="", log=lambda *_: None))
    assert out.get("skeleton") and "BAD_TAC" not in out["skeleton"]
    assert "line 1 of lemma claim_q_sq" in llm.calls[1]["last"]


def test_an_edit_that_does_not_apply_leaves_the_plan_as_it_was():
    pieces = {"skeleton": "exact foo\n  simp"}
    checked = []

    async def check():
        checked.append(dict(pieces))
        return "checked"
    tool = plan_edits.edit_tool(pieces, check)
    out = asyncio.run(tool.handler({"path": "skeleton", "old_str": "exact bar", "new_str": "x"}))
    assert out.startswith(NOT_APPLIED) and pieces == {"skeleton": "exact foo\n  simp"} and not checked
    out = asyncio.run(tool.handler({"path": "proof", "old_str": "x", "new_str": "y"}))
    assert out.startswith(NOT_APPLIED) and "skeleton" in out
    out = asyncio.run(tool.handler({"path": "skeleton", "old_str": "simp", "new_str": "ring"}))
    assert out == "Applied to skeleton. checked" and pieces["skeleton"] == "exact foo\n  ring"


def test_a_refusal_of_the_plan_as_one_file_names_the_skeletons_own_line():
    composed = "import Mathlib\n\nnamespace Page\ntheorem s1 : True := by\n  sorry\ntheorem claim : True := by\n  exact s1\n  simp\nend Page\n"
    pieces = {"skeleton": "exact s1\nsimp"}
    assert plan_edits.own_lines("line 8: no goals", pieces, composed) == "line 2 of skeleton: no goals"
    assert plan_edits.own_lines("line 5: x", pieces, composed).startswith(plan_edits.CODE_LINE)
    assert plan_edits.is_done('{"done": true}') and plan_edits.is_done('```json\n{"done": true}\n```') and not plan_edits.is_done('{"done": false}')


def test_the_trees_refused_plan_is_fixed_by_an_edit_to_its_skeleton(monkeypatch):
    from agents import driver
    seen = []

    async def plan_file(kernel, statement, steps, conditions, skeleton):
        seen.append(skeleton)
        if "BAD_TAC" in skeleton:
            composed = "import Mathlib\n\nnamespace Page\ntheorem claim : True := by\n" + "\n".join("  " + l for l in skeleton.split("\n")) + "\nend Page\n"
            return {"why": "line 6: unknown tactic", "compiled": composed}
        return {"file": "…", "uses": ["s1"]}
    monkeypatch.setattr(planner, "plan_file", plan_file)
    llm = FakeLLM([{"tag": "formaliser.tree", "match": "Applied to skeleton", "reply": plan_edits.DONE},
                   {"tag": "formaliser.tree", "match": "was refused", "reply": "",
                    "calls": [{"name": "plan.edit", "args": {"path": "skeleton", "old_str": "\nBAD_TAC", "new_str": ""}}]}], Ledger())
    ctx = {"kernel": None, "log": lambda *_: None, "llm_for": lambda role: llm}
    r = {"content": json.dumps({"skeleton": "exact s1\nBAD_TAC"})}
    plan: dict = {}
    out = {"s1": ({"theorem": "claim_s1", "lean": "theorem claim_s1 : True := by sorry"}, None)}
    asyncio.run(driver.plan_whole(ctx, {"theorem": "claim"}, r, [{"role": "user", "content": "state the steps"}], [], out, [], [], {},
                                  lambda res: False, plan))
    assert plan.get("uses") == ["s1"] and plan["skeleton"] == "exact s1", plan
    assert "line 2 of skeleton" in llm.calls[0]["last"]                       # the skeleton's own line, not the composed file's
    assert len(llm.calls) == 2                                                 # the edit, then done: the skeleton never resent
