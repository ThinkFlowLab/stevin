"""The Prove forecast's records: every first round before any sheet (5a), a
node's round and cost class, and the `forecast` event as the page keeps it."""

import asyncio

from tests.test_hidden_subgoals import make_tree, fold


def test_every_first_round_runs_before_any_sheet():
    T, t, bus, calls, _ = make_tree({"p_s1": {}, "p_s2": {}, "p_s3": {"search": True}})
    orig_attack = t.attack

    async def slow_attack(t_, node):            # s3's attack takes its time: s1's second round must wait for it
        if node["theorem"] == "p_s3":
            await asyncio.sleep(0.05)
        return await orig_attack(t_, node)

    async def second(t_, node):
        calls.append(("sheet", node["theorem"]))
        return True
    t.attack, t.second = slow_attack, second
    nodes = [t.new_node(level=3, theorem=f"p_s{i}", lean=f"theorem p_s{i} : True := by\n  sorry", title=f"s{i}", origin="answer",
                        item=f"s{i}") for i in (1, 2, 3)]

    async def go():
        return await asyncio.gather(*(t.run(n) for n in nodes))
    assert asyncio.run(go()) == ["open", "open", "closed"]
    first_sheet = calls.index(next(c for c in calls if c[0] == "sheet"))
    firsts = [i for i, c in enumerate(calls) if c == ("search", "p_s3")]
    assert firsts and firsts[0] < first_sheet                                   # s3's first round before s1's sheet
    waits = [e for e in bus.evs if e["type"] == "subgoal" and "waiting for every step's first round" in (e.get("why") or "")]
    assert waits, "the wait is visible on the node"
    rounds = [(e["theorem"], e.get("round")) for e in bus.evs if e["type"] == "subgoal" and e["state"] == "searching" and e.get("round")]
    assert ("p_s1", 1) in rounds and ("p_s1", 2) in rounds and ("p_s3", 1) in rounds and ("p_s3", 2) not in rounds
    cls = {n["theorem"]: n.get("costClass") for n in nodes}
    assert cls == {"p_s1": "round2-open", "p_s2": "round2-open", "p_s3": "round1-closed"}


def test_without_a_second_round_nothing_waits():
    T, t, bus, calls, _ = make_tree({"p_s1": {}, "p_s2": {"search": True}})
    nodes = [t.new_node(level=3, theorem=f"p_s{i}", lean=f"theorem p_s{i} : True := by\n  sorry", title=f"s{i}", origin="answer",
                        item=f"s{i}") for i in (1, 2)]

    async def go():
        return await asyncio.gather(*(t.run(n) for n in nodes))
    assert asyncio.run(go()) == ["open", "closed"]
    assert not t.firsts and nodes[0]["costClass"] == "round1-open"


def test_a_stopped_node_is_censored():
    from agents.forecast_rates import node_class
    assert node_class({"state": "open", "why": "stopped while in its first search"}, 0, False) == "censored"
    assert node_class({"state": "open", "fault": {"cls": "service"}}, 0, True) == "round2-open"     # it spent its rounds
    assert node_class({"state": "restating"}, 0, False) == "censored"
    assert node_class({"state": "planned"}, 4, True) == "split"


# ---- the `forecast` event on the record ----

def _fc(i, verdict, sign=None, stage="plan", ts=10, **kw):
    return {"board": "t", "page": "1", "ts": ts, "t0": ts, "seq": ts, "type": "forecast", "id": f"fc{i}", "claimId": "cp", "replyId": "rp1",
            "author": "driver", "stage": stage, "verdict": verdict, "sign": sign, "line": f"{verdict} · $1.00–$9.00 to come",
            "p10": 1.0, "p50": 4.0, "p90": 9.0, **kw}


