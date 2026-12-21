"""The Genius's draft is on the row as soon as it is written, marked unchecked, and the checked reply replaces it
(R-233, R-56; invariant 8's rule 10)."""

import json

from agents import genius
from agents.llm import FakeLLM
from server.store import PageStore, validate
from tests.test_genius import CLAIM, DEFN, QUICK, AGREE, Bus, final, tools
from tests.test_store import B, question_page, reply

REFUTE = {"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": True, "experiment": "sample", "suspect": []})}


def draft(**kw) -> dict:
    base = {"type": "draft", "id": "df1", "replyId": "rp1", "claimId": "cq", "author": "genius", "mode": "answer", "round": 1,
            "outcome": "answered", "restated": "is D concentrated?", "short": "Yes, as drafted.",
            "steps": [{"kind": "claim", "label": "derived", "text": "Var = sum of covariances", "hypotheses": ["A finite"]}], "further": []}
    return {**B, **base, **kw}


async def test_the_draft_is_on_the_page_before_any_check_and_each_revision_is_shown():
    srv, tl, ledger = await tools()
    try:
        bus, seen = Bus(), {}

        async def progress(agent, text, done=False):
            # what was on the page when each check began
            seen.setdefault(f"{agent}: {text.split(' · ')[0]}", [e["type"] for e in bus.events])
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final()},
                     {"tag": "genius.revise", "match": "", "reply": final(short="Yes, revised.")}], ledger)
        v = FakeLLM([REFUTE,
                     {"tag": "verifier.steps", "match": "", "once": True, "reply": json.dumps({"verdict": "objections", "objections": [
                         {"step": 2, "severity": "fatal", "text": "Step 2 claims equality; only an upper bound holds."}], "resolved": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "objections": [], "resolved": ["o1-1"]})}], ledger)
        r = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM, DEFN], budget={"rounds": 3}, request_id="rq1", progress=progress)
        drafts = bus.of("draft")
        assert [(d["round"], d["short"]) for d in drafts] == [(1, json.loads(final())["short"]), (2, "Yes, revised.")]
        assert all(d["replyId"] == r["id"] and d["requestId"] == "rq1" and d["mode"] == "answer" for d in drafts)
        types = [e["type"] for e in bus.events]
        assert types.index("draft") < types.index("evidence") < types.index("reply")
        # each check began with the draft already on the page
        for check in ("Librarian: looking up what the answer remembers", "Critic: trying to refute the answer",
                      "Critic: reading the answer step by step"):
            assert "draft" in seen[check], check
        assert types.index("draft", types.index("draft") + 1) < types.index("reply")       # the revision, before its reading
    finally:
        await srv.close()


async def test_an_ill_posed_draft_is_shown_before_its_checks():
    srv, tl, ledger = await tools()
    try:
        bus, before = Bus(), []

        async def progress(agent, text, done=False):
            if agent == "Critic" and not before:
                before.extend(bus.of("draft"))
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final(outcome="ill-posed", short="Ill-posed: the mass is not given.", testable=None)}], ledger)
        v = FakeLLM([REFUTE, {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "agree", "objections": [], "resolved": []})}], ledger)
        r = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM], progress=progress)
        assert r["outcome"] == "ill-posed" and [d["outcome"] for d in before] == ["ill-posed"]
    finally:
        await srv.close()


async def test_a_quick_answer_has_no_draft():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        r = await genius.answer(bus, FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}], ledger), FakeLLM([AGREE], ledger), tl, CLAIM, [CLAIM])
        assert r["stage"] == "quick" and not bus.of("draft")
    finally:
        await srv.close()


def test_a_draft_validates_as_an_answer_that_names_its_reply():
    assert validate(draft()) is None
    assert "replyId" in validate(draft(replyId=None))
    assert "Genius" in validate(draft(author="critic"))
    assert "answer's or ideas'" in validate(draft(mode="attack"))
    assert "label" in validate(draft(steps=[{"kind": "claim", "label": "certain", "text": "x"}]))
    assert "mark" in validate(draft(steps=[{"kind": "claim", "label": "derived", "text": "x", "marks": ["proved"]}]))


