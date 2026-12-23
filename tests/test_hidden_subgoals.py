"""Hidden subgoals, step by step, on a recorded page
(tests/fixtures/ink/problem1-16.jsonl.gz: the page's log without its progress, output, told and timing events). Fast."""

import asyncio
import gzip
import json
from pathlib import Path
from server.store import parse_log

import pytest

from agents import assemble, definitions, formaliser, page_lean
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server.store import fold
from conftest import as_driver

PAGE16 = Path(__file__).parent / "fixtures" / "ink" / "problem1-16.jsonl.gz"


def page16() -> list[dict]:
    with gzip.open(PAGE16, "rt") as f:
        return parse_log(f.read())                 # the log's events, without its format line


def statement_of(evs, name):
    return next(e for e in evs if e["type"] == "statement" and name in (e.get("decls") or []))


def test_step_0a_a_definition_s_read_back_is_told_what_the_page_names_it_uses_mean():
    evs = page16()
    state = fold(evs)
    n0 = statement_of(evs, "N0")
    llm = FakeLLM([], Ledger(), fallback="We call $N_0(a,p,b)$ the number of $b$-paintings with no partially painted row.")
    token = definitions.PAGE_DEFS.set(definitions.page_defs(state))
    try:
        asyncio.run(formaliser.definition_readback(llm, n0["decl"], n0["uses"], own=n0["decls"]))
    finally:
        definitions.PAGE_DEFS.reset(token)
    told = llm.calls[-1]["last"]
    assert "`NumberWithExactlyPartial`" in told and "number of paintings" in told
    # and what it reaches through it: a b-painting and a partially painted row
    assert "`IsPainting`" in told and "`PartiallyPainting`" in told
    assert told.rstrip().endswith(n0["decl"].strip())


def test_step_0a_a_statement_s_read_back_is_told_the_definitions_it_reaches_and_none_when_it_reaches_none():
    evs = page16()
    token = definitions.PAGE_DEFS.set(definitions.page_defs(fold(evs)))
    llm = FakeLLM([], Ledger(), fallback="…")
    try:
        asyncio.run(formaliser.readback(llm, "theorem t : Page.N2 7 5 1 = 0", ["N2"]))
        asyncio.run(formaliser.readback(llm, "theorem t : 1 = 1", []))
    finally:
        definitions.PAGE_DEFS.reset(token)
    assert "`NumberWithExactlyPartial`" in llm.calls[0]["last"] and "The Lean to read back:" in llm.calls[0]["last"]
    assert llm.calls[1]["last"] == "theorem t : 1 = 1"


class Bus:
    """A page as the fold makes it from events, appended to in memory."""

    def __init__(self, evs):
        self.evs = list(evs)

    async def state(self):
        return fold(self.evs)

    async def events(self):
        return list(self.evs)

    async def append(self, ev):
        from server.store import validate
        ev = {"seq": len(self.evs) + 1, "ts": 0, "board": "t", "page": "1", "author": "formaliser", "t0": 1, **ev}
        why = validate(ev)                  # as the server would (a closed node's search must not be refused)
        if why:
            raise RuntimeError(f"server refused {ev['type']} {ev.get('id')}: {why}")
        self.evs.append(ev)
        return ev


class RawBus(Bus):
    """A bus that takes whatever a fake job writes (the fake's statements are not the real ones)."""

    async def append(self, ev):
        ev = {"seq": len(self.evs) + 1, "ts": 0, **ev}
        self.evs.append(ev)
        return ev


def ink_only(evs, *, d1_as_assumption=True):
    """The page as the mathematician left it before the first Formalise: the rows d1, c1, n1, d2, d3 and c3 (d1 read
    again as an assumption row: the page was written before assumption rows)."""
    first = next(i for i, e in enumerate(evs) if e["type"] in ("statement", "claim") and e.get("author") == "formaliser")
    out = [e for e in evs[:first] if e["type"] not in ("request",)]
    if d1_as_assumption:
        out = [{**e, "kind": "assumption", "buttons": ["formalise"]} if e["type"] == "claim" and e["id"] == "c-1792579263479-7341" else e
               for e in out]
    return out


def test_step_0b_formalise_on_c3_states_its_definitions_then_a1_first(monkeypatch):
    # the mathematician's d2 and d3 are d1 and d2 once d1 is the assumption a1
    from agents import driver
    bus = RawBus(ink_only(page16()))
    state = asyncio.run(bus.state())
    by_ref = {c["ref"]: c for c in state["claims"]}
    assert by_ref["a1"]["kind"] == "assumption" and by_ref["d2"]["kind"] == "definition" and "d3" not in by_ref
    c3 = next(c for c in state["claims"] if c["kind"] == "claim" and c["place"] > by_ref["d2"]["place"])
    calls = []

    async def fake(kind):
        async def work(ctx, cur, state, *, verb, rule, signer, progress):
            calls.append((kind, cur["ref"], verb))
            await progress("Formaliser", "asking the model")
            await bus.append({"type": "statement", "id": f"st-{cur['ref']}", "claimId": cur["id"], "author": "formaliser", "theorem": "",
                              "name": f"D{cur['ref'].upper()}V1", "definition": True, "readback": "…", "lean": "x", "decl": "def x := 1",
                              "decls": ["x"], "version": 1})
            return "awaiting signature"
        return work
    monkeypatch.setattr(driver, "work_definition", asyncio.run(fake("definition")))
    monkeypatch.setattr(driver, "work_assumption", asyncio.run(fake("assumption")))
    said = []

    async def progress(agent, text, done=False):
        said.append(text)
    ctx = {"bus": bus, "log": lambda *a: None}
    done = asyncio.run(driver.formalise_first(ctx, c3, state, kinds=("definition", "assumption"), rule={}, signer=None, progress=progress))
    assert calls == [("definition", "d1", "formalise"), ("definition", "d2", "formalise"), ("assumption", "a1", "formalise")]
    assert done == ["d1", "d2", "a1"] and said[0] == "d1 first · asking the model"
    # a second Formalise finds them stated and states nothing again
    calls.clear()
    assert asyncio.run(driver.formalise_first(ctx, c3, asyncio.run(bus.state()), kinds=("definition", "assumption"), rule={},
                                              signer=None, progress=progress)) == [] and calls == []


def test_step_0b_a_proposal_that_is_d2_s_notion_again_is_refused_by_the_verifier():
    table = [{"claimId": "cd2", "ref": "d2", "signed": None, "latest": {"statementId": "st2", "decls": ["bPainting"],
              "decl": "def bPainting (a p b : ℕ) : Type := {P : Fin a → Fin p → Bool // True}", "readback": "a b-painting"}}]
    verifier = FakeLLM([{"tag": "critic.same-notion", "match": "", "reply": json.dumps({"same": "d2", "why": "both are b-paintings"})}], Ledger())
    token = definitions.PAGE_DEFS.set({"table": table, "prose": [], "before": ["cd2"], "verifier": verifier})
    try:
        why = asyncio.run(definitions.notion_taken(None, [{"decl": "def Painting (a p : ℕ) := Fin a → Fin p → Bool", "decls": ["Painting"]}]))
    finally:
        definitions.PAGE_DEFS.reset(token)
    assert why.startswith("`Painting` is d2's notion") and "use d2's `bPainting`" in why
    # no rows of the page's own before the claim: nothing asked
    token = definitions.PAGE_DEFS.set({"table": table, "prose": [], "before": [], "verifier": verifier})
    try:
        assert asyncio.run(definitions.notion_taken(None, [{"decl": "def X := 1", "decls": ["X"]}])) is None
    finally:
        definitions.PAGE_DEFS.reset(token)


def test_step_0b_a_claim_is_put_under_an_assumption_s_newest_statement_and_waits_for_its_signature():
    from agents import assumptions as A
    table = [{"claimId": "ca", "ref": "a1", "signed": {"statementId": "s1", "binders": "(p : ℕ)", "vars": [{"name": "p", "type": "ℕ"}]},
              "latest": {"statementId": "s2", "binders": "(p : ℕ) (hp : p.Prime)", "vars": [{"name": "p", "type": "ℕ"}],
                         "hyps": [{"name": "hp", "type": "p.Prime"}]}}]
    rows = A.rows_of(table, newest=True)
    assert rows[0]["statementId"] == "s2" and rows[0]["signed"] is False
    assert A.rows_of(table)[0]["statementId"] == "s1" and A.rows_of(table)[0]["signed"] is True


def test_step_1_hard_is_a_flag_the_genius_sets_and_code_sets_on_a_remembered_step_mathlib_lacks():
    from agents import critic, genius
    from agents.schemas import TITLE_CHARS, parse_genius, step_title
    d = parse_genius(json.dumps({"restated": "q", "outcome": "answered", "short": "s", "steps": [
        {"kind": "claim", "label": "derived", "text": "$N_1 = 0$.", "title": "No single partial row"},
        {"kind": "claim", "label": "remembered", "hard": True, "title": "Wolstenholme's theorem for $p \\\\ge 5$, binomial form, as in Hardy and Wright",
         "text": "For a prime $p \\\\ge 5$, $\\\\binom{2p-1}{p-1} \\\\equiv 1 \\\\pmod{p^3}$.", "source": "Wolstenholme 1862"}]}))
    s1, s2 = d["steps"]
    assert "hard" not in s1 and s2["hard"] is True and s1["title"] == "No single partial row"
    assert len(s2["title"]) <= TITLE_CHARS and s2["title"].endswith("…") and s2["title"].count("$") % 2 == 0
    assert step_title("   ") is None
    # code: a remembered result Mathlib's check did not find is hard; a notion, or a check that could not run, is not
    assert genius.not_in_mathlib(s2, None) and genius.not_in_mathlib(s2, {"name": "Nat.wolstenholme", "missing": True})
    assert not genius.not_in_mathlib(s2, {"name": "Nat.Prime.dvd_choose_self", "statement": "…"})
    assert not genius.not_in_mathlib(s2, {"name": "x", "unchecked": True})
    assert not genius.not_in_mathlib({**s2, "kind": "definition"}, None) and not genius.not_in_mathlib(s1, None)
    # the Critic is told which steps are hard
    text = critic.written({"restated": "q", "short": "s", "outcome": "answered", "steps": [s1, {**s2, "hardBy": "not found in Mathlib"}]})
    assert "(remembered, hard (not found in Mathlib))" in text and "1. (derived)" in text


def test_step_2_every_answer_is_kept_one_selected_and_a_new_one_selected_when_it_comes():
    from server import plans
    a1, a2 = {"id": "r1", "mode": "answer", "seq": 5}, {"id": "r2", "mode": "ideas", "seq": 9}
    att = {"id": "r3", "mode": "attack", "seq": 12}
    assert [r["id"] for r in plans.answers_of([a1, att, a2])] == ["r1", "r2"]
    assert plans.selected([a1, a2], []) == "r2"
    assert plans.selected([a1, a2], [{"replyId": "r1", "seq": 10}]) == "r1"
    a3 = {"id": "r4", "mode": "answer", "seq": 14}
    assert plans.selected([a1, a2, a3], [{"replyId": "r1", "seq": 10}]) == "r4"          # a new answer is selected
    assert plans.validate({"type": "select", "claimId": "c"}) and plans.validate({"type": "select", "claimId": "c", "replyId": "r"}) is None


def test_step_2_page_16_c5_s_plan_has_eight_conditions_and_prove_waits_for_c21():
    s = fold(page16())
    c5 = next(c for c in s["claims"] if c["ref"] == "c5")
    plan = c5["record"]["plan"]
    assert len(plan["conditions"]) == 8 and plan["hidden"] == [] and plan["waits"] == ["c21"]
    c14 = next(c for c in s["claims"] if c["ref"] == "c14")
    assert c14["planOf"] == c5["id"]
    # forgotten, the step is hidden again and blocks nothing
    c21 = next(c for c in s["claims"] if c["ref"] == "c21")
    s2 = fold(page16() + [{"type": "forget", "id": "f-x", "claimId": c21["id"], "seq": 10 ** 6, "ts": 0, "author": "w"}])
    plan2 = next(c for c in s2["claims"] if c["id"] == c5["id"])["record"]["plan"]
    assert plan2["waits"] == [] and [h["item"] for h in plan2["hidden"]] == ["s10"]


def test_step_2_prove_on_a_parent_with_an_unsigned_adopted_step_waits_and_says_so():
    from agents import driver
    evs = page16()
    bus = Bus(evs)
    c5 = next(c for c in fold(evs)["claims"] if c["ref"] == "c5")
    logged = []
    ctx = {"bus": bus, "log": logged.append, "llm_for": None, "kernel": None, "ledger": None, "oracles": {}, "budgets": {}}
    assert asyncio.run(driver.work_claim(ctx, c5, verb="prove")) == "waits"
    note = [e for e in bus.evs if e["type"] == "progress" and e["claimId"] == c5["id"]][-1]
    assert note["text"] == "waits for the signature of c21" and note["done"]


def small_page():
    """A claim c1 with an ideas answer of three steps, s2 adopted as c2 (unstated)."""
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "w", **kw}
    return [ev(1, type="stroke", id="s", points=[[0, 0, 0.5, 0, 0, 0], [5, 5, 0.5, 0, 0, 8]]),
            ev(2, type="claim", id="cp", strokeIds=["s"], short="parent", prose="$p^3$ divides $N$.", kind="claim", buttons=["formalise", "prove"]),
            ev(3, type="reply", id="rp1", claimId="cp", author="genius", mode="ideas", stage="full", outcome="answered", restated="r", short="s",
               steps=[{"kind": "claim", "label": "derived", "text": "easy", "title": "Easy"},
                      {"kind": "claim", "label": "remembered", "text": "Wolstenholme", "hard": True},
                      {"kind": "example", "label": "derived", "text": "For example, p = 7."}], further=[], objections=[], rounds=1),
            ev(4, type="claim", id="c-rp1-s2", author="server", strokeIds=["s"], short="parent-s2", prose="Wolstenholme", kind="claim",
               proposedBy="genius", replyId="rp1", item="s2", buttons=["formalise", "prove"])]


def test_step_2_formalise_on_the_parent_states_it_with_its_adopted_steps_in_one_call(monkeypatch):
    from agents import driver
    bus = Bus(small_page())
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    assert parent["record"]["plan"]["conditions"][0]["ref"] == "c2" and [h["item"] for h in parent["record"]["plan"]["hidden"]] == ["s1"]
    called = []

    async def fake_plan(ctx, par, **kw):
        called.append((par["id"], kw))
        return "stated"
    monkeypatch.setattr(driver, "work_plan", fake_plan)
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": None, "kernel": None, "ledger": None, "oracles": {}, "budgets": {}}
    assert asyncio.run(driver.work_claim(ctx, parent, verb="formalise")) == "stated"
    assert called[0][0] == "cp" and called[0][1]["reply_id"] == "rp1" and "only" not in called[0][1]


def with_objection(evs):
    """small_page with the Critic's objection on step 1, as on the recorded page's p = 0."""
    out = []
    for e in evs:
        if e["type"] == "reply":
            e = {**e, "objections": [{"id": "o1-1", "step": 1, "severity": "gap", "text": "fails at $p = 0$", "status": "open", "round": 1}]}
        out.append(e)
    return out


def test_step_2a_the_prover_is_given_the_row_s_own_selected_answer_with_the_critic_s_objections():
    from agents.context import route_block
    st = fold(with_objection(small_page()))
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    block = route_block(parent, st["claims"])
    assert "the answer selected on this row, its plan" in block and "s2 [remembered] Wolstenholme" in block
    assert "the Critic objects (open): fails at $p = 0$" in block
    step = next(c for c in st["claims"] if c["id"] == "c-rp1-s2")
    assert "this row was adopted from (as step s2)" in route_block(step, st["claims"])


def test_step_2a_a_new_ideas_is_told_what_became_of_the_previous_answer():
    from agents.context import outcome_block
    st = fold(with_objection(small_page()))
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    text = outcome_block(parent, st["claims"], [{"level": 1, "item": "s1", "replyId": "rp1", "state": "false", "counterexample": "p = 0",
                                                 "title": "Easy", "lean": "theorem easy : False"}])
    assert "c1.1 [derived] easy → false: counterexample p = 0" in text
    assert "c1.2 [remembered, hard] Wolstenholme → adopted as c2, open" in text
    assert "the Critic objects, still: fails at $p = 0$" in text and "What failed in the tree:" in text


def test_step_2a_a_note_on_c1_2_is_bound_to_the_selected_answer_and_goes_to_that_step_s_row():
    from server import plans
    evs = small_page()
    st = fold(evs)
    note = {"type": "claim", "id": "cn", "author": "conjecturer", "strokeIds": ["s"], "short": "note", "prose": "c1.2 needs $p \\\\ge 5$",
            "kind": "note", "about": ["c1.2"], "seq": 9, "ts": 9, "t0": 9, "board": "t", "page": "1"}
    bound = plans.bind_note_steps(st, note)
    assert bound["about"] == ["c1"] and bound["steps"] == [{"ref": "c1.2", "claimId": "cp", "replyId": "rp1", "item": "s2"}]
    st2 = fold(evs + [bound])
    step = next(c for c in st2["claims"] if c["id"] == "c-rp1-s2")
    assert step["record"]["brief"][0]["id"] == "cn"
    parent = next(c for c in st2["claims"] if c["id"] == "cp")
    assert parent["record"]["answers"][0]["steps"][1]["notes"] == [{"ref": "n1", "prose": "c1.2 needs $p \\\\ge 5$", "followed": True}]
    assert plans.bind_note_steps(st, {**note, "about": ["c1.9"]})["about"] == []


# ---- the tree ----

class TreeBus(Bus):
    async def event(self, eid):
        return next((e for e in self.evs if e.get("id") == eid), None)


def make_tree(script, *, level_cap=None):
    """A tree on small_page's parent with callbacks from `script`: {theorem: [what attack, search, plan do, in turn]}."""
    from agents import tree as T
    bus = TreeBus(small_page())
    calls = []

    async def attack(t, node):
        calls.append(("attack", node["theorem"]))
        w = script.get(node["theorem"], {}).get("attack") or []
        return w.pop(0) if w else None

    async def search_(t, node):
        calls.append(("search", node["theorem"]))
        ok = script.get(node["theorem"], {}).get("search")
        return {"status": "closed", "solution": page_lean.page_file([], f"theorem {node['theorem']} : True := trivial")} \
            if ok else {"status": "stopped"}

    async def plan(t, node):
        calls.append(("plan", node["theorem"]))
        lemmas = script.get(node["theorem"], {}).get("plan")
        return {"lemmas": [{"name": n, "statement": f"theorem {n} : True"} for n in lemmas],
                "main": page_lean.page_file([], f"theorem {node['theorem']} : True := by\n" + "".join(f"  have := {n}\n" for n in lemmas)
                                            + f"  exact {lemmas[0]}")} if lemmas else None

    async def restate(t, node, witness, planner=False):
        calls.append(("restate", node["theorem"]))
        return node["lean"] + " -- restated"

    falses = []

    async def on_false(t, node, witness):
        falses.append((node["theorem"], witness))
    # a kernel, as a live tree has: the tree has Lean read each file it will join as a Part (recorded outlines here)
    t = T.Tree({"bus": bus, "kernel": TreeKernel()}, {"id": "cp", "ref": "c1"}, {"id": "st-p", "theorem": "p", "lean": "theorem p : True := by\n  sorry"},
               reply={"id": "rp1"}, slots=asyncio.Semaphore(4), attack=attack, search=search_, plan=plan, restate=restate,
               recheck=on_false, on_false=on_false)
    return T, t, bus, calls, falses


def run_nodes(t, nodes):
    async def go():
        return await asyncio.gather(*(t.run(n) for n in nodes))
    return asyncio.run(go())