def test_a_forecast_folds_onto_its_answer_and_a_later_one_replaces_the_shown_line():
    from tests.test_hidden_subgoals import small_page
    evs = small_page() + [_fc(1, "fits before the hold"),
                          _fc(2, "likely past the hold", "warn", stage="first", ts=11, costly={"s1": {"why": "failed its first round", "cost": 0.45, "predicted": False}})]
    rec = next(c for c in fold(evs)["claims"] if c["id"] == "cp")["record"]
    a = next(x for x in rec["answers"] if x["id"] == "rp1")
    assert a["forecast"]["verdict"] == "likely past the hold" and a["forecast"]["sign"] == "warn" and a["forecast"]["count"] == 2
    assert [v["verdict"] for v in a["forecast"]["verdicts"]] == ["fits before the hold", "likely past the hold"]
    assert a["steps"][0]["costly"] == {"why": "failed its first round", "cost": 0.45, "predicted": False}
    assert "costly" not in a["steps"][1]


def test_a_forecast_survives_a_reload_and_carries_no_mark(tmp_path):
    from server.store import PageStore, validate
    from tests.test_hidden_subgoals import small_page
    st = PageStore(tmp_path, "t", "1")
    for e in small_page():
        st.append({k: v for k, v in e.items() if k not in ("seq", "ts")})
    st.append({k: v for k, v in _fc(1, "not today", "cross").items() if k not in ("seq", "ts")})
    again = PageStore(tmp_path, "t", "1")
    rec = next(c for c in again.state()["claims"] if c["id"] == "cp")["record"]
    assert next(x for x in rec["answers"] if x["id"] == "rp1")["forecast"]["sign"] == "cross"
    assert validate({**_fc(2, "x"), "marks": ["proved"]}) is not None          # no event may carry a mark
    assert validate({**_fc(3, "x"), "node": "nd-1"}) is not None               # a node's events are filed apart
    assert validate({**_fc(4, "x"), "sign": "green"}) is not None


def test_the_next_ideas_is_told_the_verdict_and_the_costly_steps():
    from agents.context import outcome_block
    from agents.driver import costly_before
    from tests.test_hidden_subgoals import small_page
    evs = small_page() + [_fc(1, "not today", "cross", stage="end", ended={"band": "beyond", "cost": 14.06, "status": "cancelled"},
                              costly={"s1": {"why": "split into 8", "cost": 1.11, "predicted": False}})]
    st = fold(evs)
    cur = next(c for c in st["claims"] if c["id"] == "cp")
    nodes = [{"node": "n1", "level": 1, "item": "s1", "replyId": "rp1", "state": "planned", "title": "Easy"}]
    block = outcome_block(cur, st["claims"], nodes)
    assert "its last forecast (red cross): not today, $4.00 likely to come; it ended beyond at $14.06" in block
    assert "costly: c1.1 Easy: split into 8, $1.11" in block
    assert costly_before(cur["record"])
    assert not costly_before(next(c for c in fold(small_page())["claims"] if c["id"] == "cp")["record"])


def test_the_chair_reads_each_forecast_in_the_timeline():
    from server.timeline import lines_of
    from tests.test_hidden_subgoals import small_page
    out = "\n".join(x[2] for x in lines_of(small_page() + [_fc(1, "likely past the hold", "warn", stage="first")]))
    assert "forecast (first) of" in out and "[warning sign]" in out and "likely past the hold" in out


# ---- the toolkit's money, and the coverage lookup ----

def test_a_toolkit_counts_every_turn_of_its_tool_loop():
    from agents.ledger import Ledger, tally
    from agents.told import Counting, Told
    from tests.test_row_cost import Tagged, MSG
    node, ledger = Told(), Ledger()

    async def go():
        with tally() as t:
            for _ in range(3):              # three turns of a tool loop, only the last one's reply "cost" travels
                await Counting(Tagged(ledger, cost=0.2), node).chat(MSG, tag="planner.toolkit")
        return t.cost
    assert round(asyncio.run(go()), 4) == 0.6 and round(node.cost, 4) == 0.6


