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
    path = Path(c["oobe"]["command"])                                     # /usr/lib/stevin/first-launch
    assert f"'$HERE/wsl/{path.name}'" in build and f'"\\$R{path.parent}/"' in build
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
    assert "systemctl --user enable stevin.service" in first and "/usr/lib/stevin/launch --open" in first
    launch = (VM / "wsl" / "launch").read_text()                       # started without waiting, its lines shown
    assert "UNIT=stevin.service" in launch
    assert all(c in launch for c in ('start --no-block "$UNIT"', '--user-unit="$UNIT"', "is-enabled"))
    assert first.rstrip().endswith("exit 0")                           # WSL runs it again until it exits 0


def test_stevin_starts_at_boot_by_the_hosted_unit_with_the_account_lingering():
    recipe = (VM / "recipe.sh").read_text()
    assert 'touch "/var/lib/systemd/linger/$U"' in recipe
    assert "stevin/hosted/stevin.service" in recipe and (ROOT / "hosted" / "stevin.service").exists()


def test_every_window_opened_from_windows_runs_the_launch_and_the_start_menu_shows_the_icon():
    profile = (VM / "wsl" / "profile.sh").read_text()
    assert "/usr/lib/stevin/launch --open" in profile and "WSL_DISTRO_NAME" in profile and "STEVIN_LAUNCHED" in profile
    assert subprocess.run(["sh", "-n", str(VM / "wsl" / "profile.sh")]).returncode == 0      # dash reads profile.d too
    build = (VM / "build-wsl.sh").read_text()
    assert '/etc/profile.d/stevin.sh"' in build and "'$HERE/wsl/launch'" in build
    c = ini(VM / "wsl" / "wsl-distribution.conf")
    assert c["shortcut"]["enabled"] == "true" and c["shortcut"]["icon"] == "/usr/lib/stevin/stevin.ico"
    assert '/usr/lib/stevin/stevin.ico"' in build
    launch = (VM / "wsl" / "launch").read_text()                       # the page once the server answers, not the kernel
    assert "up; then page; fi" in launch


def test_no_windows_drive_but_c_windows_read_only_for_the_browser():
    c = ini(VM / "wsl" / "wsl.conf")
    assert c["automount"]["enabled"] == "false" and c["interop"]["appendWindowsPath"] == "false"
    unit = (VM / "wsl" / "stevin-windows.service").read_text()
    assert "-o ro," in unit and "C:\\\\Windows /mnt/c/Windows" in unit
    assert "/mnt/c/Windows/explorer.exe" in (VM / "wsl" / "launch").read_text()
    assert "multi-user.target.wants/stevin-windows.service" in (VM / "build-wsl.sh").read_text()
    from PIL import Image
    with Image.open(VM / "wsl" / "stevin.ico") as im:
        assert {(16, 16), (32, 32), (256, 256)} <= set(im.info["sizes"])


@pytest.mark.parametrize("script", ["recipe.sh", "build-wsl.sh", "wsl/first-launch", "wsl/launch"])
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


def distros() -> list[list[str]]:
    return [line.split("|") for line in (VM / "distros.env").read_text().splitlines() if line and not line.startswith("#")]


def test_every_distribution_is_an_image_pinned_by_its_publishers_checksum():
    rows = distros()
    assert {r[0] for r in rows} >= {"ubuntu", "debian", "fedora", "opensuse"}
    for r in rows:
        assert r[1].startswith("https://") and r[2] in ("sha256", "sha512"), r[0]
        assert re.fullmatch(r"[0-9a-f]{%d}" % (64 if r[2] == "sha256" else 128), r[3]), r[0]
        assert len(r) == 4, r[0]                                   # cloud-init makes the user; no other way in


@pytest.mark.parametrize("script", ["test-distros.sh", "distro/guest.sh"])
def test_the_distribution_tests_parse_and_are_executable(script):
    path = VM / script
    assert os.access(path, os.X_OK) and subprocess.run(["bash", "-n", str(path)]).returncode == 0


def test_the_guest_follows_the_readme_and_runs_what_setup_names():
    guest = (VM / "distro" / "guest.sh").read_text()
    assert "./stevinctl setup --tier 2" in guest and "astral.sh/uv/install.sh" in guest
    assert "sudo (apt|dnf|zypper|pacman)" in guest and "systemctl --user start" in guest and "sudo sysctl -w" in guest
    assert "tests/test_c1_replay.py" in guest and "--answers" in guest and "/api/external/" in guest


