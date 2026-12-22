"""Rows copied across pages and branches (server/copy.py)."""

from agents import page_lean as pl
from server import copy as page_copy
from server.app import make_app
from server.store import fold

R = "def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n"
R_OTHER = "def r (n : ℕ) : Prop := n = 4"


def ev(seq, **kw):
    return {"board": "t", "page": "1", "author": "w", "t0": seq, "seq": seq, **kw}


def page_with(decl, h, *, proof=True, page="1"):
    evs = [ev(1, type="stroke", id="s1", page=page, points=[[10, 10, .5, 0, 0, 0], [20, 30, .5, 0, 0, 8]]),
           ev(2, type="claim", id="cd1", page=page, strokeIds=["s1"], short="sq", prose="Let r …", kind="definition", defines="r"),
           ev(3, type="statement", id="st-d", page=page, claimId="cd1", name="DSqV1", theorem="", definition=True, decl=decl, decls=["r"],
              hashes={"r": f"v4:{h}"}, uses={"r": []}, lean=pl.page_file([{"names": ["r"], "decl": decl}], ""), readback="r is a square"),
           ev(4, type="signature", id="sg-d", page=page, claimId="cd1", statementId="st-d", signer="w")]
    if proof:
        lean = pl.page_file([{"names": ["r"], "decl": decl}], "theorem claim_four : r 4 := by\n  sorry")
        evs += [ev(5, type="stroke", id="s2", page=page, points=[[10, 50, .5, 0, 0, 0], [20, 60, .5, 0, 0, 8]]),
                ev(6, type="claim", id="c1", page=page, strokeIds=["s2"], short="four", prose="4 is r", kind="claim"),
                ev(7, type="statement", id="st-c", page=page, claimId="c1", name="CFourV1", theorem="claim_four", lean=lean, readback="4 is r",
                   defs=[{"claimId": "cd1", "statementId": "st-d"}], reach=["r"], uses=["r"]),
                ev(8, type="signature", id="sg-c", page=page, claimId="c1", statementId="st-c", signer="w"),
                ev(9, type="certificate", id="ce-c", page=page, claimId="c1", statementId="st-c", accepted=True, solution=lean.replace("sorry", "exact ⟨2, rfl⟩"),
                   steps=[{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")],
                   axioms=["propext"], env={"toolchain": "v4.34.1", "mathlib": "x"}),
                ev(10, type="breakdown", id="bd-c", page=page, claimId="c1", certificateId="ce-c", text="2 squared")]
    return evs


def ids():
    n = iter(range(1000))
    return lambda p: f"{p}-n{next(n)}"


def test_a_copy_brings_the_definitions_it_reaches_and_marks_travel_with_an_unchanged_meaning():
    src = page_with(R, 1)
    got = page_copy.plan(fold(src), src, fold([]), ["c1"], at=(100.0, 200.0), origin={"page": "1", "branch": "main"}, new_id=ids())
    kinds = [e["type"] for e in got["events"]]
    assert kinds.count("claim") == 2 and kinds.count("stroke") == 2 and "signature" in kinds and "certificate" in kinds and "breakdown" in kinds
    strokes = [e for e in got["events"] if e["type"] == "stroke"]
    assert min(p[0] for s in strokes for p in s["points"]) == 100.0 and min(p[1] for s in strokes for p in s["points"]) == 200.0
    after = fold(got["events"] and [{**e, "seq": i + 1} for i, e in enumerate(got["events"])])
    c = next(x for x in after["claims"] if x["kind"] == "claim")
    assert c["marks"] == ["proved"] and c["copiedFrom"]["row"] == "c1"


def test_the_targets_own_definition_is_used_when_it_is_the_same():
    src = page_with(R, 1)
    tgt = page_with(R, 1, proof=False, page="2")
    got = page_copy.plan(fold(src), src, fold(tgt), ["c1"], origin={"page": "1"}, new_id=ids())
    assert got["mapped"]["cd1"] == "cd1" and sum(e["type"] == "claim" for e in got["events"]) == 1
    st = next(e for e in got["events"] if e["type"] == "statement")
    assert st["defs"] == [{"claimId": "cd1", "statementId": "st-d"}] and st["name"] == "CFourV1"       # the same file, the same challenge


def test_the_same_name_with_another_meaning_is_refused_with_the_diff_and_goes_ahead_renamed():
    src = page_with(R, 1)
    tgt = page_with(R_OTHER, 2, proof=False, page="2")
    got = page_copy.plan(fold(src), src, fold(tgt), ["c1"], origin={"page": "1"}, new_id=ids())
    assert "rename the copy" in got["refused"]
    clash = got["clashes"][0]
    assert clash["name"] == "r" and clash["source"]["decl"] == R and clash["target"]["decl"] == R_OTHER and clash["suggest"] == "r₂"
    got = page_copy.plan(fold(src), src, fold(tgt), ["c1"], renames={"r": "r₂"}, origin={"page": "1"}, new_id=ids())
    sts = [e for e in got["events"] if e["type"] == "statement"]
    d = next(e for e in sts if e.get("definition"))
    c = next(e for e in sts if not e.get("definition"))
    assert d["decl"].startswith("def r₂ ") and d["decls"] == ["r₂"] and "theorem claim_four : r₂ 4" in c["lean"]
    assert "signature" not in [e["type"] for e in got["events"]] and c["copiedSolution"] and "r₂ 4" in c["copiedSolution"]
    assert c["name"] != "CFourV1"                       # another file is another challenge
    row = next(e for e in got["events"] if e["type"] == "claim" and e.get("kind") == "definition")
    assert row["defines"] == "r" or row["defines"] == "r₂"


def test_rename_touches_identifiers_only():
    assert page_copy.rename_lean("def r (n : ℕ) : Prop := r' n ∧ «r» n ∧ rr n", "r", "r₂") == "def r₂ (n : ℕ) : Prop := r' n ∧ r₂ n ∧ rr n"


async def test_the_copy_route_between_two_pages(aiohttp_client, tmp_path):
    app = make_app(pages_root=tmp_path)
    client = await aiohttp_client(app)
    s1 = app["pages"].store("t", "1")
    for e in page_with(R, 1):
        s1.append({k: v for k, v in e.items() if k != "seq"})
    s2 = app["pages"].store("t", "2")
    for e in page_with(R_OTHER, 2, proof=False, page="2"):
        s2.append({k: v for k, v in e.items() if k != "seq"})
    r = await client.post("/api/pages/t/2/copy", json={"from": {"page": "1"}, "rows": ["c1"], "at": [300, 300]})
    assert r.status == 409 and (await r.json())["clashes"][0]["name"] == "r"
    r = await client.post("/api/pages/t/2/copy", json={"from": {"page": "1"}, "rows": ["c1"], "renames": {"r": "r₂"}, "at": [300, 300]})
    assert r.status == 200
    st = await (await client.get("/api/pages/t/2")).json()
    names = sorted(d["name"] or "" for d in st["definitions"])
    assert len(st["definitions"]) == 2 and any(c.get("copiedFrom") for c in st["claims"])


def test_a_row_without_ink_is_copied_as_a_row_without_ink():
    """A row the Chair or a program wrote has no ink (R-104): it is copied as a row with none, and stands on the target."""
    src = [ev(1, type="claim", id="cw", author="server", strokeIds=[], short="chair-claim", prose="Every prime above 2 is odd.",
              kind="claim", proposedBy="chair")]
    got = page_copy.plan(fold(src), src, fold([]), ["cw"], at=(100.0, 200.0), origin={"page": "1"}, new_id=ids())
    rows = [e for e in got["events"] if e["type"] == "claim"]
    assert [e["strokeIds"] for e in rows] == [[]] and not [e for e in got["events"] if e["type"] == "stroke"]
    after = fold([{**e, "seq": i + 1} for i, e in enumerate(got["events"])])
    assert [c["prose"] for c in after["claims"]] == ["Every prime above 2 is odd."]
