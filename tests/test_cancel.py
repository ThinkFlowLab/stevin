"""A verb tapped on a lane that is already busy is an undo.

The log is never rewritten, so a `cancel` event names the taps it withdraws and the fold leaves out what that lane wrote
in between (`store.withdrawn`). What it may take back is the agent's own work: a kernel certificate, its breakdown, a
verified citation and the mathematician's signature are not the agent's to withdraw.
"""

import pytest

from server.marks import active_notes, mark_of
from server.store import PageStore, validate, withdrawn

B = {"board": "t", "page": "1", "author": "a"}
_clock = [1000]


def at(**ev):
    """One event, stamped a tick later than the last: `since` bounds a cancel by wall clock, so order must be real."""
    _clock[0] += 10
    return {**B, "t0": _clock[0], **ev}


def page(tmp_path, kind="claim"):
    _clock[0] = 1000
    st = PageStore(tmp_path, "t", "1")
    st.append(at(type="stroke", id="s1", points=[[1, 2, 0.5, 0, 0, 0]], color="#111", width=2))
    st.append(at(type="claim", id="c1", strokeIds=["s1"], prose="x + 1 > 0", short="arc", kind=kind))
    return st


def statement(sid, version=1):
    return at(type="statement", id=sid, claimId="c1", author="formaliser", version=version,
            name=f"CArcV{version}", theorem="claim_arc", readback=f"reading {version}",
            lean="import Mathlib\n\ntheorem claim_arc : True := by\n  sorry\n")


def test_the_event_is_validated_like_any_other():
    ok = {**B, "type": "cancel", "id": "cn1", "claimId": "c1", "lane": "formal", "requestIds": ["rq1"]}
    assert validate(ok) is None
    assert "lane" in validate({**ok, "lane": "proving"})
    assert "requestIds" in validate({**ok, "requestIds": "rq1"})
    assert "claimId" in validate({k: v for k, v in ok.items() if k != "claimId"})
    assert validate({**ok, "requestIds": []}) is None            # a job nobody asked for may still be stopped


def test_a_tap_on_a_busy_lane_takes_the_row_back_to_where_it_was(tmp_path):
    st = page(tmp_path)
    st.append(at(type="request", id="rq1", claimId="c1", verb="formalise"))
    st.append(statement("st1"))
    st.append(at(type="signature", id="sg1", claimId="c1", statementId="st1", signer="author1"))
    st.append(at(type="search", id="se0", claimId="c1", statementId="st1", author="server",
                 status="ready", turn=0, maxTurns=40, note="signed · tap prove to search"))
    before = st.state()["claims"][0]

    # the prove tap, two turns of it, and the second tap that undoes it
    since = _clock[0] + 1                       # when the driver started the job the second tap will undo
    st.append(at(type="request", id="rq2", claimId="c1", verb="prove"))
    for n, sid in ((1, "se1"), (2, "se2")):
        st.append(at(type="search", id=sid, claimId="c1", statementId="st1", author="formaliser",
                     status="running", turn=n, maxTurns=40, note=f"turn {n}"))
    # mid turn 3: the note search.working() opens before a wait, which its own turn's record has not yet closed
    st.append(at(type="progress", id="pg1", claimId="c1", author="Formaliser", agent="Formaliser",
                 lane="formal", text="proof search · turn 3 of 40 · at the kernel"))
    busy = st.state()["claims"][0]
    assert busy["record"]["search"]["status"] == "running" and busy["record"]["notes"]

    st.append(at(type="request", id="rq3", claimId="c1", verb="prove"))        # the second tap
    st.append(at(type="cancel", id="cn1", claimId="c1", lane="formal", requestIds=["rq2", "rq3"], since=since))
    after = st.state()["claims"][0]

    assert after["record"]["search"] == before["record"]["search"]      # back to "signed · tap prove to search"
    assert after["smallPrint"] == before["smallPrint"] and after["marks"] == before["marks"]
    assert after["record"]["notes"] == []                               # nothing is shown as working any more
    assert after["record"]["statement"]["id"] == "st1"                  # the signed statement is untouched
    assert [r["id"] for r in after["record"]["requests"]] == ["rq1"]    # neither tap is left for a later session