def test_the_dry_run_names_every_distribution_and_starts_nothing(tmp_path):
    if not shutil.which("qemu-system-x86_64") or not os.access("/dev/kvm", os.W_OK):
        pytest.skip("no QEMU or no /dev/kvm here")
    key = tmp_path / "key"; key.write_text("k")
    r = subprocess.run([str(VM / "test-distros.sh"), "--dry-run", "--work", str(tmp_path / "w"), "--key-file", str(key)],
                       capture_output=True, text=True, timeout=30, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert all(n in r.stdout for n in ("ubuntu", "debian", "fedora", "opensuse"))
    assert not (tmp_path / "w").exists()


def test_the_table_names_a_distribution_that_stopped_early(tmp_path):
    # a guest that stopped at prerequisites has no setup_seconds; under pipefail the table once ended there
    run = tmp_path / "run"
    (run / "ubuntu").mkdir(parents=True); (run / "fedora").mkdir()
    (run / "ubuntu" / "result.env").write_text("distro=Ubuntu 26.04\nsetup_seconds=600\nc1=passed\nverdict=ok\n")
    (run / "ubuntu" / "host.env").write_text("total_seconds=700\n")
    (run / "fedora" / "result.env").write_text("distro=Fedora 45\nverdict=git or curl did not install\nstage=prerequisites\n")
    r = subprocess.run([str(VM / "test-distros.sh"), "--only", "ubuntu,fedora", "--table", str(run)],
                       capture_output=True, text=True, timeout=30, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    rows = [line for line in r.stdout.splitlines() if line.startswith("| ") and "distribution" not in line]
    assert len(rows) == 2
    assert "| Ubuntu 26.04 |" in rows[0] and "| 10 min |" in rows[0] and rows[0].endswith("| ok |")
    assert "| Fedora 45 |" in rows[1] and rows[1].endswith("(prerequisites) |")
    assert (run / "table.md").read_text().count("\n") == 4


def test_the_distribution_vms_are_waited_for_and_not_the_seed_server():
    s = (VM / "test-distros.sh").read_text()
    assert 'wait "${JOBS[@]}"' in s and not re.search(r"^wait$", s, re.M)


def test_stevinctl_puts_elan_on_its_path_once_setup_installed_it(tmp_path):
    # the shell that ran setup has not read the profile line elan's installer wrote: lake is found anyway
    stevinctl = (ROOT / "stevinctl").read_text()
    assert stevinctl.index("elan_bin\n") < stevinctl.index('bash kernel/tools/mathlib.sh')
    after = stevinctl[stevinctl.index('bash kernel/tools/mathlib.sh'):]
    assert after.index("elan_bin") < after.index("bash kernel/tools/setup.sh")
    fn = re.search(r"^elan_bin\(\) \{.*\}$", stevinctl, re.M).group(0)
    (tmp_path / ".elan" / "bin").mkdir(parents=True)
    out = subprocess.run(["bash", "-c", f"{fn}; elan_bin; elan_bin; echo \"$PATH\""], capture_output=True, text=True,
                         env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}).stdout.strip()
    assert out == f"{tmp_path}/.elan/bin:/usr/bin:/bin"
    out = subprocess.run(["bash", "-c", f"{fn}; elan_bin; echo \"$PATH\""], capture_output=True, text=True,
                         env={"HOME": str(tmp_path), "ELAN_HOME": str(tmp_path / "local"), "PATH": "/usr/bin:/bin"}).stdout.strip()
    assert out == "/usr/bin:/bin"                                   # ELAN_HOME's bin, which is not there yet


def _local_block() -> str:
    s = (ROOT / "stevinctl").read_text()
    return s[s.index("if [ ! -d local ] && [ \"${1:-}\" = setup ]"):s.index("# elan's lake and lean, which setup may install")]


def _run_local_block(root: Path, home: Path, *args: str, path: str = "/usr/bin:/bin") -> dict:
    script = (f"set -- {' '.join(args)}; ROOT={root}; cd {root}\n" + _local_block()
              + 'echo "local=$([ -d local ] && echo y || echo n)"; for v in XDG_CACHE_HOME GOPATH UV_PYTHON_INSTALL_DIR ELAN_HOME; do'
              + ' echo "$v=${!v:-}"; done')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={"HOME": str(home), "PATH": path}).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


