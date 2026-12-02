from server.marks import certificate_accepted, mark_of

OK_STEPS = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
CLAIM = {"id": "c-arc", "prose": "arc"}


def ev(**kw):
    return kw


def by(*events):
    out = {}
    for e in events:
        out.setdefault(e["type"], []).append(e)
    return out


def test_no_evidence_is_open():
    m = mark_of(CLAIM, {})
    assert m.marks == ["open"] and m.small_print == "no evidence yet"


def test_proved_needs_signed_statement_certificate_and_breakdown():
    st = ev(type="statement", id="st-1", claimId="c-arc")
    sg = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    ce = ev(type="certificate", id="ce-1", claimId="c-arc", statementId="st-1", steps=OK_STEPS,
            seconds={"comparator": 55.9, "leanchecker": 6.9}, axioms=["propext", "Classical.choice", "Quot.sound"])
    bd = ev(type="breakdown", id="b-1", claimId="c-arc", certificateId="ce-1", text="two cases")
    # certificate for an unsigned statement counts for nothing (R-14)
    assert mark_of(CLAIM, by(st, ce, bd)).marks == ["open"]
    m = mark_of(CLAIM, by(st, sg, ce))
    assert m.marks == ["proved"] and m.complete is False and "breakdown pending" in m.small_print
    m = mark_of(CLAIM, by(st, sg, ce, bd))
    assert m.marks == ["proved"] and m.complete and m.small_print == "kernel 62.8 s" and m.kernel_seconds == 62.8


def test_a_programs_row_says_so_under_every_mark():
    """R-259: the small print names the program that wrote the row while it is open and after it is proved."""
    claim = {**CLAIM, "proposedBy": "external", "client": "sciencediscovery"}
    assert mark_of(claim, {}).small_print == "written by the program sciencediscovery · no evidence yet"
    st = ev(type="statement", id="st-1", claimId="c-arc")
    sg = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    ce = ev(type="certificate", id="ce-1", claimId="c-arc", statementId="st-1", steps=OK_STEPS,
            seconds={"comparator": 55.9, "leanchecker": 6.9}, axioms=["propext", "Classical.choice", "Quot.sound"])
    bd = ev(type="breakdown", id="b-1", claimId="c-arc", certificateId="ce-1", text="two cases")
    m = mark_of(claim, by(st, sg, ce, bd))
    assert m.marks == ["proved"] and m.small_print == "written by the program sciencediscovery · kernel 62.8 s"


def test_certificate_is_rederived_not_trusted():
    bad = ev(type="certificate", id="ce", claimId="c-arc", statementId="st-1", accepted=True,
             steps=OK_STEPS[:2] + [{"name": "axioms", "ok": False}], seconds={})
    assert not certificate_accepted(bad)
    forbidden_axiom = dict(bad, steps=OK_STEPS, axioms=["propext", "sorryAx"])
    assert not certificate_accepted(forbidden_axiom)
    assert certificate_accepted(dict(bad, steps=OK_STEPS, axioms=["propext"]))


def test_superseded_statement_ignored():
    st1 = ev(type="statement", id="st-1", claimId="c-arc")
    st2 = ev(type="statement", id="st-2", claimId="c-arc")
    sg1 = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    sg2 = ev(type="signature", id="sg-2", claimId="c-arc", statementId="st-2")
    ce1 = ev(type="certificate", id="ce-1", claimId="c-arc", statementId="st-1", steps=OK_STEPS, seconds={})
    assert mark_of(CLAIM, by(st1, st2, sg1, sg2, ce1)).marks == ["open"]


