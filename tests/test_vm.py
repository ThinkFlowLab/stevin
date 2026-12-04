"""The VM's recipe and the WSL distribution (vm/): the files WSL reads, that they and the recipe agree, that the image is
given nothing of the person's (the first launch asks for it), and the build's dry run. The build itself is measured on
a machine that can run it (vm/README.md)."""
import configparser
import getpass
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VM = ROOT / "vm"


def ini(path: Path) -> configparser.ConfigParser:
    c = configparser.ConfigParser()
    c.read_string(path.read_text())
    return c


def pins() -> dict:
    return dict(line.split("=", 1) for line in (VM / "pins.env").read_text().splitlines()
                if line and not line.startswith("#"))


def test_wsl_runs_systemd_as_the_user_stevin():
    c = ini(VM / "wsl" / "wsl.conf")
    assert c["boot"]["systemd"] == "true" and c["user"]["default"] == "stevin"


def test_the_distribution_s_first_launch_is_the_file_the_build_installs_for_the_recipe_s_user():
    c = ini(VM / "wsl" / "wsl-distribution.conf")
    assert c["oobe"]["defaultName"] == "Stevin"
    build = (VM / "build-wsl.sh").read_text()
    assert f'"\\$R{c["oobe"]["command"]}"' in build                          # /usr/lib/stevin/first-launch
    recipe = (VM / "recipe.sh").read_text()
    assert f'-u {c["oobe"]["defaultUid"]} ' in recipe and 'U=stevin' in recipe
    assert "UID_=1000" in (VM / "wsl" / "first-launch").read_text()


def test_the_base_image_is_pinned_by_its_sha256():
    p = pins()
    assert p["BASE_URL"].startswith("https://releases.ubuntu.com/noble/") and p["BASE_URL"].endswith("-wsl-amd64.wsl")
    assert re.fullmatch(r"[0-9a-f]{64}", p["BASE_SHA256"]) and re.fullmatch(r"\d+\.\d+\.\d+", p["UV_VERSION"])
    assert 'sha256sum "$BASE"' in (VM / "build-wsl.sh").read_text()


def test_the_image_holds_nothing_of_the_person_s_and_the_first_launch_asks_for_it():
    recipe = (VM / "recipe.sh").read_text()
    code = "\n".join(line for line in recipe.splitlines() if not line.lstrip().startswith("#"))
    assert "./stevinctl setup --prefetch" in code
    for word in ("--tier", "--key-file", "consent", "apikeys", "--models", "chpasswd"):
        assert word not in code, word
    assert 'passwd -l "$U"' in code                                    # locked until the first launch
    first = (VM / "wsl" / "first-launch").read_text()
    assert "./stevinctl setup --no-start" in first and 'passwd "$U"' in first
    assert "UNIT=stevin.service" in first                                # enabled, then started without waiting:
    assert all(c in first for c in ('enable "$UNIT"', 'start --no-block "$UNIT"', '--user-unit="$UNIT"'))
    assert first.rstrip().endswith("exit 0")                           # WSL runs it again until it exits 0


def test_stevin_starts_at_boot_by_the_hosted_unit_with_the_account_lingering():
    recipe = (VM / "recipe.sh").read_text()
    assert 'touch "/var/lib/systemd/linger/$U"' in recipe
    assert "stevin/hosted/stevin.service" in recipe and (ROOT / "hosted" / "stevin.service").exists()


@pytest.mark.parametrize("script", ["recipe.sh", "build-wsl.sh", "wsl/first-launch"])
def test_the_scripts_parse_and_are_executable(script):
    path = VM / script
    assert os.access(path, os.X_OK)
    assert subprocess.run(["bash", "-n", str(path)]).returncode == 0


def _subids() -> bool:
    user = getpass.getuser()
    try:
        return all(any(line.startswith(f"{user}:") for line in Path(f).read_text().splitlines())
                   for f in ("/etc/subuid", "/etc/subgid"))
    except OSError:
        return False


@pytest.mark.skipif(not shutil.which("newuidmap") or not _subids(), reason="no newuidmap or no subordinate ids here")
def test_the_build_s_dry_run_downloads_and_writes_nothing(tmp_path):
    work = tmp_path / "build"
    r = subprocess.run([str(VM / "build-wsl.sh"), "--dry-run", "--work", str(work)], capture_output=True, text=True,
                       timeout=60, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert "vm/recipe.sh" in r.stdout or "recipe.sh" in r.stdout
    assert "wsl --install --from-file stevin-" in r.stdout
    assert not work.exists()