def test_a_cancelled_formalise_leaves_the_statement_that_stood_before_it(tmp_path):
    st = page(tmp_path)
    st.append(at(type="request", id="rq1", claimId="c1", verb="formalise"))
    st.append(statement("st1", version=1))
    since = _clock[0] + 1                       # the re-formalisation job begins here
    st.append(at(type="request", id="rq2", claimId="c1", verb="reformalise"))
    st.append(statement("st2", version=2))                              # it landed, and then was undone
    st.append(at(type="cancel", id="cn1", claimId="c1", lane="formal", requestIds=["rq2"], since=since))
    rec = st.state()["claims"][0]["record"]
    assert rec["statement"]["id"] == "st1" and rec["statement"]["readback"] == "reading 1"


def test_what_the_kernel_and_the_mathematician_wrote_is_not_the_agents_to_withdraw(tmp_path):
    st = page(tmp_path)
    st.append(statement("st1"))
    st.append(at(type="signature", id="sg1", claimId="c1", statementId="st1", signer="author1"))
    since = _clock[0] + 1               # the window covers everything the job could have written
    st.append(at(type="request", id="rq1", claimId="c1", verb="prove"))
    st.append(at(type="certificate", id="ce1", claimId="c1", statementId="st1", author="kernel",
                 accepted=True, steps=[{"name": n, "ok": True} for n in
                                       ("build_solution", "statement_match", "axioms", "replay_kernel", "replay_leanchecker")],
                 seconds={"comparator": 1.0}, axioms=["propext"], solution="import Mathlib\n",
                 env={"toolchain": "leanprover/lean4:v4.35.0", "mathlib": "0" * 40}))
    st.append(at(type="breakdown", id="bd1", claimId="c1", certificateId="ce1", author="critic", text="it holds"))
    st.append(at(type="cancel", id="cn1", claimId="c1", lane="formal", requestIds=["rq1"], since=since))
    c = st.state()["claims"][0]
    assert c["marks"] == ["proved"] and c["complete"] is True           # the kernel's word stands
    assert c["record"]["signature"]["signer"] == "author1"
    assert c["record"]["certificate"]["id"] == "ce1" and c["record"]["breakdown"]["id"] == "bd1"


def test_a_cancel_touches_one_lane_and_leaves_the_others_working(tmp_path):
    st = page(tmp_path, kind="question")
    for lane, agent in (("formal", "Formaliser"), ("genius", "Genius")):
        st.append(at(type="progress", id=f"pg-{lane}", claimId="c1", author=agent, agent=agent,
                     lane=lane, text=f"{lane} at work"))
    st.append(at(type="cancel", id="cn1", claimId="c1", lane="genius", requestIds=[]))
    notes = st.state()["claims"][0]["record"]["notes"]
    assert [n["lane"] for n in notes] == ["formal"]                     # the Genius's note is closed, the Formaliser's is not


def test_a_cancel_takes_back_the_job_s_own_life_and_no_more():
    events = [{"id": "rq0", "type": "request", "claimId": "c1", "verb": "prove", "t0": 100},
              {"id": "seOLD", "type": "search", "claimId": "c1", "author": "formaliser", "t0": 110},   # an earlier job's
              {"id": "rq1", "type": "request", "claimId": "c1", "verb": "prove", "t0": 200},
              {"id": "se1", "type": "search", "claimId": "c1", "author": "formaliser", "t0": 210},     # this job's
              {"id": "other", "type": "search", "claimId": "c2", "author": "formaliser", "t0": 215},   # another claim
              {"id": "ce1", "type": "certificate", "claimId": "c1", "author": "kernel", "t0": 220},    # never withdrawn
              {"id": "cn1", "type": "cancel", "claimId": "c1", "lane": "formal", "requestIds": ["rq0", "rq1"],
               "since": 200, "t0": 230},
              {"id": "se2", "type": "search", "claimId": "c1", "author": "formaliser", "t0": 300}]     # a later job's
    # both taps are withdrawn, but only what ran after `since` — not the earlier job's work, and never the kernel's
    assert withdrawn(events) == {"rq0", "rq1", "se1"}
    assert withdrawn([e for e in events if e["type"] != "cancel"]) == set()