def test_known_and_both():
    ci = ev(type="citation", id="ci-1", claimId="c-arc", verified=True, polarity="states", authors="Eberhard, Green, Manners", year=2014)
    m = mark_of(CLAIM, by(ci))
    assert m.marks == ["known"] and m.small_print == "Eberhard, Green, Manners 2014"
    neg = dict(ci, polarity="negates")
    assert mark_of(CLAIM, by(neg)).small_print == "false · Eberhard, Green, Manners 2014"
    unverified = dict(ci, verified=False)
    m = mark_of(CLAIM, by(unverified))
    assert m.marks == ["open"] and m.small_print == "no citation found"
    st = ev(type="statement", id="st-1", claimId="c-arc")
    sg = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    ce = ev(type="certificate", id="ce-1", claimId="c-arc", statementId="st-1", steps=OK_STEPS, seconds={"comparator": 1.0})
    bd = ev(type="breakdown", id="b-1", claimId="c-arc", certificateId="ce-1", text="x")
    m = mark_of(CLAIM, by(st, sg, ce, bd, ci))
    assert m.marks == ["proved", "known"] and m.small_print == "kernel 1.0 s · Eberhard, Green, Manners 2014"


def test_open_small_print_from_search():
    st = ev(type="statement", id="st-1", claimId="c-arc")
    assert mark_of(CLAIM, by(st)).small_print == "statement awaits signature"
    sg = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    ready = ev(type="search", id="se-0", claimId="c-arc", status="ready")
    assert mark_of(CLAIM, by(st, sg, ready)).small_print == "signed · proof search queued"
    run = ev(type="search", id="se-1", claimId="c-arc", status="running", turn=12, maxTurns=40, lastMessage="unsolved goals\n⊢ x < 1")
    assert mark_of(CLAIM, by(st, sg, ready, run)).small_print == "proof search: turn 12 of 40 · unsolved goals"
    stop = ev(type="search", id="se-2", claimId="c-arc", status="stopped", turn=40, maxTurns=40, note="40 turns")
    assert mark_of(CLAIM, by(st, sg, run, stop)).small_print == "search stopped after 40 turns: 40 turns"
    skip = ev(type="search", id="se-3", claimId="c-arc", status="skipped", note="search not run in this cut")
    assert mark_of(CLAIM, by(st, sg, skip)).small_print == "search not run in this cut"


def test_refuted_reserved_via_negation_statement():
    st = ev(type="statement", id="st-n", claimId="c-arc", negation=True)
    sg = ev(type="signature", id="sg", claimId="c-arc", statementId="st-n")
    ce = ev(type="certificate", id="ce", claimId="c-arc", statementId="st-n", steps=OK_STEPS, seconds={"comparator": 2})
    bd = ev(type="breakdown", id="b", claimId="c-arc", certificateId="ce", text="x")
    m = mark_of(CLAIM, by(st, sg, ce, bd))
    assert m.marks == ["refuted"] and m.small_print.startswith("counterexample · kernel")


def test_signed_before_the_challenge_is_frozen():
    st = ev(type="statement", id="st-1", claimId="c-arc")
    sg = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    assert mark_of(CLAIM, by(st, sg)).small_print == "signed · freezing the statement"


def test_request_in_small_print():
    rq = ev(type="request", id="rq-1", claimId="c-arc", verb="formalise", seq=5)
    m = mark_of(CLAIM, by(rq))
    assert m.marks == ["open"] and m.small_print == "formalise requested · waiting for the agents" and m.evidence == {"requestId": "rq-1"}
    assert mark_of(CLAIM, by(ev(type="request", id="rq", claimId="c-arc", verb="attack"))).small_print == "no evidence yet"
    question = dict(CLAIM, kind="question")                                  # an old tap on a question waits for nothing
    assert mark_of(question, by(rq)).small_print == "no evidence yet"
    definition = dict(CLAIM, kind="definition")                              # a definition is formalised (R-155)
    assert mark_of(definition, by(rq)).small_print == "formalise requested · waiting for the agents"
    st = ev(type="statement", id="st-1", claimId="c-arc")
    assert mark_of(CLAIM, by(rq, st)).small_print == "statement awaits signature"
    again = ev(type="request", id="rq-re", claimId="c-arc", verb="reformalise", seq=6)          # Re-formalize, until the new statement
    assert mark_of(CLAIM, by(rq, st, again)).small_print == "re-formalization requested · waiting for the agents"
    st2 = ev(type="statement", id="st-2", claimId="c-arc", seq=7)
    assert mark_of(CLAIM, by(rq, st, again, st2)).small_print == "statement awaits signature"
    sg = ev(type="signature", id="sg-1", claimId="c-arc", statementId="st-1")
    skip = ev(type="search", id="se-3", claimId="c-arc", status="skipped", note="signed · tap Prove to search", seq=7)
    assert mark_of(CLAIM, by(rq, st, sg, skip)).small_print == "signed · tap Prove to search"
    prove = ev(type="request", id="rq-2", claimId="c-arc", verb="prove", seq=9)
    assert mark_of(CLAIM, by(rq, st, sg, skip, prove)).small_print == "prove requested · waiting for the agents"
    run = ev(type="search", id="se-4", claimId="c-arc", status="running", turn=1, maxTurns=40, seq=10)
    assert mark_of(CLAIM, by(rq, st, sg, skip, prove, run)).small_print == "proof search: turn 1 of 40"


