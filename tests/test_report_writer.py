"""Artifact mode: the report as a job, with canned replies and a fake server.
The outline, the sections through the gates and a compile, a section that never passes left to code, the Critic's
objection revised away or kept as a note, the interview and its answers, a stop."""

import asyncio
import json

from agents import report_writer as rw
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.report_writer import fragment, material, refusal
from server import report_tex as rt
from server import reports
from server.store import fold, validate
from tests.test_archive import INFO, page_events
from tests.test_chair import Bus

RID = "rp-1-ab12"


class Srv:
    """The server's try and final build, from the pure parts: the gates by check_prose, a 'compile' that fails on \\oops."""

    def __init__(self, p):
        self.p, self.drafts, self.finals = p, [], []

    async def draft(self, prose, title):
        self.drafts.append(dict(prose))
        bib = rt.bibliography(self.p, {})
        gates = [f"{k}: {w}" for k, v in prose.items() for w in rt.check_prose(v, self.p, bib)]
        if gates:
            return {"gates": gates}
        if any(r"\oops" in v for v in prose.values()):
            return {"gates": [], "errors": ["! Undefined control sequence. l.42 \\oops"], "pdf": False}
        return {"gates": [], "errors": [], "pdf": True, "pages": 5}

    async def final(self, prose, title, notes, objections=None):
        self.finals.append({"prose": prose, "title": title, "notes": notes, "objections": objections or []})
        return {"pages": 7, "pdf": True, "bytes": 1234}


def setup(tmp_path, extra=()):
    events = page_events(tmp_path)
    req = {"type": "report", "id": RID, "reportId": RID, "status": "requested", "author": "w", "board": "t", "page": "1", "t0": 1}
    bus = Bus([*events, dict(req, seq=990, ts=9990), *extra])
    bus.board, bus.http = "t", "http://x"
    ctx = {"bus": bus, "log": lambda *a: None}
    return bus, ctx, Srv(rt.Page("t", "1", bus.log))


OUTLINE = json.dumps({"title": "The arc is sum-free", "story": "We asked whether the arc is sum-free; it is.",
                      "sections": {s: f"plan of {s}" for s in rt.SECTIONS}})


def sec(name, body):
    return {"tag": f"report.section.{name}", "match": "", "reply": f"```latex\n{body}\n```"}


def test_a_report_is_outlined_written_section_by_section_read_by_the_critic_and_built(tmp_path):
    bus, ctx, srv = setup(tmp_path)
    script = [{"tag": "report.outline", "match": "", "reply": OUTLINE},
              # results: a hand-written theorem is refused by the gates, then mended
              {"tag": "report.section.results", "match": "", "reply": "```latex\n\\begin{theorem}x\\end{theorem}\n```", "once": True},
              sec("results", r"We show \result{c1}; the record's \resultstable."),
              # discussion never compiles: the section is left to code, with a note
              sec("discussion", r"\oops"),
              # the conclusion overclaims, the Critic objects, the revision mends it
              {"tag": "report.section.conclusion", "match": "", "reply": "```latex\nEverything is proved forever.\n```", "once": True},
              sec("conclusion", r"The arc is sum-free: \row{c1}."),
              {"tag": "report.critic", "match": "", "once": True, "reply": json.dumps({"verdict": "objects", "objections": [
                  {"section": "conclusion", "quote": "Everything is proved forever.", "why": "Only c1 is proved."}]})},
              {"tag": "report.critic", "match": "", "reply": json.dumps({"verdict": "agrees", "objections": []})}]
    script += [sec(s, f"The {s}, as {{\\row{{c1}}}}.") for s in ("abstract", "introduction", "related", "background")]
    chair, critic = FakeLLM(script, Ledger()), FakeLLM(script, Ledger())
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: critic if role == "verifier" else chair, server=srv,
                               budget={"section_turns": 2, "page_calls": 0}))
    assert out["status"] == "done" and out["pages"] == 7 and out["objections"] == []
    final = srv.finals[-1]
    assert final["title"] == "The arc is sum-free"
    assert final["prose"]["results"].startswith("We show") and final["prose"]["conclusion"] == r"The arc is sum-free: \row{c1}."
    assert "discussion" not in final["prose"] and "did not pass the checks" in final["notes"]["discussion"][0]
    assert any("theorem" in json.dumps(d) for d in srv.drafts)               # the refused draft went to the gates first
    rep = fold(bus.log)["reports"][-1]
    assert rep["status"] == "done" and rep["pages"] == 7
    assert [e["stage"] for e in bus.log if e.get("type") == "report" and e.get("stage")][:3] == ["reading the page", "the outline", "section 1 of 7: Abstract"]
    told = bus.log[-1]
    assert told["type"] == "told" and told["lane"] == "report" and told["agent"] == "Chair" and told["calls"] >= 10
    # a section's turn is a short turn against LaTeX: reasoning off (one reasoned 175 510 tokens); the outline reasons
    assert all(c["reasoning"] == {"enabled": False} for c in chair.calls if c["tag"].startswith("report.section."))
    assert next(c for c in chair.calls if c["tag"] == "report.outline")["reasoning"] is None
        # the Critic read the draft with every macro as what it says
    assert any("the result c1, typeset by code" in c["last"] for c in critic.calls if c["tag"] == "report.critic")