def test_a_cancel_never_takes_back_what_the_server_wrote():
    """The server freezes a signed statement as a kernel challenge and appends `search ready` (R-10, R-14). That follows
    a signature, not a tap: a cancel that swallows it leaves the row at "signed · freezing the statement" for good, and
    every later tap answers "awaiting signature"."""
    events = [{"id": "rq1", "type": "request", "claimId": "c1", "verb": "prove", "t0": 100},
              {"id": "seReady", "type": "search", "claimId": "c1", "author": "server", "status": "ready", "t0": 150},
              {"id": "se1", "type": "search", "claimId": "c1", "author": "formaliser", "t0": 160},
              {"id": "cn1", "type": "cancel", "claimId": "c1", "lane": "formal", "requestIds": ["rq1"],
               "since": 100, "t0": 200}]
    assert withdrawn(events) == {"rq1", "se1"}


def test_a_cancel_without_a_start_withdraws_only_the_taps():
    events = [{"id": "rq1", "type": "request", "claimId": "c1", "verb": "prove", "t0": 100},
              {"id": "se1", "type": "search", "claimId": "c1", "author": "formaliser", "t0": 110},
              {"id": "cn1", "type": "cancel", "claimId": "c1", "lane": "formal", "requestIds": ["rq1"], "t0": 200}]
    assert withdrawn(events) == {"rq1"}


def test_a_second_tap_on_re_formalize_takes_back_the_gap_it_was_writing(tmp_path):
    """A `gap` is the formal lane's own work, like a statement: a cancel of the job that wrote it leaves it out."""
    st = page(tmp_path)
    st.append(at(type="request", id="rq1", claimId="c1", verb="formalise"))
    st.append(statement("st1"))
    since = _clock[0] + 1
    st.append(at(type="request", id="rq2", claimId="c1", verb="reformalise"))
    st.append(at(type="gap", id="gp1", claimId="c1", author="formaliser", text="a notion of the area of a triangle", version=2))
    assert st.state()["claims"][0]["smallPrint"] == "not formalised: Mathlib lacks a notion of the area of a triangle"
    st.append(at(type="cancel", id="cn1", claimId="c1", lane="formal", requestIds=["rq2"], since=since))
    c = st.state()["claims"][0]
    assert withdrawn(st.events) >= {"rq2", "gp1"}
    assert c["smallPrint"] == "statement awaits signature" and c["record"]["gap"] is None


def test_a_cancel_never_takes_back_the_record_of_what_the_job_was_told(tmp_path):
    st = page(tmp_path)
    st.append(at(type="request", id="rq1", claimId="c1", verb="prove"))
    st.append(statement("st1"))
    st.append(at(type="told", id="td1", claimId="c1", author="driver", lane="formal", verb="prove", agent="Formaliser", status="cancelled",
                 seconds=2.0, calls=1, cost=0.001, requestId="rq1", told={"index": [], "definitions": [], "notes": [], "chars": 10}, pulled=[], prompt="p"))
    st.append(at(type="cancel", id="cn1", claimId="c1", lane="formal", requestIds=["rq1"], since=1005))
    gone = withdrawn(st.events)
    assert "st1" in gone and "td1" not in gone
    assert [t["status"] for t in st.state()["claims"][0]["record"]["told"]] == ["cancelled"]


# ---- continuing after a cancel: what a cancel at a hold leaves half done, a tap finishes ----

