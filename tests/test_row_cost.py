"""A row's cost: a job's `told` counts every dollar charged inside its calls, a stopped call's estimate and a
slow reply's cut-off included, and the fold sums every job of a row, stopped and failed ones too."""

import asyncio

import pytest

from agents.ledger import Ledger
from agents.told import Counting, Told
from server.store import spent_of


class Charging:
    """A model client that charges its ledger as agents/llm.py does: `cut` partial charges first (a slow reply asked
    again), then the reply, or a stop after the partial charges."""

    def __init__(self, ledger: Ledger, *, cut: list[float] = (), cost: float = 0.0, stop: bool = False, ledgerless: bool = False):
        self.ledger, self.cut, self.cost, self.stop, self.ledgerless = ledger, list(cut), cost, stop, ledgerless

    async def chat(self, messages, **kw):
        for c in self.cut:
            self.ledger.charge({"cost": c, "cost_estimated": True}, "t", 1.0)
        if self.stop:
            raise asyncio.CancelledError()
        if not self.ledgerless:
            self.ledger.charge({"cost": self.cost}, "t", 1.0)
        return {"content": "ok", "cost": self.cost}


MSG = [{"role": "user", "content": "hi"}]


def test_a_reply_counts_once():
    told = Told()
    asyncio.run(Counting(Charging(Ledger(), cost=0.25), told).chat(MSG))
    assert (told.calls, round(told.cost, 4), told.stopped) == (1, 0.25, 0)


def test_a_slow_cut_and_its_retry_both_count():
    told = Told()
    asyncio.run(Counting(Charging(Ledger(), cut=[0.1], cost=0.25), told).chat(MSG))
    assert (told.calls, round(told.cost, 4)) == (1, 0.35)


def test_a_stopped_call_is_charged_to_the_job():
    told, ledger = Told(), Ledger()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(Counting(Charging(ledger, cut=[0.07], stop=True), told).chat(MSG))
    assert (told.calls, round(told.cost, 4), told.stopped) == (1, 0.07, 1)
    assert told.event()["stopped"] == 1
    assert round(ledger.cost_usd, 4) == 0.07


def test_a_client_without_a_ledger_counts_the_replys_cost():
    told = Told()
    asyncio.run(Counting(Charging(Ledger(), cost=0.2, ledgerless=True), told).chat(MSG))
    assert round(told.cost, 4) == 0.2


def test_a_nodes_client_inside_a_rows_counts_in_both():
    """A tree node's job wraps the row job's client (agents/driver.begin_told): both tolds see the call, once each."""
    row, node = Told(), Told()
    asyncio.run(Counting(Counting(Charging(Ledger(), cut=[0.05], cost=0.1), row), node).chat(MSG))
    assert round(row.cost, 4) == round(node.cost, 4) == 0.15


def test_spent_sums_every_job_of_a_row():
    tolds = [{"cost": 0.5, "calls": 4, "status": "proved"}, {"cost": 0.2, "calls": 2, "status": "cancelled", "stopped": 1},
             {"cost": 0.1, "calls": 1, "status": "failed: KernelDown"}]
    assert spent_of(tolds) == {"cost": 0.8, "calls": 7, "jobs": 3, "stoppedJobs": 1, "failedJobs": 1, "stoppedCalls": 1}
    assert spent_of([]) is None


def test_the_fold_keeps_a_nodes_told_off_the_rows_sum(tmp_path):
    from server.store import PageStore
    from tests.test_store import stroke
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "driver", "t0": 1}
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ["s-1"], "prose": "the arc", "short": "arc", "kind": "claim", **base})
    told = lambda i, cost, **kw: {**base, "type": "told", "id": i, "claimId": "c-arc", "lane": "formal", "verb": "prove", "agent": "Formaliser",
                                  "status": "cancelled", "seconds": 1.0, "calls": 1, "cost": cost, "prompt": "", "pulled": [],
                                  "told": {"index": [], "definitions": [], "notes": [], "chars": 0}, **kw}
    st.append(told("td1", 0.4, stopped=1))
    st.append(told("td2", 0.3, node="n1", verb="node"))
    rec = st.state()["claims"][0]["record"]
    assert rec["spent"] == {"cost": 0.4, "calls": 1, "jobs": 1, "stoppedJobs": 1, "failedJobs": 0, "stoppedCalls": 1}


