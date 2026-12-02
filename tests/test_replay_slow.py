"""The whole pipeline on a fixture page with canned model replies and a fake kernel service:
Conjecturer, Librarian (real corpus index if present), Formaliser (statement and read-back), signature
handled by the server, proof search, certificate, Critic; the fold shows the marks. No network."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from aiohttp.test_utils import TestServer

from agents import conjecturer, critic, formaliser, librarian, search
from agents.bus import PageBus, new_id
from agents.kernel_client import KernelClient
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server.app import make_app
from tests.fake_agents import FAKE_REPLIES, STATEMENT, fake_kernel_app

pytestmark = pytest.mark.slow
FIX = Path(__file__).parent / "fixtures" / "ink" / "sum-free-1.jsonl"

async def pipeline(tmp_path, monkeypatch):
    # the shelf is empty here, not whatever corpus/index/ holds on this machine (untracked)
    monkeypatch.setattr(librarian, "search", lambda *a, **k: [])
    kernel_srv = TestServer(fake_kernel_app())
    await kernel_srv.start_server()
    kernel_url = f"http://127.0.0.1:{kernel_srv.port}"
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url=kernel_url)
    srv = TestServer(app)
    await srv.start_server()
    try:
        # a page with real strokes and one recognition
        events = [json.loads(l) for l in FIX.read_text().splitlines() if l.strip()]
        store = app["pages"].store("t", "1")
        for e in events:
            if e["type"] == "stroke":
                store.append({k: v for k, v in e.items() if k != "seq"})
        ids = [s["id"] for s in store.state()["strokes"]]
        store.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 1, "strokeIds": ids,
                      "kind": "group", "text": "x > 0 => x + 1 > 0", "model": "fake", "machine": "fake", "seconds": 0.1})

        ledger = Ledger()
        llm = FakeLLM([dict(r) for r in FAKE_REPLIES], ledger)
        kernel = KernelClient(kernel_url)
        answers = conjecturer.Answers({"signer": "test", "claims": [{"match": "", "sign": True, "search": True}]})
        async with PageBus(f"http://127.0.0.1:{srv.port}", "t", "1", author="agents") as bus:
            state = await bus.state()
            rec = state["recognitions"][0]
            claims = await conjecturer.read(bus, llm, rec, [], answers, log=lambda *a: None)
            assert len(claims) == 1 and claims[0]["short"] == "arc"
            claim = claims[0]
            assert (await bus.state())["claims"][0]["marks"] == ["open"]

            await librarian.cite(bus, llm, claim, log=lambda *a: None)    # an empty shelf: nothing to cite, no call

            st = await formaliser.formalise(bus, llm, kernel, claim, claims, log=lambda *a: None)
            assert st and st["readback"] and "agree" not in st and st["preambleDecls"] == 0 and st["name"] == "CArcV1"
            assert (await bus.state())["claims"][0]["smallPrint"] == "statement awaits signature"

            await bus.append({"type": "signature", "id": new_id("sg"), "claimId": claim["id"], "statementId": st["id"], "signer": "test"})
            ready = await bus.wait_for(lambda m: m.get("type") == "search" and m.get("claimId") == claim["id"], 20)
            assert ready and ready["status"] == "ready", (ready or {}).get("note")
            # the server froze the statement as a challenge: a second challenge of the same name is refused
            status, _ = await kernel.add_challenge("CArcV1", STATEMENT)
            assert status == 409

            cert = await search.search(bus, llm, kernel, ledger, claim, st, max_turns=5, log=lambda *a: None)
            assert cert and cert["accepted"] and cert["turns"] == 1
            c = (await bus.state())["claims"][0]
            assert c["marks"] == ["proved"] and c["complete"] is False and "breakdown pending" in c["smallPrint"]

            await critic.breakdown(bus, llm, claim, st, cert, log=lambda *a: None)
            c = (await bus.state())["claims"][0]
            assert c["marks"] == ["proved"] and c["complete"] and re.fullmatch(r"kernel 0\.6 s( · v[^ ]+)?", c["smallPrint"]), c["smallPrint"]   # the toolchain
            # every prover call went without reasoning; the ledger counted every call
            assert all(k["reasoning"] == {"enabled": False} for k in llm.calls if k["tag"] == "prover")
            assert ledger.calls == len(llm.calls) >= 5
    finally:
        await srv.close()
        await kernel_srv.close()


def test_pipeline_offline(tmp_path, monkeypatch):
    asyncio.run(pipeline(tmp_path, monkeypatch))