class Canned:
    """A model client that answers each call from a list, as a tool loop sees it."""
    model = "deepseek/deepseek-v4.1-flash"

    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    async def chat(self, messages, **kw):
        self.sent.append((messages, kw))
        return {"content": self.replies.pop(0) if self.replies else "", "cost": 0.001}


def _tools():
    from agents.tools import Tool

    async def search(args):
        return "Nat.Prime.two_le : 2 ≤ p"
    return [Tool("mathlib.search", search, counted=True, description="find Mathlib declarations", pool="lean")]


def _node():
    return {"node": "n1", "theorem": "p_s1", "title": "Easy", "lean": "theorem p_s1 (p : ℕ) (hp : p.Prime) : 2 ≤ p := by\n  sorry"}


def test_a_coverage_call_is_parsed_and_reasoning_is_off():
    from agents import coverage
    llm = Canned(['{"tool": "mathlib.search", "args": {"query": "prime two le"}}',
                  '{"coverage": "present", "declarations": ["Nat.Prime.two_le"], "why": "stated as is"}'])
    got = asyncio.run(coverage.lookup(llm, _tools(), _node(), area="Algebra", log=lambda *a: None))
    assert got == {"call": "present", "declarations": ["Nat.Prime.two_le"], "why": "stated as is"}
    assert all(kw.get("reasoning") == {"enabled": False} and kw.get("tag") == "coverage" for _, kw in llm.sent)
    assert "theorem p_s1 (p : ℕ) (hp : p.Prime) : 2 ≤ p" in llm.sent[0][0][1]["content"]
    assert asyncio.run(coverage.lookup(Canned(["I cannot tell."]), _tools(), _node(), log=lambda *a: None)) is None


def test_the_tree_records_the_call_and_a_missing_call_is_a_predicted_costly():
    from agents import forecast as F
    T, t, bus, calls, _ = make_tree({"p_s1": {"search": True}, "p_s2": {}})

    async def cov(t_, node):
        return {"call": "missing" if node["theorem"] == "p_s2" else "present", "declarations": [], "why": "w"}
    t.coverage = cov
    nodes = [t.new_node(level=3, theorem=f"p_s{i}", lean=f"theorem p_s{i} : True := by\n  sorry", title=f"s{i}", origin="answer",
                        item=f"s{i}") for i in (1, 2)]

    async def go():
        return await asyncio.gather(*(t.run(n) for n in nodes))
    asyncio.run(go())
    view = fold(bus.evs)["claims"][0]["record"]["tree"]["nodes"]
    assert {n["theorem"]: (n.get("coverage") or {}).get("call") for n in view} == {"p_s1": "present", "p_s2": "missing"}
    got = F.costly_steps([{**n, "level": 1} for n in view])
    assert got["s2"]["predicted"] and "s1" not in got

    async def broken(t_, node):
        raise RuntimeError("no service")
    T, t2, bus2, _, _ = make_tree({"p_s1": {"search": True}})
    t2.coverage = broken
    n = t2.new_node(level=3, theorem="p_s1", lean="theorem p_s1 : True := by\n  sorry", title="s1", origin="answer", item="s1")
    assert asyncio.run(t2.run(n)) == "closed" and "coverage" not in n


def test_the_forecast_draws_a_step_from_its_calls_rates():
    from tests.test_forecast import rates, fc
    from agents import forecast as F
    r = rates(q1=0.0, splits=False)
    r["pools"]["cheap"]["coverage"] = {"present": {"round1-closed": 20}, "missing": {"round2-open": 20}}
    present = fc([F.Step(f"s{i}", coverage="present") for i in range(1, 5)], r=r, fixed_spent=5.0)
    missing = fc([F.Step(f"s{i}", coverage="missing") for i in range(1, 5)], r=r, fixed_spent=5.0)
    assert present["p50"] < 0.3 < 4.0 < missing["p50"]
