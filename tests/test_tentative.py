"""Tentative proofs (R-272): a clean compile is `proved`, dashed, at once; the certificate check runs in the background,
makes the mark final, or takes it back and the Chair says so. No network, no Lean."""

import asyncio

from agents import tentative
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.search import is_compiled, proved_by, search
from server import report_tex
from server.marks import exercise_mark, mark_of, pending_proofs
from server.store import PageStore, validate
from tests.test_agents_pure import STMT, FakeBus, FakeKernel

B = {"board": "t", "page": "1", "author": "a"}
OK_STEPS = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_kernel")]
AX = ["propext", "Classical.choice", "Quot.sound"]
CLAIM = {"id": "c1", "prose": "x + 1 > 0", "short": "arc"}
SOLUTION = "import Mathlib\n\ntheorem claim_arc : True := by\n  trivial\n"


def by(*events):
    out = {}
    for e in events:
        out.setdefault(e["type"], []).append(e)
    return out


def signed(sid="st-1"):
    return [{"type": "statement", "id": sid, "claimId": "c1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT},
            {"type": "signature", "id": "sg-1", "claimId": "c1", "statementId": sid}]


def compiled(cid="se-1", sid="st-1", **kw):
    return {"type": "search", "id": cid, "claimId": "c1", "statementId": sid, "status": "compiled", "turn": 3,
            "solution": SOLUTION, "axioms": AX, **kw}


def cert(accepted=True, compiled_id="se-1", cid="ce-1"):
    steps = OK_STEPS if accepted else OK_STEPS[:1] + [{"name": "statement_match", "ok": False, "detail": "differs"}]
    return {"type": "certificate", "id": cid, "claimId": "c1", "statementId": "st-1", "accepted": accepted, "steps": steps,
            "seconds": {"comparator": 40.0}, "axioms": AX, "compiledId": compiled_id}


# ---- the mark ----

def test_a_compiled_file_is_proved_dashed_until_its_certificate_answers():
    m = mark_of(CLAIM, by(*signed(), compiled()))
    assert m.marks == ["proved"] and m.complete is False
    assert m.small_print.startswith("compiled · certificate pending") and "breakdown pending" in m.small_print
    assert m.evidence["certificateId"] == "se-1" and m.evidence["pending"] is True
    # its breakdown, written of the compiled file, stands for the certificate that answers it
    bd = {"type": "breakdown", "id": "bd-1", "claimId": "c1", "certificateId": "se-1", "text": "two cases"}
    m = mark_of(CLAIM, by(*signed(), compiled(), bd))
    assert m.complete is False and "breakdown pending" not in m.small_print, "dashed still: the certificate is pending"
    m = mark_of(CLAIM, by(*signed(), compiled(), bd, cert()))
    assert m.marks == ["proved"] and m.complete is True and m.small_print == "kernel 40.0 s" and "pending" not in m.evidence


def test_a_refused_certificate_takes_the_mark_back():
    m = mark_of(CLAIM, by(*signed(), compiled(), cert(accepted=False)))
    assert m.marks == ["open"]


def gave_up(cid="ce-1", compiled_id="se-1", kind="runtime", **kw):
    """A check that ended without a verdict: cut twice by its clock, or a kernel service that did not answer."""
    return {"type": "certificate", "id": cid, "claimId": "c1", "statementId": "st-1", "accepted": False, "noVerdict": True,
            "steps": [{"name": "build_solution", "ok": False, "detail": "timeout after 525 s"}], "seconds": {}, "axioms": AX,
            "solution": SOLUTION, "failure": {"kind": kind, "message": "timeout after 525 s"}, "memoryGib": 7.0, "compiledId": compiled_id, **kw}


def test_a_check_without_a_verdict_leaves_the_mark_dashed_and_never_makes_it_final():
    m = mark_of(CLAIM, by(*signed(), compiled(), gave_up()))
    assert m.marks == ["proved"] and m.complete is False and "more time or memory" in m.small_print
    bd = {"type": "breakdown", "id": "bd-1", "claimId": "c1", "certificateId": "se-1", "text": "two cases"}
    assert mark_of(CLAIM, by(*signed(), compiled(), gave_up(), bd)).complete is False, "explained, and still not certified"
    # a later verdict on the same file counts, whichever it is
    assert mark_of(CLAIM, by(*signed(), compiled(), gave_up(), bd, cert(cid="ce-2"))).complete is True
    assert mark_of(CLAIM, by(*signed(), compiled(), gave_up(), cert(accepted=False, cid="ce-2"))).marks == ["open"]


def test_a_prove_after_it_clears_the_warning_while_the_check_runs_again():
    tap = {"type": "request", "id": "rq-1", "claimId": "c1", "verb": "prove", "seq": 9}
    evs = [*signed(), compiled(), gave_up(seq=5)]
    (p,) = pending_proofs("c1", by(*evs))
    assert p["gaveUp"]["kind"] == "runtime" and p["gaveUp"]["memoryGib"] == 7.0
    (p,) = pending_proofs("c1", by(*evs, tap))
    assert p["pending"] and "gaveUp" not in p


def test_the_record_lists_a_rejected_proof_and_not_one_without_a_verdict(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append({**B, "type": "stroke", "id": "s1", "points": [[1, 2, 0.5, 0, 0, 0]], "color": "#111", "width": 2})
    st.append({**B, "type": "claim", "id": "c1", "strokeIds": ["s1"], "prose": "x + 1 > 0", "short": "arc"})
    st.append({**B, "type": "statement", "id": "st-1", "claimId": "c1", "author": "formaliser", "version": 1, "name": "CArcV1",
               "theorem": "claim_arc", "readback": "r", "lean": STMT})
    st.append({**B, "type": "signature", "id": "sg-1", "claimId": "c1", "statementId": "st-1", "author": "human", "signer": "w"})
    st.append({**B, **compiled(), "author": "formaliser", "maxTurns": 40})
    st.append({**B, **gave_up(), "author": "kernel"})
    row = st.state()["claims"][0]
    assert row["marks"] == ["proved"] and row["record"]["certificate"]["gaveUp"]["why"] == "timeout after 525 s"
    assert "rejectedProofs" not in row["record"]
    st.append({**B, **cert(accepted=False, cid="ce-2"), "solution": SOLUTION, "author": "kernel"})
    row = st.state()["claims"][0]
    (x,) = row["record"]["rejectedProofs"]
    assert row["marks"] == ["open"] and x["id"] == "ce-2" and x["why"] == "statement_match: differs" and "solution" not in x


def test_only_the_signed_statement_s_compile_and_only_permitted_axioms_count():
    assert mark_of(CLAIM, by(*signed(), compiled(sid="st-0"))).marks == ["open"]
    assert mark_of(CLAIM, by(*signed(), compiled(axioms=[*AX, "sorryAx"]))).marks == ["open"]
    assert mark_of(CLAIM, by(signed()[0], compiled())).marks == ["open"], "unsigned: nothing"


def test_the_mark_does_not_depend_on_the_order_the_jobs_ran():
    """Invariant 9: the refusal of the first file and a second file compiled, in either order."""
    second = compiled(cid="se-2")
    for evs in ([compiled(), cert(accepted=False), second], [compiled(), second, cert(accepted=False)]):
        m = mark_of(CLAIM, by(*signed(), *evs))
        assert m.marks == ["proved"] and m.evidence["certificateId"] == "se-2"


def test_the_record_carries_the_compiled_file_as_its_certificate_pending(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append({**B, "type": "stroke", "id": "s1", "points": [[1, 2, 0.5, 0, 0, 0]], "color": "#111", "width": 2})
    st.append({**B, "type": "claim", "id": "c1", "strokeIds": ["s1"], "prose": "x + 1 > 0", "short": "arc"})
    st.append({**B, "type": "statement", "id": "st-1", "claimId": "c1", "author": "formaliser", "version": 1, "name": "CArcV1",
               "theorem": "claim_arc", "readback": "r", "lean": STMT})
    st.append({**B, "type": "signature", "id": "sg-1", "claimId": "c1", "statementId": "st-1", "author": "human", "signer": "w"})
    st.append({**B, **compiled(), "author": "formaliser", "maxTurns": 40})
    row = st.state()["claims"][0]
    assert row["marks"] == ["proved"] and row["complete"] is False
    ce = row["record"]["certificate"]
    assert ce["pending"] is True and ce["id"] == "se-1" and ce["solution"] == SOLUTION


def test_a_compiled_search_carries_its_file_and_axioms():
    ok = {**B, **compiled(), "author": "formaliser"}
    assert validate(ok) is None
    assert "solution" in validate({k: v for k, v in ok.items() if k != "solution"})


# ---- the search ends at the clean compile ----

def test_the_search_ends_at_a_clean_compile_and_hands_the_file_on():
    ledger = Ledger(max_turns_per_claim=10)
    good = "```lean\nimport Mathlib\n\ntheorem claim_arc (x : ℝ) (h : 0 < x) : 0 < x + 1 := by\n  GOOD\n```"
    llm = FakeLLM([{"tag": "prover", "match": "", "reply": good}], ledger)
    kernel, bus, handed = FakeKernel(), FakeBus(), []
    statement = {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT}
    got = asyncio.run(search(bus, llm, kernel, ledger, {"id": "c1", "short": "arc"}, statement, max_turns=10,
                             log=lambda *a: None, certify_later=handed.append))
    assert is_compiled(got) and proved_by(got) and got["turn"] == 1 and "GOOD" in got["solution"]
    assert got["axioms"] == sorted(AX) and handed == [got]
    assert not [c for c in kernel.calls if c[0] == "certify"], "no certificate check on the search's path"
    assert not proved_by({"type": "search", "status": "conditional"}) and not proved_by({"type": "certificate", "accepted": False})


# ---- the check in the background ----

class Refusing(FakeKernel):
    async def certify(self, name, solution, theorem_names, challenge=None, background=False):
        assert background, "nobody waits for it: on a small machine it waits for the page to be idle"
        self.calls.append(("certify", name))
        return {"accepted": False, "steps": [{"name": "statement_match", "ok": False, "detail": "the statement differs"}],
                "seconds": {}, "log": ""}


def test_an_accepted_certificate_names_the_compiled_file():
    bus = FakeBus()
    ce = asyncio.run(tentative.certify(bus, FakeKernel(), CLAIM, {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc", "lean": STMT},
                                       compiled(part={"k": 1}), log=lambda *a: None))
    assert ce["accepted"] and ce["compiledId"] == "se-1" and ce["turns"] == 3 and ce["part"] == {"k": 1}
    assert [e["type"] for e in bus.events] == ["certificate"]


def test_a_refusal_stops_the_row_s_search_and_the_chair_says_something_went_wrong():
    bus = FakeBus()
    ce = asyncio.run(tentative.certify(bus, Refusing(), {**CLAIM, "ref": "C1"}, {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc"},
                                       compiled(), log=lambda *a: None))
    assert not ce["accepted"]
    kinds = [e["type"] for e in bus.events]
    assert kinds == ["certificate", "search", "chair"]
    stop, chair = bus.events[1], bus.events[2]
    assert stop["status"] == "stopped" and "statement_match" in stop["note"] and "Prove searches again" in stop["note"]
    assert "Something went wrong with C1" in chair["text"] and "bug report" in chair["text"] and chair["certificateId"] == ce["id"]
    # an exercise: Check answer, and the answer's comparison is named
    bus = FakeBus()
    asyncio.run(tentative.certify(bus, Refusing(), {**CLAIM, "kind": "exercise", "ref": "E1"}, {"id": "st-1", "name": "N", "theorem": "t"},
                                  compiled(), log=lambda *a: None))
    assert "Check answer again" in bus.events[2]["text"] and "your answer" in bus.events[2]["text"]


def test_where_the_check_stands_is_on_the_record_until_it_ends_and_a_stop_leaves_it():
    from server.store import check_of, work_of
    w = {"type": "work", "id": "wk-1", "claimId": "c1", "author": "formaliser", "task": "certificate", "compiledId": "se-1", "state": "waiting",
         "jobs": 2, "checks": 1, "seq": 5}
    assert validate({**B, **w}) is None
    run = {**{k: v for k, v in w.items() if k not in ("jobs", "checks")}, "id": "wk-2", "state": "running", "second": True, "seq": 7}
    stop = {"type": "cancel", "id": "cn", "claimId": "c1", "lane": "formal", "seq": 8, "t0": 8}
    assert check_of("se-1", by(w)) == {"state": "waiting", "jobs": 2, "checks": 1}
    assert check_of("se-1", by(w, run, stop)) == {"state": "running", "second": True}
    assert check_of("se-1", by(w, gave_up(seq=9))) is None and check_of("se-2", by(w)) is None
    assert check_of("se-1", by(w, {"type": "progress", "claimId": "c1", "author": "server", "done": True, "error": "the driver ended", "seq": 9})) is None
    assert work_of("c1", by(w)) is None, "no task of the row's job"


def test_a_check_that_waits_again_takes_the_place_of_the_warning_it_ended_on():
    again = {"type": "work", "id": "wk-1", "claimId": "c1", "author": "formaliser", "task": "certificate", "compiledId": "se-1",
             "state": "waiting", "jobs": 2, "checks": 0, "seq": 9}
    fell = {"type": "progress", "claimId": "c1", "author": "server", "done": True, "error": "the driver ended", "seq": 10}
    p = pending_proofs("c1", by(compiled(), gave_up(seq=8)))[0]
    assert p["gaveUp"], "nothing runs: the warning stands"
    p = pending_proofs("c1", by(compiled(), gave_up(seq=8), again))[0]
    assert p["pending"] and "gaveUp" not in p, "the check waits again after a restart, with no Prove"
    p = pending_proofs("c1", by(compiled(), gave_up(seq=8), again, fell))[0]
    assert p["gaveUp"], "its driver fell: the warning is back"


def test_the_watched_check_writes_where_it_stands_on_the_row():
    from agents import kernel_client

    class Slow(FakeKernel):
        async def certify(self, *a, **kw):
            await kernel_client._WATCH.get()({"state": "waiting", "jobs": 3, "checks": 0})
            return {"accepted": True, "steps": OK_STEPS, "seconds": {}}
    bus = FakeBus()
    asyncio.run(tentative.certify(bus, Slow(), CLAIM, {"id": "st-1", "name": "N", "theorem": "t"}, compiled(), log=lambda *a: None))
    w, ce = bus.events
    assert (w["type"], w["task"], w["jobs"], w["compiledId"]) == ("work", "certificate", 3, "se-1") and ce["accepted"]
    assert kernel_client._WATCH.get() is None


def test_a_check_without_a_verdict_stops_nothing_and_the_chair_says_nothing():
    class Cut(FakeKernel):
        async def certify(self, *a, **kw):
            return {"accepted": False, "noVerdict": True, "steps": [], "seconds": {}, "log": "", "memory_gib": 7.0, "tries": [{"message": "timeout"}],
                    "failure": {"kind": "runtime", "message": "timeout after 525 s"}}
    bus = FakeBus()
    ce = asyncio.run(tentative.certify(bus, Cut(), CLAIM, {"id": "st-1", "name": "CArcV1", "theorem": "claim_arc"}, compiled(), log=lambda *a: None))
    assert [e["type"] for e in bus.events] == ["certificate"] and ce["noVerdict"] and ce["memoryGib"] == 7.0 and ce["compiledId"] == "se-1"


def test_a_check_that_ran_out_is_repeated_on_a_larger_machine_or_when_asked_only():
    searches, certs = [compiled()], [gave_up(seq=5)]
    ids = lambda *a: [e["id"] for e in tentative.unanswered(searches, certs, *a)]
    assert ids() == ids(7.0) == [] and ids(15.4) == ["se-1"], "the same machine would end the same way at every start"
    assert ids(7.0, [{"claimId": "c1", "verb": "prove", "seq": 9}]) == ["se-1"], "a Prove asked for it, and a restart cut that check"
    assert [e["id"] for e in tentative.unanswered(searches, [gave_up(kind="service")])] == ["se-1"], "a kernel that did not answer is asked again"
    assert tentative.gave_up(searches, certs, "c1", "st-1")["id"] == "se-1" and tentative.gave_up(searches, certs, "c1", "st-0") is None
    assert tentative.gave_up(searches, [*certs, cert(cid="ce-2")], "c1", "st-1") is None


def test_prove_on_a_row_whose_check_gave_up_runs_the_check_again_and_no_search():
    from agents import driver
    row = {**CLAIM, "kind": "claim", "marks": ["proved"], "statementId": "st-1", "signedStatementId": "st-1",
           "record": {"certificate": {"id": "se-1"}, "breakdown": {"id": "bd"}}}

    class Bus(FakeBus):
        async def state(self):
            return {"claims": [row]}

    async def go(monkey_events):
        bus, kernel = Bus(), FakeKernel()
        bus.events = [*signed(), compiled(), gave_up()]
        ctx = {"bus": bus, "kernel": kernel, "llm_for": lambda r: None, "ledger": Ledger(), "oracles": {}, "budgets": {"session": {}}, "log": lambda *a: None}
        orig, driver._events = driver._events, monkey_events
        try:
            got = await driver.work_claim(ctx, row, verb="prove", rule={}, signer=None)
            await asyncio.gather(*ctx["background"])
        finally:
            driver._events = orig
        return got, kernel, bus

    async def events(b, t):
        return [e for e in b.events if e["type"] == t]
    got, kernel, bus = asyncio.run(go(events))
    assert got == "certificate check again" and [c[0] for c in kernel.calls] == ["certify"]
    assert bus.events[-1]["accepted"] and bus.events[-1]["compiledId"] == "se-1"


def test_a_restarted_driver_certifies_what_no_certificate_answered():
    searches = [compiled(), compiled(cid="se-2"), {"type": "search", "id": "se-3", "status": "stopped"}]
    assert [e["id"] for e in tentative.unanswered(searches, [cert()])] == ["se-2"]


def test_certify_unanswered_starts_one_check_per_file(monkeypatch):
    """A file put together (here an assembly) is checked again with the assembly's clock, as when it compiled."""
    from agents import driver, well_formed
    whole_checked = []

    async def certify_whole(kernel, statement, whole, *, timeout_s=None, background=False):
        whole_checked.append((timeout_s, background))
        return {"accepted": True, "steps": OK_STEPS}
    monkeypatch.setattr(well_formed, "certify_whole", certify_whole)

    class Bus(FakeBus):
        async def state(self):
            return {"claims": [CLAIM]}

    bus = Bus()
    bus.events = [{**e, "seq": i} for i, e in enumerate([*signed(), compiled(), compiled(cid="se-2"), cert(),
                                                         compiled(cid="se-3", assembled=True, conditionalId="se-c")])]

    async def events(b, t):
        return [e for e in b.events if e["type"] == t]

    async def go():
        kernel = FakeKernel()
        ctx = {"bus": bus, "kernel": kernel, "budgets": {"session": {}}, "log": lambda *a: None}
        orig = driver._events
        driver._events = events
        try:
            n = await driver.certify_unanswered(ctx)
            await asyncio.gather(*ctx["background"])
        finally:
            driver._events = orig
        return n, kernel
    n, kernel = asyncio.run(go())
    assert n == 2 and [c for c in kernel.calls if c[0] == "certify"] == [("certify", "CArcV1")]
    assert any(e["type"] == "certificate" and e.get("compiledId") == "se-2" for e in bus.events)
    assert len(whole_checked) == 1 and whole_checked[0][0] and whole_checked[0][1] is True
    assembled = next(e for e in bus.events if e["type"] == "certificate" and e.get("compiledId") == "se-3")
    assert assembled["assembled"] and assembled["conditionalId"] == "se-c", "what the assembly said of it is kept"
    off = {"bus": bus, "kernel": FakeKernel(), "budgets": {"session": {"certify_later": False}}}
    assert asyncio.run(driver.certify_unanswered(off)) == 0 and driver.certify_later(off, CLAIM, {}) is None


# ---- Check answer and the report use it at once ----

def test_an_exercise_is_answered_dashed_from_a_compiled_file():
    reading = {"type": "check", "id": "ck-1", "claimId": "c1", "stage": "statement", "statementId": "st-1", "agree": True}
    comp = {"type": "check", "id": "ck-2", "claimId": "c1", "stage": "comparison", "certificateId": "se-1",
            "items": [{"label": "holds", "text": "ok"}]}
    m = exercise_mark({**CLAIM, "kind": "exercise"}, by(reading, compiled(), comp))
    assert m.marks == ["answered"] and m.complete is False and m.small_print.startswith("compiled · certificate pending")
    m = exercise_mark({**CLAIM, "kind": "exercise"}, by(reading, compiled(), comp, cert()))
    assert m.marks == ["answered"] and m.complete is True, "the comparison of the compiled file counts for its certificate"
    assert exercise_mark({**CLAIM, "kind": "exercise"}, by(reading, compiled(), comp, cert(accepted=False))).marks == ["open"]


def test_the_report_calls_a_tentative_proof_proved_and_says_the_check_has_not_finished(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    for e in [{"type": "stroke", "id": "s1", "points": [[1, 2, 0.5, 0, 0, 0]], "color": "#111", "width": 2},
              {"type": "claim", "id": "c1", "strokeIds": ["s1"], "prose": "x + 1 > 0", "short": "arc"},
              {"type": "statement", "id": "st-1", "claimId": "c1", "author": "formaliser", "version": 1, "name": "CArcV1",
               "theorem": "claim_arc", "readback": "r", "lean": STMT},
              {"type": "signature", "id": "sg-1", "claimId": "c1", "statementId": "st-1", "author": "human", "signer": "w"},
              {**compiled(), "author": "formaliser", "maxTurns": 40},
              {"type": "breakdown", "id": "bd-1", "claimId": "c1", "certificateId": "se-1", "text": "two cases", "author": "critic"}]:
        st.append({**B, **e})
    p = report_tex.Page("t", "1", st.events)
    ref = p.rows[0]["ref"]
    assert p.mark(ref) == ["proved"]
    assert "has not finished" in report_tex.result_tex(p, ref, {}) or "had not finished" in report_tex.result_tex(p, ref, {})
    assert "the certificate check, with its paranoid replay, has not finished yet" in report_tex.fact_of(p, ref)


# ---- a proof search that fails is the job's failure, never "no proof" ----

def test_a_proof_search_that_fails_fails_its_job_and_never_starts_the_negation(monkeypatch):
    """A server that refused the search's `compiled` event once made the search raise; taken as "no proof", the
    negation's search started beside a proof the prover had found, and nothing said why."""
    import pytest
    from agents import driver
    started = []

    async def refute(*a, **kw):
        started.append(True)
    monkeypatch.setattr(driver, "refute", refute)

    async def run_search(on_turn):
        raise RuntimeError("server refused search se-1: search status must be one of …")
    ctx = {"budgets": {"formal": {"refute_after_turns": 30}}, "log": lambda *a: None}
    with pytest.raises(RuntimeError, match="server refused"):
        asyncio.run(driver.prove_or_refute(ctx, CLAIM, {"id": "st-1"}, run_search))
    assert started == []


def test_the_negations_failure_is_said_and_the_proof_search_goes_on(monkeypatch):
    from agents import driver, faults
    said, faulted = [], []
    monkeypatch.setattr(faults, "fault", lambda who, what, **kw: faulted.append((who, what)))

    async def refute(*a, **kw):
        raise RuntimeError("negation broke")
    monkeypatch.setattr(driver, "refute", refute)

    async def run_search(on_turn):
        await on_turn(1, declined=True)             # the negation starts beside it
        await asyncio.sleep(0.01)
        return {"type": "search", "status": "compiled", "solution": SOLUTION, "axioms": AX}
    ctx = {"budgets": {"formal": {"refute_after_turns": 30}}, "log": said.append}
    got = asyncio.run(driver.prove_or_refute(ctx, CLAIM, {"id": "st-1"}, run_search))
    assert is_compiled(got)
    assert any("the search on the negation failed: RuntimeError: negation broke" in s for s in said)
    assert faulted and "negation" in faulted[0][0]