def test_step_3_a_hidden_step_is_attacked_then_searched_and_closes():
    T, t, bus, calls, _ = make_tree({"p_s1": {"search": True}})
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="Easy", origin="answer", item="s1")
    assert run_nodes(t, [n]) == ["closed"] and calls == [("attack", "p_s1"), ("search", "p_s1")]
    states = [e["state"] for e in bus.evs if e["type"] == "subgoal"]
    assert states == ["attacking", "searching", "closed"] and "p_s1" in t.solutions[n["node"]]
    view = fold(bus.evs)["claims"][0]["record"]["tree"]
    assert view["nodes"][0]["state"] == "closed" and "solution" not in view["nodes"][0] and not view["running"]


def test_step_3_refuted_once_it_is_stated_again_refuted_twice_it_is_false_and_the_lesson_goes_up():
    T, t, bus, calls, falses = make_tree({"p_s1": {"attack": ["p = 0"], "search": True}, "p_s2": {"attack": ["p = 0", "p = 2"]}})
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    b = t.new_node(level=1, theorem="p_s2", lean="theorem p_s2 : True := by\n  sorry", title="b", origin="answer", item="s2")
    assert run_nodes(t, [a, b]) == ["closed", "false"]
    assert ("restate", "p_s1") in calls and a["restated"] and a["counterexample"] == "p = 0"
    assert b["state"] == "false" and b["counterexample"] == "p = 2" and falses == [("p_s2", "p = 2")]


def test_step_3_a_stuck_step_is_planned_three_levels_deep_and_a_closed_plan_closes_its_node():
    script = {"p_s1": {"plan": ["p_s1_a", "p_s1_b"]}, "p_s1_a": {"search": True},
              "p_s1_b": {"plan": ["p_s1_b_x"]}, "p_s1_b_x": {"plan": ["never"]},
              "q_s1": {"plan": ["q_s1_a"]}, "q_s1_a": {"search": True}}
    T, t, bus, calls, _ = make_tree(script)
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="deep", origin="answer", item="s1")
    assert run_nodes(t, [n]) == ["open"]
    by = {x["theorem"]: x for x in t.nodes.values()}
    assert by["p_s1_a"]["state"] == "closed" and by["p_s1_b_x"]["state"] == "open" and by["p_s1_b_x"]["level"] == T.MAX_LEVEL
    assert ("plan", "p_s1_b_x") not in calls                      # no fourth level
    assert [x["theorem"] for x in t.open_leaves()] == ["p_s1_b_x"]
    m = t.new_node(level=1, theorem="q_s1", lean="theorem q_s1 : True := by\n  sorry", title="two", origin="answer", item="s2")
    assert run_nodes(t, [m]) == ["closed"] and "q_s1_a" in t.solutions[m["node"]]


def test_step_3_a_hidden_step_s_lean_is_gated_by_code_and_aliases_are_refused():
    from agents import tree as T
    rows = [{"names": ["N0"], "decl": "def N0 (a p b : ℕ) : ℕ := NumberWithExactlyPartial a p b 0", "claimId": "x", "ref": "d9", "uses": []},
            {"names": ["NumberWithExactlyPartial"], "decl": "def NumberWithExactlyPartial (a p b j : ℕ) : ℕ := 0", "claimId": "y", "ref": "d5", "uses": []}]
    al = T.aliases(rows)
    assert al == {"N0": "NumberWithExactlyPartial a p b 0"}
    assert "write the page's aliases out" in T.alias_refusal("theorem t (a p b : ℕ) : N0 a p b = 1 := by sorry", al)
    assert T.gate("theorem p_s1 (n : ℕ) (h : 0 < n) : n ≠ 0 := by sorry", "p_s1") is None
    assert "exactly one theorem" in T.gate("theorem q (n : ℕ) : n = n := by sorry", "p_s1")
    assert "name a notion" in T.gate("def cs (n : ℕ) : ℕ := n\ntheorem p_s1 (n : ℕ) : cs n = n := by sorry", "p_s1", "p")
    assert T.gate("def p_h (n : ℕ) : ℕ := n\ntheorem p_s1 (n : ℕ) : p_h n = n := by sorry", "p_s1", "p") is None
    assert T.gate("def p_s1_cs (n : ℕ) : ℕ := n\ntheorem p_s1 (n : ℕ) : p_s1_cs n = n := by sorry", "p_s1") is None
    assert "no axiom" in T.gate("axiom x : False\ntheorem p_s1 : True := by sorry", "p_s1")
    # what a pattern refused wrongly: an attribute, `sorry` in a string, a universe list; and `lemma` still refused
    assert T.gate("@[simp] theorem p_s1 (n : ℕ) : n + 0 = n := by sorry", "p_s1") is None
    assert T.gate('theorem p_s1 (h : "sorry" = "sorry") : True := by sorry', "p_s1") is None
    assert T.gate("theorem p_s1.{u} (A : Type u) (a : A) : a = a := by sorry", "p_s1") is None
    assert "no lemma" in T.gate("lemma p_s1 : True := by sorry", "p_s1")
    assert "the only sorry" in T.gate("theorem p_s1 (h : sorry) : True := by sorry", "p_s1")


def fake_inspect(source: str, modules: dict | None = None) -> dict[str, dict]:
    """A stand-in for Lean's `inspect` in tests of the driver's logic (never of what Lean reads): each top-level
    declaration uses the other declared names its text names. Lean's own reading is tested against the kernel
    (tests/test_lean_uses.py)."""
    import re
    decl = re.compile(r"^(?:noncomputable\s+)?(?:theorem|lemma|def|abbrev)\s+([^\s:(\[{]+)", re.M)
    hits = list(decl.finditer(source))

    def page_name(m) -> str:
        """The name relative to `Page`, as Lean's `inspect` reports it: a part's helper inside its namespace
        (`namespace c_s1_1a2b3c4d` within `Page`) qualified by it, `_root_.Page.<name>` at `Page` (R-252)."""
        n = m.group(1)
        if n.startswith("_root_.Page."):
            return n[len("_root_.Page."):]
        inside = []
        for line in source[:m.start()].splitlines():
            if line.startswith("namespace ") and line.split()[1] != "Page":
                inside.append(line.split()[1])
            elif line.startswith("end ") and inside and line.split()[1] == inside[-1]:
                inside.pop()
        return ".".join([*inside, n])
    bare = lambda n: n.rsplit(".", 1)[-1]
    # a page declaration the file imports (a stub in a module) is used by its name, as Lean's `inspect` says it
    names = [m.group(1) for m in hits] + [m.group(1) for t in (modules or {}).values() for m in decl.finditer(t)]
    out = {}
    for i, m in enumerate(hits):
        text = source[m.end():hits[i + 1].start() if i + 1 < len(hits) else len(source)]
        from tests.fake_agents import fake_type_hash
        out[page_name(m)] = {"kind": "theorem", "typeHash": fake_type_hash(source, bare(m.group(1))) or f"h:{bare(m.group(1))}",
                             "uses": sorted(bare(n) for n in names if n != m.group(1)
                                            and re.search(rf"(?<![\w']){re.escape(bare(n))}(?![\w'])", text))}
    return out


class TreeKernel:
    """Compiles a file clean unless it says `sorry` (then the theorem rests on sorryAx); certifies what it is sent."""

    def __init__(self):
        self.certified = []

    async def compile(self, source, names=None, timeout_s=None, inspect=False, own=False, **kw):
        seen = "\n".join([source, *(kw.get("modules") or {}).values()])      # what it imports counts, as for Lean
        ax = ["propext", "sorryAx"] if "sorry" in seen else ["propext"]
        return {"messages": [], "axioms": {n: ax for n in names or []}, "seconds": 0.1,
                **({"inspect": fake_inspect(source, kw.get("modules"))} if inspect else {}),
                **({"own": {f"Page.{n}": {"axioms": ax} for n in names or []}} if own else {})}

    async def certify(self, name, solution, theorems, challenge=None, timeout_s=None, **kw):
        self.certified.append(solution)
        return {"accepted": True, "steps": [{"name": "build_solution", "ok": True}], "seconds": {}, "machine": "test",
                "env": {"toolchain": "v4.34.1", "mathlib": "d13f23b"}}

    async def add_challenge(self, name, lean):
        return 200, {"built": True}


def read_as_parts(*items):
    """Each (text, theorem, statement) read by Lean as a Part, as the driver has them read before it joins them
    (`driver.read_glue`): Lean's recorded outlines in the fast tests (tests/conftest.py)."""
    from agents import well_formed
    asyncio.run(well_formed.read_parts(TreeKernel(), [well_formed.item(t, th, st) for t, th, st in items], log=lambda *a: None))


def signed_parent_page(*, adopted=True):
    """small_page with the parent stated and signed; s2 adopted (as c2, signed) or not; s1 hidden."""
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "w", **kw}
    evs = small_page() if adopted else [e for e in small_page() if e["id"] != "c-rp1-s2"]
    evs += [ev(10, type="statement", id="stp", claimId="cp", author="formaliser", name="CParentV1", theorem="claim_parent", version=1,
               lean=page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  sorry"), readback="…"),
            ev(11, type="signature", id="sgp", claimId="cp", statementId="stp", signer="w")]
    if adopted:
        evs += [ev(12, type="statement", id="st2", claimId="c-rp1-s2", author="formaliser", name="CTwoV1", theorem="claim_parent_s2",
                   version=1, lean=page_lean.page_file([], "theorem claim_parent_s2 (p : ℕ) : p ∣ p ^ 2 := by\n  sorry"), readback="…"),
                ev(13, type="signature", id="sg2", claimId="c-rp1-s2", statementId="st2", signer="w")]
    return evs


def tree_ctx(monkeypatch, evs, *, search_ok=True, certify_later=False):
    """`certify_later`: off, the certificate check of what the tree puts together runs inline, as these tests describe
    the tree with; on, as `[session]` ships it (R-272), the file is proved, dashed, and certified in the background."""
    from agents import driver
    bus = TreeBus(evs)
    kernel = TreeKernel()
    # the plan's proof with its steps (R-194): compiled as one file before any search
    llm = FakeLLM([{"tag": "formaliser.tree", "match": "", "reply": json.dumps({"steps": [
        {"item": "s1", "lean": "theorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by sorry"}],
        "skeleton": "exact claim_parent_s1 p (by omega) |>.trans (claim_parent_s2 p)"})}], Ledger())

    def fake_callbacks(ctx, parent, statement, reply):
        async def attack(t, node):
            return None

        async def run_search(t, node):
            return {"status": "closed", "solution": node["lean"].replace("sorry", "exact dvd_refl p")} if search_ok else {"status": "stopped"}

        async def plan(t, node):
            return None

        async def nothing(*a):
            return None
        return {"attack": attack, "search": run_search, "plan": plan, "restate": nothing, "recheck": nothing}
    monkeypatch.setattr(driver, "tree_callbacks", fake_callbacks)
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: llm, "kernel": kernel, "ledger": None, "oracles": {},
           "budgets": {"formal": {"max_concurrent": 4}, "session": {"certify_later": certify_later}}}
    return driver, ctx, bus, kernel


def test_step_3_prove_on_the_parent_states_its_hidden_step_starts_prove_on_the_adopted_one_and_waits_for_it(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page())
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    assert [h["item"] for h in parent["record"]["plan"]["hidden"]] == ["s1"] and parent["record"]["plan"]["waits"] == []
    statement = next(e for e in bus.evs if e["id"] == "stp")
    stubs = [{"claimId": "c-rp1-s2", "ref": "c2", "theorem": "claim_parent_s2", "lean": next(e for e in bus.evs if e["id"] == "st2")["lean"]}]
    seen = {}

    async def run_parent(use):
        seen["stubs"] = [s["theorem"] for s in use]
        return await bus.append({"type": "search", "id": "se-c", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                                 "status": "conditional", "turn": 3, "maxTurns": 40, "assumes": [s["claimId"] for s in use],
                                 "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s1 p")})
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, st["claims"], cands=[], stubs=stubs, run_parent=run_parent))
    assert got == "conditional"                                  # c2 is not proved yet: its own Prove was started
    # the plan compiled as one file is the row's proof (R-194): the row is not searched beside the tree
    assert seen == {}
    cond = next(e for e in bus.evs if e["type"] == "search" and e.get("plan"))
    assert cond["status"] == "conditional" and "c-rp1-s2" in cond["assumes"] and len(cond["assumes"]) == 2
    assert any(a.startswith("nd") for a in cond["assumes"])
    assert "exact claim_parent_s1 p (by omega)" in cond["solution"]
    assert any(e["type"] == "request" and e["claimId"] == "c-rp1-s2" and e["verb"] == "prove" for e in bus.evs)
    node = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"][0]
    assert node["state"] == "closed" and node["theorem"] == "claim_parent_s1" and node["item"] == "s1" and node["replyId"] == "rp1"
    assert kernel.certified == []


def test_step_3_without_adopted_steps_the_closed_tree_is_assembled_and_certified_against_the_signed_parent(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")

    async def run_parent(use):
        return await bus.append({"type": "search", "id": "se-c", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                                 "status": "conditional", "turn": 3, "maxTurns": 40, "assumes": [s["claimId"] for s in use],
                                 "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s1 p")})
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, st["claims"], cands=[], stubs=[], run_parent=run_parent))
    assert isinstance(got, dict) and got["accepted"] and got["assembled"]
    whole = kernel.certified[-1]
    assert "exact dvd_refl p" in whole and "exact claim_parent_s1 p (by omega)" in whole and "sorry" not in whole
    assert got["assumes"][0].startswith("nd")


# ---- the residue ----

LEAF1 = {"node": "nd-1", "theorem": "claim_parent_s1", "lean": "import Mathlib\n\ntheorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by\n  sorry"}
LEAF2 = {"node": "nd-2", "theorem": "claim_parent_s3", "lean": "import Mathlib\n\ntheorem claim_parent_s3 : (2 : ℕ) ∣ 4 := by\n  sorry"}


def test_step_5_the_residue_is_the_conjunction_of_the_open_leaves_as_stated_and_its_gates():
    from server import plans
    lean = plans.residue_lean([LEAF1, LEAF2], "claim_parent_residue")
    assert "theorem claim_parent_residue :\n    (∀ (p : ℕ) (hp : 0 < p), p ∣ p) ∧\n    ((2 : ℕ) ∣ 4) := by\n  sorry" in lean
    assert plans.residue_refusal([LEAF1, LEAF2], lean) is None
    assert "more than 4" in plans.residue_refusal([LEAF1] * 5, lean)
    # a notion of its own is stated in the residue, two leaves stating one notion differently refuse it
    own = {**LEAF1, "lean": LEAF1["lean"].replace("theorem claim_parent_s1", "def claim_parent_cs : ℕ := 3\n\ntheorem claim_parent_s1")}
    assert plans.residue_refusal([own], plans.residue_lean([own], "r")) is None and "def claim_parent_cs" in plans.residue_lean([own], "r")
    other = {**LEAF2, "lean": LEAF2["lean"].replace("theorem ", "def claim_parent_cs : ℕ := 4\n\ntheorem ", 1)}
    assert plans.residue_lean([own, other], "r") is None
    assert plans.residue_refusal([own, other], None) == "the open leaves state `claim_parent_cs` differently"
    assert "characters of Lean" in plans.residue_refusal([LEAF1], lean.replace("p ∣ p", "p ∣ p" + " ∧ True" * 500))
    assert [plans.projection(k, 3) for k in range(3)] == [".1", ".2.1", ".2.2"] and plans.projection(0, 1) == ""
    proj = plans.projection_file(LEAF1, "claim_parent_residue", 0, 2)
    assert "theorem claim_parent_s1 : ∀ (p : ℕ) (hp : 0 < p), p ∣ p :=\n  claim_parent_residue.1" in proj


def residue_page():
    """signed_parent_page without c2, a conditional proof of the parent on two level-1 nodes, both open, and their residue."""
    from server import plans
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "formaliser", **kw}
    evs = signed_parent_page(adopted=False)
    lean = plans.residue_lean([LEAF1, LEAF2], "claim_parent_residue")
    evs += [ev(20, type="search", id="se-c", claimId="cp", statementId="stp", status="conditional", turn=2, maxTurns=40,
               assumes=["nd-1", "nd-2"], solution=page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact Dvd.intro _ rfl"))]
    for i, leaf in enumerate((LEAF1, LEAF2)):
        evs.append(ev(21 + i, type="subgoal", id=f"sg-{i}", claimId="cp", node=leaf["node"], level=1, origin="answer", theorem=leaf["theorem"],
                      lean=leaf["lean"], statementId="stp", state="residue",
                      residue={"claimId": "c-res", "theorem": "claim_parent_residue", "k": i, "n": 2}))
    evs += [ev(30, type="claim", id="c-res", strokeIds=["s"], short="parent-residue", prose="the residue", kind="claim",
               buttons=["ideas", "prove"], residueOf="cp"),
            ev(31, type="statement", id="st-res", claimId="c-res", name="CResV1", theorem="claim_parent_residue", version=1, lean=lean,
               readback="…", residue=True, residueOf="cp", leaves=["nd-1", "nd-2"])]
    return evs


def test_step_5_a_residue_stands_unsigned_only_on_the_lean_code_derives_and_proved_says_so():
    evs = residue_page()
    c = next(c for c in fold(evs)["claims"] if c["id"] == "c-res")
    assert c["residueStatementId"] == "st-res" and c["signedStatementId"] is None
    # never "freezing", and the row it finishes named
    assert c["smallPrint"] == "residue of c1 · proving it proves c1 · derived by code, not signed · tap Prove to search it"
    cert = {"board": "t", "page": "1", "type": "certificate", "id": "ce-r", "claimId": "c-res", "statementId": "st-res", "accepted": True,
            "author": "kernel", "solution": "…", "seq": 40, "ts": 40, "axioms": ["propext"], "env": {"toolchain": "v4.34.1"},
            "steps": [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]}
    c = next(c for c in fold(evs + [cert])["claims"] if c["id"] == "c-res")
    assert c["marks"] == ["proved"] and "derived by code, not signed" in c["smallPrint"]
    # a statement a model changed is not the derived one: nothing stands in for the signature
    tampered = [{**e, "lean": e["lean"].replace("(2 : ℕ) ∣ 4", "True")} if e.get("id") == "st-res" else e for e in evs]
    c = next(c for c in fold(tampered + [cert])["claims"] if c["id"] == "c-res")
    assert "residueStatementId" not in c and c["marks"] == ["open"]


def stopped_residue_page():
    """residue_page as a Stop writes it: the parent's job cancelled, then the residue written under that same job."""
    job = {"job": "jb-tree"}
    evs = [{**e, **job} if e.get("seq", 0) >= 20 else e for e in residue_page()]
    gap = {"board": "t", "page": "1", "ts": 24, "t0": 24, "seq": 24, "author": "formaliser", "type": "gap", "id": "gp-tree",
           "claimId": "cp", "text": "the tree's own work", **job}
    cancel = {"board": "t", "page": "1", "ts": 25, "t0": 25, "seq": 25, "author": "driver", "type": "cancel", "id": "cn-stop",
              "claimId": "cp", "lane": "formal", "requestIds": [], "since": 1, **job}
    return sorted(evs + [gap, cancel], key=lambda e: e.get("seq", 0))


def test_a_stop_takes_back_its_job_s_work_but_not_the_residue_it_writes():
    from server.store import withdrawn
    evs = stopped_residue_page()
    gone = withdrawn(evs)
    assert "gp-tree" in gone                                    # the stopped job's own work is taken back
    assert "st-res" not in gone and "se-c" not in gone          # its residue's statement and the proof it finishes are not
    c = next(c for c in fold(evs)["claims"] if c["id"] == "c-res")
    assert c["statementId"] == "st-res" and c["residueStatementId"] == "st-res" and c["signedStatementId"] is None
    assert c["smallPrint"] == "residue of c1 · proving it proves c1 · derived by code, not signed · tap Prove to search it"
    # its Lean is what the row's detail shows, read-only
    assert c["record"]["statement"]["lean"].startswith("import Mathlib") and "claim_parent_residue" in c["record"]["statement"]["lean"]
    # once the residue is proved, the parent is put together from it by itself
    from agents import driver
    cert = {"board": "t", "page": "1", "type": "certificate", "id": "ce-r", "claimId": "c-res", "statementId": "st-res", "accepted": True,
            "author": "kernel", "solution": "…", "seq": 40, "ts": 40, "axioms": ["propext"], "env": {"toolchain": "v4.34.1"},
            "steps": [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]}
    st = fold(evs + [cert])
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    assert parent["record"]["conditional"]["id"] == "se-c" and driver.conditional_ready(parent, st["claims"])
    # a cancel with no residue after it takes the conditional proof back, as before
    plain = [e for e in evs if e.get("id") not in ("c-res", "st-res")]
    assert "se-c" in withdrawn(plain)


def test_prove_on_a_stop_s_residue_searches_its_derived_statement_and_never_formalises_it_again(monkeypatch):
    from agents import driver, retriever

    class Searching(Exception):
        pass

    async def candidates(bus, llm, cur, *, statement=None, **kw):
        raise Searching(statement and statement["id"])

    async def formalise(*a, **kw):
        raise AssertionError("the residue was formalised again")

    async def nothing(*a, **kw):
        return None
    monkeypatch.setattr(retriever, "candidates", candidates)
    monkeypatch.setattr(formaliser, "formalise", formalise)
    monkeypatch.setattr(driver, "close_from_trees", nothing)
    evs = stopped_residue_page()
    bus = Bus(evs)
    row = next(c for c in fold(evs)["claims"] if c["id"] == "c-res")
    ctx = {"bus": bus, "log": lambda _l: None, "llm_for": lambda _r: None, "kernel": None, "ledger": None, "oracles": {}, "budgets": {}}
    with pytest.raises(Searching) as got:
        asyncio.run(driver.work_claim(ctx, row, verb="prove"))
    assert str(got.value) == "st-res"                           # the Lemma retriever is asked about the derived statement
    assert not [e for e in bus.evs if e["type"] == "statement" and e["claimId"] == "c-res" and e["id"] != "st-res"]


def test_step_5_once_the_residue_is_proved_the_parent_is_assembled_from_it_by_projection(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, residue_page())
    cert = {"type": "certificate", "id": "ce-r", "claimId": "c-res", "statementId": "st-res", "accepted": True, "author": "kernel",
            "solution": page_lean.page_file([], "theorem claim_parent_residue : (∀ (p : ℕ) (hp : 0 < p), p ∣ p) ∧ ((2 : ℕ) ∣ 4) :=\n  ⟨fun p _ => dvd_refl p, by norm_num⟩"),
            "axioms": ["propext"], "env": {"toolchain": "v4.34.1", "mathlib": "d13f23b"},
            "steps": [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]}
    asyncio.run(bus.append(cert))
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    assert driver.conditional_ready(parent, st["claims"])
    how, got, whole = asyncio.run(driver.assembled_certificate(ctx, parent, next(e for e in bus.evs if e["id"] == "stp"), st["claims"]))
    assert how == "done" and got["accepted"]
    assert "claim_parent_residue.1" in whole and "claim_parent_residue.2" in whole and "⟨fun p _ => dvd_refl p" in whole


def test_step_5_a_tree_that_ends_with_its_leaf_open_writes_one_residue_row_attacked_before_any_search(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False), search_ok=False)
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")

    async def run_parent(use):
        return await bus.append({"type": "search", "id": "se-c", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                                 "status": "conditional", "turn": 3, "maxTurns": 40, "assumes": [s["claimId"] for s in use],
                                 "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s1 p")})
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, st["claims"], cands=[], stubs=[], run_parent=run_parent))
    assert got == "conditional"
    s2 = fold(bus.evs)
    res = next(c for c in s2["claims"] if c.get("residueOf") == "cp")
    assert res["residueStatementId"] == res["statementId"]
    assert "theorem claim_parent_residue :\n    (∀ (p : ℕ) (hp : 0 < p), p ∣ p) := by" in res["record"]["statement"]["lean"]
    node = next(c for c in s2["claims"] if c["id"] == "cp")["record"]["tree"]["nodes"][0]
    assert node["state"] == "residue" and node["residue"]["claimId"] == res["id"]
    assert any(e["type"] == "request" and e["claimId"] == res["id"] and e["verb"] == "attack" for e in bus.evs)