def test_page_costs_names_the_jobs_the_errors_and_the_stops(tmp_path):
    from agents.chair import costs_tool
    from server.store import PageStore
    from tests.test_store import stroke
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "driver", "t0": 1792232362390}
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ["s-1"], "prose": "the arc", "short": "arc", "kind": "claim", **base})
    told = lambda i, cost, status, **kw: {**base, "type": "told", "id": i, "claimId": "c-arc", "lane": "formal", "verb": "prove",
                                          "agent": "Formaliser", "status": status, "seconds": 9.0, "calls": 3, "cost": cost, "prompt": "",
                                          "pulled": [], "told": {"index": [], "definitions": [], "notes": [], "chars": 0}, **kw}
    for k in range(3):
        st.append({**base, "type": "search", "id": f"se-{k}", "claimId": "c-arc", "status": "running", "turn": k + 1, "maxTurns": 10,
                   "lastMessage": "Arc.lean:4:2: error: unknown identifier 'Finset.arc_le'\nmore"})
    st.append(told("td1", 0.6, "cancelled", stopped=1))
    st.append(told("td2", 0.2, "failed: KernelDown"))
    st.append({**base, "type": "told", "id": "td3", "claimId": "", "lane": "chair", "agent": "Chair", "verb": "say", "status": "answered",
               "seconds": 2.0, "calls": 1, "cost": 0.05, "prompt": "", "pulled": [], "told": {"index": [], "definitions": [], "notes": [], "chars": 0}})

    class B:
        async def events(self):
            return list(st.events)

        async def state(self):
            return st.state()
    tool = costs_tool(B())
    row = str(asyncio.run(tool.handler({"ref": "c1"})))
    assert "$0.80 over 2 jobs" in row and "1 cut by a stop" in row and "failed: KernelDown" in row
    assert "×3 unknown identifier 'Finset.arc_le'" in row
    page = str(asyncio.run(tool.handler({})))
    assert "c1 arc: $0.80, 2 jobs, 6 calls, 1 stopped, 1 failed" in page and "On no row: Chair say $0.05" in page


# ---- where the money went ----

class Tagged(Charging):
    """Charges its ledger under the call's own tag, as agents/llm.py does."""

    async def chat(self, messages, **kw):
        for c in self.cut:
            self.ledger.charge({"cost": c}, kw.get("tag", ""), 1.0)
        if self.stop:
            raise asyncio.CancelledError()
        self.ledger.charge({"cost": self.cost}, kw.get("tag", ""), 1.0)
        return {"content": "ok", "cost": self.cost}


def test_a_jobs_money_is_kept_by_purpose_a_stopped_call_and_a_nodes_too():
    row, node, ledger = Told(), Told(), Ledger()
    asyncio.run(Counting(Tagged(ledger, cost=0.4), row).chat(MSG, tag="planner.sheet"))
    asyncio.run(Counting(Counting(Tagged(ledger, cost=0.01), row), node).chat(MSG, tag="prover"))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(Counting(Tagged(ledger, cut=[0.2], stop=True), row).chat(MSG, tag="planner.toolkit"))
    asyncio.run(Counting(Tagged(ledger, cost=0.05), row).chat(MSG))
    ev = row.event()["byPurpose"]
    assert list(ev) == ["planner.sheet", "planner.toolkit", "untagged", "prover"]
    assert ev["planner.toolkit"] == {"calls": 1, "cost": 0.2, "seconds": 1.0} and ev["prover"] == {"calls": 1, "cost": 0.01, "seconds": 1.0}
    assert round(sum(v["cost"] for v in ev.values()), 4) == round(row.cost, 4) == 0.66
    assert node.event()["byPurpose"] == {"prover": {"calls": 1, "cost": 0.01, "seconds": 1.0}}


def test_a_jobs_purposes_carry_tokens_seconds_model_and_effort():
    """The Prove forecast's token profile per stage: what the ledger was charged
    inside the call, cache reads and writes apart, on which model and at which effort."""
    class Usage(Tagged):
        model = "anthropic/claude-opus-5.5"

        async def chat(self, messages, **kw):
            self.ledger.charge({"prompt_tokens": 1000, "completion_tokens": 300, "cost": 0.02,
                                "prompt_tokens_details": {"cached_tokens": 800, "cache_write_tokens": 100},
                                "completion_tokens_details": {"reasoning_tokens": 200}}, kw.get("tag", ""), 2.5)
            return {"content": "ok", "cost": 0.02}
    node, row = Told(), Told()
    asyncio.run(Counting(Counting(Usage(Ledger()), row), node).chat(MSG, tag="planner.sheet", reasoning={"effort": "high"}))
    asyncio.run(Counting(Usage(Ledger()), node).chat(MSG, tag="planner.sheet", reasoning={"enabled": False}))
    bp = node.event()["byPurpose"]["planner.sheet"]
    assert bp == {"in": 2000, "cached": 1600, "cacheWrite": 200, "out": 600, "reasoning": 400, "seconds": 5.0,
                  "models": {"anthropic/claude-opus-5.5": 2}, "effort": "off", "calls": 2, "cost": 0.04}
    assert row.event()["byPurpose"]["planner.sheet"]["in"] == 1000           # the outer job counts its own call once


def _costs(evs, ref="c1", near=None):
    from agents.context import cost_lines
    from server.store import fold
    return cost_lines(evs, fold(evs), ref, near=near)


