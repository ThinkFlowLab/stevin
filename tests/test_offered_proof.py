"""A proof offered from outside (server/external.py, R-262): the server asks the kernel and writes the certificate; the
program's word is never taken. The kernel is a fake here; `test_offered_proof_slow.py` offers the known exploit routes
to the real one."""

import asyncio
import json

import pytest

from conftest import as_driver, as_program
from server import external
from server.app import make_app
from server.archive import claims_markdown
from server.marks import axioms_said
from server.schema import EXTERNAL, SCHEMA, SERVER
from server.store import fold

X = "/api/external"
STEPS = ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")
ENV = {"toolchain": "leanprover/lean4:v4.99.0", "mathlib": "abc"}
LEAN = "import Mathlib\n\ntheorem tiny : 2 + 2 = 4 := by\n  sorry\n"
PROOF = "import Mathlib\n\ntheorem tiny : 2 + 2 = 4 := by\n  norm_num\n"


class FakeKernel:
    """Accepts a file that holds no `sorry`; the certificate is its own answer, whatever the caller said."""
    asked: list = []
    gate: asyncio.Event | None = None

    def __init__(self, url, **kw):
        self.url = url

    async def certify(self, name, solution, theorem_names, challenge=None, **kw):
        FakeKernel.asked.append((name, solution, theorem_names, challenge))
        if FakeKernel.gate is not None:
            await FakeKernel.gate.wait()
        ok = "sorry" not in solution
        return {"accepted": ok, "steps": [{"name": n, "ok": ok or n != "axioms"} for n in STEPS], "seconds": {"comparator": 1.0},
                "machine": "the test", "env": ENV, "log": "the kernel's own log"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    FakeKernel.asked, FakeKernel.gate = [], None
    monkeypatch.setattr(external, "KernelClient", FakeKernel)
    monkeypatch.setattr(external, "OFFER_POLL_S", 0.02)
    return make_app(pages_root=tmp_path, kernel_url="http://127.0.0.1:1")


def log_of(tmp_path, board="t", page="1"):
    return [json.loads(line) for line in (tmp_path / board / f"{page}.jsonl").read_text().splitlines()][1:]


async def page_with_a_claim(client, *, signed: bool):
    """Board t, page 1, row c1 with a Lean statement the agents wrote; signed by the mathematician's page or not.
    Returns the page's socket and the agents'."""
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
    await send(agent, {"type": "statement", "id": "st1", "claimId": cid, "author": "formaliser", "name": "Tiny", "theorem": "tiny", "lean": LEAN,
                       "readback": "two and two make four"})
    if signed:
        await send(page, {"type": "signature", "id": "sg1", "claimId": cid, "statementId": "st1", "signer": "Ada", "author": "Ada"})
    return page, agent, send, cid


async def row(client, ref="c1"):
    return await (await client.get(f"{X}/pages/t/1/rows/{ref}", headers=as_program(client))).json()


async def ended(client, n: int = 1):
    """The row once `n` certificates of offered proofs stand, or no check runs any more."""
    for _ in range(200):
        if not client.app["offers"]:            # asked before the row is read, so that the row read holds the check's end
            return await row(client)
        await asyncio.sleep(0.02)
    raise AssertionError("the check did not end")


def test_an_offer_is_the_programs_and_a_certificate_never_is():
    assert SCHEMA["offer"].writers == (EXTERNAL,) and EXTERNAL not in SCHEMA["certificate"].writers and SERVER in SCHEMA["certificate"].writers


async def test_an_offer_before_the_signature_is_refused_and_nothing_is_asked(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=False)
    n = len(log_of(tmp_path))
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    assert r.status == 409 and "not signed" in (await r.json())["error"]
    assert FakeKernel.asked == [] and len(log_of(tmp_path)) == n and not app["offers"]
    for bad in ({}, {"lean": ""}, {"lean": 7}, {"lean": "x" * (external.OFFER_CHARS + 1)}):
        assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json=bad, headers=as_program(client))).status == 400
    assert (await client.post(f"{X}/pages/t/1/rows/c9/proofs", json={"lean": PROOF}, headers=as_program(client))).status == 404
    assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF})).status == 403