def test_an_objection_the_revision_does_not_mend_stays_in_the_report(tmp_path):
    bus, ctx, srv = setup(tmp_path)
    obj = json.dumps({"verdict": "objects", "objections": [{"section": "abstract", "quote": "c1 is refuted.", "why": "c1 is proved."}]})
    script = [{"tag": "report.outline", "match": "", "reply": OUTLINE}, {"tag": "report.critic", "match": "", "reply": obj},
              *[sec(s, "c1 is refuted.") for s in rt.SECTIONS]]
    llm = FakeLLM(script, Ledger())
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: llm, server=srv, budget={"page_calls": 0}))
    assert out["objections"] and "c1 is proved." in out["objections"][0]["text"]
    assert srv.finals[-1]["objections"][0]["quote"] == "c1 is refuted."      # placed as a footnote by the server


def test_without_a_model_the_report_is_codes(tmp_path):
    bus, ctx, srv = setup(tmp_path)

    class Down:
        model = "down"

        async def chat(self, *a, **kw):
            return {"content": None, "error": "models are off: not allowed outside"}
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: Down(), server=srv, budget={"page_calls": 0}))
    assert out["status"] == "done" and "the report's prose is code's" in out["fallback"]
    assert srv.finals[-1]["prose"] == {} and srv.drafts == []


def test_the_chair_asks_about_the_story_and_the_answers_resume_it(tmp_path):
    bus, ctx, srv = setup(tmp_path)
    ask = json.dumps({"interview": ["What did you set out to show?", "Who is the report for?"]})
    llm = FakeLLM([{"tag": "report.outline", "match": "", "reply": ask}], Ledger())
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: llm, server=srv, budget={"page_calls": 0}))
    assert out["status"] == "asking" and len(out["questions"]) == 2 and srv.finals == []
    chair_msg = next(e for e in bus.log if e.get("type") == "chair" and e.get("reportId") == RID)
    assert "1. What did you set out to show?" in chair_msg["text"] and "Tap Report again" in chair_msg["text"]
    st = fold(bus.log)
    assert st["reports"][-1]["status"] == "asking" and st["thread"][-1]["reportId"] == RID
    assert reports.latest_open(st["reports"])["id"] == RID
    # the answers: asked again with them, and no interview this time
    llm2 = FakeLLM([{"tag": "report.outline", "match": "", "reply": OUTLINE}, *[sec(s, "Text.") for s in rt.SECTIONS],
                    {"tag": "report.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: llm2, server=srv, budget={"page_calls": 0}, may_ask=False,
                               interview=[("What did you set out to show?", "That the arc is sum-free, for a seminar.")], answers=["sy-9"]))
    assert out["status"] == "done"
    outline_call = next(c for c in llm2.calls if c["tag"] == "report.outline")
    assert "for a seminar" in outline_call["last"] and "interview" not in llm2.prompts[0]
    assert next(e for e in bus.log if e.get("answers"))["answers"] == ["sy-9"]


def test_a_stop_ends_the_job_stopped(tmp_path):
    bus, ctx, srv = setup(tmp_path)
    ctx["report_stop_why"] = {RID: "stopped by a second tap"}
    slow = FakeLLM([{"tag": "report.outline", "match": "", "reply": OUTLINE, "delay": 5}], Ledger())

    async def go():
        t = asyncio.create_task(rw.run(ctx, {"id": RID}, llm_for=lambda role: slow, server=srv, budget={"page_calls": 0}))
        await asyncio.sleep(0.05)
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
    asyncio.run(go())
    rep = fold(bus.log)["reports"][-1]
    assert rep["status"] == "stopped" and rep["why"] == "stopped by a second tap"


def test_report_events_and_their_fold():
    base = {"type": "report", "board": "t", "page": "1", "author": "w", "t0": 1}
    assert validate({**base, "id": RID, "reportId": RID, "status": "requested"}) is None
    assert "own reportId" in validate({**base, "id": "x", "reportId": RID, "status": "requested"})
    assert "status" in validate({**base, "id": "x", "reportId": RID, "status": "proved"})
    assert "questions" in validate({**base, "id": "x", "reportId": RID, "status": "asking", "questions": ["?"] * 7})
    evs = [{**base, "id": RID, "reportId": RID, "status": "requested", "ts": 1},
           {**base, "id": "a", "reportId": RID, "status": "running", "stage": "the outline", "ts": 2},
           {**base, "id": "b", "reportId": RID, "status": "stop", "ts": 3}]
    r = reports.fold(evs)[0]
    assert r["status"] == "running" and r["stopAsked"] and r["stage"] == "the outline"
    r = reports.fold(evs + [{**base, "id": "c", "reportId": RID, "status": "stopped", "ts": 4}])[0]
    assert r["status"] == "stopped" and "stage" not in r and reports.latest_open([r]) is None


def test_the_pieces():
    assert fragment("Here:\n```latex\nA $x$.\n```\nthanks") == "A $x$." and fragment("plain") == "plain" and fragment("") is None
    assert "checks refused" in refusal({"gates": ["x"]}) and "LaTeX stopped" in refusal({"gates": [], "errors": ["! e"]})
    assert refusal({"gates": [], "errors": [], "pdf": False, "why": "no sandbox on a machine this installation controls"}) is None


# ---- in the driver's loop: the Chair's page.do report, the interview, the answer that resumes it ----

async def test_the_chair_asks_for_a_report_and_the_answer_to_its_question_goes_to_the_report(monkeypatch):
    import time

    from agents import driver
    from tests.test_chair_task import LoopBus, call, say, until

    class LiveSrv(Srv):
        def __init__(self, bus):
            self.bus, self.drafts, self.finals = bus, [], []

        @property
        def p(self):
            return rt.Page("t", "1", self.bus.log)
    srvs = []
    monkeypatch.setattr(rw, "Server", lambda bus, rid: srvs.append(LiveSrv(bus)) or srvs[-1])
    ask = json.dumps({"interview": ["What did you set out to show?"]})
    script = [call("page.do", verb="report"), {"tag": "chair", "match": "", "reply": "The report is being written.", "once": True},
              {"tag": "report.outline", "match": "", "reply": ask, "once": True},
              {"tag": "report.outline", "match": "", "reply": OUTLINE},
              *[sec(s, "Text.") for s in rt.SECTIONS],
              {"tag": "report.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'},
              {"tag": "chair", "match": "", "reply": "A Chair reply nobody should get."}]
    llm = FakeLLM(script, Ledger())
    bus = LoopBus()
    bus.board, bus.http = "t", "http://x"
    bus.log.append(dict(say("Write the page up as a report"), seq=len(bus.log) + 1, ts=int(time.time() * 1000), board="t", page="1"))
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}, "report": {"page_calls": 0}}, "llm_for": lambda role: llm}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await until(lambda: any(e.get("status") == "asking" for e in bus.log), "the Chair's questions", 10)
        q = next(e for e in bus.log if e["type"] == "chair" and e.get("reportId"))
        assert "What did you set out to show?" in q["text"]
        await asyncio.sleep(0.1)
        bus._put({"type": "say", "id": "sy-ans", "author": "author1", "text": "That the arc is sum-free.", "source": "keyboard"})
        await until(lambda: any(e.get("status") == "done" for e in bus.log), "the report done", 10)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    rep = fold(bus.log)["reports"][-1]
    assert rep["status"] == "done" and rep["by"] == "chair"
    assert next(e for e in bus.log if e.get("answers"))["answers"] == ["sy-ans"]
    assert not any(e["type"] == "chair" and "sy-ans" in (e.get("sayIds") or []) for e in bus.log)     # the answer was the report's
    assert any("That the arc is sum-free." in c["last"] for c in llm.calls if c["tag"] == "report.outline")


