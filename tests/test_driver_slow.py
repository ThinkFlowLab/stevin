"""The interactive driver of plan M5 against a fake kernel and canned model replies: a second bus plays the
browser. It answers the Conjecturer's R-29 question by tap, taps `prove` on the claim, signs the read-back,
and the fold ends with a proved mark; the driver returns when no request arrives within the idle limit."""

import argparse
import asyncio
import json
import re
from pathlib import Path

import aiohttp
import pytest
from aiohttp.test_utils import TestServer

from agents import driver as drv
from agents.bus import PageBus, new_id
from agents.llm import FakeLLM
from server.app import append_server, make_app
from tests.fake_agents import FAKE_REPLIES, fake_kernel_app

pytestmark = pytest.mark.slow
FIX = Path(__file__).parent / "fixtures" / "ink" / "sum-free-1.jsonl"


async def scenario(tmp_path, monkeypatch):
    kernel_srv = TestServer(fake_kernel_app())
    await kernel_srv.start_server()
    kernel_url = f"http://127.0.0.1:{kernel_srv.port}"
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url=kernel_url)
    srv = TestServer(app)
    await srv.start_server()
    server = f"http://127.0.0.1:{srv.port}"
    try:
        store = app["pages"].store("t", "1")
        for e in (json.loads(l) for l in FIX.read_text().splitlines() if l.strip()):
            if e["type"] == "stroke":
                store.append({k: v for k, v in e.items() if k != "seq"})
        ids = [s["id"] for s in store.state()["strokes"]]
        store.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 1, "strokeIds": ids,
                      "kind": "group", "text": "x > 0 => x + 1 > 0", "model": "fake", "machine": "fake", "seconds": 0.1})

        # the Conjecturer disagrees with the record, so a question comes first (R-29)
        replies = [dict(r) for r in FAKE_REPLIES]
        first = json.loads(replies[0]["reply"])
        first.update({"agrees_with_record": False, "disagreement": "The record says x + 1 > 0; the ink says x + 1 ≥ 1."})
        replies[0]["reply"] = json.dumps(first)
        # the transcription tapped (the second lasso's question): the rows are written again from it, without the image
        replies.insert(1, {"tag": "conjecturer.record", "match": "", "reply": FAKE_REPLIES[0]["reply"]})
        # the Formaliser's first try is a tautology, rejected by the trivial copy; a claim Mathlib cannot state is a gap
        tautology = "import Mathlib\n\ntheorem claim_arc (x : ℝ) : x = x := by\n  sorry\n"
        replies.insert(0, {"tag": "formaliser", "match": "GAPCLAIM", "reply": json.dumps({"gap": "a notion of the circumference of a circle"})})
        replies.insert(1, {"tag": "formaliser", "match": "", "once": True, "reply": json.dumps({"lean": tautology, "audit": []})})
        # Re-formalize: the rejected statement may not come back, so the second formalisation says it otherwise
        from tests.fake_agents import STATEMENT
        replies.insert(0, {"tag": "formaliser", "match": "rejected the earlier statement",
                           "reply": json.dumps({"lean": STATEMENT.replace("(h : 0 < x)", "(h : 0 ≤ x)"), "audit": []})})
        # the Critic's attack: nothing found; with no sandbox here, a counterexample could not be confirmed anyway
        replies.insert(0, {"tag": "critic.attack", "match": "", "reply": json.dumps({
            "restated": "x > 0 implies x + 1 > 0", "outcome": "stands", "short": "Nothing found.", "witness": None,
            "steps": [{"kind": "claim", "label": "derived", "text": "At $x \\to 0^+$, $x + 1 \\to 1 > 0$.", "hypotheses": []}], "further": []})})
        llms = {}

        def llm_for(role):
            return llms.setdefault(role, FakeLLM([dict(r) for r in replies], ledger_holder[0]))
        ledger_holder = []

        class _LLM:
            def __new__(cls, cfg, proxy, ledger, name="", log=None):
                ledger_holder[:] = [ledger]
                return llm_for(name)
        monkeypatch.setattr(drv, "LLM", _LLM)
        # the second claim's job hangs until it is cancelled, so a forget has something running to stop
        cancelled = []
        real_work = drv.work_claim

        async def work(ctx, claim, **kw):
            if claim.get("short") != "arc-2":
                return await real_work(ctx, claim, **kw)
            try:
                await asyncio.sleep(120)
            except asyncio.CancelledError:
                cancelled.append(claim["short"])
                raise
        monkeypatch.setattr(drv, "work_claim", work)

        args = argparse.Namespace(board="t", page="1", answers=None, recognitions=None, oracle=None, fake=None,
                                  dry=False, server=server, kernel=kernel_url, idle=4, out=str(tmp_path / "out.json"),
                                  offline=True, sandbox="http://127.0.0.1:9")       # no network and no sandbox in this test
        driver = asyncio.create_task(drv.run(args))

        async with PageBus(server, "t", "1", author="author1") as browser:
            q = await browser.wait_for(lambda m: m.get("type") == "question", 20)
            assert q and q["recognitionId"] == "r-1" and len(q["options"]) == 3
            state = await browser.state()
            assert state["recognitions"][0]["openQuestion"]["id"] == q["id"]
            await browser.append({"type": "answer", "id": new_id("a"), "questionId": q["id"], "choice": 1})
            claim = await browser.wait_for(lambda m: m.get("type") == "claim", 20)
            assert claim and claim["short"] == "arc"
            # a verb without an agent behind it is recorded and changes nothing
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": claim["id"], "verb": "describe"})
            await asyncio.sleep(0.5)
            c = (await browser.state())["claims"][0]
            assert c["marks"] == ["open"] and c["smallPrint"] == "no evidence yet" and [r["verb"] for r in c["record"]["requests"]] == ["describe"]
            # an attack is the Critic's, on a lane of its own: one reply under the row, which stays open
            rq = new_id("rq")
            await browser.append({"type": "request", "id": rq, "claimId": claim["id"], "verb": "attack"})
            att = await browser.wait_for(lambda m: m.get("type") == "reply" and m.get("mode") == "attack", 20)
            assert att and att["author"] == "critic" and att["outcome"] == "stands" and att["requestId"] == rq
            c = (await browser.state())["claims"][0]
            assert c["marks"] == ["open"] and c["record"]["replies"]["attack"]["provenance"].startswith("Critic: no hole found")
            told = await browser.wait_for(lambda m: m.get("type") == "told" and m.get("lane") == "critic", 10)
            assert told and told["agent"] == "Critic" and told["verb"] == "attack"
            # a note lassoed for the claim starts nothing, and the next job on the claim is shown it
            await browser.append({"type": "claim", "id": "n-hint", "strokeIds": ids[:2], "recognitionId": "r-1", "prose": "try `positivity` first", "short": "hint",
                                  "kind": "note", "about": [claim.get("ref") or "c1"], "buttons": []})
            await asyncio.sleep(0.5)
            nrow = next(c for c in (await browser.state())["claims"] if c["id"] == "n-hint")
            assert nrow["ref"] == "n1" and nrow["appliesTo"] == ["c1"] and nrow["record"]["notes"] == []
            # prove: the Formaliser writes the statement, the read-back waits for the signature
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": claim["id"], "verb": "prove"})
            first = await browser.wait_for(lambda m: m.get("type") == "statement", 60)
            assert first and first["readback"] and first["temperature"] == 0.2 and first["version"] == 1
            assert first["attempts"] == 2 and ": x = x" not in first["lean"]  # the tautology was rejected, the second try landed
            assert "agree" not in first and "second" not in first            # one formalisation, no agreement check
            c = (await browser.state())["claims"][0]
            assert c["smallPrint"] == "statement awaits signature"
            # the record of what the job was told: written at the job's end, its prompt kept whole in the event and out of the push
            told = await browser.wait_for(lambda m: m.get("type") == "told" and m.get("lane") == "formal", 20)
            assert told and told["verb"] == "prove" and told["calls"] >= 2 and told["told"]["definitions"] == [] and "Claim: " in told["prompt"]
            assert told["told"]["notes"] == ["n1"] and "try `positivity` first" in told["prompt"]
            c = (await browser.state())["claims"][0]
            assert "prompt" not in json.dumps(c["record"]) and c["record"]["told"][-1]["id"] == told["id"]
            # Re-formalize: the unsigned statement is replaced by a new one at another temperature
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": claim["id"], "verb": "reformalise"})
            st = await browser.wait_for(lambda m: m.get("type") == "statement" and m["id"] != first["id"], 60)
            assert st and st["temperature"] == 0.7 and st["version"] == 2 and st["name"] != first["name"]
            c = (await browser.state())["claims"][0]
            assert c["statementId"] == st["id"] and c["smallPrint"] == "statement awaits signature"
            assert (await browser.state())["agents"] == 1
            # the unsigned read-back does not hold the driver: a lasso lassoed now is read at once
            # a reading is never the page's to write (server/schema.py): the server writes this one, as it writes a typed reading
            await append_server(app, "t", "1", {"type": "recognition", "id": "r-2", "strokeIds": ids[:3], "kind": "expression",
                                                "text": "x + 1 > 0", "model": "fake", "machine": "fake", "seconds": 0.1})
            pg = await browser.wait_for(lambda m: m.get("type") == "progress" and m.get("recognitionId") == "r-2", 20)
            assert pg and pg["agent"] == "Conjecturer"
            q2 = await browser.wait_for(lambda m: m.get("type") == "question" and m.get("recognitionId") == "r-2", 20)
            assert q2
            await browser.append({"type": "answer", "id": new_id("a"), "questionId": q2["id"], "choice": 0})
            c2 = await browser.wait_for(lambda m: m.get("type") == "claim" and m.get("recognitionId") == "r-2", 20)
            assert c2 and c2["short"] == "arc-2" and c2["reading"] == "x + 1 > 0"      # the transcription, chosen, is the reading
            assert [x["claimIds"] for x in (await browser.state())["recognitions"] if x["id"] == "r-2"] == [[c2["id"]]]
            assert not driver.done()
            # a verb tapped on a lane that is already busy is an undo: the job stops, the row goes back, nothing starts
            first_tap = await browser.append({"type": "request", "id": new_id("rq"), "claimId": c2["id"], "verb": "prove"})
            await asyncio.sleep(1.0)
            before = next(c for c in (await browser.state())["claims"] if c["id"] == c2["id"])
            assert [r["verb"] for r in before["record"]["requests"]] == ["prove"]   # asked for, and the job above is hanging on it
            second_tap = await browser.append({"type": "request", "id": new_id("rq"), "claimId": c2["id"], "verb": "prove"})
            undone = await browser.wait_for(lambda m: m.get("type") == "cancel", 20)
            assert undone and undone["lane"] == "formal" and cancelled == ["arc-2"]
            assert set(undone["requestIds"]) == {first_tap["id"], second_tap["id"]}   # both taps withdrawn, neither left standing
            after = next(c for c in (await browser.state())["claims"] if c["id"] == c2["id"])
            assert after["record"]["requests"] == [] and after["record"]["notes"] == []      # nothing asked for, nothing at work
            assert after["marks"] == ["open"]
            await asyncio.sleep(1.0)
            assert cancelled == ["arc-2"]                                            # and nothing new was started
            cancelled.clear()

            # forgetting a claim whose job is running stops the job and takes the claim off the page
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": c2["id"], "verb": "prove"})
            await asyncio.sleep(1.0)
            await browser.append({"type": "forget", "id": new_id("f"), "claimId": c2["id"]})
            for _ in range(50):
                if cancelled:
                    break
                await asyncio.sleep(0.1)
            assert cancelled == ["arc-2"]
            assert [c["id"] for c in (await browser.state())["claims"]] == [claim["id"], "n-hint"]
            # a definition is not proved: a tap on prove (from an old row) writes no statement and no note (formalised)
            base = {"strokeIds": ids[:2], "symbols": {}, "dependsOn": [], "buttons": []}
            dfn = await browser.append({"type": "claim", "id": new_id("c"), "short": "def-b", "prose": "Define b = 2a.", "kind": "definition", **base})
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": dfn["id"], "verb": "prove"})
            gap = await browser.append({"type": "claim", "id": new_id("c"), "short": "gap-circle", "kind": "claim",
                                        "prose": "GAPCLAIM The circumference of a circle of radius r is 2πr.", **base})
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": gap["id"], "verb": "formalise"})
            note = await browser.wait_for(lambda m: m.get("type") == "gap" and m.get("claimId") == gap["id"], 30)   # a record, not a note
            assert note and "circumference" in note["text"] and note["version"] == 1 and note["temperature"] == 0.2
            s = await browser.state()
            d = next(c for c in s["claims"] if c["id"] == dfn["id"])
            g = next(c for c in s["claims"] if c["id"] == gap["id"])
            assert d["statementId"] is None and d["smallPrint"] == "no evidence yet" and d["record"]["progress"] is None
            # the gap's notions are searched for before it stands: here there is no index, and the row says so
            assert g["statementId"] is None and g["smallPrint"].startswith("not formalised: Mathlib lacks a notion of the circumference of a circle")
            assert g["smallPrint"].endswith(" · unchecked: no Mathlib index on this machine") or "searched" in g["smallPrint"]
            assert g["record"]["gap"]["id"] == note["id"] and g["record"]["notes"] == []
            # the signature resumes the claim's last worked verb, prove: the search runs and the Critic writes
            await browser.append({"type": "signature", "id": new_id("sg"), "claimId": claim["id"], "statementId": st["id"], "signer": "author1"})
            bd = await browser.wait_for(lambda m: m.get("type") == "breakdown", 60)
            assert bd
            # proved, dashed, at the clean compile; the certificate in the background makes it final (R-272)
            ce = await browser.wait_for(lambda m: m.get("type") == "certificate" and m.get("accepted"), 60)
            assert ce and ce["compiledId"]
            c = (await browser.state())["claims"][0]
            assert c["marks"] == ["proved"] and c["complete"] and re.fullmatch(r"kernel 0\.6 s( · v[^ ]+)?", c["smallPrint"]), c["smallPrint"]   # and the toolchain
            assert c["record"]["signature"]["signer"] == "author1" and [r["verb"] for r in c["record"]["requests"]] == ["describe", "attack", "prove", "reformalise"]
            assert c["record"]["breakdown"]["text"] and c["record"]["certificate"]["turns"] == 1
            # the page is deleted under the driver: it stops at once with the reason, and the browser hears too
            async with aiohttp.ClientSession() as s:
                async with s.delete(f"{server}/api/pages/t/1") as r:
                    assert r.status == 200 and (await r.json())["trash"].startswith("t/.trash/1-")
            gone = await browser.wait_for(lambda m: m.get("type") == "closed", 10)
            assert gone and gone["reason"] == "page deleted"
        result = await asyncio.wait_for(driver, 30)
        assert result["stopped"] == "page closed: page deleted" and result["interactive"]
        assert [(x["verb"], x["status"]) for x in result["claims"] if x["verb"] != "cite"] == [("attack", "stands"), ("prove", "awaiting signature"), ("reformalise", "awaiting signature"),
                                                                     ("formalise", "gap"), ("prove", "proved")]
        assert result["margin"] == []                       # the page is gone; the record is in its trash
    finally:
        await srv.close()
        await kernel_srv.close()


def test_interactive_driver(tmp_path, monkeypatch):
    asyncio.run(scenario(tmp_path, monkeypatch))

