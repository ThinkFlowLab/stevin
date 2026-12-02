"""Slow: the Genius and the Experimenter through the real driver and server, with a scripted model, the fake kernel and
the fake sandbox. A question is answered unasked; a step is adopted into a claim; "ideas" and "test examples" are worked
in lanes of their own; nothing carries a mark."""

import argparse
import asyncio
import json
from pathlib import Path

import pytest
from aiohttp.test_utils import TestServer

from agents import driver as drv
from agents.bus import PageBus, new_id
from agents.llm import FakeLLM
from server.app import make_app
from tests.fake_agents import fake_kernel_app, fake_sandbox_app, program
from tests.test_genius import final

pytestmark = pytest.mark.slow
FIX = Path(__file__).parent / "fixtures" / "ink" / "sum-free-1.jsonl"

REPLIES = [
    {"tag": "conjecturer", "match": "", "reply": json.dumps({"reading": "a claim and a question", "agrees_with_record": True, "disagreement": None, "claims": [
        {"short": "third", "prose": "Every finite set A of positive integers has a sum-free subset of size at least |A|/3.", "symbols": {}, "depends_on": [], "kind": "claim"},
        {"short": "concentrated", "prose": "Is |B_θ| concentrated near n/3?", "symbols": {}, "depends_on": [], "kind": "question"}]})},
    {"tag": "genius.quick", "match": "QUICKQ", "reply": json.dumps({"known": True, "restated": "Is the arc sum-free?", "outcome": "answered", "short": "Yes.",
        "steps": [{"label": "derived", "text": "x + y lies in (2/3, 4/3).", "hypotheses": []}], "further": []})},
    {"tag": "verifier.quick", "match": "", "reply": json.dumps({"verdict": "agree", "why": "the sum leaves the arc"})},
    {"tag": "genius", "match": "", "reply": final()},
    {"tag": "genius.ideas", "match": "", "reply": final(short="Try the probabilistic method with a random dilation.", testable=None)},
    {"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": True, "experiment": "sample the variance", "suspect": []})},
    {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "resolved": [], "objections": [
        {"step": 3, "severity": "gap", "text": "Step 3 is a recollection I cannot vouch for."}]})},
    {"tag": "experimenter", "match": "", "reply": program({"status": "no counterexample", "bound": "every A ⊆ {1,…,12} with |A| ≤ 6", "checked": 2509})},
    {"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": None})},
]


