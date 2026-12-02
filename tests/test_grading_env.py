"""Invariant 5: every certificate names the environment that graded it, the archive carries it as
a Lake project another machine can rebuild, and a re-check grades only under the same environment (kernel/env.py)."""

import json
import subprocess
from pathlib import Path

import pytest

from kernel import env as grading
from kernel.recheck import recheck
from server.archive import build_archive
from server.store import validate
from tests.test_archive import INFO, members, page_events

TOOLCHAIN = "leanprover/lean4:v4.33.0-rc2"


def project(tmp_path: Path, mathlib_rev: str = "985d97018f12aa") -> dict:
    lean, mp = tmp_path / "lean", tmp_path / "mathlib-project"
    lean.mkdir(parents=True); mp.mkdir(parents=True)
    (lean / "lean-toolchain").write_text(TOOLCHAIN + "\n")
    (mp / "lean-toolchain").write_text(TOOLCHAIN + "\n")
    (lean / "lake-manifest.json").write_text(json.dumps({"packages": [
        {"name": "mathlib", "type": "path", "dir": str(mp / ".lake/packages/mathlib")},
        {"name": "Cli", "type": "git", "url": "https://github.com/leanprover/lean4-cli", "rev": "1319485273"}]}))
    (mp / "lake-manifest.json").write_text(json.dumps({"packages": [
        {"name": "mathlib", "type": "git", "url": "https://github.com/leanprover-community/mathlib4", "rev": mathlib_rev},
        {"name": "batteries", "type": "git", "url": "https://github.com/leanprover-community/batteries", "rev": "76e1c118b0"}]}))
    tool = tmp_path / "comparator"
    tool.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tool, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], cwd=tool, check=True)
    return grading.grading_env(lean_dir=lean, mathlib_project=mp, comparator_root=tool, lean4export_root=tmp_path / "absent",
                               nanoda_root=tmp_path / "absent", nanoda_enabled=True, permitted_axioms=["propext", "Quot.sound", "Classical.choice"])


def test_the_environment_names_toolchain_packages_tools_and_axioms(tmp_path):
    e = project(tmp_path)
    assert e["toolchain"] == TOOLCHAIN and e["mathlib"] == "985d97018f12aa" and e["manifestSha"]
    assert set(e["packages"]) == {"mathlib", "batteries", "Cli"}                   # path packages resolved by the Mathlib project's manifest
    assert len(e["tools"]["comparator"]["commit"]) == 40 and e["tools"]["lean4export"]["commit"] is None
    assert e["permittedAxioms"] == ["Classical.choice", "Quot.sound", "propext"]
    one = grading.per_check(e, challenge="theorem t : True := sorry\n", solution="theorem t : True := trivial\n", config={"a": 1})
    assert one["solutionSha"] == grading.sha16("theorem t : True := trivial\n") and one["configSha"] and one["mathlib"] == e["mathlib"]


def test_differences_name_each_part_that_does_not_reproduce(tmp_path):
    a = project(tmp_path / "a")
    assert grading.differences(a, a) == []
    b = project(tmp_path / "b", mathlib_rev="0000000000")
    b["tools"]["nanoda"]["enabled"] = False
    b["tools"]["comparator"]["commit"] = "f" * 40
    d = grading.differences(a, b)
    assert any(x.startswith("mathlib:") for x in d) and any(x.startswith("package mathlib:") for x in d)
    assert any(x.startswith("comparator:") for x in d)                           # another commit of the checker
    assert any(x.startswith("nanoda enabled") for x in d)


def test_the_lake_project_rebuilds_mathlib_at_its_revision(tmp_path):
    files = grading.lake_project(project(tmp_path))
    assert files["lean-toolchain"].strip() == TOOLCHAIN
    assert 'rev = "985d97018f12aa"' in files["lakefile.toml"] and "mathlib4" in files["lakefile.toml"]
    assert "lake exe cache get" in files["README.md"] and "comparator" in files["README.md"]
    assert json.loads(files["environment.json"])["packages"]["batteries"]["rev"] == "76e1c118b0"


