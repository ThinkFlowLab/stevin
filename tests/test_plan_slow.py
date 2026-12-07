"""A plan end to end (R-90, R-91), against the fake kernel and canned model replies; a second bus plays the
browser. "Formalise the plan" on a claim with a two-step answer: the steps are adopted and all three statements come
from one Formaliser call; "Sign and prove the plan" signs them with the proof asked for at once; the three searches
run together, the second step and the claim finding proofs from the earlier steps' statements (conditional); the first
step is certified; then the second is put together and certified, then the claim. Every mark is the kernel's."""

import argparse
import asyncio
import json

import pytest
from aiohttp.test_utils import TestServer

from agents import driver as drv
from agents.bus import PageBus, new_id
from agents.llm import FakeLLM
from server.app import make_app
from tests.fake_agents import fake_kernel_app

pytestmark = pytest.mark.slow

S1 = "theorem claim_amgm_s1 (x y : ℝ) : 0 ≤ (x - y) ^ 2 := by"
S2 = "theorem claim_amgm_s2 (x y : ℝ) (h : 0 ≤ (x - y) ^ 2) : 2 * x * y ≤ x ^ 2 + y ^ 2 := by"
P = "theorem claim_amgm (x y : ℝ) : 2 * x * y ≤ x ^ 2 + y ^ 2 := by"


def file(header, body="sorry"):
    return f"import Mathlib\n\n{header}\n  {body}\n"


REPLIES = [
    {"tag": "formaliser", "match": "State these items", "reply": json.dumps({"statements": [
        {"lean": file(S1), "audit": [], "gaps": []}, {"lean": file(S2), "audit": [], "gaps": []}, {"lean": file(P), "audit": [], "gaps": []}]})},
    {"tag": "readback", "match": "readback", "reply": "for all real x and y ..."},
    # the claim's search sees both stubs, the second step's only the first: the first match wins
    {"tag": "prover", "match": "theorem claim_amgm_s2 (x y", "reply": "```lean\n" + file(P, "exact claim_amgm_s2 x y (claim_amgm_s1 x y)") + "```"},
    {"tag": "prover", "match": "theorem claim_amgm_s1 (x y", "reply": "```lean\n" + file(S2, "have := claim_amgm_s1 x y\n  nlinarith [h]") + "```"},
    {"tag": "prover", "match": "", "reply": "```lean\n" + file(S1, "positivity") + "```"},
    {"tag": "critic", "match": "", "reply": "The square of a real number is non-negative; the rest follows by nlinarith."},
]