def _tree_page():
    """A row whose Prove was cancelled at a hold: s2 had ended its first search and was in its second round, s3 was being
    planned, s5 closed; the job's money by purpose; the prover guessed a name."""
    base = {"board": "t", "page": "1", "t0": 1792232362390, "ts": 1792232362390}
    ev = lambda **kw: {**base, "id": kw.pop("id"), **kw}
    told = lambda i, cost, status, **kw: ev(id=i, type="told", claimId="c-arc", author="driver", lane="formal", verb=kw.pop("verb", "prove"),
                                            agent="Formaliser", status=status, seconds=9.0, calls=3, cost=cost, prompt="", pulled=[],
                                            told={"index": [], "definitions": [], "notes": [], "chars": 0}, **kw)
    sub = lambda i, node, item, state, why=None, ts=1: ev(id=i, type="subgoal", claimId="c-arc", author="formaliser", node=node,
                                                          item=item, title=f"step {item}", theorem=f"arc_{item}", state=state,
                                                          **({"why": why} if why else {}), ts=base["ts"] + ts)
    return [
        {"type": "stroke", "id": "s-1", "board": "t", "page": "1", "author": "W", "t0": 1, "points": [[0, 0, 0.5, 0, 0, 1]], "seq": 1},
        ev(id="c-arc", type="claim", author="conjecturer", strokeIds=["s-1"], prose="the arc", short="arc", kind="claim"),
        sub("g1", "n2", "s2", "searching", ts=1), sub("g2", "n3", "s3", "searching", ts=1), sub("g3", "n5", "s5", "searching", ts=1),
        ev(id="se1", type="search", claimId="c-arc", node="n2", status="stopped", turn=10, maxTurns=10, note="the prover gave up",
           lastMessage="error: Unknown constant `Finset.arc_le`", ts=base["ts"] + 2),
        ev(id="se0", type="search", claimId="c-arc", node="n2", status="running", turn=3, maxTurns=10,
           lastMessage="error: Unknown identifier `ha`", ts=base["ts"] + 2),
        sub("g4", "n2", "s2", "searching", why="the planner writes a sheet after that failure", ts=3),
        ev(id="se2", type="search", claimId="c-arc", node="n5", status="closed", turn=1, maxTurns=10, ts=base["ts"] + 3),
        sub("g5", "n5", "s5", "closed", ts=4),
        sub("g6", "n3", "s3", "planning", ts=5),
        ev(id="ha1", type="halt", author="server", reason="cancelled at a hold", ts=base["ts"] + 9000),
        ev(id="cn1", type="cancel", author="driver", claimId="c-arc", lane="formal", ts=base["ts"] + 9500),
        sub("g7", "n2", "s2", "open", why="stopped while in its second round (the planner's sheet and toolkit, then 10 more turns)", ts=9600),
        sub("g8", "n3", "s3", "open", why="stopped", ts=9600),
        told("tn2", 0.5, "arc_s2: stopped while in its second round (the planner's sheet and toolkit, then 10 more turns)", node="n2", verb="node"),
        told("tn3", 0.9, "arc_s3: stopped", node="n3", verb="node"),
        told("tn5", 0.1, "arc_s5: closed", node="n5", verb="node"),
        told("tp", 1.6, "cancelled", byPurpose={"planner.sheet": {"calls": 2, "cost": 0.9}, "prover": {"calls": 40, "cost": 0.05},
                                                "critic.attack": {"calls": 3, "cost": 0.65}}),
        told("tf", 0.2, "awaiting signature", verb="formalise"),
    ]


def test_page_costs_says_where_the_money_went_and_what_the_stop_cut():
    near = lambda n: [{"name": "Finset.arc_le_of_le"}] if n == "Finset.arc_le" else []
    out = _costs(_tree_page(), near=near)
    assert "- $0.90 cheat sheets for the prover, by the planner (2 calls)" in out
    assert out.index("cheat sheets") < out.index("the Critic's attacks") < out.index("the prover's compile turns")
    assert "By purpose: not recorded for 1 of its jobs" in out                      # the formalise job, written before
    assert "- s2 (step s2): cut by a stop, while in its second round" in out
    assert "its searches: stopped after 10 of 10 turns (the prover gave up)" in out
    assert "- s3 (step s3): cut by a stop, while being planned one level down" in out       # an older record: from its states
    assert "- s5 (step s5): closed" in out
    assert out.index("- s3 ") < out.index("- s2 ") < out.index("- s5 ")                    # costliest first
    assert "Stopped 2024-" not in out and "the formal lane: cancelled at a hold." in out
    assert "`Finset.arc_le`: near it in the pinned Mathlib, Finset.arc_le_of_le" in out and "- `ha`" not in out
    assert "not a sign that Mathlib lacks the fact" in out