def test_step_5_a_residue_too_big_asks_the_genius_again_at_once_and_after_a_stop_offers_it():
    from agents import driver
    for stopped in (False, True):
        T, t, bus, calls, _ = make_tree({})
        for i in range(5):
            n = t.new_node(level=1, theorem=f"p_s{i}", lean=LEAF2["lean"].replace("claim_parent_s3", f"p_s{i}"), title=f"n{i}", origin="answer")
            n["state"] = "open"
        ctx = {"bus": bus, "kernel": TreeKernel(), "log": lambda *a: None, "llm_for": lambda r: None}
        st = {"id": "st-p", "theorem": "p", "lean": "…"}
        assert asyncio.run(driver.make_residue(ctx, t, {"id": "cp", "ref": "c1", "short": "parent"}, st, stopped=stopped)) == "too big"
        asked = [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"]
        note = [e for e in bus.evs if e["type"] == "progress"][-1]["text"]
        assert ("5 open leaves, more than 4" in note) and (bool(asked) != stopped) and (("tap Ideas" in note) == stopped)


def deep_tree_nodes():
    """A tree that went deep and ended open: step A planned with five lemmas open and one closed, step B open, step C
    planned with two lemmas open and three closed. Eight open leaves."""
    lean = lambda i: LEAF2["lean"].replace("claim_parent_s3", f"p_s{i}")
    n = lambda nid, level, state, text, up=None: {"node": nid, "level": level, "state": state, "theorem": text.split("theorem ")[1].split()[0],
                                                  "lean": text, "title": nid, **({"parentNode": up} if up else {})}
    nodes = [n("A", 1, "planned", lean(0)), n("B", 1, "open", LEAF1["lean"]), n("C", 1, "planned", lean(4))]
    nodes += [n(f"A{i}", 2, "open", lean(3), "A") for i in range(1, 6)] + [n("A6", 2, "closed", lean(3), "A")]
    nodes += [n("C1", 2, "open", lean(1), "C"), n("C2", 2, "open", lean(2), "C")] + [n(f"C{i}", 2, "closed", lean(3), "C") for i in (3, 4, 5)]
    return nodes


def test_a_residue_is_at_most_four_nodes_of_the_tree_a_planned_node_standing_for_the_leaves_below_it():
    """The limit of 4 keeps a residue one statement a mathematician can read and leaves something to go on from. Counted
    in leaves only, the tree that got furthest is the one refused: every step it could not prove was planned into
    lemmas, so it ends with many leaves at its last level. The step above stands for them: the one that sets aside the
    fewest closed lemmas for each leaf it takes away."""
    from server import plans
    nodes = deep_tree_nodes()
    by = {x["node"]: x for x in nodes}
    leaves = [by[k] for k in ("A1", "A2", "A3", "A4", "A5", "B", "C1", "C2")]
    cut, lean, why = plans.residue_nodes(nodes, leaves, "p_residue")
    assert [x["node"] for x in cut] == ["A", "B", "C1", "C2"] and why is None, "A for its five; C keeps its three closed lemmas"
    assert lean == plans.residue_lean(cut, "p_residue") and lean.count("∧") == 3
    # at most four leaves: the leaves themselves, as before
    cut, lean, why = plans.residue_nodes(nodes, [by["B"], by["C1"], by["C2"]], "p_residue")
    assert [x["node"] for x in cut] == ["B", "C1", "C2"] and why is None
    # nothing above to take: refused, and the reason counts the leaves
    flat = [{**by["B"], "node": f"n{i}"} for i in range(5)]
    assert plans.residue_nodes(flat, flat, "r") == (flat, None, "5 open leaves, more than 4")
    # five steps each with two leaves open: the steps above are still too many
    wide = [x for i in range(5) for x in ({**by["A"], "node": f"S{i}"}, {**by["A1"], "node": f"S{i}a", "parentNode": f"S{i}"},
                                         {**by["A1"], "node": f"S{i}b", "parentNode": f"S{i}"})]
    cut, lean, why = plans.residue_nodes(wide, [x for x in wide if x["level"] == 2], "r")
    assert [x["node"] for x in cut] == [f"S{i}" for i in range(5)] and lean is None and why == "10 open leaves, more than 4"
    # a node that rests on an adopted step is that row's: never taken in its leaves' place
    held = [{**x, **({"uses": ["c2"]} if x["node"] == "A" else {})} for x in nodes]
    cut, _, why = plans.residue_nodes(held, [x for x in held if x["state"] == "open"], "r")
    assert "A" not in [x["node"] for x in cut] and "more than 4" in why


def test_the_driver_makes_the_residue_of_a_planned_node_and_sets_aside_what_was_open_below_it(monkeypatch):
    from agents import driver, formaliser
    T, t, bus, calls, _ = make_tree({})
    made = {}
    for x in deep_tree_nodes():
        n = t.new_node(level=x["level"], theorem=x["theorem"], lean=x["lean"],
                       title=x["title"], origin="answer", parent_node=made.get(x.get("parentNode")))
        n["state"] = x["state"]
        made[x["node"]] = n["node"]

    async def readback(llm, body):
        return "what is left"

    async def build(kernel, short, lean, v, log):
        return "ResV1", 1
    monkeypatch.setattr(formaliser, "readback", readback)
    monkeypatch.setattr(formaliser, "_build_challenge", build)
    ctx = {"bus": bus, "kernel": TreeKernel(), "log": lambda *a: None, "llm_for": lambda r: None}
    st = {"id": "st-p", "theorem": "p", "lean": "…"}
    assert asyncio.run(driver.make_residue(ctx, t, {"id": "cp", "ref": "c1", "short": "parent", "strokeIds": ["s"]}, st, stopped=False)) == "residue"
    stmt = next(e for e in bus.evs if e["type"] == "statement" and e.get("residue"))
    assert stmt["leaves"] == [made[k] for k in ("B", "A", "C1", "C2")], "in the order the tree has its open leaves"
    state = {k: t.nodes[v]["state"] for k, v in made.items()}
    assert state["A"] == "residue" and all(state[f"A{i}"] == "unused" for i in range(1, 6)) and state["A6"] == "closed"
    assert state["C"] == "planned" and state["C1"] == "residue" and state["C3"] == "closed"
    assert t.open_leaves() == [] and not [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"]


def test_step_7_a_question_s_answer_is_a_claim_of_its_own_and_only_an_answered_answer_is():
    from server.store import item_of
    reply = {"mode": "answer", "outcome": "answered", "restated": "Which $n$ make $n^2+1$ prime?", "short": "Exactly $n = 1, 2, 4$ below 5."}
    part = item_of(reply, "answer")
    assert part["kind"] == "claim" and part["text"] == "Which $n$ make $n^2+1$ prime? Answer: Exactly $n = 1, 2, 4$ below 5."
    assert item_of({**reply, "outcome": "unanswered"}, "answer") is None and item_of({**reply, "mode": "ideas"}, "answer") is None


@pytest.fixture
def app(tmp_path):
    from server.app import make_app
    return make_app(pages_root=tmp_path, recogniser={})


async def test_step_7_formalise_the_answer_writes_the_row_and_the_question_stays(aiohttp_client, app):
    client = await aiohttp_client(app)
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()

    async def send(ws, ev):
        await ws.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    assert (await send(agent, {"type": "text", "id": "t-q", "via": "chair-ask", "chairId": "ch-1", "author": "chair",
                               "source": "Which $n$ make $n^2+1$ prime?"}))["type"] == "ack"
    m0 = (await send(agent, {"type": "reply", "id": "rp-q", "claimId": "c-t-q", "author": "genius", "mode": "answer", "stage": "full",
                               "outcome": "answered", "restated": "Which n?", "short": "Exactly 1, 2, 4.", "steps": [], "further": [], "rounds": 1,
                               "objections": []}))
    assert m0["type"] == "ack", m0
    m = await send(page, {"type": "adopt", "id": "ad-1", "author": "author1", "claimId": "c-t-q", "replyId": "rp-q", "item": "answer"})
    assert m["type"] == "ack", m
    st = await (await client.get("/api/pages/t/1")).json()
    row = next(c for c in st["claims"] if c.get("answerOf") == "c-t-q")
    assert row["kind"] == "claim" and row["prose"] == "Which n? Answer: Exactly 1, 2, 4." and row["item"] == "answer"
    assert next(c for c in st["claims"] if c["id"] == "c-t-q")["kind"] == "question"
    await page.close(); await agent.close()


def test_a_two_line_docstring_before_a_definition_is_read_with_it():
    # else a Formalise fails on "your Lean declares nothing by name"
    text = "/-- A painting of a table:\na set of cells. -/\ndef painting (a p b : ℕ) : Prop := True\n"
    assert page_lean.declared(text) == ["painting"] and definitions.definition_gate(text, "painting") is None


def test_a_hidden_step_s_gate_reads_the_lean_without_its_comments():
    from agents import tree as T
    # no hidden step is refused for a "sorry" in a comment or `:= sorry` without `by`
    assert T.gate("/-- the step, sorry-free in words -/\ntheorem p_s2 (a : ℕ) : a = a := by sorry", "p_s2") is None
    assert T.gate("theorem p_s2 (a : ℕ) : a = a := sorry -- the step", "p_s2") is None
    assert T.gate("theorem p_s2 : True := by\n  sorry\n  sorry", "p_s2") is not None


def test_a_hidden_step_that_restates_the_row_is_refused(monkeypatch):
    from agents import driver
    _, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    same = FakeLLM([{"tag": "formaliser.tree", "match": "", "reply": json.dumps({"steps": [
        {"item": "s1", "lean": "theorem claim_parent_s1 (p : ℕ) : p ∣ p ^ 3 := by sorry"}]})}], Ledger())
    ctx["llm_for"] = lambda role: same
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    got = asyncio.run(driver.state_hidden(ctx, parent, statement, parent["record"]["answers"][0], [{"item": "s1", "kind": "claim"}],
                                          [], [], {}, []))
    assert got["s1"][0] is None and "the claim itself" in got["s1"][1]


def test_a_node_s_closed_search_is_an_event_the_server_takes_and_a_row_s_is_not():
    # a closed node's record refused ("search status must be one of …") would end the node's job without a word
    from server.store import validate
    ev = {"type": "search", "id": "se-1", "claimId": "c", "statementId": "st-n", "status": "closed", "turn": 5, "maxTurns": 10,
          "board": "t", "page": "1", "author": "formaliser", "t0": 1}
    assert validate({**ev, "node": "nd-1"}) is None
    assert validate(ev) is not None


def test_a_node_whose_job_fails_is_open_with_a_warning_sign_and_the_others_go_on():
    T, t, bus, calls, _ = make_tree({"p_s2": {"search": True}})

    async def broken(tr, node):
        if node["theorem"] == "p_s1":
            raise RuntimeError("server refused search")
        return {"status": "closed", "solution": "theorem p_s2 : True := trivial"}
    t.search = broken
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer")
    b = t.new_node(level=1, theorem="p_s2", lean="theorem p_s2 : True := by\n  sorry", title="b", origin="answer")
    assert run_nodes(t, [a, b]) == ["open", "closed"]
    view = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]
    assert view[0]["fault"]["text"] == "RuntimeError: server refused search" and "fault" not in view[1]


def test_a_tree_a_restart_cut_off_goes_on_from_where_it_stood(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "formaliser", **kw}
    leaf = page_lean.page_file([], "theorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by\n  sorry")
    bus.evs += [ev(20, type="search", id="se-c", claimId="cp", statementId="stp", status="conditional", turn=2, maxTurns=40,
                   assumes=["nd-1"], solution=page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s1 p")),
                ev(21, type="subgoal", id="sg-1", claimId="cp", node="nd-1", level=1, origin="answer", item="s1", replyId="rp1",
                   theorem="claim_parent_s1", lean=leaf, statementId="stp", state="searching")]
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, st["claims"], cands=[], stubs=[], run_parent=None, resume=True))
    assert isinstance(got, dict) and got["accepted"]                  # nd-1 searched again, closed, the row assembled
    nodes = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]
    again = next(n for n in nodes if n["node"] == "nd-1")
    assert again["state"] == "closed" and len([n for n in nodes if n.get("item") == "s1"]) == 1   # the same node, not a new one
    assert not any(e["type"] == "reply" and e.get("mode") == "plan" for e in bus.evs)   # nothing planned again


def test_a_notion_two_steps_share_is_made_noncomputable_and_declared_once_in_the_assembly():
    from agents import tree as T
    from agents import lean_read, lean_shape
    src = "def p_h (n : ℕ) : ℕ := n\ntheorem p_s1 : True := by sorry"
    assert lean_shape.noncomputable(src, lean_read.cached(src)).startswith("noncomputable def p_h")
    a = page_lean.page_file([], "noncomputable def p_h (n : ℕ) : ℕ := n\n\ntheorem p_s1 : p_h 1 = 1 := rfl")
    b = page_lean.page_file([], "noncomputable def p_h (n : ℕ) : ℕ := n\n\ntheorem p_s2 : p_h 2 = 2 := rfl")
    top = page_lean.page_file([], "theorem p : True := trivial")
    read_as_parts((a, "p_s1", ""), (b, "p_s2", ""), (top, "p", ""))
    whole = assemble.assemble([a, b], top)
    assert whole.count("def p_h") == 1 and "theorem p_s1" in whole and "theorem p_s2" in whole


def test_an_attack_s_evidence_text_fits_the_server_s_limit_however_long_the_witness():
    # "evidence needs a text of at most 160 characters" must not end a node's attack
    from agents.views import marked
    text = (f"the Critic's counterexample {marked('p = 7, a = 3, b = 2, ' * 20, 70)}: confirmed by a second program")[:160]
    assert len(text) <= 160 and text.endswith("by a second program")


def test_a_stopped_search_whose_planner_finds_no_plan_says_why_on_the_row(monkeypatch):
    # a row Mathlib lacks the means for (Wolstenholme's congruence) must not read "search stopped" and the driver
    # "planned"
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))

    def callbacks(ctx_, parent, statement, reply):
        async def plan(t, node):
            return {"why": "Mathlib has no Wolstenholme theorem"}

        async def nothing(*a):
            return None
        return {"attack": nothing, "search": nothing, "plan": plan, "restate": nothing, "recheck": nothing}
    monkeypatch.setattr(driver, "tree_callbacks", callbacks)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    parent = {**parent, "record": {**parent["record"], "plan": None}}
    got = asyncio.run(driver.work_tree(ctx, parent, next(e for e in bus.evs if e["id"] == "stp"), parent, page["claims"],
                                       cands=[], stubs=[], run_parent=None))
    assert got is None
    note = [e for e in bus.evs if e["type"] == "progress"][-1]
    assert note["text"] == "no plan: Mathlib has no Wolstenholme theorem" and note["done"]


def test_a_node_whose_planner_says_it_is_false_as_stated_is_stated_again_once():
    # a level-2 lemma without `0 < p`, false at p = 0, must not end open as "no plan"
    T, t, bus, calls, _ = make_tree({})
    restated = {"n": 0}

    async def plan(tr, node):
        return {"why": "false as signed at p = 0; holds only under 0 < p"} if not node.get("restated") else {"lemmas": [], "why": "still none"}

    async def restate(tr, node, why, planner=False):
        restated["n"] += 1
        return node["lean"].replace("(p : ℕ)", "(p : ℕ) (hp : 0 < p)")

    async def search(tr, node):
        return {"status": "closed", "solution": "…"} if node.get("restated") else {"status": "stopped"}
    t.plan, t.restate, t.search = plan, restate, search
    n = t.new_node(level=2, theorem="p_x", lean="theorem p_x (p : ℕ) : 0 < p ^ 0 := by\n  sorry", title="x", origin="planner")
    assert run_nodes(t, [n]) == ["closed"] and restated["n"] == 1 and "(hp : 0 < p)" in n["lean"]


