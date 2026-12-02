"""The R-20 archive of a page, built from synthetic events around the oracle arc proof: every member, the
manifest's hashes, the solution hash against the certificate, the comparator config, the readable claims."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from kernel.certificate import comparator_config
from server.archive import build_archive, sha16, versions_from
from server.app import make_app
from server.store import PageStore

ROOT = Path(__file__).resolve().parent.parent
CHALLENGE = (ROOT / "kernel" / "lean" / "Challenges" / "Arc.lean").read_text()
ORACLE = (ROOT / "tests" / "fixtures" / "lean" / "arc_oracle.lean").read_text()
STEPS = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
INFO = {"kernel": "Lean 4", "toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib_rev": "985d97018f12", "machine": "box", "where": "laptop",
        "comparator": {"tag": "v4.33.0-rc2"}, "nanoda": {"enabled": True}, "landrun": {"real": True},
        "permitted_axioms": ["propext", "Quot.sound", "Classical.choice"]}


def page_events(tmp_path, *, sha=True, accepted=True):
    st = PageStore(tmp_path, "t", "1")
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    fix = ROOT / "tests" / "fixtures" / "ink" / "sum-free-1.jsonl"
    for e in (json.loads(l) for l in fix.read_text().splitlines() if l.strip()):
        if e["type"] == "stroke":
            st.append({k: v for k, v in e.items() if k != "seq"})
    ids = [s["id"] for s in st.state()["strokes"]]
    st.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 2, "strokeIds": ids, "kind": "group",
               "text": "Arc (1/3, 2/3) is sum-free", "model": "qwen", "machine": "gpu", "seconds": 0.8})
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ids, "recognitionId": "r-1", "prose": "The open arc (1/3, 2/3) is sum-free.",
               "short": "arc", "kind": "claim", "reading": "the arc claim", **base})
    st.append({"type": "statement", "id": "st-1", "claimId": "c-arc", "name": "Arc", "theorem": "arc_sumfree", "lean": CHALLENGE,
               "readback": "The open arc is sum-free.", "audit": [{"notion": "Int.fract", "meaning": "fractional part"}], "agree": True,
               "agreeHow": "comparator statement_match: same elaborated term", "preambleDecls": 0, "preambleList": [], **base})
    st.append({"type": "signature", "id": "sg-1", "claimId": "c-arc", "statementId": "st-1", "signer": "author1", **base})
    st.append({"type": "certificate", "id": "ce-1", "claimId": "c-arc", "statementId": "st-1", "steps": STEPS if accepted else STEPS[:2] + [{"name": "axioms", "ok": False}],
               "seconds": {"comparator": 42.9, "leanchecker": 6.4}, "axioms": ["propext", "Classical.choice", "Quot.sound"], "solution": ORACLE,
               "turns": 0, "oracle": True, **({"solutionSha": sha16(ORACLE)} if sha else {}), **base})
    st.append({"type": "breakdown", "id": "b-1", "claimId": "c-arc", "certificateId": "ce-1", "text": "Two cases on the floor of x + y.", **base})
    st.append({"type": "citation", "id": "ci-1", "claimId": "c-arc", "paperId": "2502.08624", "passage": "the interval (1/3, 2/3) ⊂ T is sum-free",
               "locator": {"page": 1, "paragraph": 2}, "polarity": "states", "verified": True, "authors": "Bedert", "year": 2025, **base})
    st.append({"type": "told", "id": "td-1", "claimId": "c-arc", "author": "driver", "lane": "formal", "verb": "prove", "agent": "Formaliser", "status": "proved",
               "seconds": 41.2, "calls": 3, "cost": 0.0123, "told": {"index": ["q1"], "definitions": ["d1"], "notes": [], "chars": 3200}, "pulled": [],
               "prompt": "[system]\nrules", **base})
    return st.events


def members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}


def test_archive_members_manifest_and_hashes(tmp_path):
    data = build_archive("t", "1", page_events(tmp_path), INFO, {})
    m = members(data)
    for name in ("README.md", "events.jsonl", "page.json", "claims.md", "ink.png", "certificates.json", "manifest.json",
                 "lean/lean-toolchain", "lean/lakefile.toml", "lean/Challenges/Arc.lean", "lean/Solutions/Arc.lean", "lean/certify/Arc.json"):
        assert name in m, name
    assert m["ink.png"][:8] == b"\x89PNG\r\n\x1a\n"
    assert m["lean/Challenges/Arc.lean"].decode() == CHALLENGE and m["lean/Solutions/Arc.lean"].decode() == ORACLE
    manifest = json.loads(m["manifest.json"])
    for path, meta in manifest["files"].items():
        assert hashlib.sha256(m[path]).hexdigest() == meta["sha256"] and len(m[path]) == meta["bytes"], path
    assert set(manifest["files"]) == set(m) - {"manifest.json"}
    c = manifest["certificates"][0]
    assert c["accepted"] and c["solutionShaMatches"] is True and c["solutionFile"] == "lean/Solutions/Arc.lean" and c["challengeFile"] == "lean/Challenges/Arc.lean"
    assert manifest["versions"]["toolchain"].endswith("v4.33.0-rc2") and manifest["versions"]["source"] == "kernel /info at export"
    assert json.loads(m["lean/certify/Arc.json"]) == comparator_config("Arc", ["arc_sumfree"], permitted_axioms=INFO["permitted_axioms"], enable_nanoda=True)
    md = m["claims.md"].decode()
    assert "## c1 · The open arc (1/3, 2/3) is sum-free." in md and "proved + known" in md and "(1/3, 2/3) ⊂ T is sum-free" in md
    assert "Two cases on the floor" in md and "Bedert 2025" in md and "same elaborated term" in md
    assert "Told (formal · prove): d1 · index of 1 · 3 calls" in md and "the prompt is event `td-1` in events.jsonl" in md
    readme = m["README.md"].decode()
    assert "v4.33.0-rc2" in readme and "985d97018f12" in readme and "stevinctl recheck" in readme
    page = json.loads(m["page.json"])
    assert page["claims"][0]["marks"] == ["proved", "known"]
    assert len(m["events.jsonl"].decode().splitlines()) == len(page_events(tmp_path / "again"))


def test_archive_without_sha_and_refused_certificate(tmp_path):
    m = members(build_archive("t", "1", page_events(tmp_path, sha=False), None, {"toolchain": "leanprover/lean4:v4.33.0-rc2", "permitted_axioms": ["propext"]}))
    manifest = json.loads(m["manifest.json"])
    assert manifest["certificates"][0]["solutionShaMatches"] is None and manifest["versions"]["source"].startswith("repository files")
    assert json.loads(m["lean/certify/Arc.json"])["permitted_axioms"] == ["propext"]
    m = members(build_archive("t", "1", page_events(tmp_path / "b", accepted=False), INFO, {}))
    assert "lean/Solutions/Arc.lean" not in m and "lean/Challenges/Arc.lean" in m     # signed, so frozen; nothing accepted
    assert json.loads(m["manifest.json"])["certificates"][0]["accepted"] is False


def test_versions_fallback():
    v = versions_from(None, {"toolchain": "x"})
    assert v["toolchain"] == "x" and v["mathlib_rev"] is None


async def test_archive_route(aiohttp_client, tmp_path, monkeypatch):
    import server.app as sa

    async def info(url):
        return INFO
    monkeypatch.setattr(sa, "kernel_info", info)
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    client = await aiohttp_client(app)
    assert (await client.get("/api/pages/t/1/archive")).status == 404
    page_events(tmp_path)
    app["pages"].stores.clear()
    r = await client.get("/api/pages/t/1/archive")
    assert r.status == 200 and r.content_type == "application/zip" and 'filename="t-1-' in r.headers["Content-Disposition"]
    m = members(await r.read())
    assert "lean/Solutions/Arc.lean" in m and json.loads(m["manifest.json"])["versions"]["mathlib_rev"] == "985d97018f12"


def test_the_pages_papers_go_by_what_they_are_and_never_their_files(tmp_path):
    """papers.json names each paper, its standing, outline and hash; no paper file is in the archive."""
    events = page_events(tmp_path) + [
        {"type": "paper", "id": "pa-1000-aa", "sha256": "a" * 64, "ext": "pdf", "format": "pdf", "name": "draft.pdf", "bytes": 9,
         "source": {"kind": "upload", "value": "draft.pdf"}, "seq": 900},
        {"type": "paperState", "id": "ps-1", "paperId": "pa-1000-aa", "state": "ready", "identified": {"status": "unidentified"},
         "outline": {"results": [{"label": "Lemma 1.1", "page": 1}]}, "seq": 901}]
    m = members(build_archive("t", "1", events, INFO, {}))
    papers = json.loads(m["papers.json"])
    assert papers == [{"ref": "r1", "name": "draft.pdf", "title": None, "authors": None, "format": "pdf", "bytes": 9, "sha256": "a" * 64,
                       "source": {"kind": "upload", "value": "draft.pdf"}, "identified": {"status": "unidentified"},
                       "outline": {"results": [{"label": "Lemma 1.1", "page": 1}]}, "forgotten": False}]
    assert not any(k.endswith((".pdf", ".ps", ".docx", ".tar")) for k in m)


async def test_the_agents_read_a_page_without_its_ink(aiohttp_client, tmp_path):
    """Most of a fold's bytes are strokes, and the agents read the page often: they read it without its ink."""
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    client = await aiohttp_client(app)
    page_events(tmp_path)
    app["pages"].stores.clear()
    whole = await (await client.get("/api/pages/t/1")).json()
    lean = await (await client.get("/api/pages/t/1", params={"strokes": "0"})).json()
    assert whole["strokes"] and "strokes" not in lean
    assert lean["claims"] == whole["claims"] and lean["seq"] == whole["seq"]


def test_the_certificate_check_is_named_as_the_kernel_runs_it():
    """The status, the archive and the reports name `lake comparator --paranoid` for a kernel on Lean v4.35.0, not
    "comparator v4.34.0 · leanchecker"."""
    from server.archive import checker_line, checker_of
    new = {"checker": "lake comparator", "paranoid": True, "comparator": {"tag": "v4.34.0"}, "toolchain": "leanprover/lean4:v4.35.0"}
    v = {**checker_of(new), "toolchain": new["toolchain"]}
    assert v == {"checker": "lake comparator", "paranoid": True, "comparator_tag": None, "toolchain": new["toolchain"]}
    assert checker_line(v) == "lake comparator --paranoid (part of Lean leanprover/lean4:v4.35.0)"
    old = checker_of({"checker": "leanprover/comparator", "comparator": {"tag": "v4.34.0"}})
    assert old["comparator_tag"] == "v4.34.0" and checker_line(old) == "comparator v4.34.0 · leanchecker"
    assert checker_of({})["checker"] == "leanprover/comparator", "a kernel from before 2026-11-07 names no checker"