def test_a_gap_answers_the_tap_and_stays_until_the_next_one():
    """The Formaliser's word that Mathlib has nothing to state the claim with is a record: without it, the
    row reads "waiting for the agents" for good once the job's note is closed, with Sign and Re-formalize disabled."""
    rq = ev(type="request", id="rq-1", claimId="c-arc", verb="formalise", seq=5)
    pg = ev(type="progress", id="pg-1", claimId="c-arc", agent="Formaliser", lane="formal", text="asking the model for a Lean statement", seq=6)
    gap = ev(type="gap", id="gp-1", claimId="c-arc", text="Mathlib lacks a notion of the area of a triangle.", seq=7)
    m = mark_of(CLAIM, by(rq, pg, gap))
    assert m.marks == ["open"] and m.small_print == "not formalised: Mathlib lacks a notion of the area of a triangle"
    assert m.evidence == {"gapId": "gp-1"} and m.notes == []                 # the gap ends the formal lane's note
    done = ev(type="progress", id="pg-2", claimId="c-arc", agent="Formaliser", lane="formal", text="gap", seq=8, done=True)
    assert mark_of(CLAIM, by(rq, pg, gap, done)).small_print == "not formalised: Mathlib lacks a notion of the area of a triangle"
    again = ev(type="request", id="rq-re", claimId="c-arc", verb="reformalise", seq=9)
    assert mark_of(CLAIM, by(rq, gap, again)).small_print == "re-formalization requested · waiting for the agents"
    prove = ev(type="request", id="rq-p", claimId="c-arc", verb="prove", seq=9)
    assert mark_of(CLAIM, by(rq, gap, prove)).small_print == "prove requested · waiting for the agents"
    st = ev(type="statement", id="st-1", claimId="c-arc", seq=10)
    assert mark_of(CLAIM, by(rq, gap, again, st)).small_print == "statement awaits signature"
    # a statement that said the wrong thing, Re-formalize, and a gap at the second temperature
    again2 = ev(type="request", id="rq-re2", claimId="c-arc", verb="reformalise", seq=11)
    gap2 = ev(type="gap", id="gp-2", claimId="c-arc", text="a notion of the area of a triangle", seq=12)
    assert mark_of(CLAIM, by(rq, st, again2)).small_print == "re-formalization requested · waiting for the agents"
    assert mark_of(CLAIM, by(rq, st, again2, gap2)).small_print == "not formalised: Mathlib lacks a notion of the area of a triangle"
    # a sentence from the model is cut to a row's width; the row's detail has it in full
    long = ev(type="gap", id="gp-3", claimId="c-arc", seq=13, text="Mathlib has no " + "very " * 60 + "long notion")
    sp = mark_of(CLAIM, by(rq, long)).small_print
    assert sp.startswith("not formalised: Mathlib lacks very very") and sp.endswith("…") and len(sp) < 240
    # a question is never formalised, so a stray gap on one says nothing; a definition is formalised
    assert mark_of(dict(CLAIM, kind="question"), by(gap)).small_print == "no evidence yet"


