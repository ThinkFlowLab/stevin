"""The prover bench (agents/prover_bench.py): cases from a recorded tree, the planner's calls written out as the
API would get them, the sheet and toolkit accepted as live, a run that is the driver's node search, the dollar ceiling."""

import asyncio
import json

from agents import prover_bench as pb, sheet, toolkit
from agents.ledger import Ledger
from agents.llm import FakeLLM

LEAN = ("import Mathlib\n\nnamespace Page\n\n-- the statement\nnoncomputable def c_D0 : ℕ := 3\n\n"
        "theorem c_s1 : c_D0 = 3 := by\n  sorry\n\nend Page\n")


def events():
    base = {"type": "subgoal", "claimId": "cl", "statementId": "st"}
    return [{"type": "statement", "id": "st", "claimId": "cl", "theorem": "c", "lean": LEAN.replace("c_s1", "c")},
            {**base, "node": "n1", "level": 1, "theorem": "c_s1", "lean": LEAN, "state": "stated", "ownDefs": ["c_D0"], "title": "D0 is 3"},
            {**base, "node": "n1", "state": "closed", "solution": "theorem c_s1 : c_D0 = 3 := rfl"},
            {**base, "node": "n2", "level": 2, "theorem": "c_s1_x", "lean": LEAN.replace("c_s1", "c_s1_x"), "state": "open"},
            {"type": "toolkit", "claimId": "cl", "entries": [{"kind": "theorem", "name": "c_tk_one", "lean": "theorem c_tk_one : 1 = 1 := rfl"}],
             "file": "theorem c_tk_one : 1 = 1 := rfl"}]


def test_extract_keeps_the_solutions_out_of_the_cases_and_writes_the_plan(tmp_path):
    assert sorted(pb.extract(events(), "cl", tmp_path)) == ["c_s1", "c_s1_x"]
    assert (tmp_path / "solutions/c_s1.lean").read_text().startswith("theorem c_s1")
    assert not any("rfl" in p.read_text() for p in (tmp_path / "cases").rglob("*") if p.is_file()), "no proof where a subagent looks"
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert plan["claim"]["theorem"] == "c" and [s["theorem"] for s in plan["steps"]] == ["c_s1"]
    assert plan["defs"] == "noncomputable def c_D0 : ℕ := 3" and plan["recorded"]["entries"][0]["name"] == "c_tk_one"


def test_the_prompts_written_out_are_the_messages_the_live_call_sends(tmp_path):
    pb.extract(events(), "cl", tmp_path)
    pb.brief(tmp_path, None)
    pb.brief(tmp_path, tmp_path / "cases/c_s1")
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert (tmp_path / "toolkit.prompt.md").read_text() == pb.as_markdown(toolkit.request(plan["claim"], plan["steps"], defs=plan["defs"]))
    case = json.loads((tmp_path / "cases/c_s1/case.json").read_text())
    sent = []

    class LLM(FakeLLM):
        async def chat(self, messages, **kw):
            sent.append(messages)
            return {"content": json.dumps({"sketch": "rfl", "declarations": [{"name": "Page.c_D0"}]}), "cost": 0.0}
    got = asyncio.run(sheet.write(LLM([], Ledger()), case["statement"], step_text=case["text"], get=lambda n: None, near=lambda n: []))
    assert (tmp_path / "cases/c_s1/sheet.prompt.md").read_text() == pb.as_markdown(sent[0])
    assert got["kept"] == ["Page.c_D0"], "the step's own notion, named with Page., is kept"


def test_a_run_stops_at_the_ceiling(tmp_path, monkeypatch):
    pb.extract(events(), "cl", tmp_path)
    (tmp_path / "spent.json").write_text(json.dumps({"usd": 5.0}))
    ran = []

    async def run_one(*a, **k):
        ran.append(a)
        return {"usd": 0.01}
    monkeypatch.setattr(pb, "run_one", run_one)
    asyncio.run(pb.run(tmp_path, ["c_s1"], ["bare"], 2, 10, 2, 5.0, "accepted", pb.PROVER))
    assert ran == [] and pb.spent(tmp_path) == 5.0


