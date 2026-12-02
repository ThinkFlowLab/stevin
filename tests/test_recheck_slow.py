"""The R-20 re-check through the real certificate toolchain: the archive of a page whose proof is
the oracle arc proof is accepted again from the archived files alone; a solution with sorry is refused at
the axioms step; a tampered file fails the manifest. About three minutes."""

import asyncio
import json
import os
import zipfile
from pathlib import Path

import pytest

from kernel.recheck import Archive, pairs_of, recheck, sha16, verify_manifest
from kernel.service import LEAN, Kernel, load_config
from server.archive import build_archive
from tests.test_archive import CHALLENGE, INFO, ORACLE, page_events

pytestmark = pytest.mark.slow
ROOT = Path(__file__).resolve().parent.parent


def _ready() -> bool:
    try:
        cfg = load_config()
    except Exception:
        return False
    comp = Path(os.path.expanduser(cfg["comparator"]))
    comp = comp if comp.is_absolute() else ROOT / comp
    return (LEAN / ".lake").exists() and comp.exists()


if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)


def test_pure_helpers(tmp_path):
    data = build_archive("t", "1", page_events(tmp_path), INFO, {})
    zpath = tmp_path / "t-1.zip"; zpath.write_bytes(data)
    arc = Archive(zpath)
    manifest = json.loads(arc.text("manifest.json"))
    assert verify_manifest(arc.read, manifest) == [] and [p["name"] for p in pairs_of(manifest)] == ["Arc"]
    assert sha16(ORACLE) == manifest["certificates"][0]["solutionSha"]
    # a tampered file: repack with one byte changed in the record
    with zipfile.ZipFile(zpath) as z:
        files = {n: z.read(n) for n in z.namelist()}
    key = next(n for n in files if n.endswith("events.jsonl"))
    files[key] = files[key][:-2] + b"X\n"
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    arc2 = Archive(bad)
    assert any("events.jsonl" in p for p in verify_manifest(arc2.read, json.loads(arc2.text("manifest.json"))))


def test_recheck_accepts_the_oracle_and_refuses_sorry(tmp_path):
    k = Kernel(load_config())
    good = tmp_path / "good.zip"
    good.write_bytes(build_archive("t", "1", page_events(tmp_path / "g"), INFO, {}))
    res = asyncio.run(recheck(good, kernel=k, log=lambda *a: None))
    assert res["ok"] and res["manifest_problems"] == []
    pair = res["pairs"][0]
    assert pair["accepted"] and pair["sha_ok"] and [s["name"] for s in pair["steps"]][:3] == ["build_challenge", "build_solution", "statement_match"]
    assert all(s["ok"] for s in pair["steps"]) and pair["seconds"]["comparator"] > 1
    assert not (LEAN / "Challenges" / "Recheck_Arc.lean").exists()        # cleaned up, so a re-run does not hit the freeze

    # the same statement with the challenge text itself (sorry) as the solution: refused at the axioms step
    events = page_events(tmp_path / "s")
    for e in events:
        if e["type"] == "certificate":
            e["solution"] = CHALLENGE
            e["solutionSha"] = sha16(CHALLENGE)
    bad = tmp_path / "sorry.zip"
    bad.write_bytes(build_archive("t", "1", events, INFO, {}))
    res = asyncio.run(recheck(bad, kernel=k, log=lambda *a: None))
    assert not res["ok"]
    steps = {s["name"]: s["ok"] for s in res["pairs"][0]["steps"]}
    assert steps["statement_match"] is True and steps["axioms"] is False