def test_progress_in_small_print_until_the_next_record():
    rq = ev(type="request", id="rq-1", claimId="c-arc", verb="formalise", seq=5)
    pg = ev(type="progress", id="pg-1", claimId="c-arc", agent="Librarian", text="searching the local papers", seq=6)
    assert mark_of(CLAIM, by(rq, pg)).small_print == "Librarian: searching the local papers"
    ci = ev(type="citation", id="ci-1", claimId="c-arc", verified=True, polarity="states", authors="Bedert", year=2025, seq=7)
    assert mark_of(CLAIM, by(rq, pg, ci)).small_print == "Bedert 2025"          # the citation closes the note
    pg2 = ev(type="progress", id="pg-2", claimId="c-arc", agent="Formaliser", text="writing the statement", seq=8)
    assert mark_of(CLAIM, by(rq, pg, ci, pg2)).small_print == "Bedert 2025 · Formaliser: writing the statement"
    st = ev(type="statement", id="st-1", claimId="c-arc", seq=9)
    assert mark_of(CLAIM, by(rq, pg, ci, pg2, st)).small_print == "Bedert 2025"
    assert mark_of(CLAIM, by(rq, pg, pg2, st)).small_print == "statement awaits signature"
    done = ev(type="progress", id="pg-3", claimId="c-arc", agent="Librarian", text="nothing cited", seq=6, done=True)
    assert mark_of(CLAIM, by(rq, done)).small_print == "formalise requested · waiting for the agents"


# ---- the Genius's and the Experimenter's verbs, evidence and step citations ----

QUESTION = {"id": "c-arc", "prose": "is it concentrated?", "kind": "question"}


def test_ideas_and_examples_wait_on_any_kind_and_formalise_still_does_not():
    assert mark_of(QUESTION, by(ev(claimId="c-arc", type="request", verb="formalise", seq=1))).small_print == "no evidence yet"
    assert mark_of(QUESTION, by(ev(claimId="c-arc", type="request", id="r1", verb="ideas", seq=1))).small_print == "ideas requested · waiting for the agents"
    done = by(ev(claimId="c-arc", type="request", id="r1", verb="ideas", seq=1),
              ev(claimId="c-arc", type="reply", id="rp", requestId="r1", mode="ideas", outcome="answered", rounds=1, steps=[], objections=[], seq=2))
    assert mark_of(QUESTION, done).small_print.startswith("Genius · 1 round · Critic: no objection open")
    assert mark_of(CLAIM, by(ev(claimId="c-arc", type="request", id="r2", verb="test examples", seq=1))).small_print == "test examples requested · waiting for the agents"


def test_evidence_is_said_in_the_small_print_and_never_changes_the_mark():
    e = ev(claimId="c-arc", type="evidence", id="e1", purpose="examples", status="no counterexample", text="no counterexample: 14 892 sets, |A| ≤ 6", seq=2)
    m = mark_of(CLAIM, by(ev(claimId="c-arc", type="request", id="r2", verb="test examples", seq=1), e))
    assert m.marks == ["open"] and m.small_print == "no counterexample: 14 892 sets, |A| ≤ 6"
    m = mark_of(CLAIM, by(ev(claimId="c-arc", type="statement", id="st", seq=1), e))
    assert m.small_print == "statement awaits signature · no counterexample: 14 892 sets, |A| ≤ 6"
    bad = ev(claimId="c-arc", type="evidence", id="e2", purpose="refute", status="counterexample", text="counterexample A = {1, 2}: not kernel-checked", seq=3)
    assert mark_of(CLAIM, by(bad)).marks == ["open"]                     # only the kernel refutes (R-25)


def test_a_passage_for_a_step_of_a_reply_does_not_make_the_question_known():
    cite = ev(claimId="c-arc", type="citation", id="ci", verified=True, polarity="states", replyId="rp", step=2, paperId="1210.0741", title="GCD sums", authors=["A"], year=2012)
    m = mark_of(QUESTION, by(cite))
    assert m.marks == ["open"] and "known" not in m.marks
    assert mark_of(QUESTION, by({**cite, "replyId": None})).marks == ["known"]