def _restated_once(new_hash):
    """A planned node with the planner's type hash, said false once, stated again by a restate callback that hands back
    `new_hash` as Lean read the new statement (or none), then closed; its recorded node."""
    T, t, bus, calls, _ = make_tree({})

    async def plan(tr, node):
        return {"why": "false as signed at p = 0"} if not node.get("restated") else {"lemmas": [], "why": "still none"}

    async def restate(tr, node, why, planner=False):
        if new_hash:
            node["_restatedHash"] = new_hash
        return node["lean"].replace("(p : ℕ)", "(p : ℕ) (hp : 0 < p)")

    async def search(tr, node):
        return {"status": "closed", "solution": "…"} if node.get("restated") else {"status": "stopped"}
    t.plan, t.restate, t.search = plan, restate, search
    n = t.new_node(level=2, theorem="p_x", lean="theorem p_x (p : ℕ) : 0 < p ^ 0 := by\n  sorry", title="x", origin="planner")
    n["typeHash"] = "v4.35.0:111"
    assert run_nodes(t, [n]) == ["closed"]
    return T.latest(bus.evs, "cp")[n["node"]]


def test_a_node_stated_again_takes_its_new_statement_s_type_hash():
    # R-178: a step stated again that kept the planner's hash of its old statement made the assembly of a fully proved
    # tree refuse it for "its type hash changed"
    rec = _restated_once("v4.35.0:222")
    assert rec["restated"] and "(hp : 0 < p)" in rec["lean"] and rec["typeHash"] == "v4.35.0:222"


def test_a_node_stated_again_without_a_hash_from_lean_keeps_no_stale_one():
    rec = _restated_once(None)
    assert rec["restated"] and "typeHash" not in rec, "the old statement's hash would refuse the new one at assembly"


def test_an_assembly_s_steps_carry_their_hashes_and_a_stale_restated_one_is_left_out():
    # a step stated again may have kept its old statement's hash in the record; the glue replay compares the steps' hashes
    # as the driver's assembly does, except where the record shows the stale one
    from agents.glue_corpus import step_hashes
    sg = lambda node, th, h, **kw: {"type": "subgoal", "claimId": "c1", "node": node, "theorem": th, "typeHash": h, **kw}
    evs = [sg("a", "s1", "v:1"), sg("b", "s2", "v:2"), sg("c", "s3", "v:3"),
           sg("b", "s2", "v:2", restated=True, state="closed"),          # restated, the old hash kept: stale
           sg("c", "s3", "v:33", restated=True, state="closed")]         # restated with its own hash
    assert step_hashes(evs, "c1", ["a", "b", "c"]) == ({"s1": "v:1", "s3": "v:33"}, 1)


# ---- the adopted steps in the tree (else a planner states an adopted row again as a lemma of its own) ----

C4 = ("import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem claim_binom_congruence_mod_p3_s8 (p : ℕ) (h1 : Nat.Prime p ∧ 5 ≤ p) :\n"
      "    (p^3 : ℕ) ∣ Nat.choose (2*p) p - 2 := by\n  sorry\n\nend Page\n")
COPY = ("import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem claim_binom_congruence_mod_p3_wolstenholme (p : ℕ) (hp : Nat.Prime p) "
        "(hp5 : 5 < p) :\n    (p ^ 3 : ℕ) ∣ Nat.choose (2 * p) p - 2 := by\n  sorry\n\nend Page\n")
C4_STUB = {"claimId": "c-c4", "ref": "c4", "theorem": "claim_binom_congruence_mod_p3_s8", "lean": C4}


def test_the_planner_is_told_the_adopted_steps_compiles_above_them_and_may_rest_on_them_alone():
    from agents import planner
    stmt = {"theorem": "claim_binom_congruence_mod_p3",
            "lean": "import Mathlib\n\nnamespace Page\n\ntheorem claim_binom_congruence_mod_p3 (p a b : ℕ) (hp : Nat.Prime p) (h5 : 5 < p) :\n"
                    "    p ^ 3 ∣ Nat.choose (p * a) (p * b) - Nat.choose a b := by\n  sorry\n\nend Page\n"}
    reply = json.dumps({"lemmas": [], "proof": "have := claim_binom_congruence_mod_p3_s8 p ⟨hp, by omega⟩\n  sorry"})
    llm = FakeLLM([{"tag": "planner", "match": "", "reply": reply}], Ledger())
    k = TreeKernel()
    files = []
    k.compile = (lambda orig: (lambda source, names=None, **kw: (files.append("\n".join([source, *(kw.get("modules") or {}).values()])),
                                                                 orig(source, names, **kw))[1]))(k.compile)
    out = asyncio.run(planner.plan(llm, k, stmt, tools=[], context="The proof search stopped.", log=lambda *_: None, stubs=[C4_STUB]))
    told = llm.calls[0]["last"]
    assert "never state one of them again as a lemma" in told and "claim_binom_congruence_mod_p3_s8 (p : ℕ)" in told
    assert out["lemmas"] == [] and out["uses"] == ["c-c4"]
    assert "theorem claim_binom_congruence_mod_p3_s8" in files[0], "the skeleton compiled with the adopted step, imported"
    # without the adopted steps a skeleton without lemmas is refused, as before
    assert planner.gates(stmt, [], planner.skeleton(stmt, [], "exact foo")[0]) == "the skeleton has no lemmas"


def test_a_plan_that_rests_on_an_adopted_step_waits_for_it_is_no_residue_leaf_and_is_assembled_with_its_proof():
    from agents import tree as T
    _, t, bus, calls, _ = make_tree({})
    t.conditions = [{"claimId": "c-rp1-s2", "ref": "c2", "theorem": "claim_parent_s2", "lean": "theorem claim_parent_s2 : True := by\n  sorry"}]

    async def plan(tr, node):
        return {"lemmas": [], "uses": ["c-rp1-s2"], "main": page_lean.page_file([], f"theorem {node['theorem']} : True := by\n  exact claim_parent_s2")}

    async def search_(tr, node):
        return {"status": "stopped"}
    t.plan, t.search = plan, search_
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="planner")
    assert run_nodes(t, [n]) == ["waiting"]
    assert n["state"] == "planned" and n["uses"] == ["c-rp1-s2"] and "rests on c2" in n["why"]
    assert t.open_leaves() == [], "its step is a row already: nothing of it goes into a residue"
    nodes = T.latest(bus.evs, "cp")
    assert not T.node_ready(n["node"], nodes, set()) and T.node_ready(n["node"], nodes, {"c-rp1-s2"})
    s2 = page_lean.page_file([], "theorem claim_parent_s2 : True := trivial")
    read_as_parts((s2, "claim_parent_s2", ""))             # the adopted step's proof, as the row's assembly reads it
    whole = T.solution(n["node"], nodes, {"c-rp1-s2": s2})
    assert "theorem claim_parent_s2 : True := trivial" in whole and "exact claim_parent_s2" in whole


def test_the_row_s_own_planner_may_rest_on_an_adopted_step_and_its_conditional_proof_assumes_it(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page())

    def callbacks(ctx_, parent, statement, reply):
        async def plan(t, node):
            assert [c["claimId"] for c in t.conditions] == ["c-rp1-s2"]
            return {"lemmas": [], "uses": ["c-rp1-s2"], "main": "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  sorry"}

        async def nothing(*a):
            return None
        return {"attack": nothing, "search": nothing, "plan": plan, "restate": nothing, "recheck": nothing}
    monkeypatch.setattr(driver, "tree_callbacks", callbacks)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    parent = {**parent, "record": {**parent["record"], "plan": {**parent["record"]["plan"], "hidden": []}}}
    stubs = [{"claimId": "c-rp1-s2", "ref": "c2", "theorem": "claim_parent_s2", "lean": next(e for e in bus.evs if e["id"] == "st2")["lean"]}]

    async def run_parent(use):
        return None                             # the row's own search stopped
    asyncio.run(driver.work_tree(ctx, parent, next(e for e in bus.evs if e["id"] == "stp"), parent, page["claims"],
                                 cands=[], stubs=stubs, run_parent=run_parent))
    cond = [e for e in bus.evs if e["type"] == "search" and e.get("status") == "conditional"][-1]
    assert cond["assumes"] == ["c-rp1-s2"] and cond["tree"]


def test_a_node_that_says_what_an_adopted_step_says_is_found_by_its_names_and_bridged_both_ways():
    from agents import tree as T
    node = {"node": "nd-w", "theorem": "claim_binom_congruence_mod_p3_wolstenholme", "lean": COPY}
    other = {**C4_STUB, "claimId": "c-x", "theorem": "claim_x", "lean": "theorem claim_x (n : ℕ) : n + 0 = n := by\n  sorry"}
    assert {"Nat.Prime", "Nat.choose", "∣", "5", "3"} <= T.statement_words(COPY, node["theorem"]) and "p" not in T.statement_words(COPY, node["theorem"])
    assert [s["ref"] for s in T.likely_same(node, [other, C4_STUB])] == ["c4"]
    fwd = T.bridge_file(COPY, node["theorem"], C4_STUB["theorem"])
    assert "apply claim_binom_congruence_mod_p3_s8 <;>" in fwd and "sorry" not in fwd and fwd.rstrip().endswith("end Page")
    assert "(hp5 : 5 < p)" in fwd, "the node's own header, frozen"


def test_a_linked_node_is_ready_once_its_step_is_proved_and_a_closed_one_gives_the_step_its_proof():
    from agents import tree as T
    _, t, bus, calls, _ = make_tree({"p_s1": {"search": True}})
    t.conditions = [{"claimId": "c-rp1-s2", "ref": "c2", "theorem": "claim_parent_s2", "lean": "theorem claim_parent_s2 : True := by\n  sorry"}]
    given = []

    async def link(tr, node):
        return {"sameAs": "c-rp1-s2", "gives": "c-rp1-s2", "ref": "c2",
                "bridge": page_lean.page_file([], f"theorem {node['theorem']} : True := by\n  exact claim_parent_s2")}

    async def on_closed(tr, node):
        given.append((node["theorem"], node["gives"]))
    t.link, t.on_closed = link, on_closed
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="planner")
    b = t.new_node(level=1, theorem="p_s3", lean="theorem p_s3 : True := by\n  sorry", title="b", origin="planner")
    assert run_nodes(t, [a, b]) == ["closed", "open"]
    assert given == [("p_s1", "c-rp1-s2")]
    view = {n["theorem"]: n for n in fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]}
    assert view["p_s3"]["sameAs"] == "c-rp1-s2" and view["p_s3"]["sameRef"] == "c2" and "bridge" not in view["p_s3"]
    assert t.open_leaves() == []
    nodes = T.latest(bus.evs, "cp")
    assert T.node_ready(b["node"], nodes, {"c-rp1-s2"}) and not T.node_ready(b["node"], nodes, set())
    s2 = page_lean.page_file([], "theorem claim_parent_s2 : True := trivial")
    read_as_parts((s2, "claim_parent_s2", ""))             # the adopted step's proof, as the row's assembly reads it
    # the bridge the tree stored on the node was read by Lean when it was stored (`Tree.put`): joined as Parts
    whole = T.solution(b["node"], nodes, {"c-rp1-s2": s2})
    assert "exact claim_parent_s2" in whole and "theorem claim_parent_s2 : True := trivial" in whole


def test_the_driver_compares_by_the_kernel_and_certifies_the_adopted_row_from_a_closed_node(monkeypatch, tmp_path):
    from agents import driver, tree as T
    from tests.conftest import recorded_outlines
    _, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page())
    monkeypatch.undo()                          # the real callbacks
    recorded_outlines(monkeypatch, tmp_path)    # and Lean's outlines, recorded
    ctx.update(ledger=Ledger(), budgets={"formal": {"max_concurrent": 4}, "session": {"certify_later": False}})
    written = []

    async def breakdown(bus_, llm, claim, statement, cert, log=print):
        written.append(claim["id"])
        return {}
    monkeypatch.setattr(driver.critic, "breakdown", breakdown)
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    cbs = driver.tree_callbacks(ctx, parent, statement, None)
    t = T.Tree(ctx, parent, statement, reply=None, slots=asyncio.Semaphore(2), attack=None, search=None, plan=None, restate=None,
               recheck=None)
    t.conditions = [{"claimId": "c-rp1-s2", "ref": "c2", "theorem": "claim_parent_s2", "lean": next(e for e in bus.evs if e["id"] == "st2")["lean"]}]
    node = {"node": "nd-1", "theorem": "claim_parent_lemma", "lean": page_lean.page_file([], "theorem claim_parent_lemma (q : ℕ) : q ∣ q ^ 2 := by\n  sorry")}
    got = asyncio.run(cbs["link"](t, node))
    assert got["sameAs"] == got["gives"] == "c-rp1-s2" and "apply claim_parent_s2" in got["bridge"]
    t.solutions["nd-1"] = node["lean"].replace("sorry", "exact dvd_pow_self q two_ne_zero")
    asyncio.run(cbs["on_closed"](t, {**node, "gives": "c-rp1-s2"}))
    cert = [e for e in bus.evs if e["type"] == "certificate"][-1]
    assert cert["claimId"] == "c-rp1-s2" and cert["accepted"] and {k: cert["fromTree"][k] for k in ("claimId", "node")} == {"claimId": "cp", "node": "nd-1"}
    assert cert["fromTree"]["title"], "the row's detail names the step the proof came from"
    assert "apply claim_parent_lemma" in cert["solution"] and "exact dvd_pow_self" in cert["solution"] and written == ["c-rp1-s2"]


def test_the_stating_call_offers_lean_try(monkeypatch):
    # hidden steps that never compile ("failed to synthesize instance") get Lean to try, not the error told twice
    from agents.prompts import TREE_STATE
    driver, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    llm = ctx["llm_for"]("formaliser")
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    got = asyncio.run(driver.state_hidden(ctx, parent, statement, parent["record"]["answers"][0], [{"item": "s1", "kind": "claim"}],
                                          [], [], {}, []))
    assert got["s1"][0] is not None
    assert "lean_try" in llm.calls[0]["tools"] and "lean.try" in TREE_STATE


def test_a_step_formalised_alone_after_its_parent_says_so_while_it_runs_and_when_it_ends(monkeypatch):
    # c6's own Formalise, tapped after c5 was signed, must not read "formalised with the plan of c5" while it runs
    from agents import driver
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "w", **kw}
    bus = TreeBus(small_page() + [
        ev(10, type="statement", id="stp", claimId="cp", author="formaliser", name="CParentV1", theorem="claim_parent", version=1,
           lean=page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  sorry"), readback="…"),
        ev(11, type="signature", id="sgp", claimId="cp", statementId="stp", signer="w")])

    async def chain(bus_, llm, kernel, cur, todo, claims, **kw):
        await kw["progress"]("reading the Lean back")
        return {}

    async def first(*a, **kw):
        return False
    monkeypatch.setattr(driver.formaliser, "formalise_chain", chain)
    monkeypatch.setattr(driver, "formalise_first", first)
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: None, "kernel": None, "ledger": None, "oracles": {}, "budgets": {}}
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    asyncio.run(driver.work_plan(ctx, parent, reply_id="rp1", only="c-rp1-s2"))
    notes = [(e["text"], e["done"]) for e in bus.evs if e["type"] == "progress" and e["claimId"] == "c-rp1-s2"]
    assert notes == [("formalising, shown c1's statement", False), ("reading the Lean back", False), ("stated", True)]
    assert not [e for e in bus.evs if e["type"] == "progress" and e["claimId"] == "cp"], "nothing in the parent's detail"


def test_a_node_is_read_back_when_stated_and_again_when_stated_again_and_a_failed_read_back_stops_nothing():
    # the tree shows a node's read-back, not its Lean alone; the read-back is made as it is stated
    _, t, bus, calls, _ = make_tree({"p_s1": {"attack": ["p = 0"], "search": True}, "p_s2": {"search": True}})
    asked = []

    async def readback(tr, node):
        asked.append((node["theorem"], node.get("restated", False)))
        if node["theorem"] == "p_s2":
            raise RuntimeError("model down")
        return f"For every $p$: {node['theorem']}" + (" (again)" if node.get("restated") else "")
    t.readback = readback
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    b = t.new_node(level=1, theorem="p_s2", lean="theorem p_s2 : True := by\n  sorry", title="b", origin="answer", item="s2")
    assert run_nodes(t, [a, b]) == ["closed", "closed"]
    assert asked == [("p_s1", False), ("p_s2", False), ("p_s1", True)]
    view = {n["theorem"]: n for n in fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]}
    assert view["p_s1"]["readback"] == "For every $p$: p_s1 (again)" and "readback" not in view["p_s2"]


def test_the_driver_reads_a_node_back_from_its_lean_with_the_page_s_definitions(monkeypatch, tmp_path):
    from tests.conftest import recorded_outlines
    from agents import driver
    _, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page())
    monkeypatch.undo()
    recorded_outlines(monkeypatch, tmp_path)    # and Lean's outlines, recorded
    rb = FakeLLM([{"tag": "readback", "match": "", "reply": "For every natural number $q$, $q \\mid q^2$."}], Ledger())
    ctx.update(ledger=Ledger(), budgets={"formal": {"max_concurrent": 4}, "session": {"certify_later": False}}, llm_for=lambda role: rb)
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    cbs = driver.tree_callbacks(ctx, parent, next(e for e in bus.evs if e["id"] == "stp"), None)
    node = {"node": "nd-1", "theorem": "claim_parent_lemma", "lean": page_lean.page_file([], "theorem claim_parent_lemma (q : ℕ) : q ∣ q ^ 2 := by\n  sorry")}
    assert asyncio.run(cbs["readback"](None, node)).startswith("For every natural number")
    assert "theorem claim_parent_lemma (q : ℕ) : q ∣ q ^ 2" in rb.calls[0]["last"]


# ---- how a tree ends, said on the row; a warning only where a failure left work undone ----

TESTING3 = Path(__file__).parent / "fixtures" / "pages" / "testing-3-trees.jsonl.gz"


def page_testing3() -> list[dict]:
    """A recorded page, without its output, told, progress, evidence, lookup and timing
    events and the nodes' own searches and replies: c5's tree ended with 54 leaves open, c6's left one, now c7."""
    with gzip.open(TESTING3, "rt") as f:
        return parse_log(f.read())                 # the log's events, without its format line


def test_testing3_c5_says_its_tree_ended_open_c6_that_it_waits_on_c7_and_c7_that_it_finishes_c6():
    rows = {c["ref"]: c for c in fold(page_testing3())["claims"] if c.get("ref") in ("c5", "c6", "c7")}
    assert rows["c5"]["smallPrint"] == ("tree ended open: 54 of 173 hidden steps open, no residue (54 open leaves, more than 4)"
                                        " · the Genius was asked for new ideas: answer 3 in the row's detail")
    assert rows["c6"]["marks"] == ["known"] and rows["c6"]["smallPrint"].endswith(
        "· its proof: proved from its tree on condition of c7 (1 step left) · prove c7 to finish it")
    assert rows["c7"]["smallPrint"].startswith("residue of c6 · proving it proves c6 · ")
    # c5's warning is the hidden step our own code failed on, not the first slow reply the job retried
    f = rows["c5"]["record"]["fault"]
    assert f["text"] == "2 of 173 hidden steps not done" and "ValueError: statement has no `theorem … := by`" in f["error"]
    assert f["how"].startswith("tap “prove” again") and f["errorTs"] < 1792741331151
    assert rows["c6"]["record"]["fault"] is None and rows["c7"]["record"]["fault"] is None
    # the new answer says why it was asked, and what was left open
    asked = rows["c5"]["record"]["answers"][2]["asked"]
    assert asked["why"].startswith("the residue would be too big (54 open leaves")