def test_the_draft_is_on_the_row_until_its_reply_replaces_it(tmp_path):
    st = question_page(tmp_path)
    st.append({**B, "type": "request", "id": "rq1", "claimId": "cq", "verb": "try harder"})
    st.append({**B, "type": "progress", "id": "pg1", "claimId": "cq", "agent": "Genius", "lane": "genius", "text": "thinking"})
    st.append(draft(requestId="rq1"))
    st.append({**B, "type": "progress", "id": "pg2", "claimId": "cq", "agent": "Critic", "lane": "genius", "text": "trying to refute the answer"})
    c = st.state()["claims"][0]
    rec = c["record"]
    assert rec["drafts"]["answer"]["short"] == "Yes, as drafted." and rec["drafts"]["answer"]["steps"][0]["item"] == "s1"
    assert "replies" not in rec and "answers" not in rec                     # not an answer of the row's: nothing to adopt or select
    assert [n["agent"] for n in rec["notes"]] == ["Critic"]                  # the job is still at work: a draft ends no lane
    assert not any(q.get("ended") for q in rec["requests"])
    assert c["marks"] == ["open"] and c["smallPrint"].startswith("the Genius's draft, not yet checked: Yes, as drafted. · ")
    st.append(reply(requestId="rq1", short="Yes, checked."))
    c = st.state()["claims"][0]
    assert "drafts" not in c["record"] and c["record"]["replies"]["answer"]["short"] == "Yes, checked."
    assert "drafted" not in c["record"]["replies"]["answer"]                 # the same verdict: nothing withdrawn
    assert not c["record"].get("notes") and "draft" not in c["smallPrint"]


def test_a_verdict_the_checks_reversed_stays_readable_as_withdrawn(tmp_path):
    st = question_page(tmp_path)
    st.append(draft(outcome="ill-posed", short="Ill-posed: the mass is not given."))
    st.append(draft(id="df2", round=2, outcome="answered", short="Yes."))
    st.append(reply())
    view = st.state()["claims"][0]["record"]["replies"]["answer"]
    assert view["drafted"]["outcome"] == "ill-posed" and view["drafted"]["short"] == "Ill-posed: the mass is not given."


def test_a_stopped_job_takes_its_draft_back(tmp_path):
    st = question_page(tmp_path)
    st.append(draft(job="j1"))
    st.append({**B, "type": "cancel", "id": "cn1", "claimId": "cq", "lane": "genius", "requestIds": [], "job": "j1"})
    assert "drafts" not in st.state()["claims"][0]["record"]


def test_the_chair_reads_the_draft_as_unchecked(tmp_path):
    from agents.context import row_text
    st = question_page(tmp_path)
    st.append(draft())
    claims = st.state()["claims"]
    text = row_text(claims[0], claims=claims)
    assert "NOT YET CHECKED" in text and "Yes, as drafted." in text


def test_a_page_without_drafts_is_unchanged(tmp_path):
    st: PageStore = question_page(tmp_path)
    st.append(reply())
    assert "drafts" not in st.state()["claims"][0]["record"]


def test_a_draft_whose_job_failed_says_its_checks_failed(tmp_path):
    st = question_page(tmp_path)
    st.append(draft())
    assert st.state()["claims"][0]["smallPrint"].startswith("the Genius's draft, not yet checked: ")
    st.append({**B, "type": "told", "id": "td1", "claimId": "cq", "lane": "genius", "verb": "answer", "agent": "Genius",
               "status": "failed: RuntimeError", "seconds": 1.0, "told": {"index": [], "definitions": [], "notes": [], "chars": 0}, "pulled": [], "prompt": "[system]\nrules", "calls": 1, "cost": 0.01})
    assert st.state()["claims"][0]["smallPrint"].startswith("the Genius's draft, its checks failed: Yes, as drafted. · ")