def test_runs_with_tagged_sheets_of_one_step_stay_apart(tmp_path, monkeypatch):
    pb.extract(events(), "cl", tmp_path)
    tags = []

    async def run_one(c, arm, seed, turns, *, tag="", **k):
        tags.append(tag)
        return {"case": c.name, "arm": arm, "seed": seed, "closed": True, "turns": 1, "usd": 0.01}
    monkeypatch.setattr(pb, "run_one", run_one)
    for tag in ("-low", "-high"):
        asyncio.run(pb.run(tmp_path, ["c_s1"], ["both"], 1, 10, 1, 5.0, "accepted", pb.PROVER, sheet_tag=tag))
    runs = tmp_path / "cases/c_s1/runs"
    assert tags == ["-low", "-high"] and sorted(p.name for p in runs.iterdir()) == ["both-accepted-high-1.json", "both-accepted-low-1.json"]
    assert json.loads((runs / "both-accepted-low-1.json").read_text())["sheet_tag"] == "-low"
    assert "both-low" in pb.report(tmp_path) and "both-high" in pb.report(tmp_path)


def test_a_run_no_call_answered_is_no_result(tmp_path, monkeypatch):
    pb.extract(events(), "cl", tmp_path)

    async def run_one(c, arm, seed, turns, **k):
        return {"case": c.name, "arm": arm, "seed": seed, "closed": False, "turns": 0, "usd": 0.0}
    monkeypatch.setattr(pb, "run_one", run_one)
    asyncio.run(pb.run(tmp_path, ["c_s1"], ["bare"], 1, 10, 1, 5.0, "accepted", pb.PROVER))
    assert not (tmp_path / "cases/c_s1/runs").exists()


def test_a_repeated_open_for_the_next_command_stays_above_each_command():
    from agents import assemble
    lean = ("open Lean Meta in\npartial def a (e : Expr) : MetaM Nat := pure 0\n\n"
            "open Lean Meta in\npartial def b (e : Expr) : MetaM Nat := pure 1\n\nopen Nat\n\nopen Nat\n")
    block = assemble.stub_block([{"lean": lean, "proved": True, "toolkit": True}])
    assert block.count("open Lean Meta in") == 2 and block.count("open Nat") == 1
    # joined from its Part, each command keeps the `open` that was above it, in a section of its own (`leanfile.render`)
    from agents import page_lean, well_formed
    part, top = page_lean.page_file([], lean), page_lean.page_file([], "theorem c : True := trivial")
    asyncio.run(well_formed.read_parts(None, [well_formed.item(part, ""), well_formed.item(top, "c")], log=lambda *a: None))
    whole = assemble.assemble([part], top)
    assert whole.count("open Lean Meta\npartial def a") == 1 and whole.count("open Lean Meta\npartial def b") == 1


STMT = {"id": "st", "name": "CP", "theorem": "claim_p", "lean": "import Mathlib\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry\n"}
SORRY = "```lean\nimport Mathlib\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry\n```"
PROOF = "```lean\nimport Mathlib\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  positivity\n```"


class CleanKernel:
    async def compile(self, source, names, **kw):
        left = "sorry" in source
        return {"messages": [], "axioms": {n: ["propext"] + (["sorryAx"] if left else []) for n in names}}


def test_the_prover_may_ask_the_planner_and_the_answer_stays_in_its_context():
    from agents import search
    asked = []

    async def ask(question, file, message, who):
        asked.append((question, who))
        return "Use `positivity`."
    llm = FakeLLM([{"tag": "prover", "match": "Use `positivity`", "reply": PROOF},
                   {"tag": "prover", "match": "ASK PLANNER", "reply": "ASK PLANNER: how do I show a square plus one is positive?"}], Ledger())
    bus = pb.Bus()
    got = asyncio.run(search.search(bus, llm, CleanKernel(), Ledger(), {"id": "p", "short": "p"}, STMT, max_turns=4,
                                    log=lambda *a: None, certify=False, ask=ask, asks=2, prover_asks=True))
    assert got["status"] == "closed" and asked == [("how do I show a square plus one is positive?", "the prover")]


def test_code_asks_for_a_prover_that_makes_no_progress_and_never_more_than_allowed():
    from agents import search
    asked = []

    async def ask(question, file, message, who):
        asked.append(who)
        return "Use `positivity`."
    llm = FakeLLM([{"tag": "prover", "match": "Use `positivity`", "reply": PROOF}, {"tag": "prover", "match": "", "reply": SORRY}], Ledger())
    got = asyncio.run(search.search(pb.Bus(), llm, CleanKernel(), Ledger(), {"id": "p", "short": "p"}, STMT, max_turns=10,
                                    log=lambda *a: None, certify=False, ask=ask, asks=2))
    assert got["status"] == "closed" and asked == ["code"], "asked once, after ASK_AT turns of sorry"
    stuck = FakeLLM([{"tag": "prover", "match": "", "reply": SORRY}], Ledger())
    asked.clear()
    asyncio.run(search.search(pb.Bus(), stuck, CleanKernel(), Ledger(), {"id": "p", "short": "p"}, STMT, max_turns=20,
                              log=lambda *a: None, certify=False, ask=ask, asks=2))
    assert asked == ["code", "code"]