def test_a_note_per_lane_and_another_lanes_record_ends_nothing():
    """The Librarian's lookup on a question does not wipe the Genius's "thinking", so the row never reads as idle."""
    think = ev(type="progress", id="pg-1", claimId="c-arc", agent="Genius", lane="genius", text="thinking", seq=5)
    look = ev(type="progress", id="pg-2", claimId="c-arc", agent="Librarian", lane="librarian", text="searching the papers", seq=6)
    m = mark_of(QUESTION, by(think, look))
    assert m.small_print == "Genius: thinking · Librarian: searching the papers" and [n["id"] for n in m.notes] == ["pg-1", "pg-2"]
    lk = ev(type="lookup", id="lk-1", claimId="c-arc", service="arxiv", query="q", seq=7)
    none = ev(type="progress", id="pg-3", claimId="c-arc", agent="Librarian", lane="librarian", text="nothing cited", done=True, seq=8)
    m = mark_of(QUESTION, by(think, look, lk, none))
    assert m.small_print == "Genius: thinking" and m.progress["id"] == "pg-1"
    test = ev(type="evidence", id="ev-1", claimId="c-arc", replyId="rp-1", purpose="test", status="consistent", text="tested", seq=9)
    assert mark_of(QUESTION, by(think, look, lk, none, test)).small_print.startswith("Genius: thinking")    # the answer's own test ends no lane
    rp = ev(type="reply", id="rp-1", claimId="c-arc", mode="answer", outcome="answered", short="yes", steps=[], seq=10)
    assert not mark_of(QUESTION, by(think, look, lk, none, test, rp)).notes


# ---- the Literature verb: the Librarian searches on a tap, on any row, and says where it looked ----

def test_literature_waits_on_any_kind_and_a_search_that_found_nothing_says_where_it_looked():
    rq = ev(claimId="c-arc", type="request", id="r1", verb="literature", seq=1)
    for claim in (CLAIM, QUESTION, {**CLAIM, "kind": "definition"}, {**CLAIM, "kind": "diagram"}):
        assert mark_of(claim, by(rq)).small_print == "literature requested · waiting for the agents"
    none = ev(claimId="c-arc", type="literature", id="lt-1", requestId="r1", found=[], note=None, seq=2,
              searched=[{"where": "shelf", "query": "arc sum-free", "hits": 8}, {"where": "zbmath", "query": "arc sum-free", "hits": 0}])
    m = mark_of(QUESTION, by(rq, none))
    assert m.marks == ["open"] and m.small_print == "literature: nothing found · searched your papers, zbMATH"
    other = ev(claimId="c-arc", type="literature", id="lt-0", requestId="r0", found=[], searched=[], seq=2)       # another tap's answer
    assert mark_of(QUESTION, by(rq, other)).small_print.startswith("literature requested")
    stopped = {**none, "searched": [], "note": "the search stopped: TimeoutError"}
    assert mark_of(CLAIM, by(rq, stopped)).small_print == "literature: nothing found · the search stopped: TimeoutError"
    note = ev(type="progress", id="pg-1", claimId="c-arc", agent="Librarian", lane="librarian", text="searching the literature", seq=2)
    assert mark_of(CLAIM, by(rq, note)).small_print == "Librarian: searching the literature"
    assert mark_of(CLAIM, by(rq, note, {**none, "seq": 3})).notes == []                # the summary ends the lane's note