def test_a_theorem_whose_name_ends_in_a_prime_is_found_by_its_header():
    from agents import search
    lean = "theorem claim_x_corr' (a : ℕ) : a = a := by\n  sorry\n"
    assert search.frozen_header(lean, "claim_x_corr'").endswith(":= by")
    with pytest.raises(ValueError):
        search.frozen_header("theorem claim_x_corr'' (a : ℕ) : a = a := by\n  sorry\n", "claim_x_corr'")
    fixed, changed = asyncio.run(search.restore_header(None, "theorem claim_x_corr' (a : ℕ) : a = 0 := by\n  rfl\n", lean, "claim_x_corr'"))
    assert changed and "a = a := by\n  rfl" in fixed


def test_a_planner_whose_model_did_not_answer_leaves_its_node_open_to_run_again_and_never_restates_it():
    T, t, bus, calls, _ = make_tree({})

    async def plan(tr, node):
        return {"failed": "the model did not answer: too slow: 82.2 tokens a second, 3 times", "cls": "service"}
    t.plan = plan
    n = t.new_node(level=2, theorem="p_x", lean="theorem p_x : True := by\n  sorry", title="x", origin="planner")
    assert run_nodes(t, [n]) == ["open"] and ("restate", "p_x") not in calls
    assert n["fault"]["cls"] == "service" and n["fault"]["how"].startswith("tap “prove” again") and not n.get("skipped")
    assert T.unfinished(n), "Prove runs it again"
    row = fold(bus.evs)["claims"][0]
    assert row["record"]["fault"]["text"] == "1 of 1 hidden step not done" and "too slow" in row["record"]["fault"]["error"]


def test_a_planner_whose_lemmas_did_not_compile_leaves_its_node_open_with_a_fault_and_never_restates_it():
    """A step whose attempts failed in the stubs is left open with a fault, never stated again."""
    for cls, text, how in (("workspace", "the stubs above the planner's lemmas did not compile: line 0: in the stubs of the earlier "
                            "steps (not your text): Unknown identifier `claim_S0`", "tap “prove” again"),
                           ("planner", "no skeleton of the planner's compiled: line 12: unsolved goals", "tap “prove” again: the planner")):
        T, t, bus, calls, _ = make_tree({})

        async def plan(tr, node, cls=cls, text=text):
            return {"failed": text, "cls": cls}
        t.plan = plan
        n = t.new_node(level=2, theorem="p_x", lean="theorem p_x : True := by\n  sorry", title="x", origin="planner")
        assert run_nodes(t, [n]) == ["open"] and ("restate", "p_x") not in calls and n.get("state") != "restating"
        assert n["fault"]["cls"] == cls and n["fault"]["how"].startswith(how) and T.unfinished(n), n["fault"]


def test_the_same_failure_of_our_own_code_twice_skips_the_node_and_says_why_a_tap_cannot_help():
    T, t, bus, calls, _ = make_tree({})

    async def broken(tr, node):
        raise ValueError("statement has no `theorem … := by`")
    t.search = broken
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    assert run_nodes(t, [n]) == ["open"]
    assert n["fault"]["cls"] == "workspace" and n["fault"]["how"] and T.unfinished(n)
    again = t.resumed_node({**n, "state": "open"})
    assert run_nodes(t, [again]) == ["open"]
    assert again["skipped"] and "bug in the workspace" in again["fault"]["whyNot"] and not T.unfinished(again)
    f = fold(bus.evs)["claims"][0]["record"]["fault"]
    assert f["whyNot"] and not f.get("how")


def test_a_tree_resumed_keeps_a_plan_and_runs_only_its_lemma_a_failure_left_open():
    T, t, bus, calls, _ = make_tree({"p_s1_b": {"search": True}})
    top = {"node": "nd-1", "level": 1, "theorem": "p_s1", "lean": "theorem p_s1 : True := by\n  sorry", "origin": "answer", "item": "s1",
           "state": "planned", "main": page_lean.page_file([], "theorem p_s1 : True := by\n  have := p_s1_b\n  exact p_s1_a"),
           "statementId": "st-p"}
    a = {"node": "nd-2", "parentNode": "nd-1", "level": 2, "theorem": "p_s1_a", "lean": "theorem p_s1_a : True := by\n  sorry",
         "origin": "planner", "state": "closed", "statementId": "st-p"}
    b = {"node": "nd-3", "parentNode": "nd-1", "level": 2, "theorem": "p_s1_b", "lean": "theorem p_s1_b : True := by\n  sorry",
         "origin": "planner", "state": "open", "why": "the model did not answer: too slow: 82.2 tokens a second, 3 times", "statementId": "st-p",
         "fault": {"cls": "service", "text": "the model did not answer: too slow: 82.2 tokens a second, 3 times"}}
    latest = {e["node"]: e for e in (top, a, b)}
    sol_a = page_lean.page_file([], "theorem p_s1_a : True := trivial")
    read_as_parts((top["main"], "p_s1", ""), (sol_a, "p_s1_a", ""))     # as the tree had them read when they were recorded
    n = t.rebuilt(top, latest, {"nd-2": sol_a})
    assert n is not None and [k["node"] for k in n["_kids"]] == ["nd-2", "nd-3"]
    assert run_nodes(t, [n]) == ["closed"]
    assert ("search", "p_s1_b") in calls and ("search", "p_s1_a") not in calls and ("search", "p_s1") not in calls
    assert t.rebuilt({**top, "state": "planned"}, {"nd-1": top, "nd-2": a}, {"nd-2": "…"}) is None, "nothing under it to run"


def test_a_job_that_did_what_it_was_asked_counts_its_retried_faults_and_one_that_did_not_says_how_to_recover():
    from agents import driver
    first = {"where": "verifier critic.attack (qwen/x)", "text": "HTTP 502 after 3.0 s: Provider returned error", "ts": 111, "cls": "service"}
    (ok,) = driver.closing_notes("c-1", "formal", "proved", "verifier …: HTTP 502", None, None, first, 15, "prove")
    assert "error" not in ok and ok["retried"] == 15
    (bad,) = driver.closing_notes("c-1", "formal", "search stopped", "verifier …: HTTP 502", None, None, first, 1, "prove")
    assert bad["error"] and bad["errorTs"] == 111 and bad["how"].startswith("tap “prove” again")
    (gen,) = driver.closing_notes("c-1", "genius", "unanswered, 2 rounds", "genius …: HTTP 402", None, None,
                                  {**first, "text": "HTTP 402: the daily limit"}, 1, "ideas")
    assert "spending limit" in gen["how"] and "“ideas”" in gen["how"]
    assert driver.closing_notes("c-1", "critic", "cancelled", "x", None, None, first, 1, "attack")[0].get("error") is None


def test_the_tree_s_outcome_while_it_runs_and_when_it_waits_for_an_adopted_step():
    from server import plans
    row = {"id": "cp", "signedStatementId": "st", "marks": ["open"],
           "record": {"tree": {"nodes": [{"node": "a", "state": "closed", "statementId": "st"}, {"node": "b", "state": "searching", "statementId": "st"}]}}}
    assert plans.tree_outcome(row, [row], []) == "tree: 1 of 2 hidden steps closed, 1 at work"
    c4 = {"id": "c4", "ref": "c4", "marks": ["open"]}
    row["record"] = {"tree": {"nodes": [{"node": "a", "state": "closed", "statementId": "st"},
                                        {"node": "b", "state": "planned", "uses": ["c4"], "statementId": "st"}]},
                     "plan": {"conditions": [{"claimId": "c4"}]}}
    assert plans.tree_outcome(row, [row, c4], []) == "tree closed · waiting for c4 to be proved"


def test_a_closed_planned_node_is_put_together_again_from_its_lemmas():
    # a step's file stored when it closed may lack its lemma `_const`; the row's assembly would fail on it
    from agents import tree
    lemma = lambda n: f"import Mathlib\n\nnamespace Page\n\ntheorem {n} : True := trivial\n\nend Page\n"
    nodes = {"p": {"node": "p", "state": "closed", "main": "import Mathlib\n\nnamespace Page\n\ntheorem t : True := t_a\n\nend Page\n",
                   "solution": "stale"},
             "a": {"node": "a", "parentNode": "p", "state": "closed", "solution": lemma("t_a")},
             "b": {"node": "b", "parentNode": "p", "state": "superseded", "solution": lemma("t_b")}}
    read_as_parts((nodes["p"]["main"], "t", ""), (lemma("t_a"), "t_a", ""))   # read by Lean before the row's assembly joins them
    whole = tree.solution("p", nodes, {})
    assert "theorem t_a" in whole and "theorem t :" in whole and "t_b" not in whole
    assert tree.solution("a", nodes, {}) == lemma("t_a")


def test_steps_the_rows_proof_does_not_use_are_stopped_and_shown_not_needed():
    # steps the row's proof does not use need not run to their end
    from server import plans
    T, t, bus, calls, _ = make_tree({"p_s1": {"search": True}})
    used = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="used", origin="answer", item="s1")
    slow = t.new_node(level=1, theorem="p_s2", lean="theorem p_s2 : True := by\n  sorry", title="slow", origin="answer", item="s2")
    lemma = t.new_node(level=2, theorem="p_s2_a", lean="theorem p_s2_a : True := by\n  sorry", title="its lemma", origin="planner",
                       parent_node=slow["node"])
    lemma["state"] = "searching"
    plain = t.search
    never = asyncio.Event()

    async def search_(t_, node):
        if node["theorem"] == "p_s2":
            await never.wait()
        return await plain(t_, node)
    t.search = search_

    async def go():
        t.start(used)
        t.start(slow)
        await asyncio.sleep(0.05)
        aside = await t.set_aside([used["node"]])
        await asyncio.gather(*t.tasks, return_exceptions=True)
        return aside
    aside = asyncio.run(go())
    assert {n["theorem"] for n in aside} == {"p_s2", "p_s2_a"} and slow["state"] == lemma["state"] == "unused"
    assert used["state"] == "closed" and t.open_leaves() == []
    view = fold(bus.evs)["claims"][0]
    nodes = view["record"]["tree"]["nodes"]
    assert not any(plans.unfinished(n) for n in nodes) and plans.view_leaves(nodes) == []
    assert plans.tree_outcome({**view, "signedStatementId": "st-p"}, [view], []) == "tree closed: 1 of 1 hidden step · 1 not needed"


def test_a_step_set_aside_as_unused_is_not_stated_or_run_again_at_the_next_prove(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "formaliser", **kw}
    leaf = page_lean.page_file([], "theorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by\n  sorry")
    bus.evs += [ev(20, type="search", id="se-c", claimId="cp", statementId="stp", status="conditional", turn=2, maxTurns=40,
                   assumes=[], solution=page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact dvd_pow_self p (by norm_num)")),
                ev(21, type="subgoal", id="sg-1", claimId="cp", node="nd-1", level=1, origin="answer", item="s1", replyId="rp1",
                   theorem="claim_parent_s1", lean=leaf, statementId="stp", state="unused", why="the row's proof does not use it")]
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, st["claims"], cands=[], stubs=[], run_parent=None, resume=True))
    assert isinstance(got, dict) and got["accepted"]
    assert not any(e["type"] == "subgoal" and e["seq"] != 21 for e in bus.evs if "seq" in e and e["seq"] > 21)
    assert [n["state"] for n in fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]] == ["unused"]


def test_a_refuted_step_is_stated_again_with_the_plan_s_shared_notions_named_after_the_row(monkeypatch, tmp_path):
    from tests.conftest import recorded_outlines
    # steps sharing a notion of the plan's: a restatement refused for not naming it after the step would leave a
    # mis-statement refuted once taken as false
    from agents import driver
    _, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page())
    monkeypatch.undo()
    recorded_outlines(monkeypatch, tmp_path)    # and Lean's outlines, recorded
    again = ("noncomputable def claim_parent_D0 (p : ℕ) : ℕ := p\n\n"
             "theorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : claim_parent_D0 p ∣ p := by sorry")
    fl = FakeLLM([{"tag": "formaliser.tree", "match": "", "reply": json.dumps({"lean": again})}], Ledger())
    ctx.update(ledger=Ledger(), budgets={"formal": {"max_concurrent": 4}, "session": {"certify_later": False}}, llm_for=lambda role: fl)
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    cbs = driver.tree_callbacks(ctx, parent, next(e for e in bus.evs if e["id"] == "stp"), None)
    node = {"node": "nd-1", "theorem": "claim_parent_s1", "title": "a", "ownDefs": ["claim_parent_D0"],
            "lean": "import Mathlib\n\nnoncomputable def claim_parent_D0 (p : ℕ) : ℕ := p\n\n"
                    "theorem claim_parent_s1 (p : ℕ) : claim_parent_D0 p ∣ p := by sorry"}
    lean = asyncio.run(cbs["restate"](None, node, "p = 0"))
    assert lean and "claim_parent_D0" in lean and "(hp : 0 < p)" in lean
    assert "_restatedHash" in node, "the new statement's hash as Lean read it goes with it to the tree (R-178)"


def test_the_plan_callback_hands_on_the_lemmas_the_plan_s_proof_uses(monkeypatch, tmp_path):
    # R-179: the planner reports which lemmas its proof uses (Lean's inspect, `mainUses`); dropped by the callback, every
    # planned step would be assumed and searched
    from types import SimpleNamespace
    from tests.conftest import recorded_outlines
    from agents import driver, tree as T
    _, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page())
    monkeypatch.undo()                          # the real callbacks
    recorded_outlines(monkeypatch, tmp_path)
    ctx.update(ledger=Ledger(), budgets={"formal": {"max_concurrent": 4}, "session": {"certify_later": False}})
    lemmas = [{"name": "claim_parent_s1", "statement": "theorem claim_parent_s1 (p : ℕ) : p ∣ p"},
              {"name": "claim_parent_s9", "statement": "theorem claim_parent_s9 (p : ℕ) : 0 ≤ p"}]

    async def plan(*a, **kw):
        return {"skeleton": True, "lemmas": lemmas, "main": "exact claim_parent_s1 p", "uses": [], "mainUses": ["claim_parent_s1"]}
    monkeypatch.setattr(driver.planner, "plan", plan)
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    cbs = driver.tree_callbacks(ctx, parent, statement, None)
    got = asyncio.run(cbs["plan"](SimpleNamespace(toolkit=None, conditions=[]), {"lean": statement["lean"], "theorem": statement["theorem"]}))
    assert got["mainUses"] == ["claim_parent_s1"]
    kids = [{"node": f"nd-{l['name']}", "theorem": l["name"]} for l in lemmas]
    need = T.needed_kids({"main": got["main"], "lemmaUses": got.get("mainUses")}, kids, {})
    assert [k["theorem"] for k in need] == ["claim_parent_s1"], "the row rests only on the step its proof uses"


# ---- a false step ends its plan, rather than its siblings being searched on ----

def test_a_step_taken_as_false_stops_its_siblings_at_work_and_keeps_the_closed_ones():
    _, t, bus, calls, falses = make_tree({"p_s1": {"attack": ["w1", "w2"]}, "p_s3": {"search": True}})
    hang = asyncio.Event()

    async def search(tr, node):
        if node["theorem"] == "p_s2":
            await hang.wait()                   # never set: s2 searches until it is stopped
        return {"status": "closed", "solution": f"theorem {node['theorem']} : True := trivial"}
    t.search = search
    dead = []

    async def on_dead(tr, node):
        dead.append(node["theorem"])
    t.on_dead = on_dead
    s1, s2, s3 = (t.new_node(level=1, theorem=f"p_s{i}", lean=f"theorem p_s{i} : True := by\n  sorry", title=f"step {i}",
                             origin="answer", item=f"s{i}") for i in (1, 2, 3))

    async def go():
        t.start(s3)
        await asyncio.gather(*t.tasks)          # s3 closes first: a fact
        t.start(s2)
        await asyncio.sleep(0)                  # s2 is searching
        t.start(s1)
        await asyncio.gather(*t.tasks, return_exceptions=True)
    asyncio.run(go())
    assert (s1["state"], s2["state"], s3["state"]) == ("false", "stopped", "closed")
    assert s2["why"] == "step 1 is false: the plan cannot close" and dead == ["p_s1"] and t.dead["node"] == s1["node"]
    assert t.open_leaves() == [], "a stopped node is no residue leaf"
    view = {n["theorem"]: n for n in fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]}
    assert view["p_s2"]["state"] == "stopped" and view["p_s3"]["state"] == "closed"
    from server.plans import unfinished
    assert not unfinished(view["p_s2"]), "a later Prove does not run a stopped node again"


def test_a_false_lemma_stops_its_sibling_lemmas_and_the_new_plan_keeps_the_proved_ones():
    _, t, bus, calls, _ = make_tree({"p_s1_a": {"attack": ["w1", "w2"]}, "p_s1_c": {"search": True}, "p_s1_d": {"search": True}})
    hang = asyncio.Event()
    told = []

    async def search(tr, node):
        if node["theorem"] == "p_s1_b":
            await hang.wait()
        return {"status": "closed" if node["theorem"] in ("p_s1_c", "p_s1_d", "p_s2") else "stopped",
                "solution": page_lean.page_file([], f"theorem {node['theorem']} : True := trivial")}

    async def plan(tr, node):
        told.append([k["theorem"] for k in node.get("_proved") or []])
        if len(told) == 1:
            return {"lemmas": [{"name": n, "statement": f"theorem {n} : True"} for n in ("p_s1_a", "p_s1_b", "p_s1_c")],
                    "main": page_lean.page_file([], "theorem p_s1 : True := by\n  have := p_s1_b\n  have := p_s1_c\n  exact p_s1_a")}
        c = next(k for k in node["_proved"] if k["theorem"] == "p_s1_c")
        return {"lemmas": [{"name": "p_s1_d", "statement": "theorem p_s1_d : True"}], "uses": [c["node"]],
                "main": page_lean.page_file([], "theorem p_s1 : True := by\n  have := p_s1_d\n  exact p_s1_c")}
    t.search, t.plan = search, plan
    s1 = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="one", origin="answer", item="s1")
    s2 = t.new_node(level=1, theorem="p_s2", lean="theorem p_s2 : True := by\n  sorry", title="two", origin="answer", item="s2")

    async def go():
        t.start(s1)
        t.start(s2)
        await asyncio.gather(*t.tasks, return_exceptions=True)
    asyncio.run(go())
    by = {n["theorem"]: n for n in t.nodes.values()}
    assert by["p_s1_b"]["state"] in ("stopped", "superseded") and by["p_s1_a"]["state"] == "false"
    assert told == [[], ["p_s1_c"]], "the new plan is told the lemma the kernel closed"
    assert by["p_s1_c"]["state"] == "closed" and by["p_s1_c"].get("parentNode") == s1["node"]
    assert s1["state"] == "closed" and t.dead is None, "a lemma's plan replanned is not the row's plan dead"
    assert "theorem p_s1_c" in t.solutions[s1["node"]] and "theorem p_s1_d" in t.solutions[s1["node"]]


def test_the_driver_ends_a_dead_plan_stops_the_row_s_search_and_asks_for_ideas_without_a_residue(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))

    def callbacks(ctx_, parent, statement, reply):
        async def attack(t, node):
            return "p = 0"

        async def restate(t, node, w, planner=False):
            return None                         # no restatement compiled: taken as false

        async def nothing(*a):
            return None
        return {"attack": attack, "search": nothing, "plan": nothing, "restate": restate, "recheck": nothing}
    monkeypatch.setattr(driver, "tree_callbacks", callbacks)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    searched = {}

    async def run_parent(use):
        searched["started"] = True
        await asyncio.Event().wait()            # the row's own search, beside the tree, until it is stopped
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=run_parent))
    assert got is None and not searched, "the plan compiled as one file: the row is not searched beside the tree"
    req = [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"][-1]
    assert req["why"].startswith(driver.PLAN_DEAD) and req["statementId"] == "stp" and req["failed"]
    assert not [e for e in bus.evs if e["type"] == "statement" and e.get("residue")]
    note = [e for e in bus.evs if e["type"] == "progress"][-1]
    assert "the plan cannot close" in note["text"] and note["done"]
    # Prove again on the same answer: nothing runs, a new plan first
    n = len(bus.evs)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    assert asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=run_parent)) is None
    assert [e["type"] for e in bus.evs[n:]] == ["progress"] and "a new plan first" in bus.evs[-1]["text"]


