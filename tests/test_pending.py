"""A change of signed meaning: the clash, the pending page, its review and Accept (R-160 to R-162).
Fast: events written as the agents and the browser write them, through the socket."""

from agents import page_lean as pl
from server import review
from server.app import make_app
from server.store import fold
from conftest import as_driver

R_OLD = "def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n"
R_NEW = "def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n ∧ 0 < n"
INK = {"type": "stroke", "id": "s", "points": [[0, 0, 0.5, 0, 0, 0], [4, 4, 0.5, 0, 0, 8]], "pointerId": 1, "pointerType": "pen",
       "tool": "pen", "colour": "graphite"}


def dstate(cid, sid, decl, h, **kw):
    return {"type": "statement", "id": sid, "claimId": cid, "name": "DRV1", "theorem": "", "definition": True, "decl": decl,
            "decls": ["r"], "hashes": {"r": f"v4:{h}"}, "uses": {"r": []}, "lean": pl.page_file([{"names": ["r"], "decl": decl}], ""),
            "readback": "…", "version": 1, **kw}


def cstate(cid, sid, *, defs, reach=("r",)):
    return {"type": "statement", "id": sid, "claimId": cid, "name": f"C{cid.upper()}V1", "theorem": f"claim_{cid}", "readback": "…",
            "lean": pl.page_file([{"names": ["r"], "decl": R_OLD}], f"theorem claim_{cid} : r 4 := by\n  sorry"),
            "defs": defs, "reach": list(reach), "uses": list(reach)}


def row(cid, kind, short, **kw):
    return {"type": "claim", "id": cid, "strokeIds": ["s"], "short": short, "prose": f"{short} …", "kind": kind, "symbols": {},
            "dependsOn": [], **kw}


async def _send(ws, e):
    await ws.send_json({"board": "t", "page": "1", "author": "w", "t0": 1, **e})
    while True:
        m = await ws.receive_json()
        if m.get("type") in ("ack", "error") and m.get("id") == e["id"]:
            return m


async def page(aiohttp_client, tmp_path):
    app = make_app(pages_root=tmp_path)
    client = await aiohttp_client(app)
    me = await client.ws_connect("/ws?board=t&page=1")
    ag = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (me, ag):
        await s.receive_json()
    assert (await _send(me, INK))["type"] == "ack"
    for e in (row("cd1", "definition", "radius", defines="r"), dstate("cd1", "st-d1", R_OLD, 1),
              row("c1", "claim", "four"), cstate("c1", "st-c1", defs=[{"claimId": "cd1", "statementId": "st-d1"}]),
              row("c2", "claim", "other"),
              {**cstate("c2", "st-c2", defs=[], reach=()), "lean": pl.page_file([], "theorem claim_c2 : 1 = 1 := by\n  sorry")}):
        assert (await _send(ag, e))["type"] == "ack", e
    for cid, sid in (("cd1", "st-d1"), ("c1", "st-c1"), ("c2", "st-c2")):
        assert (await _send(me, {"type": "signature", "id": f"sg-{cid}", "claimId": cid, "statementId": sid, "signer": "w"}))["type"] == "ack"
    return client, me, ag


async def state(client):
    return await (await client.get("/api/pages/t/1")).json()


