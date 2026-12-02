"""Slow: the known exploit routes offered as proofs from outside (R-262), through the workspace server's own door to a
real kernel. `sorry`, an added axiom and a changed statement are refused and leave the row `open`; an honest proof of
the signed statement is accepted. Needs the built Lean project and the certificate tools."""

import asyncio
import json

import pytest

from conftest import as_driver, as_program
from kernel.service import make_app as kernel_app
from server.app import make_app
from test_kernel_service import FIX, LEAN, _cfg, _once

pytestmark = pytest.mark.slow
X = "/api/external"
TINY = (LEAN / "Challenges" / "Tiny.lean").read_text()         # theorem tiny : 2 + 2 = 4, frozen as the challenge `Tiny`
CHANGED = "import Mathlib\n\ntheorem tiny : 2 + 2 = 4 ∨ True := by\n  exact Or.inr trivial\n"      # another statement under the name


async def test_the_exploit_routes_offered_from_outside_are_refused_and_an_honest_proof_is_accepted(aiohttp_client, aiohttp_server, tmp_path):
    kernel = await aiohttp_server(_once(kernel_app(_cfg(), LEAN)))
    client = await aiohttp_client(make_app(pages_root=tmp_path, kernel_url=f"http://127.0.0.1:{kernel.port}"))
    assert (await client.post(f"{X}/boards/t/pages", headers=as_program(client))).status == 201
    r = await client.post(f"{X}/pages/t/1/rows", json={"kind": "claim", "text": "2 + 2 = 4"}, headers=as_program(client))
    cid = (await r.json())["row"]["claimId"]
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))

    async def send(sock, ev):
        await sock.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while True:
            m = await sock.receive_json()
            if m.get("type") in ("ack", "error") and m.get("id") == ev["id"]:
                assert m["type"] == "ack", m
                return

    async def row():
        return await (await client.get(f"{X}/pages/t/1/rows/c1", headers=as_program(client))).json()

    async def offered(lean: str) -> dict:
        """The row after the check of this offer has ended."""
        r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": lean}, headers=as_program(client))
        assert r.status == 202, await r.text()
        job = (await r.json())["job"]["id"]
        for _ in range(1200):
            if job not in client.app["offers"]:
                return await row()
            await asyncio.sleep(0.5)
        raise AssertionError("the check did not end")

    def refused_at(got: dict) -> str | None:
        return next((s["name"] for s in got["certificate"]["steps"] if s["ok"] is False), None)

    await send(agent, {"type": "statement", "id": "st1", "claimId": cid, "author": "formaliser", "name": "Tiny", "theorem": "tiny", "lean": TINY,
                       "readback": "two and two make four"})
    # before the signature nothing is taken (invariant 3)
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": (FIX / "tiny_oracle.lean").read_text()}, headers=as_program(client))
    assert r.status == 409
    await send(page, {"type": "signature", "id": "sg1", "claimId": cid, "statementId": "st1", "signer": "Ada", "author": "Ada"})

    for lean, step in (((FIX / "exploit6_sorry.lean").read_text(), "axioms"), ((FIX / "exploit7_axiom.lean").read_text(), "axioms"),
                       (CHANGED, "statement_match")):
        got = await offered(lean)
        assert got["certificate"]["accepted"] is False and got["marks"] == ["open"], got["certificate"]
        assert refused_at(got) == step, (refused_at(got), got["certificate"]["steps"])
    got = await offered((FIX / "tiny_oracle.lean").read_text())
    assert got["certificate"]["accepted"] is True and got["marks"] == ["proved"] and got["certificate"]["offeredBy"] == "tester"
    assert got["certificate"]["env"]["toolchain"] and got["certificate"]["axioms"] is None and "machine" not in got["certificate"] and got["signer"] == "Ada"
    certs = [json.loads(line) for line in (tmp_path / "t" / "1.jsonl").read_text().splitlines()[1:] if '"type":"certificate"' in line]
    assert len(certs) == 4 and all(c["author"] == "kernel" and c["offered"] is True and "via" not in c and "axioms" not in c and c["machine"] for c in certs)