async def test_the_server_asks_the_kernel_and_writes_the_certificate(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    # what the program says of its own proof is not read: only the Lean is
    forged = {"lean": PROOF, "accepted": True, "steps": [{"name": "all", "ok": True}], "axioms": [], "env": ENV, "statementId": "another", "claimId": "another"}
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json=forged, headers=as_program(client))
    assert r.status == 202, await r.text()
    job = (await r.json())["job"]
    assert job["verb"] == "offer" and job["row"] == "stevin:t/1/c1" and job["id"].startswith("of-")
    got = await ended(client)
    # the kernel was asked about the offered file, against the signed statement's frozen text
    assert FakeKernel.asked == [("Tiny", PROOF, ["tiny"], LEAN)]
    offer, note, cert = [e for e in log_of(tmp_path) if e["type"] in ("offer", "progress", "certificate")][-3:]
    assert offer["via"] == "external" and offer["client"] == "tester" and offer["statementId"] == "st1"
    # the text is kept once, in the certificate: the offer holds its hash and length
    assert offer["sha"] == cert["solutionSha"] == external.sha16(PROOF) and offer["chars"] == len(PROOF)
    assert not {"accepted", "steps", "axioms", "env", "lean"} & set(offer)
    assert note["author"] == "server" and note["lane"] == "formal" and "offered by the program tester" in note["text"]
    assert cert["author"] == "kernel" and "via" not in cert and cert["client"] == "tester" and cert["offered"] is True and cert["offerId"] == job["id"]
    assert cert["statementId"] == "st1" and cert["solution"] == PROOF and [s["name"] for s in cert["steps"]] == list(STEPS) and cert["env"] == ENV
    assert got["marks"] == ["proved"] and got["certificate"]["accepted"] is True and got["certificate"]["offeredBy"] == "tester"
    assert got["certificate"]["env"] == ENV and got["running"] == [] and got["signer"] == "Ada"
    # the machine that checked stays in the record and never reaches a program
    assert cert["machine"] == "the test" and "machine" not in got["certificate"]
    # proved: nothing more is taken
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    assert r.status == 409 and "proved already" in (await r.json())["error"]


async def test_the_certificate_of_an_offered_proof_lists_no_axioms_the_check_did_not_list(aiohttp_client, app, tmp_path):
    """`/certify` checks the axioms in a step and lists none: the certificate holds no list, and every reader says the
    axioms are within the permitted ones when that step passed, never the permitted list and never "none", which is a
    measured empty list."""
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))).status == 202
    got = await ended(client)
    cert = [e for e in log_of(tmp_path) if e["type"] == "certificate"][-1]
    assert got["marks"] == ["proved"] and "axioms" not in cert
    assert got["certificate"]["axioms"] is None
    state = fold(log_of(tmp_path))
    rec = next(c for c in state["claims"] if c["ref"] == "c1")["record"]["certificate"]
    assert rec["axioms"] is None and axioms_said(rec) == "within the permitted ones, not listed"
    assert "axioms: within the permitted ones, not listed" in claims_markdown("t", "1", state, "today")
    assert axioms_said({"axioms": []}) == "none" and axioms_said({"axioms": ["propext", "Quot.sound"]}) == "propext, Quot.sound"
    assert axioms_said({"steps": [{"name": "axioms", "ok": False}]}) == axioms_said({"steps": []}) == "not listed"


async def test_a_proof_the_kernel_refuses_leaves_the_row_open(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": LEAN}, headers=as_program(client))      # the statement itself: sorry
    assert r.status == 202
    got = await ended(client)
    assert got["marks"] == ["open"] and got["certificate"]["accepted"] is False and got["running"] == []
    assert [s["ok"] for s in got["certificate"]["steps"] if s["name"] == "axioms"] == [False]
    # and may be followed by another offer
    assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))).status == 202
    assert (await ended(client))["marks"] == ["proved"]