@pytest.mark.parametrize("env, ok", [(None, False), ({"toolchain": TOOLCHAIN}, False), ({"toolchain": TOOLCHAIN, "mathlib": "abc"}, True)])
def test_an_accepted_certificate_must_name_its_environment(env, ok):
    ev = {"type": "certificate", "id": "ce-1", "claimId": "c", "statementId": "st", "steps": [], "accepted": True, "author": "kernel",
          **({"env": env} if env else {})}
    assert (validate(ev) is None) == ok
    assert validate({**ev, "accepted": False, "env": None}) is None            # a refusal graded nothing to repeat


def with_env(events, env):
    return [{**e, "accepted": True, "env": env} if e.get("type") == "certificate" else e for e in events]


def test_the_archive_carries_each_environment_as_a_lake_project(tmp_path):
    e = grading.per_check(project(tmp_path / "p"), challenge="c", solution="s", config={})
    m = members(build_archive("t", "1", with_env(page_events(tmp_path), e), INFO, {}))
    k = grading.key(e)
    assert k == "v4.33.0-rc2-mathlib-985d97018f12"
    for f in ("lean-toolchain", "lakefile.toml", "README.md", "environment.json"):
        assert f"lean/environments/{k}/{f}" in m
    c = json.loads(m["manifest.json"])["certificates"][0]
    assert c["environment"] == k and c["env"]["mathlib"] == "985d97018f12aa"


class FakeKernel:
    """Enough of kernel.service.Kernel for recheck to decide whether to grade; grading itself is the slow suite's."""

    def __init__(self, lean: Path, env: dict):
        self.lean, self.env, self.info_cache, self.graded = lean, env, {"toolchain": TOOLCHAIN}, []

    def grading_env(self):
        return self.env

    async def add_challenge(self, name, source):
        self.graded.append(name)
        return {"built": True, "seconds": 0.1}

    async def certify(self, name, solution, theorems, parts=None):
        self.certified = getattr(self, "certified", []) + [(solution, parts)]
        return {"accepted": True, "steps": [{"name": "statement_match", "ok": True}], "seconds": {}}


async def test_recheck_refuses_to_grade_under_another_environment(tmp_path):
    archived = grading.per_check(project(tmp_path / "a"), challenge="c", solution="s", config={})
    zp = tmp_path / "page.zip"
    zp.write_bytes(build_archive("t", "1", with_env(page_events(tmp_path / "pg"), archived), INFO, {}))
    lean = tmp_path / "klean"
    for d in ("Challenges", "Solutions", ".certify"):
        (lean / d).mkdir(parents=True)
    other = project(tmp_path / "b", mathlib_rev="1111111111")
    k = FakeKernel(lean, other)
    r = await recheck(zp, kernel=k, log=lambda *_: None)
    assert not r["ok"] and k.graded == [] and any("mathlib" in d for d in r["pairs"][0]["envDiffers"])
    r = await recheck(zp, kernel=k, anyway=True, log=lambda *_: None)
    assert k.graded == ["Recheck_Arc"] and r["pairs"][0]["accepted"]
    k2 = FakeKernel(lean, {**archived})                                          # the same environment: graded
    r = await recheck(zp, kernel=k2, log=lambda *_: None)
    assert k2.graded == ["Recheck_Arc"] and r["pairs"][0]["envDiffers"] == []


def test_a_binary_without_its_checkout_names_its_commit_from_the_file_beside_it(tmp_path):
    b = tmp_path / "release" / "nanoda_bin"
    b.parent.mkdir()
    b.write_bytes(b"\x7fELF built")
    (tmp_path / "release" / "nanoda_bin.commit").write_text("4c544ed4 https://github.com/ammkrn/nanoda_lib\n")
    t = grading._commit(tmp_path / "no-checkout", b)
    assert t == {"commit": "4c544ed4", "url": "https://github.com/ammkrn/nanoda_lib", "binarySha": grading.sha16(b"\x7fELF built")}