def test_a_passage_found_on_a_tap_points_from_the_tapped_row_and_marks_only_its_own():
    from server.marks import literature_key, literature_row_due, pointer_print
    rq = ev(claimId="c-arc", type="request", id="r1", verb="literature", seq=1)
    ci = ev(claimId="c-arc", type="citation", id="ci-1", requestId="r1", verified=True, polarity="states", authors="Bedert", year=2025, paperId="p",
            locator={"page": 3, "paragraph": 7}, passage="…", restated="…", restatedSense={"second": "states", "agreed": True},
            sense={"first": "states", "second": "states", "agreed": True}, seq=2)
    lt = ev(claimId="c-arc", type="literature", id="lt-1", requestId="r1", found=["ci-1"], searched=[], seq=3)
    m = mark_of(CLAIM, by(rq, ci, lt))
    assert m.marks == ["open"] and m.small_print == "stated in the literature: Bedert 2025"          # the tapped row is not marked
    assert mark_of(QUESTION, by(rq, {**ci, "polarity": "negates", "sense": {"agreed": True}}, lt)).small_print == "the literature says no: Bedert 2025"
    assert mark_of(CLAIM, by(rq, {**ci, "sense": {"agreed": False}}, lt)).small_print == "related in the literature: Bedert 2025"
    assert "did not pass the second reading" in mark_of(CLAIM, by(rq, {**ci, "restatedSense": {"agreed": False}}, lt)).small_print
    assert "not verbatim" in pointer_print({**ci, "verified": False})
    assert literature_key(ci) == literature_key({**ci, "id": "other", "claimId": "c-2"}) != literature_key({**ci, "locator": {"page": 3, "paragraph": 8}})
    assert literature_row_due(ci) and not literature_row_due({**ci, "restated": " "})
    # the row the server wrote: its own copy of the citation, without a requestId, under the rule that was always there
    row = {"id": "c-lit-x", "prose": "…", "kind": "claim", "proposedBy": "librarian"}
    copy = ev(claimId="c-lit-x", type="citation", id="ci-1-row", fromCitationId="ci-1", typeset=True, verified=True, polarity="states",
              authors="Bedert", year=2025, sense={"first": "states", "second": "states", "agreed": True}, seq=4)
    m = mark_of(row, by(rq, ci, lt, copy))
    assert m.marks == ["known"] and m.small_print == "from the literature · Bedert 2025 · typeset by the Librarian"


def test_the_small_print_names_the_toolchain_that_graded_the_proof_never_the_machine():
    """The toolchain that graded the proof counts, not the machine that ran it (invariant 5)."""
    base = [{"type": "claim", "id": "c1", "short": "t", "prose": "p"},
            {"type": "statement", "id": "st1", "claimId": "c1", "lean": "sorry", "theorem": "t", "readback": "r", "name": "CT"},
            {"type": "signature", "claimId": "c1", "statementId": "st1"}]
    cert = {"type": "certificate", "id": "ce1", "claimId": "c1", "statementId": "st1", "steps": OK_STEPS, "axioms": ["propext"],
            "seconds": {"comparator": 20.0, "leanchecker": 4.0}}
    assert mark_of(base[0], by(*base, cert)).small_print.startswith("kernel 24.0 s · ")
    m = mark_of(base[0], by(*base, {**cert, "machine": "box", "env": {"toolchain": "leanprover/lean4:v4.34.1"}}))
    assert m.marks == ["proved"] and m.small_print.startswith("kernel 24.0 s · v4.34.1") and "box" not in m.small_print


def test_a_conditional_proof_leaves_the_row_open_and_says_so():
    """R-91: a proof from the plan's earlier steps is no mark; the small print says what it waits for."""
    base = [{"type": "claim", "id": "c1", "short": "t", "prose": "p"},
            {"type": "statement", "id": "st1", "claimId": "c1", "lean": "sorry", "theorem": "t", "readback": "r", "name": "CT"},
            {"type": "signature", "claimId": "c1", "statementId": "st1"},
            {"type": "search", "id": "se1", "claimId": "c1", "statementId": "st1", "status": "conditional", "turn": 2, "maxTurns": 40,
             "note": "proved from c2, c3; waiting for their proofs", "assumes": ["a", "b"], "solution": "theorem t := by exact claim_a"}]
    m = mark_of(base[0], by(*base))
    assert m.marks == ["open"] and m.small_print == "conditional: proved from c2, c3; waiting for their proofs"