def test_a_first_setup_makes_the_clone_self_contained_and_a_configured_one_keeps_its_paths(tmp_path):
    home = tmp_path / "home"; home.mkdir()
    fresh = tmp_path / "fresh"; (fresh / "config").mkdir(parents=True)
    got = _run_local_block(fresh, home, "setup")
    assert got == {"local": "y", "XDG_CACHE_HOME": f"{fresh}/local/cache", "GOPATH": f"{fresh}/local/go",
                   "UV_PYTHON_INSTALL_DIR": f"{fresh}/local/python", "ELAN_HOME": f"{fresh}/local/elan"}
    assert _run_local_block(fresh, home, "start")["GOPATH"] == f"{fresh}/local/go"      # every later command, too
    # configured before (a hosted account, a worktree slot, an older installation): the home directory, as it was
    old = tmp_path / "old"; (old / "config").mkdir(parents=True); (old / "config" / "endpoints.local.toml").write_text("")
    assert _run_local_block(old, home, "setup") == {"local": "n", "XDG_CACHE_HOME": "", "GOPATH": "",
                                                    "UV_PYTHON_INSTALL_DIR": "", "ELAN_HOME": ""}
    other = tmp_path / "other"; (other / "config").mkdir(parents=True)
    assert _run_local_block(other, home, "setup", "tex")["local"] == "n" and _run_local_block(other, home, "status")["local"] == "n"


def test_a_self_contained_clone_uses_an_elan_the_person_has_and_leaves_its_home_alone(tmp_path):
    home = tmp_path / "home"; (home / ".elan" / "bin").mkdir(parents=True)
    (home / ".elan" / "bin" / "elan").write_text("#!/bin/sh\n"); (home / ".elan" / "bin" / "elan").chmod(0o755)
    clone = tmp_path / "clone"; (clone / "config").mkdir(parents=True)
    assert _run_local_block(clone, home, "setup")["ELAN_HOME"] == ""                    # theirs, in ~/.elan
    on_path = tmp_path / "bin"; on_path.mkdir(); (on_path / "elan").write_text("#!/bin/sh\n"); (on_path / "elan").chmod(0o755)
    assert _run_local_block(clone, tmp_path / "nohome", "start", path=f"{on_path}:/usr/bin:/bin")["ELAN_HOME"] == ""
    (clone / "local" / "elan").mkdir(parents=True)                                      # one setup installed here
    assert _run_local_block(clone, home, "start")["ELAN_HOME"] == f"{clone}/local/elan"


def test_go_keeps_its_telemetry_in_a_self_contained_installation(tmp_path):
    # every go command writes Go's telemetry under the config directory; setup.sh points it into local/ there
    s = (ROOT / "kernel" / "tools" / "setup.sh").read_text()
    fn = re.search(r'^case "\$GOBIN" in\n.*?^esac$', s, re.M | re.S).group(0)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "go").write_text('#!/bin/sh\necho "$XDG_CONFIG_HOME $GOENV"\n'); (tmp_path / "bin" / "go").chmod(0o755)
    def run(gobin):
        return subprocess.run(["bash", "-c", f'ROOT=/c; GOBIN={gobin}\n{fn}\ngo version'], capture_output=True, text=True,
                              env={"HOME": "/h", "PATH": f"{tmp_path}/bin:/usr/bin:/bin"}).stdout.strip()
    assert run("/c/local/go/bin") == "/c/local/config /h/.config/go/env"
    assert run("/h/go/bin") == ""                                   # an installation configured before: Go's defaults


def test_a_first_launch_that_stops_says_how_to_run_it_again_without_installing_again():
    first = (VM / "wsl" / "first-launch").read_text()
    name = configparser.ConfigParser(interpolation=None)
    name.read_string((VM / "wsl" / "wsl-distribution.conf").read_text())
    assert f"wsl -d {name['oobe']['defaultName']}" in first and "need not be installed again" in first
    for stop in re.findall(r"\|\| \{ echo.*?exit 1; \}", first):
        assert "$again" in stop, stop