async def test_a_new_definition_of_a_signed_name_makes_the_page_pending_and_commits_first(aiohttp_client, tmp_path):
    client, me, ag = await page(aiohttp_client, tmp_path)
    assert (await state(client))["pending"] is None
    # new ink for r, formalised: its Lean defines r otherwise
    assert (await _send(ag, row("cd2", "definition", "radius-2", defines="r")))["type"] == "ack"
    rq = await _send(me, {"type": "request", "id": "rq-f", "claimId": "cd2", "verb": "formalise"})
    assert rq["type"] == "ack"
    assert (await _send(ag, dstate("cd2", "st-d2", R_NEW, 2)))["type"] == "ack"
    s = await state(client)
    p = s["pending"]
    assert p["names"] == ["r"] and p["clashes"][0]["signedRef"] == "d1" and p["reach"] == ["c1"]      # c2 uses no r
    commit = s["history"]["branches"][0]["commits"][0]
    assert commit["auto"] and commit["id"] == p["commitId"] and commit["upTo"] == rq["seq"] - 1         # before the Formalise request
    then = await (await client.get(f"/api/pages/t/1?commit={commit['id']}")).json()
    assert [d["claimId"] for d in then["definitions"]] == ["cd1"]       # the new row is there, as prose: its Lean came after
    # on hold: Prove on the row that reaches r; not on c2
    held = await _send(me, {"type": "request", "id": "rq-p", "claimId": "c1", "verb": "prove"})
    assert held["type"] == "error" and "held" in held["reason"]
    assert (await _send(me, {"type": "request", "id": "rq-p2", "claimId": "c2", "verb": "prove"}))["type"] == "ack"
    # the new definition is signed in the review, not on the page
    sg = await _send(me, {"type": "signature", "id": "sg-x", "claimId": "cd2", "statementId": "st-d2", "signer": "w"})
    assert sg["type"] == "error" and "review" in sg["reason"]
    # forgetting the signed d1 that c1 uses is refused
    fg = await _send(me, {"type": "forget", "id": "fg", "claimId": "cd1"})
    assert fg["type"] == "error" and "d1 is used by c1" in fg["reason"]
    # the agents are told the new one as pending, replacing d1
    d2 = next(c for c in s["claims"] if c["id"] == "cd2")
    assert d2["record"]["definition"]["pendingReplaces"] == "d1"
    c1 = next(c for c in s["claims"] if c["id"] == "c1")
    assert c1["record"]["held"].startswith("held:")