async def test_a_tap_on_a_proved_row_whose_breakdown_was_cancelled_writes_it(tmp_path, monkeypatch):
    """The kernel accepted the proof, the Critic's breakdown was held and then cancelled with all agent work; a later
    prove tap must not answer "already proved" and leave the row at "breakdown pending" for good."""
    from agents import driver
    st = page(tmp_path)
    st.append(statement("st1"))
    st.append(at(type="signature", id="sg1", claimId="c1", statementId="st1", signer="author1"))
    steps = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
    st.append(at(type="certificate", id="ce1", claimId="c1", statementId="st1", author="kernel", accepted=True, steps=steps,
                 solution="theorem claim_arc : True := trivial", env={"toolchain": "t", "mathlib": "m"}))
    assert st.state()["claims"][0]["marks"] == ["proved"] and not st.state()["claims"][0]["complete"]

    class Bus:
        async def state(self):
            return st.state()

        async def append(self, ev):
            st.append({**B, "t0": 99999, **ev})
            return ev
    written = []

    async def breakdown(bus, llm, claim, stmt, cert, log=print):
        written.append((stmt["id"], cert["id"]))
        return await bus.append({"type": "breakdown", "id": "b1", "claimId": claim["id"], "certificateId": cert["id"], "text": "Trivial."})

    async def events(bus, kind):
        return [e for e in st.events if e.get("type") == kind]
    monkeypatch.setattr(driver.critic, "breakdown", breakdown)
    monkeypatch.setattr(driver, "_events", events)
    ctx = {"bus": Bus(), "llm_for": lambda role: None, "kernel": None, "ledger": None, "oracles": {}, "log": lambda *a: None}
    assert await driver.work_claim(ctx, {"id": "c1", "short": "arc"}, verb="prove") == "breakdown written"
    assert written == [("st1", "ce1")] and st.state()["claims"][0]["complete"]
    assert await driver.work_claim(ctx, {"id": "c1", "short": "arc"}, verb="prove") == "already"     # nothing more to finish


def test_a_question_nobody_answered_offers_answer_and_nothing_else_does():
    from server.marks import lane_of, worked
    assert worked({"kind": "question"}, "answer") and not worked({"kind": "claim"}, "answer") and lane_of("answer") == "genius"


def test_a_chair_turn_or_a_critic_reading_cancelled_at_a_hold_is_an_event():
    base = {**B, "type": "chair", "id": "ch1", "author": "chair", "sayIds": ["sy1"], "text": "Cancelled."}
    assert validate({**base, "role": "reply", "cancelled": True}) is None
    assert validate({**base, "role": "critic", "replyTo": "ch0", "cancelled": True}) is None        # no verdict: nothing was read
    assert "verdict" in validate({**base, "role": "critic", "replyTo": "ch0"})
    assert "cancelled" in validate({**base, "role": "reply", "cancelled": "yes"})


def test_a_tap_stops_only_a_job_that_answers_a_tap_and_waits_behind_one_a_signature_started():
    """A Prove tap a few seconds after its signature must not stop the signature's closing turn and be taken back with
    it, leaving the row at "proof search queued" with nothing running."""
    from agents.driver import tap_stops
    assert tap_stops("rq-prove", "rq-formalise") is True          # the verb tapped twice: a stop (R-76)
    assert tap_stops("rq-prove", None) is False                   # behind a job a signature started: it waits, then runs


def test_a_cancel_names_the_tap_it_cancels_and_only_on_a_stop():
    # the 🛑 on a tapped verb
    base = {"type": "request", "id": "rq-2", "board": "t", "page": "1", "author": "w", "claimId": "c-1", "verb": "prove"}
    assert validate({**base, "stop": True, "cancels": "rq-1"}) is None
    assert "cancels" in validate({**base, "cancels": "rq-1"})
    assert "cancels" in validate({**base, "stop": True, "cancels": 7})