def test_a_dead_plan_is_said_on_the_row_with_what_was_kept_and_the_new_ideas():
    from server.plans import tree_outcome
    nodes = [{"node": "a", "level": 1, "title": "Far face", "state": "false", "t0": 10},
             {"node": "b", "level": 1, "title": "Mirror", "state": "closed", "t0": 9},
             {"node": "c", "level": 1, "title": "Prism", "state": "stopped", "t0": 11}]
    row = {"id": "cp", "record": {"tree": {"nodes": nodes}, "answers": [{"requestId": "rq1"}]}, "marks": []}
    ideas = [{"id": "rq1", "why": "the plan is dead: Far face is false", "t0": 12}]
    assert tree_outcome(row, [row], ideas) == ("plan ended: Far face is false · 1 of 3 hidden steps proved and kept, 1 stopped"
                                               " · the Genius was asked for new ideas: answer 1 in the row's detail")


def test_the_next_ideas_is_told_the_facts_a_false_step_s_reading_the_steps_too_big_and_where_the_money_went():
    # everything a dead plan leaves goes into the next plan
    from agents.context import outcome_block
    st = fold(with_objection(small_page()))
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    lean = "import Mathlib\n\nnamespace Page\n\ntheorem p_s{} (p : ℕ) : p ∣ p := by sorry\n\nend Page\n"
    nodes = [{"node": "n1", "level": 1, "item": "s1", "replyId": "rp1", "state": "false", "counterexample": "p = 0", "title": "Easy",
              "lean": lean.format(1), "rowCheck": "not confirmed", "restated": True, "cost": 0.4},
             {"node": "n3", "level": 1, "item": "s3", "replyId": "rp1", "state": "stopped", "title": "Big", "lean": lean.format(3), "cost": 1.2},
             {"node": "n3a", "level": 2, "parentNode": "n3", "state": "closed", "title": "Half", "lean": lean.format("3a")},
             {"node": "n3b", "level": 2, "parentNode": "n3", "state": "stopped", "title": "Other half", "lean": lean.format("3b")}]
    text = outcome_block(parent, st["claims"], nodes, search={"status": "stopped", "turn": 7, "note": "the prover gave up"},
                         evidence=[{"node": "n3", "purpose": "value", "text": "computed |G| = 10"}])
    assert "Proved by the kernel and kept" in text and "theorem p_s3a (p : ℕ) : p ∣ p" in text and "sorry" not in text
    assert "(stated again once, refuted again) · the counterexample does not break the claim: the step, or its Lean, is wrong" in text
    assert "- Big: needed a plan of 2 lemmas, 1 proved: Half (closed); Other half (stopped)" in text
    assert "Stopped when the plan could not close (2): Big; Other half" in text
    assert "- Big: computed |G| = 10" in text and "The row's own search: stopped after 7 turns: the prover gave up" in text
    assert "Where the money went, per hidden step: Easy $0.40; Big $1.20" in text


def test_hidden_steps_sharing_a_notion_of_the_plan_s_own_go_with_the_row_s_search_with_it_declared_once():
    # steps that each state the plan's D0 would fail every turn of the row's search on "`Page.…_D0` has already been
    # declared"
    from agents import assemble
    step = ("import Mathlib\n\nnamespace Page\n\n-- the statement\nnoncomputable def claim_r_D0 (φ : ℝ) : Set ℝ := {φ}\n"
            "theorem claim_r_sK (φ : ℝ) : φ ∈ claim_r_D0 φ := by sorry\n\nend Page\n")
    stubs = [{"claimId": f"n{i}", "ref": f"s{i}", "theorem": f"claim_r_s{i}", "lean": step.replace("K", str(i))} for i in (1, 2)]
    own = "import Mathlib\n\nnamespace Page\n\ntheorem claim_r : True := by\n  trivial\n\nend Page\n"
    _, extra, _ = asyncio.run(assemble.with_stubs(None, own, stubs, own, "claim_r"))
    defs = next(v for k, v in extra["modules"].items() if k.endswith(".Defs"))
    stubs_mod = next(v for k, v in extra["modules"].items() if k.endswith(".Stubs"))
    text = defs + stubs_mod                         # what the row's file imports
    assert text.count("def claim_r_D0") == 1 and "theorem claim_r_s1" in text and "theorem claim_r_s2" in text


# ---- the plan as a compiled graph (R-194) ----

def test_the_genius_s_steps_carry_the_graph_and_the_reply_what_the_answer_follows_from():
    from agents.schemas import parse_genius
    r = parse_genius(json.dumps({"restated": "q", "outcome": "answered", "short": "s3 and s6", "claim_from": ["s3", "s9", "s3"],
                                 "steps": [{"kind": "claim", "label": "derived", "text": "a", "uses": ["s1", "s2", "s7", "x"]},
                                           {"kind": "claim", "label": "derived", "text": "b"},
                                           {"kind": "claim", "label": "derived", "text": "c", "uses": ["s1"]}]}))
    assert r["steps"][0]["uses"] == ["s2"], "never itself, never a step that is not there"
    assert "uses" not in r["steps"][1] and r["steps"][2]["uses"] == ["s1"] and r["claimFrom"] == ["s3"]


def test_the_formaliser_is_told_the_graph_and_the_plan_compiles_as_one_file_before_any_search(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    llm = ctx["llm_for"]("formaliser")
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    reply = {**parent["record"]["answers"][0], "claimFrom": ["s1"]}
    reply["steps"] = [{**reply["steps"][0], "uses": ["s2"]}] + reply["steps"][1:]
    plan = {}
    got = asyncio.run(driver.state_hidden(ctx, parent, statement, reply, [{"item": "s1", "kind": "claim"}], [], [], {}, [], plan=plan))
    told = llm.calls[0]["last"]
    assert "(uses: s2 = claim_parent_s2)" in told and "The claim follows from: s1 = claim_parent_s1." in told
    assert got["s1"][0] is not None and plan["uses"] == ["s1"] and "claim_parent_s1 p (by omega)" in plan["file"]


def test_a_plan_whose_file_does_not_prove_the_claim_is_dead_before_any_search(monkeypatch):
    from agents import planner
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))

    async def refused(*a, **kw):
        return {"why": "line 9: type mismatch"}
    monkeypatch.setattr(planner, "plan_file", refused)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    got = asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=None))
    assert got is None
    node = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"][0]
    assert node["state"] == "stopped" and node["why"] == "the plan does not prove the claim"
    req = [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"][-1]
    assert "the plan does not prove the claim: line 9: type mismatch" in req["why"]
    asked = [c for c in ctx["llm_for"]("formaliser").calls if "The plan as one file was refused: line 9" in c["last"]]
    assert len(asked) == 2, "the plan asked again twice, told why"


def test_a_step_the_plan_s_proof_does_not_name_is_not_searched(monkeypatch):
    from agents import planner
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))

    async def without_s1(*a, **kw):
        return {"file": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact Dvd.intro _ rfl"), "uses": []}
    monkeypatch.setattr(planner, "plan_file", without_s1)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=None))
    node = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"][0]
    assert node["state"] == "unused" and node["why"] == "the plan's proof does not use it"


def test_prove_on_a_plan_with_a_false_step_from_before_ends_it_instead_of_running_its_siblings_again(monkeypatch):
    # steps false and siblings cut at work when the driver ended, recorded before R-192
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    ev = lambda seq, **kw: {"board": "t", "page": "1", "ts": seq, "t0": seq, "seq": seq, "author": "formaliser", "type": "subgoal",
                            "claimId": "cp", "statementId": "stp", "level": 1, "origin": "answer", "replyId": "rp1", **kw}
    lean = "import Mathlib\n\ntheorem claim_parent_s{} (p : ℕ) : p ∣ p := by\n  sorry"
    asyncio.run(bus.append(ev(20, id="g1", node="n1", item="s1", theorem="claim_parent_s1", lean=lean.format(1), title="One",
                              state="false", counterexample="p = 0")))
    asyncio.run(bus.append(ev(21, id="g3", node="n3", item="s3", theorem="claim_parent_s3", lean=lean.format(3), title="Three",
                              state="searching")))
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    called = []

    async def run_parent(use):
        called.append(use)
    assert asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=run_parent,
                                        resume=True)) is None
    assert not called and not ctx["llm_for"]("formaliser").calls
    nodes = {n["node"]: n for n in fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]}
    assert nodes["n3"]["state"] == "stopped" and nodes["n1"]["state"] == "false"
    req = [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"][-1]
    assert req["why"].startswith(driver.PLAN_DEAD) and "One is false" in req["why"]


def test_the_next_ideas_is_told_every_answer_on_the_row_with_its_objections_and_suggestions():
    # every earlier answer goes with its objections, or a route ended by an objection is proposed again
    from agents.context import outcome_block
    st = fold(with_objection(small_page()))
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    rec = parent["record"]
    first = {**rec["answers"][0], "id": "rp0", "short": "by the diameter, five pairs parallel to n",
             "objections": [{"step": 4, "text": "the pairs are not diametral"}], "suggestions": [{"step": None, "text": "use extreme points"}]}
    parent = {**parent, "record": {**rec, "answers": [first] + rec["answers"]}}
    text = outcome_block(parent, st["claims"], [])
    assert "Your earlier answer on c1 (not tried): by the diameter, five pairs parallel to n" in text
    assert "    the Critic objected to step 4: the pairs are not diametral" in text and "the Critic suggested: use extreme points" in text
    assert text.index("(not tried)") < text.index("(selected as its plan)"), "oldest first"


def test_a_lemma_proved_in_an_earlier_tree_is_told_to_the_formaliser_and_goes_into_the_plan_file(monkeypatch):
    # a new plan may use a lemma the kernel closed in an old answer's tree; the plan file must have it as a stub
    from agents import planner
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    lemma = page_lean.page_file([], "theorem claim_parent_s7_transfer (q : ℕ) : q ∣ q := by\n  sorry")
    asyncio.run(bus.append({"type": "subgoal", "id": "g-old", "claimId": "cp", "statementId": "stp", "author": "formaliser", "node": "n-old",
                            "parentNode": "n-s7", "level": 2, "origin": "planner", "replyId": None, "theorem": "claim_parent_s7_transfer",
                            "title": "Conjugating", "lean": lemma, "state": "closed", "solution": lemma.replace("sorry", "exact dvd_refl q")}))
    seen = {}

    async def plan_file(kernel_, statement, steps, conditions, skeleton):
        seen["stubs"] = [s["claimId"] for s in conditions]
        return {"file": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s7_transfer p"), "uses": ["n-old", "s1"]}
    monkeypatch.setattr(planner, "plan_file", plan_file)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=None))
    told = next(c for c in ctx["llm_for"]("formaliser").calls if "State these hidden steps" in c["last"])["last"]
    assert "Proved by the kernel in earlier trees" in told and "theorem claim_parent_s7_transfer (q : ℕ)" in told
    assert "n-old" in seen["stubs"]
    cond = next(e for e in bus.evs if e["type"] == "search" and e.get("plan"))
    assert "n-old" in cond["assumes"], "its file is taken at the row's assembly"


def test_a_plan_whose_proof_the_model_did_not_write_is_not_judged_and_is_stated_again_at_the_next_prove(monkeypatch):
    # slow hosts may lose the stating call, its plan's proof with it, and the retries too; the plan is not taken as
    # dead and Ideas asked again, for a failure of the model's hosts
    from agents import planner
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    slow = FakeLLM([{"tag": "formaliser.tree", "match": "", "reply": json.dumps({"steps": [
        {"item": "s1", "lean": "theorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by sorry"}]})}], Ledger())
    calls = {"n": 0}
    orig = slow.chat

    async def chat(messages, **kw):
        calls["n"] += 1
        if calls["n"] > 1:                      # the first call states the step without a skeleton; every retry is too slow
            return {"content": None, "error": "too slow: 26.3 tokens a second, 3 times"}
        return await orig(messages, **kw)
    slow.chat = chat
    ctx["llm_for"] = lambda role: slow

    async def no_skeleton(kernel_, statement, steps, conditions, skeleton):
        return {"why": "no plan's proof (skeleton) was given"} if not skeleton else {"file": "…", "uses": ["s1"]}
    monkeypatch.setattr(planner, "plan_file", no_skeleton)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    assert asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=None)) is None
    assert not [e for e in bus.evs if e["type"] == "request" and e.get("verb") == "ideas"], "no Ideas: the plan was not judged"
    note = [e for e in bus.evs if e["type"] == "progress"][-1]
    assert note["text"].startswith("the plan's proof was not written: the model did not answer") and "tap Prove" in note["error"]
    node = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"][0]
    assert node["state"] == "superseded"


def test_with_a_cheaper_prover_the_planner_writes_the_plan_s_toolkit_before_any_step_is_searched(monkeypatch):
    # R-197: what the kernel can decide becomes a tool the cheaper prover calls
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    smart = ctx["llm_for"]("formaliser")
    smart.model = "smart/opus"
    entry = "theorem claim_parent_tk_dvd (p : ℕ) : p ∣ p ^ 2 := by\n  exact dvd_pow_self p two_ne_zero"
    planner = FakeLLM([{"tag": "planner.toolkit", "match": "", "reply": json.dumps({"entries": [
        {"lean": entry, "use": "p divides its square"},
        {"lean": 'notation "x" => 0', "use": "refused"}]})}], Ledger())
    planner.model = "smart/opus"
    cheap = FakeLLM([], Ledger())
    cheap.model = "cheap/flash"
    ctx["llm_for"] = lambda role: {"planner": planner, "toolkit": planner, "sheet": planner, "prover": cheap}.get(role, smart)
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=None))
    tk = next(e for e in bus.evs if e["type"] == "toolkit")
    assert [e["name"] for e in tk["entries"]] == ["claim_parent_tk_dvd"] and "not in a toolkit: notation" in tk["dropped"][0]["why"]
    assert "exact dvd_pow_self" in tk["file"]
    view = next(c for c in fold(bus.evs)["claims"] if c["id"] == "cp")["record"]["tree"]["toolkit"]
    assert view["entries"] == [{"name": "claim_parent_tk_dvd", "kind": "theorem", "use": "p divides its square"}]
    first_node = next(i for i, e in enumerate(bus.evs) if e["type"] == "subgoal" and e.get("state") == "attacking")
    assert bus.evs.index(tk) < first_node, "written before any step is searched"


def test_a_resumed_step_past_its_attack_is_not_attacked_again():
    # the Critic does not attack a resumed step a second time
    T, t, bus, calls, _ = make_tree({"p_s1": {"search": True}, "p_s2": {"search": True}})
    lean = "theorem p_s{} : True := by\n  sorry"
    past = t.resumed_node({"node": "n1", "level": 1, "item": "s1", "origin": "answer", "theorem": "p_s1", "lean": lean.format(1), "state": "searching",
                           "turn": 7, "readback": "True."})
    cut = t.resumed_node({"node": "n2", "level": 1, "item": "s2", "origin": "answer", "theorem": "p_s2", "lean": lean.format(2), "state": "attacking"})
    assert run_nodes(t, [past, cut]) == ["closed", "closed"]
    assert ("attack", "p_s1") not in calls and ("attack", "p_s2") in calls


def test_a_resumed_tree_with_a_cheaper_prover_and_no_toolkit_writes_one_first(monkeypatch):
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    smart = ctx["llm_for"]("formaliser")
    smart.model = "smart/opus"
    planner = FakeLLM([{"tag": "planner.toolkit", "match": "", "reply": json.dumps({"entries": [
        {"lean": "theorem claim_parent_tk_dvd (p : ℕ) : p ∣ p ^ 2 := by\n  exact dvd_pow_self p two_ne_zero", "use": "p ∣ p²"}]})}], Ledger())
    planner.model = "smart/opus"
    cheap = FakeLLM([], Ledger())
    cheap.model = "cheap/flash"
    ctx["llm_for"] = lambda role: {"planner": planner, "toolkit": planner, "sheet": planner, "prover": cheap}.get(role, smart)
    lean = page_lean.page_file([], "theorem claim_parent_s1 (p : ℕ) (hp : 0 < p) : p ∣ p := by\n  sorry")
    asyncio.run(bus.append({"type": "search", "id": "se-plan", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                            "status": "conditional", "turn": 0, "maxTurns": 0, "plan": True, "assumes": ["n1"],
                            "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s1 p")}))
    asyncio.run(bus.append({"type": "subgoal", "id": "g1", "claimId": "cp", "statementId": "stp", "author": "formaliser", "node": "n1",
                            "level": 1, "item": "s1", "replyId": "rp1", "origin": "answer", "theorem": "claim_parent_s1", "lean": lean,
                            "state": "searching", "turn": 4}))
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    asyncio.run(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[], run_parent=None, resume=True))
    tk = next(e for e in bus.evs if e["type"] == "toolkit")
    resumed = next(i for i, e in enumerate(bus.evs) if e["type"] == "subgoal" and e["node"] == "n1" and e.get("state") == "searching"
                   and e["id"] != "g1")
    assert bus.evs.index(tk) < resumed and [e["name"] for e in tk["entries"]] == ["claim_parent_tk_dvd"]


def test_a_restatement_refused_is_asked_once_more_told_why_and_failing_twice_leaves_a_fault():
    """A restatement that fails ("line 8: expected token") must not leave the step open with its old reason, never
    taken up again."""
    from agents import tree as T

    async def check(text):
        return ({"lean": text}, "") if "good" in text else (None, "line 8: expected token")
    llm = FakeLLM([{"tag": "formaliser.tree", "match": "was refused: line 8", "reply": "good"},
                   {"tag": "formaliser.tree", "match": "", "reply": "bad"}], Ledger())
    assert asyncio.run(T.state_again(llm, [{"role": "user", "content": "state it"}], check, log=lambda *_: None)) == ({"lean": "good"}, "")
    never = FakeLLM([{"tag": "formaliser.tree", "match": "", "reply": "bad"}], Ledger())
    assert asyncio.run(T.state_again(never, [{"role": "user", "content": "state it"}], check, log=lambda *_: None)) == (None, "line 8: expected token")

    T_, t, bus, calls, _ = make_tree({})

    async def plan(tr, node):
        return {"why": "false as stated: σ₀ fixes no vertex"}

    async def restate(tr, node, why, planner=False):
        node["_restate_failed"] = "line 8: expected token"
        return None
    t.plan, t.restate = plan, restate
    n = t.new_node(level=2, theorem="p_x", lean="theorem p_x : True := by\n  sorry", title="x", origin="planner")
    assert run_nodes(t, [n]) == ["open"]
    assert n["fault"]["cls"] == "restatement" and n["fault"]["how"] == "tap “prove” again: the step is stated again"
    assert T_.unfinished(n) and "not stated again" in n["why"]


def test_the_steps_of_an_earlier_answer_are_marked_not_followed_and_counted_nowhere():
    """The small print's count of hidden steps (and of those at work) counts only the steps of the answer followed, not
    those of an answer the tree left behind."""
    from server import plans
    ev = lambda node, t0, state, **k: {"type": "subgoal", "node": node, "t0": t0, "seq": t0, "state": state, "statementId": "st", **k}
    events = [ev("o1", 1, "superseded", level=1, replyId="rp-old"), ev("o2", 2, "searching", level=2, parentNode="o1"),
              ev("o3", 3, "open", level=1, replyId="rp-old", fault={"cls": "service", "text": "x", "ts": 3}),
              ev("n1", 10, "closed", level=1, replyId="rp-new"), ev("n2", 11, "open", level=1, replyId="rp-new"),
              ev("n3", 12, "open", level=2, parentNode="n2")]
    tree = plans.tree_view(events, [])
    assert tree["replyId"] == "rp-new" and not tree["running"]
    assert [n["node"] for n in tree["nodes"] if n.get("followed") is False] == ["o1", "o2", "o3"]
    row = {"id": "cp", "signedStatementId": "st", "marks": ["open"], "record": {"tree": tree}}
    assert plans.tree_outcome(row, [row], []).startswith("tree ended open: 1 of 3 hidden steps open")
    assert plans.tree_fault(tree) is None, "a failure in an answer left behind is no warning on the row"