def test_a_re_formalization_of_a_signed_statement_waits_for_its_own_signature():
    """R-44: a signed statement that was wrong is formalised again; the new version is signed afresh."""
    base = [{"type": "claim", "id": "c1", "short": "t", "prose": "p"},
            {"type": "statement", "id": "st1", "claimId": "c1", "lean": "sorry", "theorem": "t", "readback": "r", "name": "CTV1", "version": 1},
            {"type": "signature", "claimId": "c1", "statementId": "st1"},
            {"type": "search", "id": "se1", "claimId": "c1", "statementId": "st1", "status": "stopped", "turn": 40, "maxTurns": 40, "note": "40 turns"},
            {"type": "statement", "id": "st2", "claimId": "c1", "lean": "sorry", "theorem": "t", "readback": "r", "name": "CTV2", "version": 2}]
    m = mark_of(base[0], by(*base))
    assert m.marks == ["open"] and m.small_print == "statement 2 awaits signature · replaces the signed one"
    m = mark_of(base[0], by(*base, {"type": "signature", "claimId": "c1", "statementId": "st2"}))
    assert m.small_print == "signed · freezing the statement"


def test_a_fault_on_the_review_lane_ends_with_the_row_s_next_signature_or_statement():
    from server.marks import fault_of
    note = {"type": "progress", "claimId": "c", "lane": "review", "done": True, "error": "the driver ended", "seq": 5}
    by = {"progress": [note]}
    assert fault_of("c", by) is note
    by["signature"] = [{"type": "signature", "claimId": "c", "statementId": "s", "seq": 9}]
    assert fault_of("c", by) is None


def test_an_old_reference_rows_empty_reading_is_written_from_the_citation_it_was_copied_from():
    # a row written before the server copied the reading: second and why were None, and the page printed "null";
    # format 2's step writes the reading in (server/migrate.py), and the fold reads the row's citation as it is
    from server import migrate
    origin = {"type": "citation", "id": "ci1", "sense": {"first": "states", "second": "states", "agreed": True, "why": "the p = 1 mod 4 branch"}}
    old = {"type": "citation", "id": "ci1-row", "fromCitationId": "ci1", "sense": {"first": "states", "second": None, "agreed": True, "why": None}}
    restated = {**old, "id": "ci2-row", "sense": {"first": "states", "second": "states", "agreed": True, "why": "faithful"}}
    a, b, c = migrate.STEPS[1]([origin, old, restated])
    assert b["sense"] == {**origin["sense"], "read": "against the row it was found for"}
    assert c["sense"] == restated["sense"] and a == origin                # a restatement's own reading stays; not a row's: as it is


def test_a_passage_from_a_page_paper_says_the_format_it_was_read_from():
    # Jackson's theorem from arXiv:2103.11389 read from its LaTeX source was shown as LaTeX source
    from server.store import source_format
    by_type = {"paper": [{"type": "paper", "id": "pa-1", "format": None}, {"type": "paper", "id": "pa-2", "format": "pdf"}],
               "paperState": [{"type": "paperState", "paperId": "pa-1", "state": "queued", "format": "latex"}]}
    assert source_format({"paperId": "page:pa-1"}, by_type) == {"sourceFormat": "latex"}      # known once it was fetched
    assert source_format({"paperId": "page:pa-2"}, by_type) == {"sourceFormat": "pdf"}
    assert source_format({"paperId": "pw:1638"}, by_type) == {}                                # not a page's paper
    assert source_format({"paperId": "page:pa-9"}, by_type) == {}


def test_the_fold_puts_the_papers_format_on_a_passage_quoted_from_it():
    from server.store import fold
    from tests.test_figures import stroke
    events = [
        stroke(1, 0, 0, 10, 10),
        {"type": "paper", "id": "pa-1", "seq": 1, "ts": 1},
        {"type": "paperState", "id": "ps-1", "paperId": "pa-1", "state": "queued", "format": "latex", "seq": 2, "ts": 2},
        {"type": "claim", "id": "c1", "strokeIds": ["s-1"], "prose": "Jackson", "short": "jackson", "kind": "claim", "symbols": {}, "dependsOn": [],
         "board": "t", "page": "1", "t0": 3, "seq": 3, "ts": 3},
        {"type": "citation", "id": "ci1", "claimId": "c1", "paperId": "page:pa-1", "passage": "for every prime $p$", "polarity": "states",
         "verified": True, "locator": {"page": 2, "paragraph": 4}, "seq": 4, "ts": 4},
    ]
    claim = next(c for c in fold(events)["claims"] if c["id"] == "c1")
    assert claim["record"]["citations"][0]["sourceFormat"] == "latex"
