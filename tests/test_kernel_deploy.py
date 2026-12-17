"""kernel/vm/deploy.sh's step 2: the checker tools a server needs, by the toolchain's checker (kernel/tools/setup.sh)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _step(tmp_path: Path, toolchain: str, *, tools: tuple[str, ...]) -> subprocess.CompletedProcess:
    """deploy.sh's `say`, `die` and `checker_tools`, run with the given stand-in tools on a PATH of their own."""
    text = (ROOT / "kernel/vm/deploy.sh").read_text()
    lines = [line for line in text.splitlines() if line.startswith(("say() ", "die() "))]
    i = text.index("checker_tools() {")
    body = "\n".join(lines) + "\n" + text[i:text.index("\n}\n", i) + 3] + "checker_tools\n"
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name in ("sed", "cat", "rsync"):
        if real := shutil.which(name):
            (bin_ / name).symlink_to(real)
    for name in tools:
        (bin_ / name).write_text("#!/bin/sh\nexit 0\n")
        (bin_ / name).chmod(0o755)
    home, tree = tmp_path / "home", tmp_path / "tree"
    (tree / "kernel/tools").mkdir(parents=True)
    home.mkdir(exist_ok=True)
    env = {"PATH": str(bin_), "HOME": str(home), "TREE": str(tree), "TOOLCHAIN": toolchain}
    return subprocess.run(["/bin/bash", "-c", body], capture_output=True, text=True, env=env, timeout=30)


def test_from_v4_35_a_server_needs_no_comparator_of_its_own(tmp_path):
    """The toolchain's own `lake comparator` checks the certificate: a server with bwrap and landrun and no comparator
    built is ready."""
    r = _step(tmp_path, "leanprover/lean4:v4.35.0", tools=("bwrap", "landrun"))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "tools: lake comparator of leanprover/lean4:v4.35.0, bwrap, landrun present"


def test_from_v4_35_a_server_without_bwrap_is_refused(tmp_path):
    r = _step(tmp_path, "leanprover/lean4:v4.36.0", tools=("landrun",))
    assert r.returncode == 1 and "no bwrap" in r.stderr


def test_before_v4_35_the_comparator_built_for_the_toolchain_is_still_needed(tmp_path):
    r = _step(tmp_path, "leanprover/lean4:v4.34.1", tools=("bwrap", "landrun"))
    assert r.returncode == 1 and "no built comparator" in r.stderr


@pytest.mark.skipif(not shutil.which("rsync"), reason="no rsync on this machine")
def test_before_v4_35_the_built_tools_are_copied_into_the_tree(tmp_path):
    built = tmp_path / "home/src/mathagent/kernel/tools/comparator"
    (built / ".lake/build/bin").mkdir(parents=True)
    (built / ".lake/build/bin/comparator").write_text("#!/bin/sh\n")
    os.chmod(built / ".lake/build/bin/comparator", 0o755)
    (built / "lean-toolchain").write_text("leanprover/lean4:v4.34.1\n")
    r = _step(tmp_path, "leanprover/lean4:v4.34.1", tools=("landrun",))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "tools: comparator, nanoda, landrun present"
    assert (tmp_path / "tree/kernel/tools/comparator/.lake/build/bin/comparator").exists()


def test_the_servers_config_names_mathlibs_project_where_step_1_found_it(tmp_path):
    """The kernel reads Mathlib's packages and manifest at `[kernel] mathlib_project`, and the walls of a certificate
    check mount it: left out, the server's kernel looks at the default path and its self-test fails."""
    import tomllib
    text = (ROOT / "kernel/vm/deploy.sh").read_text()
    say = next(line for line in text.splitlines() if line.startswith("say() "))
    i = text.index("local_config() {")
    body = say + "\n" + text[i:text.index("\n}\n", i) + 3] + "local_config\n"
    (tmp_path / "config").mkdir()
    env = {"PATH": os.environ["PATH"], "TREE": str(tmp_path), "SLOTS": "4", "project": "/srv/mathlib-v4.35.0"}
    r = subprocess.run(["/bin/bash", "-c", body], capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 0, r.stderr
    kernel = tomllib.loads((tmp_path / "config/endpoints.local.toml").read_text())["kernel"]
    assert kernel == {"host": "127.0.0.1", "slots": 4, "mathlib_project": "/srv/mathlib-v4.35.0"}