def cheap_tree(script, wrote):
    T, t, bus, calls, falses = make_tree(script)

    async def second(t_, node):
        calls.append(("second", node["theorem"]))
        return wrote
    t.second = second
    return T, t, calls


def step(t, name="p_s1"):
    return t.new_node(level=1, theorem=name, lean=f"theorem {name} : True := by\n  sorry", title="s", origin="answer", item="s1")


def test_a1_the_cheap_prover_searches_alone_then_with_what_each_failure_earned_then_the_plan():
    """cheap-prover-rollout A1: the bench's policy, 18/18 where a sheet up front closed 11 to 13 of 18; then a third
    and a fourth round (agents/contexts.py, a row's rule too), a fresh context after a fresh sheet closing more than more
    turns in one context."""
    T, t, calls = cheap_tree({"p_s1": {"plan": ["p_s1_a"]}}, True)
    run_nodes(t, [step(t)])
    assert [c for c in calls if c[1] == "p_s1" and c[0] != "attack"] == [("search", "p_s1"), ("second", "p_s1"), ("search", "p_s1"),
                                                                       ("second", "p_s1"), ("search", "p_s1"),
                                                                       ("second", "p_s1"), ("search", "p_s1"), ("plan", "p_s1")]


def test_a1_a_node_closed_alone_costs_no_sheet():
    T, t, calls = cheap_tree({"p_s1": {"search": True}}, True)
    assert run_nodes(t, [step(t)]) == ["closed"] and ("second", "p_s1") not in calls


def test_a1_without_a_cheaper_prover_one_search_as_before():
    T, t, calls = cheap_tree({"p_s1": {}}, False)
    run_nodes(t, [step(t)])
    assert [c[0] for c in calls if c[1] == "p_s1" and c[0] != "attack"] == ["search", "second", "plan"]


def test_a1_a_resumed_node_with_its_own_attempt_starts_from_the_sheet():
    T, t, calls = cheap_tree({"p_s1": {}}, True)
    n = t.resumed_node({"node": "n1", "level": 1, "item": "s1", "origin": "answer", "theorem": "p_s1", "state": "searching", "turn": 7,
                        "lean": "theorem p_s1 : True := by\n  sorry", "readback": "True."})
    run_nodes(t, [n])
    assert [c[0] for c in calls if c[1] == "p_s1"] == ["second", "search", "second", "search", "second", "search", "plan"]


def test_a_toolkit_past_the_old_bounds_is_a_valid_event():
    """The server's gate bounds a toolkit only by its file, at 400 000 characters: a meta toolkit of 28 000 characters and
    30 entries is valid."""
    from server.store import validate
    ev = {"type": "toolkit", "id": "tk", "board": "t", "page": "1", "author": "planner", "t0": 1, "claimId": "c", "statementId": "s",
          "file": "x" * 28000, "entries": [{"name": f"e{i}"} for i in range(30)]}
    assert validate(ev) is None


def test_a_stop_says_what_each_step_was_doing():
    """At a hold's cancel a step that only says "stopped" leaves the Chair taking steps in their second round or being
    planned for searches cut short. A step cut says what it was doing, in its why and its told status."""
    T, t, bus, calls, _ = make_tree({})
    hold = asyncio.Event()
    ended = {}

    async def search_(t_, node):                # the first search fails; the second round's search never comes back
        if node.get("_round") == 2:
            await hold.wait()
        return {"status": "stopped"}

    async def second(t_, node):                 # the sheet and the toolkit, written after that failure
        return True

    async def end(t_, node, state, seconds):
        ended[node["theorem"]] = (state, node.get("_cut"))
    t.search, t.second, t.end = search_, second, end
    n = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")

    async def go():
        task = asyncio.create_task(t.run(n))
        for _ in range(50):
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    assert n["state"] == "open" and n["why"] == "stopped while in its second round (the planner's sheet and toolkit, then 10 more turns)"
    assert ended["p_s1"] == ("stopped", n["why"]) and T.is_stopped(n["why"])
    assert T.cut_why("planning") == "stopped while being planned one level down" and T.cut_why("searching", 1).endswith("first search")
    assert T.cut_why("closed") == "stopped"


def test_a_step_stopped_while_doing_something_is_unfinished_for_the_next_prove():
    from server.plans import unfinished
    assert unfinished({"state": "open", "why": "stopped while being planned one level down"})
    assert unfinished({"state": "open", "why": "stopped"}) and not unfinished({"state": "open", "why": "turns spent at level 3"})


# ---- a refused assembly is final for its file (not certified again and again, then a dead plan declared and Prove
# restarted by the loop) ----

NOT_DECLARED = {"kind": "solution", "site": "dumpConstant", "message": "the solution does not declare Page.claim_parent"}


class RefusingKernel(TreeKernel):
    """Compiles as TreeKernel does; every certification refused with `failure` (as kernel/service.py answers it)."""

    def __init__(self, failure):
        super().__init__()
        self.failure = failure

    async def certify(self, name, solution, theorems, challenge=None, timeout_s=None, **kw):
        self.certified.append(solution)
        return {"accepted": False, "failure": self.failure, "seconds": {}, "machine": "test",
                "env": {"toolchain": "v4.34.1", "mathlib": "d13f23b"}, "log": "PANIC at dumpConstant …",
                "steps": [{"name": "build_solution", "ok": True},
                          {"name": "statement_match", "ok": False, "detail": self.failure["message"]},
                          *({"name": n, "ok": None} for n in ("axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker"))]}


def proved_residue(bus):
    asyncio.run(bus.append({"type": "certificate", "id": "ce-r", "claimId": "c-res", "statementId": "st-res", "accepted": True,
                            "author": "kernel", "axioms": ["propext"], "env": {"toolchain": "v4.34.1", "mathlib": "d13f23b"},
                            "solution": page_lean.page_file([], "theorem claim_parent_residue : (∀ (p : ℕ) (hp : 0 < p), p ∣ p) ∧ ((2 : ℕ) ∣ 4) :=\n  ⟨fun p _ => dvd_refl p, by norm_num⟩"),
                            "steps": [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda",
                                                                         "replay_kernel", "replay_leanchecker")]}))


def test_a_refused_assembly_is_never_sent_again_and_the_loop_does_not_restart_it(monkeypatch):
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page())
    kernel = RefusingKernel(NOT_DECLARED)
    ctx["kernel"] = kernel
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    parent = lambda: next(c for c in asyncio.run(bus.state())["claims"] if c["id"] == "cp")
    assert driver.conditional_ready(parent(), asyncio.run(bus.state())["claims"])
    how, first, whole = asyncio.run(driver.assembled_certificate(ctx, parent(), statement, asyncio.run(bus.state())["claims"]))
    assert how == "done" and not first["accepted"] and first["failure"]["kind"] == "solution" and first["conditionalId"] == "se-c"
    how, again, whole2 = asyncio.run(driver.assembled_certificate(ctx, parent(), statement, asyncio.run(bus.state())["claims"]))
    assert again["id"] == first["id"] and whole2 == whole
    assert len(kernel.certified) == 1, "the same file is not certified twice"
    # the loop's R-91 restart: not on a refused assembly; a new conditional proof (a new plan) may be put together again
    assert not driver.conditional_ready(parent(), asyncio.run(bus.state())["claims"])
    asyncio.run(bus.append({"type": "search", "id": "se-c2", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                            "status": "conditional", "turn": 1, "maxTurns": 40, "assumes": ["nd-1", "nd-2"],
                            "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact Dvd.intro _ rfl")}))
    assert driver.conditional_ready(parent(), asyncio.run(bus.state())["claims"])


def test_a_runtime_failure_may_be_sent_again_on_a_tap_but_the_loop_does_not_restart_it(monkeypatch):
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page())
    kernel = RefusingKernel({"kind": "runtime", "site": None, "message": "the checker's run died: Stack overflow detected"})
    ctx["kernel"] = kernel
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    for _ in range(2):
        claims = asyncio.run(bus.state())["claims"]
        asyncio.run(driver.assembled_certificate(ctx, next(c for c in claims if c["id"] == "cp"), statement, claims))
    assert len(kernel.certified) == 2
    claims = asyncio.run(bus.state())["claims"]
    assert not driver.conditional_ready(next(c for c in claims if c["id"] == "cp"), claims)


def test_a_tree_whose_steps_are_all_proved_and_whose_assembly_is_refused_ends_on_the_reason_not_on_a_new_plan(monkeypatch):
    from agents import faults
    driver, ctx, bus, _ = tree_ctx(monkeypatch, signed_parent_page(adopted=False), search_ok=True)
    kernel = RefusingKernel(NOT_DECLARED)
    ctx["kernel"] = kernel
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")

    async def run_parent(use):
        return await bus.append({"type": "search", "id": "se-c", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                                 "status": "conditional", "turn": 3, "maxTurns": 40, "assumes": [s["claimId"] for s in use],
                                 "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact claim_parent_s1 p")})

    async def go():
        mine = faults.collect()
        got = await driver.work_tree(ctx, parent, statement, parent, st["claims"], cands=[], stubs=[], run_parent=run_parent)
        return got, mine, faults.ended()
    got, mine, ended = asyncio.run(go())
    assert got is None
    assert len(kernel.certified) == 1, "certified once: no second chance in make_residue"
    assert not any(e["type"] == "request" and e.get("verb") == "ideas" for e in bus.evs), "a refused file is no dead plan"
    assert not any(c.get("residueOf") == "cp" for c in fold(bus.evs)["claims"])
    note = [e for e in bus.evs if e["type"] == "progress"][-1]["text"]
    assert "every step is proved, but the assembled proof was refused" in note and "does not declare Page.claim_parent" in note
    assert any("does not declare Page.claim_parent" in f["text"] for f in mine)
    assert "does not declare Page.claim_parent" in (ended.get("reason") or "")


class NestingKernel(TreeKernel):
    """Compiles as TreeKernel does, but Lean reports the theorem of a step under `Page.Page.…` or with another type
    hash; counts what reaches the certificate check."""

    def __init__(self, inspect):
        super().__init__()
        self.inspect = inspect

    async def compile(self, source, names=None, timeout_s=None, inspect=False):
        c = await super().compile(source, names, timeout_s=timeout_s)
        return {**c, "inspect": self.inspect} if inspect else c


def test_a_malformed_assembly_never_reaches_the_certificate_check_and_names_the_part(monkeypatch):
    """The assembled file is compiled with `inspect` first; a theorem declared inside a
    second `namespace Page` is a refusal of kind `assembly`, with no comparator run, the part named."""
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page())
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    claims = asyncio.run(bus.state())["claims"]
    nodes = {e["node"]: e for e in bus.evs if e.get("type") == "subgoal"}
    step = next(n for n in nodes.values() if n.get("theorem"))["theorem"]
    kernel = NestingKernel({"claim_parent": {"line": 40}, f"Page.{step}": {"line": 10}})
    ctx["kernel"] = kernel
    parent = next(c for c in claims if c["id"] == "cp")
    how, cert, whole = asyncio.run(driver.assembled_certificate(ctx, parent, statement, claims))
    assert how == "done" and not cert["accepted"] and cert.get("precheck")
    assert kernel.certified == [], "comparator never sees a malformed file"
    assert cert["failure"]["kind"] == "assembly" and f"Page.Page.{step} is declared inside a second `namespace Page`" in cert["failure"]["message"]
    # final for its file: not sent again, and the loop does not restart it
    asyncio.run(driver.assembled_certificate(ctx, parent, statement, asyncio.run(bus.state())["claims"]))
    assert sum(1 for e in bus.evs if e["type"] == "certificate" and e.get("claimId") == "cp") == 1
    assert not driver.conditional_ready(next(c for c in asyncio.run(bus.state())["claims"] if c["id"] == "cp"), asyncio.run(bus.state())["claims"])


def test_a_part_whose_type_hash_changed_is_refused_before_the_certificate_check(monkeypatch):
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page())
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    claims = asyncio.run(bus.state())["claims"]
    node = next(e for e in bus.evs if e.get("type") == "subgoal" and e.get("theorem") and e["node"] in ("nd-1", "nd-2"))
    asyncio.run(bus.append({**{k: v for k, v in node.items() if k not in ("seq", "ts")}, "typeHash": "v4.34.1:111"}))
    insp = {"claim_parent": {"line": 40}, **{e["theorem"]: {"line": 5} for e in bus.evs if e.get("type") == "subgoal" and e.get("theorem")},
            node["theorem"]: {"line": 10, "typeHash": "v4.34.1:222"}}
    kernel = NestingKernel(insp)
    ctx["kernel"] = kernel
    how, cert, _ = asyncio.run(driver.assembled_certificate(ctx, next(c for c in claims if c["id"] == "cp"), statement, claims))
    assert kernel.certified == [] and cert["failure"]["kind"] == "assembly" and "type hash changed" in cert["failure"]["message"]


def test_a_well_formed_assembly_goes_on_to_the_certificate_check(monkeypatch):
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page())
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    claims = asyncio.run(bus.state())["claims"]
    names = {e["theorem"]: {"line": 5} for e in bus.evs if e.get("type") == "subgoal" and e.get("theorem")}
    kernel = NestingKernel({"claim_parent": {"line": 40}, **names})
    ctx["kernel"] = kernel
    how, cert, _ = asyncio.run(driver.assembled_certificate(ctx, next(c for c in claims if c["id"] == "cp"), statement, claims))
    assert len(kernel.certified) == 1 and not cert.get("precheck")


def test_with_the_check_in_the_background_an_assembled_proof_is_proved_dashed_and_put_together_once(monkeypatch):
    """R-272 for a proof put together from its steps: once Lean says the file is well formed it is recorded `compiled`
    (the row proved, dashed), a second Prove takes that file without assembling or checking it again, and the
    certificate in the background names it and keeps what the assembly said of it."""
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, residue_page(), certify_later=True)
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")

    async def go():
        claims = (await bus.state())["claims"]
        parent = next(c for c in claims if c["id"] == "cp")
        how, first, whole = await driver.assembled_certificate(ctx, parent, statement, claims)
        assert how == "done" and first["type"] == "search" and first["status"] == "compiled" and first["solution"] == whole
        assert first["assembled"] and first["conditionalId"] == "se-c" and first["assumes"] and kernel.certified == []
        assert driver.search.proved_by(first), "a win for every caller, as a certificate is"
        how, again, _ = await driver.assembled_certificate(ctx, parent, statement, (await bus.state())["claims"])
        assert again["id"] == first["id"], "pending: not put together a second time"
        await asyncio.gather(*ctx["certifying"])
        return first
    first = asyncio.run(go())
    cert = next(e for e in bus.evs if e.get("type") == "certificate" and e.get("compiledId") == first["id"])
    assert cert["accepted"] and cert["conditionalId"] == "se-c" and cert["assembled"] and len(kernel.certified) == 1


def test_an_assembled_proof_the_background_check_refuses_is_taken_back_and_never_sent_again(monkeypatch):
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page(), certify_later=True)
    kernel = RefusingKernel(NOT_DECLARED)
    ctx["kernel"] = kernel
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")

    async def go():
        claims = (await bus.state())["claims"]
        parent = next(c for c in claims if c["id"] == "cp")
        _, first, _ = await driver.assembled_certificate(ctx, parent, statement, claims)
        await asyncio.gather(*ctx["certifying"])
        _, again, _ = await driver.assembled_certificate(ctx, parent, statement, (await bus.state())["claims"])
        return first, again
    first, again = asyncio.run(go())
    assert first["status"] == "compiled" and again["type"] == "certificate" and not again["accepted"]
    assert again["compiledId"] == first["id"] and len(kernel.certified) == 1, "refused: final for its file"
    assert any(e.get("type") == "chair" and e.get("certificateId") == again["id"] for e in bus.evs), "the Chair says so"


def test_a_malformed_assembly_is_refused_at_once_with_the_check_in_the_background_too(monkeypatch):
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page(), certify_later=True)
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    kernel = NestingKernel({"claim_parent": {"line": 40}})      # the steps' theorems missing: malformed
    ctx["kernel"] = kernel
    claims = asyncio.run(bus.state())["claims"]
    how, cert, _ = asyncio.run(driver.assembled_certificate(ctx, next(c for c in claims if c["id"] == "cp"), statement, claims))
    assert cert["type"] == "certificate" and not cert["accepted"] and cert.get("precheck") and kernel.certified == []
    assert not any(e.get("status") == "compiled" for e in bus.evs)


def test_with_the_check_in_the_background_a_planners_proof_and_a_trees_proof_given_to_a_row_are_proved_dashed(monkeypatch):
    """R-272 for the planner's file that proves the row outright and for a closed node's proof given to a row: each is
    recorded `compiled`, says where it came from, and its certificate comes in the background."""
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, residue_page(), certify_later=True)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    row = {"id": "cp", "short": "parent", "ref": "c1"}
    file = page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact Dvd.intro _ rfl")

    async def go():
        give = lambda: driver.give_row(ctx, row, statement, file, source={"id": "c9", "ref": "c9"},     # noqa: E731
                                       node={"node": "nd-9", "theorem": "claim_nine", "title": "nine"}, stop=False, breakdown=False)
        given = await give()
        assert await give() is None, "proved, dashed, meanwhile: one result per row"
        planned = await driver.certify_plan(ctx, row, statement, file)
        await asyncio.gather(*ctx["certifying"])
        return planned, given
    planned, given = asyncio.run(go())
    assert planned["status"] == "compiled" and planned["planner"] is True
    assert given["status"] == "compiled" and given["fromTree"]["node"] == "nd-9"
    certs = {e["compiledId"]: e for e in bus.evs if e.get("type") == "certificate" and e.get("compiledId")}
    assert certs[planned["id"]]["planner"] and certs[given["id"]]["fromTree"]["ref"] == "c9" and len(kernel.certified) == 2


def test_an_older_complete_conditional_proof_is_put_together_when_the_newest_waits(monkeypatch):
    """A first plan may be complete while a newer plan rests on a residue; Prove must not take only the newest
    conditional proof and say "waiting for the steps it uses to be proved". The newest complete one is put together."""
    driver, ctx, bus, _ = tree_ctx(monkeypatch, residue_page())
    kernel = TreeKernel()
    ctx["kernel"] = kernel
    proved_residue(bus)
    statement = next(e for e in bus.evs if e["id"] == "stp")
    asyncio.run(bus.append({"type": "search", "id": "se-c2", "claimId": "cp", "statementId": "stp", "author": "formaliser",
                            "status": "conditional", "turn": 1, "maxTurns": 40, "assumes": ["nd-1", "nd-2", "nd-later"],
                            "solution": page_lean.page_file([], "theorem claim_parent (p : ℕ) : p ∣ p ^ 3 := by\n  exact Dvd.intro _ rfl")}))
    claims = asyncio.run(bus.state())["claims"]
    how, cert, whole = asyncio.run(driver.assembled_certificate(ctx, next(c for c in claims if c["id"] == "cp"), statement, claims))
    assert how == "done" and cert["conditionalId"] == "se-c" and len(kernel.certified) == 1


def test_a_conditional_proof_takes_the_toolkit_of_its_own_plan():
    from agents import driver
    evs = [{"type": "toolkit", "claimId": "c", "statementId": "s", "file": "first", "replyId": "r1"},
           {"type": "toolkit", "claimId": "c", "statementId": "s", "file": "second", "replyId": "r2"}]
    nodes = {"n1": {"replyId": "r1"}, "n2": {"replyId": "r2"}}
    assert driver.toolkit_files(evs, "c", "s", driver.conditional_plan({"assumes": ["n1"]}, nodes)) == ["first"]
    # steps of two plans: both toolkits (a step of answer 2 uses answer 2's toolkit)
    assert driver.toolkit_files(evs, "c", "s", driver.conditional_plans({"assumes": ["n1", "n2"]}, nodes)) == ["first", "second"]
    assert driver.toolkit_files(evs, "c", "s", driver.conditional_plans({"assumes": ["n2"]}, nodes)) == ["second"]
    assert driver.toolkit_files(evs, "c", "s") == ["second"]