async def test_a_plan_is_formalised_signed_proved_at_once_and_put_together(tmp_path, monkeypatch):
    kernel_srv = TestServer(fake_kernel_app())
    await kernel_srv.start_server()
    kernel_url = f"http://127.0.0.1:{kernel_srv.port}"
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url=kernel_url)
    srv = TestServer(app)
    await srv.start_server()
    server = f"http://127.0.0.1:{srv.port}"
    try:
        store = app["pages"].store("t", "1")
        base = {"board": "t", "page": "1", "author": "agents", "t0": 1}
        store.append({**base, "type": "stroke", "id": "s1", "author": "w", "pointerId": 1, "pointerType": "pen", "tool": "pen",
                      "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
        store.append({**base, "type": "claim", "id": "cc", "strokeIds": ["s1"], "prose": "2xy <= x^2 + y^2", "short": "amgm", "kind": "claim",
                      "symbols": {}, "dependsOn": []})
        store.append({**base, "type": "reply", "id": "rp", "claimId": "cc", "mode": "ideas", "outcome": "answered", "restated": "r",
                      "short": "square it", "rounds": 1, "further": [], "objections": [],
                      "steps": [{"kind": "claim", "label": "derived", "text": "$(x-y)^2 \\ge 0$"},
                                {"kind": "claim", "label": "derived", "text": "hence $2xy \\le x^2+y^2$", "hypotheses": ["$(x-y)^2 \\ge 0$"]}]})
        llms = {}
        ledger_holder = []

        class _LLM:
            def __new__(cls, cfg, proxy, ledger, name="", log=None):
                ledger_holder[:] = [ledger]
                return llms.setdefault(name, FakeLLM([dict(r) for r in REPLIES], ledger))
        monkeypatch.setattr(drv, "LLM", _LLM)
        args = argparse.Namespace(board="t", page="1", answers=None, recognitions=None, oracle=None, fake=None,
                                  dry=False, server=server, kernel=kernel_url, idle=6, out=str(tmp_path / "out.json"),
                                  offline=True, sandbox="http://127.0.0.1:9")
        driver = asyncio.create_task(drv.run(args))

        async with PageBus(server, "t", "1", author="author1") as browser:
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": "cc", "verb": "formalise plan", "replyId": "rp"})
            for _ in range(120):
                claims = (await browser.state())["claims"]
                if len(claims) == 3 and all(c.get("statementId") for c in claims):
                    break
                await asyncio.sleep(0.25)
            by = {c["id"]: c for c in claims}
            assert set(by) == {"cc", "c-rp-s1", "c-rp-s2"} and all(c["statementId"] for c in claims), [c.get("smallPrint") for c in claims]
            assert by["c-rp-s2"]["record"]["statement"]["readback"]
            formaliser_calls = [c for c in llms["formaliser"].calls if c["tag"] == "formaliser"]
            assert len(formaliser_calls) == 1, "one call for the whole plan"
            # "Sign and prove the plan": one signature per statement, each asking for its proof at once
            for cid in ("c-rp-s1", "c-rp-s2", "cc"):
                await browser.append({"type": "signature", "id": new_id("sg"), "claimId": cid, "statementId": by[cid]["statementId"],
                                      "signer": "author1", "prove": True})
            for _ in range(240):
                claims = {c["id"]: c for c in (await browser.state())["claims"]}
                if all("proved" in c["marks"] for c in claims.values()):
                    break
                await asyncio.sleep(0.25)
            assert all(c["marks"] == ["proved"] for c in claims.values()), {k: c["smallPrint"] for k, c in claims.items()}
        await asyncio.wait_for(driver, 30)
        events = [e for e in store.events]
        certs = {e["claimId"]: e for e in events if e["type"] == "certificate" and e.get("accepted")}
        assert not certs["c-rp-s1"].get("assembled")
        assert certs["c-rp-s2"]["assembled"] and certs["c-rp-s2"]["assumes"] == ["c-rp-s1"]
        assert certs["cc"]["assembled"] and certs["cc"]["assumes"] == ["c-rp-s1", "c-rp-s2"]
        whole = certs["cc"]["solution"]
        # one file with a namespace per part, each step's theorem at Page (R-252)
        assert "sorry" not in whole and whole.count("theorem _root_.Page.claim_amgm_s1 ") == 1
        assert whole.index("claim_amgm_s2 (x y") < whole.index("theorem _root_.Page.claim_amgm ")
        conditional = [e for e in events if e["type"] == "search" and e.get("status") == "conditional"]
        assert {e["claimId"] for e in conditional} == {"c-rp-s2", "cc"}
        assert all(e["type"] != "breakdown" or e.get("text") for e in events)
    finally:
        await srv.close()
        await kernel_srv.close()


async def test_a_false_signed_statement_is_refuted_by_the_search_on_its_negation(tmp_path, monkeypatch):
    """From the proof search's `refute_after_turns`-th turn a search on the derived negation runs beside it;
    its certificate makes the row `refuted` and stops the proof search."""
    from server.negation import negation
    stmt = file("theorem claim_ones (n : ℕ) (hn : 1 ≤ n) : 2 ≤ n := by")
    neg = negation(stmt, "claim_ones")
    replies = [{"tag": "formaliser", "match": "", "reply": json.dumps({"lean": stmt, "audit": [], "gaps": []})},
               {"tag": "readback", "match": "readback", "reply": "every n ≥ 1 is at least 2"},
               {"tag": "prover", "match": "NEGATION", "reply": "```lean\n" + "intro h\n  have := h 1 le_rfl\n  omega".join(neg.rsplit("sorry", 1)) + "```"},
               {"tag": "prover", "match": "", "reply": "```lean\n" + stmt.replace("sorry", "BAD") + "```"},
               {"tag": "critic", "match": "", "reply": "At n = 1 the hypothesis holds and the conclusion fails."}]
    real_loads = drv.tomllib.loads

    def loads(text):
        d = real_loads(text)
        if "formal" in d:
            d["formal"] = {**d["formal"], "refute_after_turns": 2, "refute_turns": 3}
        return d
    monkeypatch.setattr(drv.tomllib, "loads", loads)
    kernel_srv = TestServer(fake_kernel_app())
    await kernel_srv.start_server()
    kernel_url = f"http://127.0.0.1:{kernel_srv.port}"
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url=kernel_url)
    srv = TestServer(app)
    await srv.start_server()
    server = f"http://127.0.0.1:{srv.port}"
    try:
        store = app["pages"].store("t", "1")
        base = {"board": "t", "page": "1", "author": "agents", "t0": 1}
        store.append({**base, "type": "stroke", "id": "s1", "author": "w", "pointerId": 1, "pointerType": "pen", "tool": "pen",
                      "points": [[1, 1, .5, 0, 0, 0], [9, 1, .5, 0, 0, 16]]})
        store.append({**base, "type": "claim", "id": "cc", "strokeIds": ["s1"], "prose": "every n ≥ 1 is at least 2", "short": "ones",
                      "kind": "claim", "symbols": {}, "dependsOn": []})

        class _LLM:
            def __new__(cls, cfg, proxy, ledger, name="", log=None):
                return FakeLLM([dict(r) for r in replies], ledger)
        monkeypatch.setattr(drv, "LLM", _LLM)
        args = argparse.Namespace(board="t", page="1", answers=None, recognitions=None, oracle=None, fake=None,
                                  dry=False, server=server, kernel=kernel_url, idle=6, out=str(tmp_path / "out.json"),
                                  offline=True, sandbox="http://127.0.0.1:9")
        driver = asyncio.create_task(drv.run(args))
        async with PageBus(server, "t", "1", author="author1") as browser:
            await browser.append({"type": "request", "id": new_id("rq"), "claimId": "cc", "verb": "prove"})
            st = await browser.wait_for(lambda m: m.get("type") == "statement", 60)
            await browser.append({"type": "signature", "id": new_id("sg"), "claimId": "cc", "statementId": st["id"], "signer": "author1"})
            for _ in range(240):
                c = (await browser.state())["claims"][0]
                if c["marks"] != ["open"] and c["complete"]:
                    break
                await asyncio.sleep(0.25)
            assert c["marks"] == ["refuted"] and c["smallPrint"].startswith("counterexample · kernel"), c["smallPrint"]
        await asyncio.wait_for(driver, 30)
        negs = [e for e in store.events if e["type"] == "negation"]
        # the negation of the statement as signed: inside the page's namespace (agents/page_lean.py)
        assert len(negs) == 1 and negs[0]["lean"] == negation(st["lean"], "claim_ones") and negs[0]["negationOf"] == st["id"]
        assert neg.split("theorem", 1)[1] in negs[0]["lean"]
        proof_turns = [e["turn"] for e in store.events if e["type"] == "search" and e.get("statementId") == st["id"] and e.get("turn")]
        assert max(proof_turns) < 40, "the proof search was stopped by the refutation"
    finally:
        await srv.close()
        await kernel_srv.close()