def test_turns_that_look_names_up_do_not_count_as_giving_up():
    """Turns spent on `#check` lines are not taken for a prover that has given up."""
    from agents import search
    look = "```lean\nimport Mathlib\n\n#check Submodule.mem_orthogonal\n\ntheorem claim_p (x : ℝ) : 0 < x ^ 2 + 1 := by\n  sorry\n```"
    bus = pb.Bus()
    asyncio.run(search.search(bus, FakeLLM([{"tag": "prover", "match": "", "reply": look}], Ledger()), CleanKernel(), Ledger(),
                              {"id": "p", "short": "p"}, STMT, max_turns=7, log=lambda *a: None, certify=False))
    last = [e for e in bus.events if e["type"] == "search"][-1]
    assert last["turn"] == 7 and "gave up" not in last["note"], last["note"]


def test_a_mathlib_declaration_restated_is_told_to_be_used_by_name():
    from agents import assemble
    f = "import Mathlib\n\ntheorem Submodule.mem_orthogonal : True := trivial\n\ntheorem claim_p : True := trivial\n"
    said = assemble.name_problems(f, "claim_p", [], in_mathlib=lambda n: n == "Submodule.mem_orthogonal")
    assert said.startswith("`Submodule.mem_orthogonal` is Mathlib's own: use it by name")
    assert assemble.name_problems(f, "claim_p", [], in_mathlib=lambda n: False) is None, "a helper's name is its own (R-252)"


def test_a_subagent_answers_each_call_from_its_file_and_stop_ends_a_waiting_call(tmp_path):
    """FileLLM: the call as a prompt file a subagent answers; its reply comes back as the API's would, text or
    native tool calls; a STOP file ends a call nobody answers, and the run knows it was stopped."""
    llm = pb.FileLLM(tmp_path / "calls", Ledger(), stop=tmp_path / "STOP", poll_s=0.01)
    tools = [{"type": "function", "function": {"name": "mathlib_search", "description": "look a name up", "parameters": {}}}]
    msgs = [{"role": "system", "content": "You prove."}, {"role": "user", "content": "theorem x : 1 = 1"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "call_0", "type": "function",
                                                                   "function": {"name": "mathlib_search", "arguments": "{\"q\": \"rfl\"}"}}]},
            {"role": "tool", "tool_call_id": "call_0", "content": "rfl : a = a"}]

    async def answer(n: int, reply: dict):
        while not (tmp_path / f"calls/{n:03d}.prompt.md").exists():
            await asyncio.sleep(0.01)
        (tmp_path / f"calls/{n:03d}.reply.json").write_text(json.dumps(reply))

    async def go():
        a = asyncio.create_task(answer(1, {"tool_calls": [{"name": "mathlib_search", "arguments": {"q": "one"}}]}))
        r1 = await llm.chat(msgs, tools=tools, tag="prover")
        await a
        b = asyncio.create_task(answer(2, {"content": "```lean\ntheorem x : 1 = 1 := rfl\n```"}))
        r2 = await llm.chat(msgs[:2], tag="prover")
        await b
        (tmp_path / "STOP").write_text("")
        try:
            await llm.chat(msgs[:2], tag="prover")
        except pb.Stopped:
            return r1, r2, True
        return r1, r2, False
    r1, r2, stopped = asyncio.run(go())
    prompt = (tmp_path / "calls/001.prompt.md").read_text()
    assert "You prove." in prompt and "rfl : a = a" in prompt and "mathlib_search" in prompt and "How to answer" in prompt
    assert json.loads((tmp_path / "calls/001.request.json").read_text())["messages"] == msgs
    assert r1["tool_calls"][0]["name"] == "mathlib_search" and json.loads(r1["tool_calls"][0]["arguments"]) == {"q": "one"}
    assert r1["message"]["tool_calls"][0]["function"]["name"] == "mathlib_search"
    assert "rfl" in r2["content"] and not r2.get("tool_calls")
    assert stopped and llm.stopped and [c["n"] for c in llm.log] == [1, 2]