def test_more_than_four_questions_are_asked_again_never_cut(tmp_path):
    """R-140: at most four questions; five are refused and the model told (R-111). Five again: the report is written
    from the page."""
    bus, ctx, srv = setup(tmp_path)
    five = json.dumps({"interview": [f"Question {i}?" for i in range(1, 6)]})
    two = json.dumps({"interview": ["What did you set out to show?", "Who is the report for?"]})
    llm = FakeLLM([{"tag": "report.outline", "match": "", "once": True, "reply": five},
                   {"tag": "report.outline", "match": "", "reply": two}], Ledger())
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: llm, server=srv, budget={"page_calls": 0}))
    assert out["status"] == "asking" and out["questions"] == ["What did you set out to show?", "Who is the report for?"]
    assert "You asked 5 questions; ask at most 4" in llm.calls[1]["last"]
    llm2 = FakeLLM([{"tag": "report.outline", "match": "", "once": True, "reply": five},
                    {"tag": "report.outline", "match": "", "once": True, "reply": five},
                    {"tag": "report.outline", "match": "", "reply": OUTLINE}, *[sec(s, "Text.") for s in rt.SECTIONS],
                    {"tag": "report.critic", "match": "", "reply": '{"verdict": "agrees", "objections": []}'}], Ledger())
    out = asyncio.run(rw.write(ctx, {"id": RID}, llm_for=lambda role: llm2, server=srv, budget={"page_calls": 0}))
    assert out["status"] == "done" and len([c for c in llm2.calls if c["tag"] == "report.outline"]) == 3


def test_a_report_keeps_every_objection_and_refuses_five_questions():
    base = {"type": "report", "id": "rs-1", "reportId": RID, "status": "done", "board": "t", "page": "1", "author": "chair", "t0": 1}
    assert validate({**base, "objections": [{"section": "results", "text": f"objection {i}"} for i in range(30)]}) is None
    assert validate({**base, "status": "asking", "questions": [f"q{i}?" for i in range(5)]}) is not None