def test_what_a_proof_uses_is_what_it_reaches_through_lean_s_uses_never_through_a_candidate():
    # the candidates a theorem uses, walked through the file's own helpers (c5's `.2.2` is Lean's to read:
    # tests/test_lean_uses.py against the kernel)
    from agents import lean_uses
    ins = {"main": {"uses": ["helper", "s3"]}, "helper": {"uses": ["s2", "J2"]}, "s2": {"uses": ["s9"]}, "s3": {"uses": []},
           "J2": {"uses": []}}
    assert lean_uses.reached(ins, "main", {"s2", "s3", "s9"}) == {"s2", "s3"}       # not s9: through a candidate
    stubs = [{"theorem": t} for t in ("s2", "s3", "s4")]
    assert [x["theorem"] for x in lean_uses.of({"messages": [], "inspect": ins}, "main", stubs)] == ["s2", "s3"]
    with pytest.raises(lean_uses.LeanUnread):
        lean_uses.of({"messages": [{"severity": "error", "text": "x"}], "inspect": ins}, "main", stubs)
    with pytest.raises(lean_uses.LeanUnread):
        lean_uses.of({"messages": []}, "main", stubs)


def test_a_step_the_conditional_proof_names_but_set_aside_as_unused_is_put_back_at_prove():
    # a record that says s2 is unused while the conditional proof names it: the assembly is refused for the unknown
    # s2, and the same file was refused before. Prove reads the record again:
    # s2 is stated again, the conditional proof recorded again with s2, and the assembly waits for s2 instead of the old one
    from agents import driver
    with gzip.open(Path(__file__).parent / "fixtures" / "pages" / "calculus-10.jsonl.gz", "rt") as f:
        evs = parse_log(f.read())
    c5 = next(c for c in fold(evs)["claims"] if c.get("ref") == "c5")
    st = c5["record"]["statement"]["id"]
    s2 = next(n for n in c5["record"]["tree"]["nodes"] if n["item"] == "s2")
    assert s2["state"] == "unused" and s2["node"] not in c5["record"]["conditional"]["assumes"]
    sea = [e for e in evs if e["type"] == "search"]
    sub = [e for e in evs if e["type"] == "subgoal"]
    put, again = asyncio.run(driver.misread_steps(TreeKernel(), sea, sub, c5["id"], st, c5["record"]["statement"]["theorem"]))
    assert [(e["item"], e["state"]) for e in put] == [("s2", "stated")]
    assert again["assumes"][-1] == s2["node"] and len(again["assumes"]) == 4 and again["replaces"] == "se-1793973413309-f78c"
    bus = Bus(evs)
    for e in put + [again]:
        asyncio.run(bus.append(e))
    c5 = next(c for c in fold(bus.evs)["claims"] if c["id"] == c5["id"])
    assert next(n for n in c5["record"]["tree"]["nodes"] if n["item"] == "s2")["state"] == "stated"
    assert c5["record"]["conditional"]["id"] == again["id"]
    # read once: a second Prove finds nothing to put back
    assert asyncio.run(driver.misread_steps(TreeKernel(), [e for e in bus.evs if e["type"] == "search"],
                                            [e for e in bus.evs if e["type"] == "subgoal"], c5["id"], st,
                                            c5["record"]["statement"]["theorem"])) == ([], None)
    # the assembly waits for s2: the replaced conditional proof, complete without it, is not put together again
    ctx = {"bus": bus, "kernel": None, "log": lambda *_: None}
    how, cert, _ = asyncio.run(driver.assembled_certificate(ctx, c5, c5["record"]["statement"], fold(bus.evs)["claims"]))
    assert (how, cert) == ("waiting", None)


def calculus10():
    with gzip.open(Path(__file__).parent / "fixtures" / "pages" / "calculus-10.jsonl.gz", "rt") as f:
        return parse_log(f.read())                 # the log's events, without its format line


def prove_on(monkeypatch, ref, tree_returns):
    """Prove on a row of a recorded page, through `work_claim`, every stage before the tree
    finding nothing; `work_tree` replaced by a recorder that answers `tree_returns`."""
    from agents import driver
    evs = calculus10()
    bus = Bus(evs)
    calls = []

    async def work_tree(ctx, claim, statement, cur, claims, *, cands, stubs, run_parent, resume=False):
        calls.append({"resume": resume, "parent": run_parent is not None, "plan": ((cur.get("record") or {}).get("plan") or {}).get("replyId")})
        return tree_returns

    async def nothing(*a, **k):
        return None

    async def breakdown(*a, **k):
        return "read"
    monkeypatch.setattr(driver, "work_tree", work_tree)
    monkeypatch.setattr(driver, "close_from_trees", nothing)
    monkeypatch.setattr(driver.retriever, "tried", lambda *a: True)
    monkeypatch.setattr(driver.search, "close_from_page", nothing)
    monkeypatch.setattr(driver.cas_route, "tried", lambda *a: True)
    monkeypatch.setattr(driver.critic, "breakdown", breakdown)
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: None, "kernel": TreeKernel(), "ledger": None, "oracles": {},
           "budgets": {}}
    row = next(c for c in fold(evs)["claims"] if c.get("ref") == ref)
    return asyncio.run(driver.work_claim(ctx, row, verb="prove")), calls, bus


def test_prove_works_the_selected_plan_when_the_waiting_proof_rests_on_a_plan_whose_tree_ended(monkeypatch):
    # a tree on one answer ended open and another answer selected: Prove must not say "conditional proof kept · waiting
    # for the steps it uses to be proved", searching nothing
    got, calls, bus = prove_on(monkeypatch, "c4", "conditional")
    assert got == "conditional"
    assert calls == [{"resume": False, "parent": True, "plan": "rp-1793975966278-019d"}]
    assert not any(e["type"] == "progress" and "waiting for the steps it uses" in str(e.get("text")) for e in bus.evs[-20:])


def test_a_resumed_tree_s_proof_ends_prove_without_a_search_after_it(monkeypatch):
    # a resumed tree certified ends Prove: no second search and second proof of the row
    cert = {"type": "certificate", "id": "ce-x", "accepted": True, "assumes": ["n"], "statementId": "st-1793972293434-508a"}
    got, calls, _ = prove_on(monkeypatch, "c5", cert)
    assert got == "proved" and [c["resume"] for c in calls] == [True]


def test_c4_s_open_leaves_make_a_residue_that_states_s6_s_notion_once():
    # open leaves under s6 each state s6's `…_J2`; a residue that leaves it out fails to compile on "Unknown
    # identifier", and the Genius is asked for ideas instead. The residue is
    # exactly the missing part of the signed statement's proof, so the notion stays in it, not on a row of its own
    from server import plans
    evs = calculus10()
    latest = {}
    for e in evs:
        if e["type"] == "subgoal":
            latest[e["node"]] = e
    leaves = [latest[n] for n in ("nd-1793974288247-ceb0", "nd-1793975057290-22c3", "nd-1793975057290-0c9d")]
    assert all(not l.get("ownDefs") for l in leaves)
    lean = plans.residue_lean(leaves, "claim_surface_area_of_gamma_answer_residue")
    assert plans.residue_refusal(leaves, lean) is None
    assert lean.count("def claim_surface_area_of_gamma_answer_J2") == 1
    assert lean.index("def claim_surface_area_of_gamma_answer_J2") < lean.index("theorem claim_surface_area_of_gamma_answer_residue")


def test_a_new_plan_s_step_does_not_take_the_name_of_an_earlier_plan_s_proved_step(monkeypatch):
    # answer 3's s3 and answer 2's s3 (proved and reused) must not both be `…_answer_s3`; an assembly holding both is
    # refused by Lean
    from agents import tree as T
    assert T.theorem_for("claim_x", "s3") == "claim_x_s3"
    assert T.theorem_for("claim_x", "s3", {"claim_x_s3"}) == "claim_x_s3_2"
    assert T.theorem_for("claim_x", "s3", {"claim_x_s3", "claim_x_s3_2"}) == "claim_x_s3_3"
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    st = asyncio.run(bus.state())
    parent = next(c for c in st["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")
    fact = {"claimId": "nd-old", "theorem": "claim_parent_s1", "fact": True,
            "lean": page_lean.page_file([], "theorem claim_parent_s1 : True := by\n  sorry")}
    llm = ctx["llm_for"]("formaliser")
    asyncio.run(driver.state_hidden(ctx, parent, statement, {"steps": [{"text": "a step"}]}, [{"item": "s1"}], [], [], {}, [],
                                    kept=[fact]))
    told = llm.calls[0]["last"]
    assert "item s1, theorem claim_parent_s1_2:" in told and "item s1, theorem claim_parent_s1:" not in told


def test_a_conditional_proof_resting_on_two_steps_of_one_name_keeps_the_earlier_plan_s():
    # answer 3's proof rests on answer 2's s3 (the caps, a proved fact) and its own s3,
    # both `claim_surface_area_of_gamma_answer_s3`; without the second the assembly compiles clean
    from agents import driver
    sub = lambda node, item, reply, seq: {"type": "subgoal", "claimId": "c", "node": node, "level": 1, "item": item,
                                          "replyId": reply, "theorem": f"claim_x_{item}", "statementId": "st", "state": "closed",
                                          "seq": seq}
    # the newer plan's steps listed first: the earlier one is kept by when the node was made, not by its place
    subs = [sub("nd-100-a", "s2", "r2", 1), sub("nd-100-b", "s3", "r2", 2), sub("nd-900-c", "s3", "r3", 3),
            sub("nd-900-d", "s4", "r3", 4)]
    cond = {"type": "search", "id": "se-1", "claimId": "c", "statementId": "st", "status": "conditional", "solution": "…",
            "assumes": ["nd-900-d", "nd-900-c", "nd-100-a", "nd-100-b"], "seq": 5}
    again = driver.doubled_steps([cond], subs, "c", "st")
    assert again["assumes"] == ["nd-900-d", "nd-100-a", "nd-100-b"] and again["replaces"] == "se-1"
    assert "claim_x_s3 named twice" in again["note"]
    assert driver.doubled_steps([{**cond, "assumes": again["assumes"]}], subs, "c", "st") is None


def test_the_record_invariants_group_a_name_two_nodes_hold_and_rows_with_two_toolkits():
    # only a name held by two or more nodes of one row's tree on one statement
    # needs Lean; a superseded node is left out
    import importlib.util
    spec = importlib.util.spec_from_file_location("ri", Path(__file__).parent.parent / "scripts" / "record-invariants.py")
    ri = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ri)
    sub = lambda node, theorem, state="closed", claim="c": {"type": "subgoal", "node": node, "claimId": claim, "statementId": "st",
                                                            "theorem": theorem, "lean": f"-- {node}", "state": state}
    evs = [sub("n1", "x_s3"), sub("n2", "x_s3"), sub("n3", "x_s4"), sub("n4", "x_s4", "superseded"), sub("n5", "x_s3", claim="d")]
    groups = ri.name_groups("p", evs)
    assert [(g["claim"], g["theorem"], [n["node"] for n in g["nodes"]]) for g in groups] == [("c", "x_s3", ["n1", "n2"])]
    kits = [{"type": "toolkit", "claimId": "c", "statementId": "st", "file": f} for f in ("a", "b", "a")]
    assert ri.toolkit_groups("p", kits) == [{"page": "p", "claim": "c", "statement": "st", "files": ["a", "b"]}]
    assert ri.toolkit_groups("p", kits[:1]) == []


def test_a_lemma_may_not_take_a_name_another_node_of_the_row_holds():
    # under the node `…_block` a planner may name a lemma `<row>_block_expansion`, the name of the level-1 lemma
    # `<row>` + `_block_expansion`: two statements by one name in one tree (record invariant 1)
    from agents import planner
    row = "claim_binomial_congruence_mod_p3"
    st = {"theorem": f"{row}_block", "lean": f"theorem {row}_block : True := by\n  sorry"}
    lemmas = [{"name": f"{row}_block_expansion", "statement": "True"}]
    why = planner.gates(st, lemmas, "", taken={f"{row}_block_expansion", row})
    assert why == f"{row}_block_expansion already names another step of this row's tree: name the lemma otherwise"
    other = planner.gates(st, [{"name": f"{row}_block_sum", "statement": "True"}], "", taken={f"{row}_block_expansion"})
    assert "already names" not in (other or "")


def test_a_residue_keeps_a_leafs_goal_whole_when_it_holds_a_named_argument():
    """A leaf's goal ends at its one `:= by sorry`, not at a `:=` inside it (`(M := R)`, `letI x := …`)."""
    from agents import page_lean
    from server import plans
    leaf = {"theorem": "c_s1", "lean": page_lean.page_file([], "theorem c_s1 (n : ℕ) : id (α := ℕ) n = n := by\n  sorry")}
    assert plans.residue_parts([leaf]) == ["(∀ (n : ℕ), id (α := ℕ) n = n)"]


# ---- a hidden step's decline put to the test ----

WORDS = "It is false as stated: at p = 0 the conclusion fails."


def decline_tree(attacks: dict, declines: dict, *, second=None):
    """A tree whose search on each step `declines` (a reply in words) as many times as listed, and whose attack returns
    `attacks[theorem]` in turn; every attack's lead is recorded."""
    from agents import tree as T
    bus = TreeBus(small_page())
    calls = []

    async def attack(t, node, lead=""):
        calls.append(("attack", node["theorem"], lead))
        w = attacks.get(node["theorem"]) or []
        return w.pop(0) if w else None

    async def search_(t, node):
        calls.append(("search", node["theorem"], node.get("_round")))
        left = declines.get(node["theorem"], 0)
        if left:
            declines[node["theorem"]] = left - 1
            from agents.views import output_event
            out = await bus.append(output_event(WORDS, "prover", "cp", tool="prover turn 1, declined"))
            return await bus.append({"type": "search", "id": f"se-{len(calls)}", "claimId": "cp", "node": node["node"],
                                     "statementId": f"st-{node['node']}", "status": "stopped", "file": out["id"],
                                     "lastMessage": "declined: " + WORDS, "declined": WORDS})
        return {"status": "closed", "solution": f"theorem {node['theorem']} : True := trivial"}

    async def plan(t, node):
        calls.append(("plan", node["theorem"]))
        return None

    async def restate(t, node, witness, planner=False):
        calls.append(("restate", node["theorem"]))
        return node["lean"] + " -- restated"

    falses = []

    async def on_false(t, node, witness):
        falses.append((node["theorem"], witness))
    # a kernel, as a live tree has: the tree has Lean read each file it will join as a Part (recorded outlines here)
    t = T.Tree({"bus": bus, "kernel": TreeKernel()}, {"id": "cp", "ref": "c1"}, {"id": "st-p", "theorem": "p", "lean": "theorem p : True := by\n  sorry"},
               reply={"id": "rp1"}, slots=asyncio.Semaphore(4), attack=attack, search=search_, plan=plan, restate=restate,
               recheck=on_false, on_false=on_false, second=second)
    return t, bus, calls, falses


def test_a_decline_is_attacked_with_the_prover_s_words_and_a_confirmed_witness_restates_then_ends_the_step():
    # (a) the first attack finds nothing; the search declines; the attack with the words confirms: stated again once,
    # and attacked again as any restated step is; that attack confirms too: false, its sibling stopped
    t, bus, calls, falses = decline_tree({"p_s1": [None, "p = 0", "p = 2"]}, {"p_s1": 1})
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    b = t.new_node(level=1, theorem="p_s2", lean="theorem p_s2 : True := by\n  sorry", title="b", origin="answer", item="s2")
    b["state"] = "searching"
    got = asyncio.run(t.run(a))
    assert got == "false", (calls, a.get("why"), a.get("state"))
    mine = [c for c in calls if c[1] == "p_s1"]
    assert mine == [("attack", "p_s1", ""), ("search", "p_s1", 1), ("attack", "p_s1", WORDS), ("restate", "p_s1"),
                    ("attack", "p_s1", "")], mine
    assert a["restated"] and a["state"] == "false" and falses == [("p_s1", "p = 2")] and b["state"] == "stopped"
    # one such attack per node and run: the restated step that declines again goes on to its plan
    t, bus, calls, falses = decline_tree({"p_s1": [None, "p = 0", None]}, {"p_s1": 2})
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    assert asyncio.run(t.run(a)) == "open" and falses == []
    assert [c[0] for c in calls] == ["attack", "search", "attack", "restate", "attack", "search", "plan"], calls


def test_a_decline_the_attack_cannot_refute_goes_to_the_second_round_whose_sheet_is_told_the_words():
    # (b) no witness: the second round, its sheet's writer told the prover's words as words
    from agents import driver, sheet
    told = []

    async def second(t, node):
        att = await driver.last_attempt(bus_[0], "cp", node["node"])
        told.append(sheet.request({"theorem": node["theorem"], "lean": node["lean"]}, attempt=att)[1]["content"])
        return True
    bus_ = []
    t, bus, calls, _ = decline_tree({}, {"p_s1": 1}, second=second)
    bus_.append(bus)
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    assert asyncio.run(t.run(a)) == "closed"
    assert [c[0] for c in calls] == ["attack", "search", "attack", "search"] and calls[2][2] == WORDS and calls[3][2] == 2
    assert "with a reply in words, with no Lean file" in told[0] and WORDS in told[0] and "```lean\n" + WORDS not in told[0]


def test_no_decline_no_second_attack_and_a_decline_in_a_later_round_goes_on_to_the_plan():
    # (c) a search that does not decline is attacked once; a decline in a later round is not attacked again
    t, bus, calls, _ = decline_tree({}, {})
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    assert asyncio.run(t.run(a)) == "closed" and [c[0] for c in calls] == ["attack", "search"]

    async def second(t, node):
        return True
    t, bus, calls, _ = decline_tree({}, {"p_s1": 4}, second=second)
    a = t.new_node(level=1, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="a", origin="answer", item="s1")
    asyncio.run(t.run(a))
    assert [c[0] for c in calls] == ["attack", "search", "attack", "search", "search", "search", "plan"], calls


def test_a_tree_the_row_s_search_outran_ends_superseded_without_a_residue(monkeypatch):
    """`driver.plan_beside`: the row's next contexts proved it while its plan's steps were searched; the tree is cancelled
    as the row was proved without it, not as a Stop: its live nodes superseded, no residue made."""
    driver, ctx, bus, kernel = tree_ctx(monkeypatch, signed_parent_page(adopted=False))
    base = driver.tree_callbacks

    def hanging(ctx_, parent, statement, reply):
        cbs = base(ctx_, parent, statement, reply)

        async def forever(t, node):
            await asyncio.sleep(60)
        return {**cbs, "search": forever}
    monkeypatch.setattr(driver, "tree_callbacks", hanging)
    made = []
    monkeypatch.setattr(driver, "make_residue", lambda *a, **kw: made.append(1) or asyncio.sleep(0))
    page = fold(bus.evs)
    parent = next(c for c in page["claims"] if c["id"] == "cp")
    statement = next(e for e in bus.evs if e["id"] == "stp")

    async def go():
        task = asyncio.create_task(driver.work_tree(ctx, parent, statement, parent, page["claims"], cands=[], stubs=[],
                                                    run_parent=None, beside=True))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if any(n.get("state") == "searching" for n in (fold(bus.evs)["claims"][0]["record"].get("tree") or {}).get("nodes") or []):
                break
        ctx.setdefault("outrun", set()).add("cp")
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    nodes = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]
    states = [(n["state"], n.get("why")) for n in nodes]
    assert ("superseded", "the row was proved without it") in states and not any(st in ("open", "searching") for st, _ in states), states
    assert made == []