async def test_forgetting_every_clashing_row_ends_it(aiohttp_client, tmp_path):
    client, me, ag = await page(aiohttp_client, tmp_path)
    await _send(ag, row("cd2", "definition", "radius-2", defines="r"))
    await _send(ag, dstate("cd2", "st-d2", R_NEW, 2))
    assert (await state(client))["pending"]
    assert (await _send(me, {"type": "forget", "id": "fg", "claimId": "cd2"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"] is None and s["history"]["branches"][0]["commits"][0]["auto"]       # the commit stays, an ordinary one


async def test_the_same_term_is_a_duplicate_not_a_clash(aiohttp_client, tmp_path):
    client, me, ag = await page(aiohttp_client, tmp_path)
    await _send(ag, row("cd2", "definition", "radius-2", defines="r"))
    await _send(ag, dstate("cd2", "st-d2", "def r (m : ℕ) : Prop := ∃ b : ℕ, b * b = m", 1))       # the kernel's same hash
    assert (await state(client))["pending"] is None


async def test_re_formalize_on_a_signed_claim_is_no_clash(aiohttp_client, tmp_path):
    client, me, ag = await page(aiohttp_client, tmp_path)
    again = cstate("c1", "st-c1b", defs=[{"claimId": "cd1", "statementId": "st-d1"}])
    again["lean"] = again["lean"].replace("r 4", "r 9")
    assert (await _send(ag, again))["type"] == "ack"
    assert (await state(client))["pending"] is None


async def test_the_review_locks_the_page_cancel_keeps_the_change_and_accept_retires_and_carries(aiohttp_client, tmp_path):
    client, me, ag = await page(aiohttp_client, tmp_path)
    await _send(ag, row("cd2", "definition", "radius-2", defines="r"))
    await _send(ag, dstate("cd2", "st-d2", R_NEW, 2))
    assert (await _send(me, {"type": "review", "id": "rv0", "action": "accept"}))["type"] == "error"      # none open
    assert (await _send(me, {"type": "review", "id": "rv1", "action": "open"}))["type"] == "ack"
    assert (await state(client))["pending"]["review"] is True
    ink = await _send(me, {**INK, "id": "s2"})
    assert ink["type"] == "error" and "read-only" in ink["reason"]
    assert (await _send(me, {"type": "review", "id": "rv2", "action": "cancel"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"]["review"] is False and s["pending"]["names"] == ["r"]                         # the change kept
    assert (await _send(me, {**INK, "id": "s3"}))["type"] == "ack"
    # Revise again; the review formalised c1 against the new r and the kernel showed the two equal by rfl
    await _send(me, {"type": "review", "id": "rv3", "action": "open"})
    c1b = cstate("c1", "st-c1b", defs=[{"claimId": "cd2", "statementId": "st-d2"}])
    c1b["lean"] = pl.page_file([{"names": ["r"], "decl": R_NEW}], "theorem claim_c1 : r 4 := by\n  sorry")
    assert (await _send(ag, c1b))["type"] == "ack"
    assert (await _send(ag, {"type": "equivalence", "id": "eq1", "claimId": "cd2", "old": "st-d1", "new": "st-d2", "tier": "rfl",
                             "how": "Old.r = r by rfl"}))["type"] == "ack"
    # definitions first: c1's new statement cannot be signed before the new r
    c1sg = await _send(me, {"type": "signature", "id": "sg-c1b", "claimId": "c1", "statementId": "st-c1b", "signer": "w"})
    assert c1sg["type"] == "error" and "waits for the signature of d2" in c1sg["reason"]
    assert (await _send(me, {"type": "signature", "id": "sg-d2", "claimId": "cd2", "statementId": "st-d2", "signer": "w"}))["type"] == "ack"
    assert (await _send(me, {"type": "review", "id": "rv4", "action": "accept"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"] is None
    ids = {c["id"] for c in s["claims"]}
    assert "cd1" not in ids and "cd2" in ids                                             # d1 retired, in the commit still
    c1 = next(c for c in s["claims"] if c["id"] == "c1")
    assert c1["signedStatementId"] == "st-c1b"                                           # carried: equal by rfl
    log = (await (await client.get("/api/pages/t/1/export")).text())
    assert '"carried":"st-c1"' in log and '"replacedBy":"cd2"' in log
    commits = s["history"]["branches"][0]["commits"]
    assert commits[0]["reason"].startswith("accepted the change") and commits[1]["reason"].startswith("before the change")


def test_a_change_not_shown_equal_comes_over_unsigned():
    st = {"pending": {"clashes": [{"claimId": "cd2", "ref": "d2", "name": "r", "statementId": "n", "signedClaimId": "cd1",
                                   "signedRef": "d1", "signedStatementId": "o"}], "names": ["r"], "reach": ["c1"],
                      "equivalences": [{"old": "o", "new": "n", "tier": "not equivalent"}]},
          "definitions": [{"claimId": "cd2", "signed": {"statementId": "n"}}],
          "claims": [{"id": "c1", "statementId": "new", "signedStatementId": "old"}]}
    events = [{"type": "commit", "auto": True, "clash": True, "upTo": 5, "seq": 6},
              {"type": "signature", "claimId": "c1", "statementId": "old", "seq": 3}, {"type": "statement", "id": "new", "reach": ["r"]}]
    out = review.accept_events(st, events)
    assert [e["type"] for e in out] == ["forget", "commit"]


def test_reach_follows_a_definition_built_on_the_changed_one():
    defs = [{"claimId": "cd1", "ref": "d1", "signed": {"statementId": "o", "decls": ["r"], "uses": {"r": []}, "hashes": {"r": "v4:1"}},
             "latest": {"statementId": "o", "decls": ["r"], "uses": {"r": []}, "hashes": {"r": "v4:1"}}, "signedSeq": 1},
            {"claimId": "cd2", "ref": "d2", "signed": None, "latest": {"statementId": "n", "decls": ["r"], "uses": {"r": []}, "hashes": {"r": "v4:2"}}},
            {"claimId": "cd7", "ref": "d7", "signed": {"statementId": "s7", "decls": ["d7"], "uses": {"d7": ["r"]}, "hashes": {}},
             "latest": {"statementId": "s7", "decls": ["d7"], "uses": {"d7": ["r"]}, "hashes": {}}, "signedSeq": 2}]
    by = {"statement": [{"id": "s7", "claimId": "cd7", "definition": True, "decls": ["d7"], "uses": {"d7": ["r"]}},
                        {"id": "sc", "claimId": "c9", "defs": [{"claimId": "cd7"}], "reach": ["d7", "r"]}]}
    claims = [{"id": "cd1"}, {"id": "cd2"}, {"id": "cd7"}, {"id": "c9"}]
    p = review.fold([], claims, defs, by)
    assert p["names"] == ["r"] and p["reach"] == ["cd7", "c9"]
    assert fold([])["pending"] is None


async def test_after_accept_the_new_definition_is_not_outdated_and_the_old_statement_says_replaced(aiohttp_client, tmp_path):
    """After the Accept that retires d1 in d2's favour, d2 does not read "statement written with d1, forgotten since" with
    Bring up to date."""
    client, me, ag = await page(aiohttp_client, tmp_path)
    TOLD = {"index": [], "definitions": ["d1"], "notes": [], "chars": 10}
    await _send(ag, row("cd2", "definition", "radius-2", defines="r"))
    await _send(me, {"type": "request", "id": "rq-f", "claimId": "cd2", "verb": "formalise"})
    await _send(ag, dstate("cd2", "st-d2", R_NEW, 2, requestId="rq-f"))
    assert (await _send(ag, {"type": "told", "id": "td-d2", "claimId": "cd2", "lane": "formal", "verb": "formalise", "requestId": "rq-f",
                     "agent": "Formaliser", "calls": 1, "cost": 0.0, "seconds": 1.0, "pulled": [], "prompt": "", "status": "awaiting signature", "told": TOLD}))["type"] == "ack"
    assert (await _send(ag, {"type": "told", "id": "td-c1", "claimId": "c1", "lane": "formal", "verb": "formalise",
                     "agent": "Formaliser", "calls": 1, "cost": 0.0, "seconds": 1.0, "pulled": [], "prompt": "", "status": "ok", "told": TOLD}))["type"] == "ack"
    await _send(me, {"type": "review", "id": "rv1", "action": "open"})
    await _send(me, {"type": "signature", "id": "sg-d2", "claimId": "cd2", "statementId": "st-d2", "signer": "w"})
    assert (await _send(me, {"type": "review", "id": "rv2", "action": "accept"}))["type"] == "ack"
    s = await state(client)
    d2 = next(c for c in s["claims"] if c["id"] == "cd2")
    assert not d2["record"].get("stale"), d2["record"].get("stale")
    c1 = next(c for c in s["claims"] if c["id"] == "c1")
    assert c1["record"]["stale"] == [{"ref": "d1", "why": "replaced by d2"}]       # the old signed statement: the hint stays


async def test_a_row_proved_under_a_replaced_definition_is_open_with_the_old_result_as_evidence(aiohttp_client, tmp_path):
    """After Accept, c1 no longer shows proved unconditionally."""
    client, me, ag = await page(aiohttp_client, tmp_path)
    cert = {"type": "certificate", "id": "ce1", "claimId": "c1", "statementId": "st-c1", "accepted": True, "solution": "…",
            "steps": [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")],
            "axioms": ["propext"], "env": {"toolchain": "v4.34.1", "mathlib": "x"}}
    assert (await _send(ag, cert))["type"] == "ack"
    assert (await _send(ag, {"type": "breakdown", "id": "bd1", "claimId": "c1", "certificateId": "ce1", "text": "…"}))["type"] == "ack"
    assert next(c for c in (await state(client))["claims"] if c["id"] == "c1")["marks"] == ["proved"]
    await _send(ag, row("cd2", "definition", "radius-2", defines="r"))
    await _send(ag, dstate("cd2", "st-d2", R_NEW, 2))
    assert next(c for c in (await state(client))["claims"] if c["id"] == "c1")["marks"] == ["proved"]      # pending: not yet
    await _send(me, {"type": "review", "id": "rv1", "action": "open"})
    await _send(me, {"type": "signature", "id": "sg-d2", "claimId": "cd2", "statementId": "st-d2", "signer": "w"})
    await _send(me, {"type": "review", "id": "rv2", "action": "accept"})
    c1 = next(c for c in (await state(client))["claims"] if c["id"] == "c1")
    assert c1["marks"] == ["open"] and c1["outdated"]["mark"] == "proved" and c1["outdated"]["certificateId"] == "ce1"
    assert c1["smallPrint"] == "proved under d1, replaced by d2 · Bring up to date"


async def _unsigned_pair(aiohttp_client, tmp_path):
    """d2 declares r otherwise while d1 is not signed yet (two formalisations at once); no clash
    until d1 is signed."""
    client = await aiohttp_client(make_app(pages_root=tmp_path))
    me = await client.ws_connect("/ws?board=t&page=1")
    ag = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    for s in (me, ag):
        await s.receive_json()
    await _send(me, INK)
    for e in (row("cd1", "definition", "radius", defines="r"), dstate("cd1", "st-d1", R_OLD, 1),
              row("c1", "claim", "four"), cstate("c1", "st-c1", defs=[{"claimId": "cd1", "statementId": "st-d1"}]),
              row("cd2", "definition", "radius-2", defines="r", proposedWith="c1"), dstate("cd2", "st-d2", R_NEW, 2, proposedWith="c1")):
        assert (await _send(ag, e))["type"] == "ack", e
    assert (await state(client))["pending"] is None
    return client, me, ag


async def test_a_signature_that_makes_a_clash_commits_the_page_before_it(aiohttp_client, tmp_path):
    client, me, ag = await _unsigned_pair(aiohttp_client, tmp_path)
    sg = await _send(me, {"type": "signature", "id": "sg-d1", "claimId": "cd1", "statementId": "st-d1", "signer": "w"})
    assert sg["type"] == "ack"
    s = await state(client)
    p = s["pending"]
    assert p["names"] == ["r"] and p["born"] == sg["seq"]
    commit = s["history"]["branches"][0]["commits"][0]
    assert commit["id"] == p["commitId"] and commit["upTo"] == sg["seq"] - 1
    then = await (await client.get(f"/api/pages/t/1?commit={commit['id']}")).json()
    assert {c["id"] for c in then["claims"]} >= {"cd1", "cd2", "c1"}       # the review's left column is the page, not empty


async def test_a_change_without_its_commit_gets_one_when_its_review_opens(aiohttp_client, tmp_path):
    client, me, ag = await _unsigned_pair(aiohttp_client, tmp_path)
    sg = await _send(me, {"type": "signature", "id": "sg-d1", "claimId": "cd1", "statementId": "st-d1", "signer": "w"})
    # an older log has no commit for this change: take it out
    path = next(tmp_path.rglob("1.jsonl"))
    import json
    lines = [l for l in path.read_text().splitlines() if json.loads(l).get("type") != "commit"]
    path.write_text("\n".join(lines) + "\n")
    client2 = await aiohttp_client(make_app(pages_root=tmp_path))
    me2 = await client2.ws_connect("/ws?board=t&page=1")
    await me2.receive_json()
    assert (await state(client2))["pending"]["commitId"] is None
    assert (await _send(me2, {"type": "review", "id": "rv1", "action": "open"}))["type"] == "ack"
    s = await state(client2)
    p = s["pending"]
    assert p["review"] is True and p["commitId"]
    commit = next(c for c in s["history"]["branches"][0]["commits"] if c["id"] == p["commitId"])
    assert commit["upTo"] == sg["seq"] - 1


def test_in_an_open_review_only_prove_is_held_on_a_reached_row():
    """The Chair's Re-formalize of reached rows in the review is not refused as held: stating the reached rows again is
    the review's work."""
    p = {"names": ["S"], "reach": ["c1"], "clashes": [], "review": False}
    req = lambda verb: {"type": "request", "id": "rq", "claimId": "c1", "verb": verb}
    assert all(review.held(p, req(v)) for v in ("prove", "formalise", "reformalise"))
    p["review"] = True
    assert review.held(p, req("prove")) and not review.held(p, req("reformalise")) and not review.held(p, req("formalise"))


async def test_two_new_definitions_of_one_name_block_accept_and_one_may_be_forgotten_in_the_review(aiohttp_client, tmp_path):
    """A row formalised again and another both giving `S` block Accept, which would retire the first for the second."""
    client, me, ag = await page(aiohttp_client, tmp_path)
    await _send(ag, row("cd2", "definition", "radius-2", defines="r"))
    await _send(ag, dstate("cd2", "st-d2", R_NEW, 2))
    await _send(ag, dstate("cd1", "st-d1b", "def r (n : ℕ) : Prop := n = 7", 3))           # d1 formalised again, otherwise
    s = await state(client)
    assert review.rivals(s["pending"]) == {"r": ["d1", "d2"]}
    await _send(me, {"type": "review", "id": "rv1", "action": "open"})
    acc = await _send(me, {"type": "review", "id": "rv2", "action": "accept"})
    assert acc["type"] == "error" and "`r` has 2 new definitions in this change (d1, d2)" in acc["reason"]
    brief = review.brief(await state(client), [])
    assert "Accept is refused now" in brief and "d1 retired, replaced by d2" in brief
    assert (await _send(me, {**INK, "id": "s9"}))["type"] == "error"                       # the page stays read-only
    assert (await _send(me, {"type": "forget", "id": "fg", "claimId": "cd2"}))["type"] == "ack"     # but d2 may go
    s = await state(client)
    assert review.rivals(s["pending"]) == {}
    # d1's new Lean is not signed: Accept would sign nothing and the change would stand, so it says so
    acc = await _send(me, {"type": "review", "id": "rv3", "action": "accept"})
    assert acc["type"] == "error" and "sign the new definition first (d1)" in acc["reason"]
    assert (await _send(me, {"type": "signature", "id": "sg-d1b", "claimId": "cd1", "statementId": "st-d1b", "signer": "w"}))["type"] == "ack"
    assert (await _send(me, {"type": "review", "id": "rv4", "action": "accept"}))["type"] == "ack"
    assert (await state(client))["pending"] is None


async def test_a_row_formalised_again_and_signed_in_the_review_stays_in_the_change_until_accept(aiohttp_client, tmp_path):
    """Signing the changed rows again does not end the change without Accept, which would carry nothing; and Accept
    with them unsigned does not commit and leave the page pending."""
    client, me, ag = await page(aiohttp_client, tmp_path)
    await _send(ag, dstate("cd1", "st-d1b", R_NEW, 2))
    await _send(me, {"type": "review", "id": "rv1", "action": "open"})
    acc = await _send(me, {"type": "review", "id": "rv2", "action": "accept"})
    assert acc["type"] == "error" and "sign the new definition first (d1)" in acc["reason"]
    assert (await _send(me, {"type": "signature", "id": "sg-d1b", "claimId": "cd1", "statementId": "st-d1b", "signer": "w"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"] and s["pending"]["review"] and s["pending"]["clashes"][0]["signedStatementId"] == "st-d1"
    assert (await _send(me, {"type": "review", "id": "rv3", "action": "accept"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"] is None and next(d for d in s["definitions"] if d["claimId"] == "cd1")["signed"]["statementId"] == "st-d1b"


async def test_withdraw_takes_back_a_definition_s_unsigned_versions_and_ends_the_change_and_ctrl_z_brings_them_back(aiohttp_client, tmp_path):
    """A row formalised again twice by a tap, the page pending: Withdraw is the way back, not a reset."""
    client, me, ag = await page(aiohttp_client, tmp_path)
    assert (await _send(me, {"type": "withdraw", "id": "wd0", "claimId": "cd1"}))["reason"].startswith("its newest statement is the signed one")
    await _send(me, {"type": "request", "id": "rq-r", "claimId": "cd1", "verb": "reformalise"})
    await _send(ag, dstate("cd1", "st-d1b", R_NEW, 2, requestId="rq-r"))
    busy = await _send(me, {"type": "withdraw", "id": "wd1", "claimId": "cd1"})
    assert busy["type"] == "error" and "second tap" in busy["reason"]                  # the job has not ended
    await _send(ag, {"type": "told", "id": "td-r", "claimId": "cd1", "lane": "formal", "verb": "reformalise", "requestId": "rq-r",
                     "agent": "Formaliser", "calls": 1, "cost": 0.0, "seconds": 1.0, "pulled": [], "prompt": "", "status": "awaiting signature",
                     "told": {"index": [], "definitions": [], "notes": [], "chars": 1}})
    await _send(ag, dstate("cd1", "st-d1c", "def r (n : ℕ) : Prop := n = 3", 3))
    assert (await state(client))["pending"]["names"] == ["r"]
    assert (await _send(me, {"type": "withdraw", "id": "wd2", "claimId": "cd1"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"] is None
    d1 = next(c for c in s["claims"] if c["id"] == "cd1")
    assert d1["record"]["statement"]["id"] == "st-d1" and d1["signedStatementId"] == "st-d1"
    log = await (await client.get("/api/pages/t/1/export")).text()
    assert '"statementIds":["st-d1b","st-d1c"]' in log
    sg = await _send(me, {"type": "signature", "id": "sg-x", "claimId": "cd1", "statementId": "st-d1c", "signer": "w"})
    assert sg["type"] == "error" and "withdrawn" in sg["reason"]
    # ctrl+z: the versions come back, and the change with them
    assert (await _send(me, {"type": "withdraw", "id": "wd3", "claimId": "cd1", "undoes": "wd2"}))["type"] == "ack"
    s = await state(client)
    assert s["pending"]["names"] == ["r"] and next(c for c in s["claims"] if c["id"] == "cd1")["record"]["statement"]["id"] == "st-d1c"
    assert (await _send(ag, {"type": "withdraw", "id": "wd4", "claimId": "cd1"}))["type"] == "error"     # never an agent's


async def test_on_a_row_never_signed_withdraw_takes_back_the_newest_version_and_pushes_the_page(aiohttp_client, tmp_path):
    """Withdraw is offered before the first signature, and a withdraw pushes a new state, so the page does not keep its
    pending bar."""
    from server.app import MARGIN_TRIGGERS
    assert "withdraw" in MARGIN_TRIGGERS
    client, me, ag = await page(aiohttp_client, tmp_path)
    await _send(ag, row("cd9", "definition", "nine", defines="n"))
    nine = lambda sid, v: {**dstate("cd9", sid, f"def n : ℕ := {v}", v), "decls": ["n"], "hashes": {"n": f"v4:{v}"}, "uses": {"n": []}}   # noqa: E731
    await _send(ag, nine("st-d9", 9))
    await _send(ag, nine("st-d9b", 10))
    assert (await _send(me, {"type": "withdraw", "id": "wd", "claimId": "cd9"}))["type"] == "ack"
    d9 = next(c for c in (await state(client))["claims"] if c["id"] == "cd9")
    assert d9["record"]["statement"]["id"] == "st-d9"                                     # the version before stands
    assert (await _send(me, {"type": "withdraw", "id": "wd2", "claimId": "cd9"}))["type"] == "ack"
    d9 = next(c for c in (await state(client))["claims"] if c["id"] == "cd9")
    assert not d9["record"].get("statement")                                             # none: Formalise again
    # its job's note is not in force again (else "reading the definition back" stands, the row busy for good)
    await _send(ag, {"type": "progress", "id": "pg9", "claimId": "cd9", "lane": "formal", "agent": "Formaliser", "text": "reading the definition back"})
    await _send(ag, nine("st-d9c", 11))
    assert (await _send(me, {"type": "withdraw", "id": "wd2b", "claimId": "cd9"}))["type"] == "ack"
    d9 = next(c for c in (await state(client))["claims"] if c["id"] == "cd9")
    assert not d9["record"].get("notes") and "reading the definition back" not in (d9.get("smallPrint") or "")
    await _send(me, {"type": "request", "id": "rq-9", "claimId": "cd9", "verb": "formalise"})
    await _send(ag, nine("st-d9d", 12))
    await _send(ag, {"type": "told", "id": "td-9", "claimId": "cd9", "lane": "formal", "verb": "formalise", "requestId": "rq-9",
                     "agent": "Formaliser", "calls": 1, "cost": 0.0, "seconds": 1.0, "pulled": [], "prompt": "", "status": "awaiting signature",
                     "told": {"index": [], "definitions": [], "notes": [], "chars": 1}})
    assert (await _send(me, {"type": "withdraw", "id": "wd2c", "claimId": "cd9"}))["type"] == "ack"
    d9 = next(c for c in (await state(client))["claims"] if c["id"] == "cd9")
    assert d9["smallPrint"].startswith("its statement withdrawn · Formalise writes one again"), d9["smallPrint"]
    got = await _send(me, {"type": "withdraw", "id": "wd3", "claimId": "cd9"})
    assert got["type"] == "error" and "no statement" in got["reason"]


def test_formalise_on_a_definition_whose_only_statement_was_withdrawn_writes_one_again(monkeypatch):
    """The driver does not count a withdrawn statement as standing and answer "formalised already"."""
    import asyncio
    from agents import driver, formaliser

    called = {}

    async def fake(bus, llm, kernel, cur, state, **kw):
        called["rejected"] = kw.get("rejected")
        return None

    monkeypatch.setattr(formaliser, "formalise_definition", fake)

    class Bus:
        async def events(self):
            return [{"type": "statement", "id": "st-1", "claimId": "cd", "definition": True, "decl": "def n : ℕ := 1"},
                    {"type": "withdraw", "id": "wd", "claimId": "cd", "statementIds": ["st-1"]}]

    async def progress(*a, **k):
        pass
    ctx = {"bus": Bus(), "llm_for": lambda r: None, "kernel": None, "log": lambda *a: None, "budgets": {}}
    cur = {"id": "cd", "ref": "d1", "short": "one", "kind": "definition", "record": {}}
    got = asyncio.run(driver.work_definition(ctx, cur, {"claims": [cur], "definitions": []}, verb="formalise", rule={}, signer=None,
                                             progress=progress))
    assert got == "no statement" and "rejected" in called