async def test_the_check_is_seen_on_the_row_and_stopped_by_the_program_or_on_the_page(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    page, agent, send, cid = await page_with_a_claim(client, signed=True)
    FakeKernel.gate = asyncio.Event()           # the kernel takes its time
    job = (await (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))).json())["job"]
    got = await row(client)
    assert got["running"] == [{"lane": "formal", "agent": "Kernel", "text": "the certificate check of a proof offered by the program tester"}]
    # one check per row at a time
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    assert r.status == 409 and "formal lane is at work" in (await r.json())["error"]
    r = await client.post(f"{X}/pages/t/1/jobs/{job['id']}/stop", headers=as_program(client))
    assert r.status == 202 and (await r.json())["stopped"] == job["id"]
    got = await ended(client)
    assert got["running"] == [] and got["certificate"] is None and got["marks"] == ["open"]
    assert log_of(tmp_path)[-1]["text"] == "stopped: the check of the offered proof (by the program tester)"
    # the page's own Stop of the formal lane reaches it too
    job = (await (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))).json())["job"]
    await send(page, {"type": "request", "id": "rq-stop", "claimId": cid, "verb": "prove", "stop": True, "author": "Ada"})
    got = await ended(client)
    assert got["running"] == [] and got["certificate"] is None and not [e for e in log_of(tmp_path) if e["type"] == "certificate"]
    assert log_of(tmp_path)[-1]["text"] == "stopped: the check of the offered proof, on the page"
    # the server's end stops a check and says so
    await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    await external.stop_offers(app)
    assert log_of(tmp_path)[-1]["text"].startswith("stopped: the check of the offered proof (the server stopped")


async def test_a_kernel_that_does_not_answer_is_said_on_the_row(aiohttp_client, app, tmp_path, monkeypatch):
    class Down(FakeKernel):
        async def certify(self, *a, **kw):
            raise ConnectionError("refused")
    monkeypatch.setattr(external, "KernelClient", Down)
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))).status == 202
    got = await ended(client)
    assert got["certificate"] is None and got["marks"] == ["open"] and got["running"] == []
    assert "was not checked: ConnectionError" in log_of(tmp_path)[-1]["text"]


async def test_an_offer_is_decided_on_the_page_as_it_stands_at_the_write(aiohttp_client, app, tmp_path, monkeypatch):
    """Invariant 9: a statement written while the kernel is looked up is seen by the offer's gates: the signed statement
    is no longer the row's newest, and the offer is refused before anything is logged or asked."""
    from server import app as srv
    client = await aiohttp_client(app)
    _, _, _, cid = await page_with_a_claim(client, signed=True)
    store = app["pages"].store("t", "1")
    looked_up = srv.current_kernel

    async def kernel_while_a_statement_lands(app_):
        store.append({"type": "statement", "id": "st2", "board": "t", "page": "1", "author": "formaliser", "claimId": cid, "name": "Tiny",
                      "theorem": "tiny", "lean": LEAN.replace("2 + 2 = 4", "2 + 2 = 5"), "readback": "two and two make five"})
        return await looked_up(app_)
    monkeypatch.setattr(srv, "current_kernel", kernel_while_a_statement_lands)
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    assert r.status == 409 and "not signed" in (await r.json())["error"], await r.text()
    assert log_of(tmp_path)[-1]["id"] == "st2" and FakeKernel.asked == [] and not app["offers"]


async def test_two_offers_at_once_for_one_row_are_one_check(aiohttp_client, app, tmp_path, monkeypatch):
    """The decision and the entry in app["offers"] have no await between them: of two offers sent together, one is
    checked and the other refused, however long the first one's write takes to reach the page."""
    from server import app as srv
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    pushed = srv.push_margin

    async def slow_push(app_, store):            # the first offer's write yields here, after its append
        await asyncio.sleep(0.05)
        await pushed(app_, store)
    monkeypatch.setattr(srv, "push_margin", slow_push)
    FakeKernel.gate = asyncio.Event()
    post = lambda: client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    a, b = await asyncio.gather(post(), post())
    assert sorted([a.status, b.status]) == [202, 409], (a.status, b.status)
    assert len([e for e in log_of(tmp_path) if e["type"] == "offer"]) == 1 and len(app["offers"]) == 1
    FakeKernel.gate.set()
    assert (await ended(client))["marks"] == ["proved"] and len(FakeKernel.asked) == 1