def test_lake_comparators_environment_names_the_checker_and_every_binary(tmp_path):
    """On `lake comparator` the tools come from the toolchain; a re-check refuses another checker or another
    build of any binary that takes part."""
    from kernel import env as grading
    lean, ml, tc = tmp_path / "lean", tmp_path / "ml", tmp_path / "tc"
    for d in (lean, ml, tc / "bin"):
        d.mkdir(parents=True)
    (lean / "lean-toolchain").write_text("leanprover/lean4:v4.35.0\n")
    for b in grading.LAKE_CHECKERS:
        (tc / "bin" / b).write_bytes(b.encode())
    e = grading.lake_grading_env(lean_dir=lean, mathlib_project=ml, sysroot=tc, paranoid=True, permitted_axioms=["propext"])
    assert e["checker"] == {"name": "lake comparator", "paranoid": True}
    assert set(e["tools"]["lake"]["binaries"]) == set(grading.LAKE_CHECKERS) and all(e["tools"]["lake"]["binaries"].values())
    assert grading.differences(e, e) == []
    other = {**e, "tools": {"lake": {"binaries": {**e["tools"]["lake"]["binaries"], "nanoda_bin": "x"}}}}
    assert grading.differences(e, other) == [f"binary nanoda_bin: archived {e['tools']['lake']['binaries']['nanoda_bin']}, here x"]
    old = {**e, "toolchain": "leanprover/lean4:v4.34.1", "tools": {"comparator": {"commit": "d03acab"}}}
    old.pop("checker")
    d = grading.differences(old, e)
    assert any(x.startswith("toolchain") for x in d) and any(x.startswith("checker") for x in d)
    assert "`lake comparator` --paranoid" in grading.lake_project(e)["README.md"]


async def test_a_certificate_of_an_earlier_environment_is_graded_by_the_kept_one(tmp_path):
    """After the move to v4.35.0 a v4.34.1 certificate is
    re-checked by the kernel kept for that environment, never by today's, and graded only if one reproduces it."""
    archived = grading.per_check(project(tmp_path / "a"), challenge="c", solution="s", config={})
    zp = tmp_path / "page.zip"
    zp.write_bytes(build_archive("t", "1", with_env(page_events(tmp_path / "pg"), archived), INFO, {}))
    lean = tmp_path / "klean"
    for d in ("Challenges", "Solutions", ".certify"):
        (lean / d).mkdir(parents=True)
    today = FakeKernel(lean, project(tmp_path / "b", mathlib_rev="1111111111"))
    kept = FakeKernel(lean, {**archived})
    r = await recheck(zp, kernel=today, earlier=[kept], log=lambda *_: None)
    assert today.graded == [] and kept.graded == ["Recheck_Arc"] and r["pairs"][0]["envDiffers"] == []
    gone = FakeKernel(lean, project(tmp_path / "c", mathlib_rev="2222222222"))
    today2 = FakeKernel(lean, today.env)
    r = await recheck(zp, kernel=today2, earlier=[gone], log=lambda *_: None)
    assert today2.graded == gone.graded == [] and not r["ok"]


async def test_a_certificate_graded_as_modules_is_archived_and_rechecked_as_modules(tmp_path):
    """Parts as modules: the archive carries a certificate's modules beside its joined file, and the
    re-check certifies the modules, what was graded."""
    import zipfile
    archived = grading.per_check(project(tmp_path / "a"), challenge="c", solution="s", config={})
    events = with_env(page_events(tmp_path / "pg"), archived)
    for e in events:
        if e["type"] == "certificate":
            e["modules"] = {"Parts.Arc.P0": "-- part zero\n"}
            e["solutionModule"] = "import Parts.Arc.P0\n-- the solution module\n"
    zp = tmp_path / "page.zip"
    zp.write_bytes(build_archive("t", "1", events, INFO, {}))
    names = zipfile.ZipFile(zp).namelist()
    assert any(n.endswith("lean/Parts/Arc/P0.lean") for n in names) and any(n.endswith("Solutions/Arc.module.lean") for n in names)
    lean = tmp_path / "klean"
    for d in ("Challenges", "Solutions", ".certify"):
        (lean / d).mkdir(parents=True)
    k = FakeKernel(lean, {**archived})
    await recheck(zp, kernel=k, log=lambda *_: None)
    assert k.certified == [("import Parts.Arc.P0\n-- the solution module\n", {"Parts.Arc.P0": "-- part zero\n"})]