async def scenario(tmp_path, monkeypatch):
    kernel_srv, sandbox_srv = TestServer(fake_kernel_app()), TestServer(fake_sandbox_app())
    await kernel_srv.start_server()
    await sandbox_srv.start_server()
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url=f"http://127.0.0.1:{kernel_srv.port}")
    srv = TestServer(app)
    await srv.start_server()
    server = f"http://127.0.0.1:{srv.port}"
    try:
        store = app["pages"].store("t", "1")
        for e in (json.loads(l) for l in FIX.read_text().splitlines() if l.strip()):
            if e["type"] == "stroke":
                store.append({k: v for k, v in e.items() if k != "seq"})
        ids = [s["id"] for s in store.state()["strokes"]]
        store.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 1, "strokeIds": ids, "kind": "group",
                      "text": "some B ⊆ A sum-free, |B| ≥ n/3. Is |B_θ| concentrated?", "model": "fake", "machine": "fake", "seconds": 0.1})
        holder, llms = [], {}

        class _LLM:
            def __new__(cls, cfg, proxy, ledger, name="", log=None):
                holder[:] = [ledger]
                return llms.setdefault(name, FakeLLM([dict(r) for r in REPLIES], ledger))
        monkeypatch.setattr(drv, "LLM", _LLM)
        args = argparse.Namespace(board="t", page="1", answers=None, recognitions=None, oracle=None, fake=None, dry=False, server=server,
                                  kernel=f"http://127.0.0.1:{kernel_srv.port}", sandbox=f"http://127.0.0.1:{sandbox_srv.port}", offline=True,
                                  idle=6, out=str(tmp_path / "out.json"))
        driver = asyncio.create_task(drv.run(args))
        async with PageBus(server, "t", "1", author="author1") as browser:
            # the question is answered unasked, as its own job, with the Critic's and the Experimenter's work shown while it runs
            reply = await browser.wait_for(lambda m: m.get("type") == "reply" and m.get("mode") == "answer", 60)
            assert reply and reply["outcome"] == "answered" and reply["rounds"] == 1 and reply["author"] == "genius"
            # what the answer remembers was looked up before the Critic read it, so the reply is the lane's last word
            await asyncio.sleep(0.5)
            state = await browser.state()
            claim = next(c for c in state["claims"] if c["short"] == "third")
            q = next(c for c in state["claims"] if c["short"] == "concentrated")
            assert reply["claimId"] == q["id"] and q["marks"] == ["open"] and claim["marks"] == ["open"]
            assert q["smallPrint"].startswith("Genius · 1 round · Critic: 1 objection open · 2 derived, 1 remembered, 0 assumed · no counterexample")
            view = q["record"]["replies"]["answer"]
            assert [o["text"] for o in view["objections"]] == ["Step 3 is a recollection I cannot vouch for."] and view["provenance"] == q["smallPrint"]
            assert any(e["replyId"] == reply["id"] and e["purpose"] == "refute" for e in q["record"]["evidence"])
            assert "ideas" in q["buttons"] and "formalise" not in q["buttons"]
            agents_said = {(e["agent"]) for e in store.events if e["type"] == "progress" and e.get("claimId") == q["id"]}
            assert {"Genius", "Critic", "Experimenter", "Librarian"} <= agents_said
            # adopt step 2: the server writes the claim; it is open, proposed, and takes verbs like any claim
            await browser.append({"type": "adopt", "id": new_id("ad"), "claimId": q["id"], "replyId": reply["id"], "item": "s2"})
            adopted = await browser.wait_for(lambda m: m.get("type") == "claim" and m.get("proposedBy") == "genius", 10)
            assert adopted and adopted["id"] == f"c-{reply['id']}-s2" and adopted["author"] == "server"
            # an adopted further question is answered unasked too
            await browser.append({"type": "adopt", "id": new_id("ad"), "claimId": q["id"], "replyId": reply["id"], "item": "fa"})
            second = await browser.wait_for(lambda m: m.get("type") == "reply" and m.get("claimId") == f"c-{reply['id']}-fa", 60)
            assert second and second["mode"] == "answer"
            # two stages: a question the Genius knows at once is answered in one quick exchange; "Try harder" runs the thorough stage
            base = {"strokeIds": ids[:2], "symbols": {}, "dependsOn": [], "buttons": ["ideas"]}
            easy = await browser.append({"type": "claim", "id": new_id("c"), "short": "arc-q", "kind": "question", "prose": "QUICKQ Is the arc (1/3, 2/3) sum-free?", **base})
            quick = await browser.wait_for(lambda m: m.get("type") == "reply" and m.get("claimId") == easy["id"], 30)
            assert quick and quick["stage"] == "quick" and quick["critic"]["verdict"] == "agree" and quick["rounds"] == 0
            e = next(c for c in (await browser.state())["claims"] if c["id"] == easy["id"])
            assert e["smallPrint"].startswith("Genius · quick answer, without reasoning · Critic agrees on one quick reading")
            rq_h = new_id("rq")
            await browser.append({"type": "request", "id": rq_h, "claimId": easy["id"], "verb": "try harder"})
            harder = await browser.wait_for(lambda m: m.get("type") == "reply" and m.get("requestId") == rq_h, 60)
            assert harder and harder["stage"] == "full" and harder["rounds"] == 1
            await asyncio.sleep(0.5)
            e = next(c for c in (await browser.state())["claims"] if c["id"] == easy["id"])
            assert e["record"]["replies"]["answer"]["id"] == harder["id"] and e["smallPrint"].startswith("Genius · 1 round")      # the thorough reply replaces the quick one
            # "ideas" and "test examples" on the claim, at the same time: two lanes, neither waits for the other
            rq_i, rq_t = new_id("rq"), new_id("rq")
            await browser.append({"type": "request", "id": rq_i, "claimId": claim["id"], "verb": "ideas"})
            await browser.append({"type": "request", "id": rq_t, "claimId": claim["id"], "verb": "test examples"})
            ideas = await browser.wait_for(lambda m: m.get("type") == "reply" and m.get("requestId") == rq_i, 60)
            ev = await browser.wait_for(lambda m: m.get("type") == "evidence" and m.get("requestId") == rq_t, 60)
            assert ideas and ideas["mode"] == "ideas" and ideas["short"].startswith("Try the probabilistic method")
            assert ev and ev["status"] == "no counterexample" and ev["text"] == "no counterexample: every A ⊆ {1,…,12} with |A| ≤ 6 · 2 509 cases · evidence"
            await asyncio.sleep(0.5)
            c = next(c for c in (await browser.state())["claims"] if c["id"] == claim["id"])
            assert c["marks"] == ["open"] and c["smallPrint"].endswith(ev["text"]) and "requested" not in c["smallPrint"]
            assert c["record"]["replies"]["ideas"]["requestId"] == rq_i and "answer" not in c["record"]["replies"]
            s2 = next(x for x in (await browser.state())["claims"] if x["id"] == adopted["id"])
            assert s2["smallPrint"].startswith("proposed by the Genius · step 2")
            # Literature on the adopted step's row: the Librarian searches because a tap asked, in its own lane, and the job ends
            # in a summary that says where it looked (the fixture's Librarian finds nothing; the run is offline)
            rq_l = new_id("rq")
            await browser.append({"type": "request", "id": rq_l, "claimId": adopted["id"], "verb": "literature"})
            lit = await browser.wait_for(lambda m: m.get("type") == "literature" and m.get("requestId") == rq_l, 30)
            assert lit and lit["found"] == [] and [x["where"] for x in lit["searched"]] == ["shelf"]
            await asyncio.sleep(0.5)
            d = next(c for c in (await browser.state())["claims"] if c["id"] == adopted["id"])
            assert d["marks"] == ["open"] and d["smallPrint"].endswith("literature: nothing found · searched your papers") and not d["record"]["notes"]
            assert "marks" not in json.dumps([e for e in store.events if e["type"] in ("reply", "evidence", "adopt", "lookup", "literature")])
        result = await asyncio.wait_for(driver, 40)
        # nothing is searched for unasked: the only Librarian job is the tap's
        assert not [x for x in result["claims"] if x["verb"] == "cite"]
        verbs = sorted((x["verb"], x["status"].split(",")[0]) for x in result["claims"])
        assert verbs == [("answer", "answered"), ("answer", "answered"), ("answer", "answered"), ("ideas", "answered"), ("literature", "nothing found"),
                         ("test examples", "no counterexample"), ("try harder", "answered")], verbs
        assert {"genius", "verifier.steps", "experimenter"} <= set(result["ledger"]["by_tag"])
    finally:
        await srv.close()
        await kernel_srv.close()
        await sandbox_srv.close()


def test_genius_and_experimenter_through_the_driver(tmp_path, monkeypatch):
    asyncio.run(scenario(tmp_path, monkeypatch))