async def test_an_offer_is_refused_while_the_agents_prover_is_at_work_on_the_row(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    _, agent, send, cid = await page_with_a_claim(client, signed=True)
    await send(agent, {"type": "progress", "id": "pg-prover", "claimId": cid, "author": "Formaliser", "agent": "Formaliser", "lane": "formal",
                       "text": "proof search, turn 2"})
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    body = await r.json()
    assert r.status == 409 and "formal lane is at work" in body["error"] and body["running"][0]["agent"] == "Formaliser"
    assert FakeKernel.asked == [] and not [e for e in log_of(tmp_path) if e["type"] == "offer"] and not app["offers"]


async def test_an_offer_is_refused_while_the_storage_hold_is_on(aiohttp_client, app, tmp_path):
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    app["storage"].held = {"reason": "share", "used": 1, "since_checkpoint": 1, "at": 0}
    r = await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))
    assert r.status == 409 and (await r.json())["error"] == "a hold is on: the mathematician lifts it on the page"
    assert FakeKernel.asked == [] and not [e for e in log_of(tmp_path) if e["type"] == "offer"] and not app["offers"]


async def test_an_accepted_offer_starts_the_pages_driver_for_its_breakdown(aiohttp_client, app, tmp_path, monkeypatch):
    """Invariant 7: the driver is started after an accepted certificate, and finds the row's breakdown due; a refused
    one starts nothing."""
    from agents import driver
    from server import app as srv
    started = []

    async def ensure_driver(app_, board, page, since, **kw):
        started.append((board, page))
    monkeypatch.setattr(srv, "ensure_driver", ensure_driver)
    client = await aiohttp_client(app)
    await page_with_a_claim(client, signed=True)
    await asyncio.sleep(0.05)
    started.clear()                             # the signature's own start of the driver
    assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": LEAN}, headers=as_program(client))).status == 202
    await ended(client)
    assert started == [] and driver.offered_unexplained(fold(log_of(tmp_path))["claims"][0]) is None
    assert (await client.post(f"{X}/pages/t/1/rows/c1/proofs", json={"lean": PROOF}, headers=as_program(client))).status == 202
    await ended(client)
    assert started == [("t", "1")]
    events = log_of(tmp_path)
    cert = [e for e in events if e["type"] == "certificate"][-1]
    row = fold(events)["claims"][0]
    assert row["marks"] == ["proved"] and not row["complete"] and driver.offered_unexplained(row) == cert["id"]
    events.append({"type": "breakdown", "id": "bd1", "board": "t", "page": "1", "author": "critic", "claimId": row["id"],
                   "certificateId": cert["id"], "text": "By arithmetic.", "seq": cert["seq"] + 1, "ts": cert["ts"] + 1})
    row = fold(events)["claims"][0]
    assert row["complete"] and driver.offered_unexplained(row) is None


def test_a_programs_view_of_the_environment_keeps_only_public_origins():
    env = {"toolchain": "t", "mathlib": "m", "packages": {"mathlib": {"rev": "abc", "url": "https://github.com/leanprover-community/mathlib4"}},
           "tools": {"nanoda": {"commit": "c", "url": "/home/someone/nanoda", "binarySha": "b"},
                     "comparator": {"commit": "d", "url": "https://user:key@example.org/c.git"}}}
    got = external.program_env(env)
    assert got["packages"] == env["packages"] and got["tools"]["nanoda"] == {"commit": "c", "binarySha": "b"}
    assert got["tools"]["comparator"] == {"commit": "d"} and env["tools"]["nanoda"]["url"] == "/home/someone/nanoda"
