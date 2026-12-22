"""The basic install (server/install.py, `./stevinctl setup`, R-96): what a computer lacks said one sentence each, the
configuration a basic install gets and how the loader reads it back, the key kept private, the index files downloaded,
else fetched through gh, else built, and the consent shown before it is asked."""
import json
import os
import shutil
import subprocess
import sys
import stat
import tomllib
from pathlib import Path

import pytest

from server import install
from server.config import load_config, upstreams

ROOT = Path(__file__).resolve().parent.parent
ALL_TOOLS = {"PATH": "/fake"}


def which_all(monkeypatch, missing=()):
    monkeypatch.setattr(install, "_which", lambda tool, env: tool not in missing)
    monkeypatch.setattr(install, "_user_units_work", lambda env: True)
    monkeypatch.setattr(install, "landlock_abi", lambda: 4)
    monkeypatch.setattr(install, "gos", lambda env: [] if "go" in missing else [("/fake/go", (1, 24))], raising=False)


def test_a_computer_with_everything_passes(monkeypatch):
    which_all(monkeypatch)
    assert install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None, free_gb=100, memory_gb=32) == []


def test_another_system_is_refused_in_one_sentence():
    out = install.check(system="Darwin", env=ALL_TOOLS)
    assert len(out) == 1 and "Linux or on Windows under WSL2, not on macOS" in out[0]


def test_each_missing_tool_says_how_to_get_it(monkeypatch):
    which_all(monkeypatch, missing=("uv", "bwrap", "go"))
    ubuntu = {"/etc/os-release": 'NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian'}.get
    out = install.check(system="Linux", env=ALL_TOOLS, read=ubuntu)
    assert [o.split(":")[0] for o in out] == ["no uv", "no go", "no bwrap"]
    assert "astral.sh/uv/install.sh" in out[0] and "sudo apt install golang-go" in out[1] and "sudo apt install bubblewrap" in out[2]


@pytest.mark.parametrize("os_release,line", [
    ('ID=fedora', "sudo dnf install golang"),
    ('ID="rocky"\nID_LIKE="rhel centos fedora"', "sudo dnf install golang"),
    ('ID="openEuler"', "sudo dnf install golang"),
    ('ID=arch', "sudo pacman -S go"),
    ('ID=manjaro\nID_LIKE=arch', "sudo pacman -S go"),
    ('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"', "sudo zypper install go"),
    ('ID=linuxmint\nID_LIKE="ubuntu debian"', "sudo apt install golang-go"),
])
def test_the_command_that_supplies_a_tool_follows_the_distribution(monkeypatch, os_release, line):
    which_all(monkeypatch, missing=("go",))
    out = install.check(system="Linux", env=ALL_TOOLS, read={"/etc/os-release": os_release}.get)
    assert len(out) == 1 and line in out[0]


def test_an_unknown_distribution_is_told_the_package_in_a_plain_sentence(monkeypatch):
    which_all(monkeypatch, missing=("bwrap",))
    for os_release in ("ID=alpine", None):
        out = install.check(system="Linux", env=ALL_TOOLS, read={"/etc/os-release": os_release}.get)
        assert len(out) == 1 and "bubblewrap" in out[0] and "your distribution's package manager" in out[0]
        assert "sudo" not in out[0]


def test_a_kernel_without_landlock_is_said_before_anything_is_downloaded(monkeypatch):
    which_all(monkeypatch)
    files = {"/proc/sys/kernel/osrelease": "5.10.0-28-amd64"}
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: "absent")
    assert len(out) == 1 and "Landlock" in out[0] and "5.19 or later" in out[0] and "5.10.0-28-amd64" in out[0]
    files["/proc/sys/kernel/osrelease"] = "6.6.0-175.0.0.5.oe2609.x86_64"    # new enough, built without it
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: "absent")
    assert len(out) == 1 and "built without it" in out[0] and "newer kernel" not in out[0]
    del files["/proc/sys/kernel/osrelease"]
    files["/sys/kernel/security/lsm"] = "lockdown,capability,yama,apparmor"
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: "disabled")
    assert len(out) == 1 and "not turned on" in out[0] and "lsm=" in out[0] and "lockdown,capability,yama,apparmor" in out[0]
    wsl = {"/proc/version": "Linux version 5.15.90.1-microsoft-standard-WSL2"}.get
    out = install.check(system="Linux", env=ALL_TOOLS, read=wsl, landlock=lambda: "absent")
    assert len(out) == 1 and "wsl --update" in out[0]
    assert install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None, landlock=lambda: 2) == []


def test_a_kernel_with_landlock_abi_1_is_too_old_and_is_told_the_way_to_a_newer_one(monkeypatch):
    # on ABI 1 (Linux before 5.19) landrun's best effort applies no rule once a directory is read-write
    which_all(monkeypatch)
    files = {"/proc/sys/kernel/osrelease": "5.15.0-203-generic",
             "/etc/os-release": 'NAME="Ubuntu"\nVERSION_ID="22.04"\nID=ubuntu\nID_LIKE=debian\n'}
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: 1)
    assert len(out) == 1 and "5.19 or later" in out[0] and "5.15.0-203-generic" in out[0]
    assert "sudo apt install linux-generic-hwe-22.04" in out[0]
    files["/etc/os-release"] = "ID=debian\nVERSION_ID=\"11\"\n"
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: 1)
    assert len(out) == 1 and "newer kernel of your distribution" in out[0] and "hwe" not in out[0]
    wsl = {"/proc/version": "Linux version 5.15.90.1-microsoft-standard-WSL2"}.get
    out = install.check(system="Linux", env=ALL_TOOLS, read=wsl, landlock=lambda: 1)
    assert len(out) == 1 and "wsl --update" in out[0]
    assert install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: 2) == []


def test_setups_landrun_smoke_test_grants_a_directory_read_write_as_the_service_does():
    # without one, the test holds on a kernel where the service's runs have no rules at all
    text = (ROOT / "kernel" / "tools" / "setup.sh").read_text()
    tests = [line for line in text.splitlines() if '"$LANDRUN" --best-effort' in line]
    assert len(tests) == 2 and all("--rw /dev/shm" in line for line in tests)


def test_a_landlock_the_kernel_runs_but_a_filter_refuses_is_said_as_refused_not_missing(monkeypatch):
    # a seccomp filter on landlock_create_ruleset answers ENOSYS, as a kernel without Landlock does; the list of the
    # kernel's security modules tells them apart
    which_all(monkeypatch)
    files = {"/proc/sys/kernel/osrelease": "7.0.0-44-generic", "/sys/kernel/security/lsm": "lockdown,capability,landlock,yama,apparmor"}
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: "absent")
    assert len(out) == 1 and "refused" in out[0] and "landlock_create_ruleset" in out[0] and "built without it" not in out[0]


def test_user_namespaces_off_by_their_maximum_are_said_with_its_sysctl(monkeypatch):
    # Fedora and RHEL turn them off with user.max_user_namespaces=0; neither Debian's nor AppArmor's sysctl is there
    which_all(monkeypatch)
    out = install.check(system="Linux", env=ALL_TOOLS, read={"/proc/sys/user/max_user_namespaces": "0"}.get)
    assert len(out) == 1 and "user.max_user_namespaces" in out[0] and "sudo sysctl -w" in out[0]
    assert install.check(system="Linux", env=ALL_TOOLS, read={"/proc/sys/user/max_user_namespaces": "63421"}.get) == []

def test_a_go_too_old_for_landrun_is_said_with_the_newer_package_and_one_beside_it_is_used(monkeypatch):
    # Ubuntu 22.04: golang-go is Go 1.18, which cannot read landrun's go.mod nor fetch a newer Go (GOTOOLCHAIN, 1.21)
    which_all(monkeypatch)
    ubuntu = {"/etc/os-release": "ID=ubuntu\nID_LIKE=debian"}.get
    old = [("/usr/bin/go", (1, 18))]
    out = install.check(system="Linux", env=ALL_TOOLS, read=ubuntu, go=lambda: old)
    assert len(out) == 1 and "go is 1.18" in out[0] and "1.21 or later" in out[0] and "golang-1.24-go" in out[0]
    out = install.check(system="Linux", env=ALL_TOOLS, read={"/etc/os-release": "ID=fedora"}.get, go=lambda: old)
    assert len(out) == 1 and "go.dev/dl" in out[0] and "apt" not in out[0]
    # golang-1.24-go installed beside it: nothing to say, and setup builds landrun with that one
    beside = old + [("/usr/lib/go-1.24/bin/go", (1, 24)), ("/usr/lib/go-1.22/bin/go", (1, 22))]
    assert install.check(system="Linux", env=ALL_TOOLS, read=ubuntu, go=lambda: beside) == []
    assert install.go_bin(beside) == "/usr/lib/go-1.24/bin"
    # a new enough Go on PATH is the one used; with no go on PATH, one beside counts as having Go
    assert install.go_bin([("/usr/local/go/bin/go", (1, 25))] + beside[1:]) == "/usr/local/go/bin"
    which_all(monkeypatch, missing=("go",))
    assert install.check(system="Linux", env=ALL_TOOLS, read=ubuntu, go=lambda: beside[1:]) == []
    assert install.check(system="Linux", env=ALL_TOOLS, read=ubuntu, go=lambda: [])[0].startswith("no go: sudo apt install golang-go")


@pytest.mark.skipif(shutil.which("go") is None, reason="no go on this computer")
def test_reading_the_gos_version_leaves_nothing_in_the_home(tmp_path, monkeypatch):
    # every go command writes Go's telemetry under the user's config directory; setup keeps all it makes in the clone
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert install._go_version(shutil.which("go"))
    assert list(tmp_path.rglob("*")) == []


def test_the_go_found_on_this_computer_reads_its_version():
    for g, v in install.gos({"PATH": os.environ.get("PATH", "")}):
        assert v is None or (isinstance(v, tuple) and v[0] >= 1), (g, v)


def test_the_landlock_probe_answers_on_this_computer():
    got = install.landlock_abi()
    assert (isinstance(got, int) and got >= 1) or got in ("absent", "disabled")


def test_the_setup_check_runs_before_any_download_and_needs_no_python_of_its_own():
    text = (ROOT / "stevinctl").read_text()
    setup = text[text.index('step "1/8'):]
    assert setup.index("server.install check") < setup.index("uv sync") < setup.index("kernel/tools/mathlib.sh")
    # the Python check is before the first python3 that reads the configuration, and gets one through uv
    assert text.index("uv python install") < text.index("cfgval()")


def test_user_namespaces_off_or_held_by_apparmor_are_said_with_their_sysctl(monkeypatch):
    which_all(monkeypatch)
    files = {"/proc/sys/kernel/unprivileged_userns_clone": "0", "/proc/sys/kernel/apparmor_restrict_unprivileged_userns": "1"}
    out = install.check(system="Linux", env=ALL_TOOLS, read=files.get, userns_ok=lambda: False)
    assert len(out) == 2 and "unprivileged_userns_clone=1" in out[0] and "apparmor_restrict_unprivileged_userns=0" in out[1]
    # AppArmor's restriction with namespaces that work anyway (a profile for each): nothing to say
    assert install.check(system="Linux", env=ALL_TOOLS, read={"/proc/sys/kernel/apparmor_restrict_unprivileged_userns": "1"}.get,
                         userns_ok=lambda: True) == []


def test_the_user_namespace_check_tries_unshare_too_which_ubuntus_profile_for_bwrap_does_not_cover(monkeypatch):
    # Ubuntu 26.04: bwrap makes its namespace under AppArmor's restriction, `unshare --map-root-user` does not
    which_all(monkeypatch)
    ran = []
    def fake(cmd, **kw):
        ran.append(cmd[0])
        return subprocess.CompletedProcess(cmd, 0 if cmd[0] == "bwrap" else 1)
    monkeypatch.setattr(install.subprocess, "run", fake)
    assert install._userns_work(ALL_TOOLS) is False and ran == ["bwrap", "unshare"]


def test_too_little_disk_or_memory_is_said(monkeypatch):
    which_all(monkeypatch)
    out = install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None, free_gb=10, memory_gb=4)
    assert "10 GB free" in out[0] and "--mathlib DIR" in out[0] and "4.0 GiB of memory" in out[1]


def test_a_vm_or_computer_of_8_gb_passes_though_the_kernel_counts_less(monkeypatch):
    which_all(monkeypatch)
    wsl_8gb = 8132832 / 2**20                       # MemTotal in a WSL VM given memory=8GB: 7.76 GiB
    assert install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None, free_gb=100, memory_gb=wsl_8gb,
                         userns_ok=lambda: True, user_units_ok=lambda: True, landlock=lambda: 4) == []
    out = install.check(system="Linux", env=ALL_TOOLS, read={"/proc/version": "Linux 6.6 microsoft-standard-WSL2"}.get,
                        free_gb=100, memory_gb=5.8, userns_ok=lambda: True, user_units_ok=lambda: True, landlock=lambda: 4)
    assert len(out) == 1 and "5.8 GiB" in out[0] and "memory=8GB" in out[0] and ".wslconfig" in out[0]


def a_clone(tmp_path, *, local: bool) -> Path:
    """A clone's files that the paths depend on: the toolchain, the Mathlib lakefile and manifest kept for it."""
    root = tmp_path / "clone"
    (root / "kernel" / "lean").mkdir(parents=True)
    shutil.copy(ROOT / "kernel" / "lean" / "lean-toolchain", root / "kernel" / "lean")
    shutil.copytree(ROOT / "hosted", root / "hosted", ignore=lambda d, names: [n for n in names if not n.startswith("mathlib-")])
    if local:
        (root / "local").mkdir()
    return root


def test_mathlib_goes_where_the_config_names_an_existing_project_else_under_the_home(tmp_path):
    root = a_clone(tmp_path, local=False)
    proj = tmp_path / "ml"
    proj.mkdir()
    tag = install.toolchain_tag(root)
    assert install.mathlib_dir({"kernel": {"mathlib_project": str(proj)}}, home=tmp_path, root=root).name == f"mathlib-{tag}"
    (proj / "lake-manifest.json").write_text("{}")
    assert install.mathlib_dir({"kernel": {"mathlib_project": str(proj)}}, home=tmp_path, root=root) == proj
    assert install.mathlib_dir({}, home=tmp_path, root=root) == tmp_path / ".local" / "share" / "stevin" / f"mathlib-{tag}"


def test_a_self_contained_installation_keeps_mathlib_the_key_and_landrun_in_its_folder(tmp_path):
    root = a_clone(tmp_path, local=True)
    tag = install.toolchain_tag(root)
    assert install.mathlib_dir({}, home=tmp_path, root=root) == root / "local" / f"mathlib-{tag}"
    proj = tmp_path / "ml"; proj.mkdir(); (proj / "lake-manifest.json").write_text("{}")
    assert install.mathlib_dir({"kernel": {"mathlib_project": str(proj)}}, home=tmp_path, root=root) == proj   # a configured one wins
    assert install.key_path("openrouter", root) == str(root / "local" / "keys" / "openrouter_ai")
    assert install.key_path("openai", a_clone(tmp_path / "b", local=False)) == "~/.apikeys/openai"
    cfg = tomllib.loads(install.basic_config("openrouter", root / "local" / f"mathlib-{tag}", root=root))
    landrun = str(root / "local" / "go" / "bin" / "landrun")
    assert cfg["upstream"]["openrouter"]["api_key_file"] == str(root / "local" / "keys" / "openrouter_ai")
    assert cfg["kernel"]["landrun"] == landrun and cfg["sandbox"]["landrun"] == landrun
    other = tomllib.loads(install.basic_config("openrouter", Path("/data/ml"), root=a_clone(tmp_path / "c", local=False)))
    assert "landrun" not in other["kernel"] and "sandbox" not in other                # the committed ~/go/bin/landrun


def a_project(d: Path, toolchain: str, rev: str | None, input_rev: str, *, built: bool) -> Path:
    d.mkdir(parents=True)
    (d / "lean-toolchain").write_text(toolchain + "\n")
    (d / "lakefile.toml").write_text('name = "theirs"\n')
    (d / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "mathlib", "rev": rev, "inputRev": input_rev}]}))
    if built:
        olean = d / ".lake" / "packages" / "mathlib" / ".lake" / "build" / "lib" / "lean" / "Mathlib.olean"
        olean.parent.mkdir(parents=True); olean.write_text("")
    return d


def test_a_mathlib_setup_made_is_built_only_once_lake_build_passed_so_a_stopped_download_goes_on(tmp_path):
    """The cache unpacks Mathlib's files in the order they arrive: its root module may be among the first, so a download
    stopped half-way would have passed for a built Mathlib, and step 4 was skipped at the next run."""
    import subprocess
    tag = install.toolchain_tag(ROOT)
    tc = (ROOT / "kernel" / "lean" / "lean-toolchain").read_text().strip()

    def step4(d):
        r = subprocess.run(["bash", str(ROOT / "kernel" / "tools" / "mathlib.sh"), str(d), "--dry-run"],
                           capture_output=True, text=True, timeout=30)
        return r.stdout
    ours = a_project(tmp_path / "ours", tc, None, tag, built=True)                       # the root module came first
    (ours / ".stevin-mathlib").write_text("made by Stevin's kernel/tools/mathlib.sh\n")
    assert "Mathlib built" not in step4(ours) and "would install" in step4(ours)
    (ours / ".stevin-mathlib-built").write_text("v0.0.0\n")                              # another toolchain's
    assert "would install" in step4(ours)
    (ours / ".stevin-mathlib-built").write_text(tag + "\n")                              # lake build passed here
    assert "Mathlib built" in step4(ours)
    theirs = a_project(tmp_path / "theirs", tc, None, tag, built=True)                   # --mathlib: as before
    assert "Mathlib built" in step4(theirs)
    text = (ROOT / "kernel" / "tools" / "mathlib.sh").read_text()
    assert text.index('rm -f "$DONE"') < text.index("  lake exe cache get &&") < text.index('echo "$TAG" > "$DONE"')
    assert text.index("lake build Mathlib\n") < text.index('echo "$TAG" > "$DONE"')


def test_setup_uses_a_mathlib_it_did_not_make_only_at_the_kernels_version_and_never_writes_into_it(tmp_path):
    root = a_clone(tmp_path, local=True)
    want = (root / "kernel" / "lean" / "lean-toolchain").read_text().strip()
    tag = install.toolchain_tag(root)
    pinned = json.loads((root / "hosted" / f"mathlib-manifest-{tag}.json").read_text())
    rev = next(p["rev"] for p in pinned["packages"] if p["name"] == "mathlib")
    # setup's to write into: missing, empty, marked, or holding its own lakefile from before the marker
    assert install.mathlib_problem(tmp_path / "none", root) is None
    (tmp_path / "empty").mkdir()
    assert install.mathlib_problem(tmp_path / "empty", root) is None
    marked = a_project(tmp_path / "marked", "other", None, "master", built=False); (marked / ".stevin-mathlib").write_text("")
    assert install.mathlib_problem(marked, root) is None
    older = a_project(tmp_path / "older", "other", None, "master", built=False)
    (older / "lakefile.toml").write_text(install._our_lakefile(root) + "\n")
    assert install.mathlib_problem(older, root) is None
    # someone's own: used when built at the kernel's toolchain and Mathlib revision, else said, with what it holds
    assert install.mathlib_problem(a_project(tmp_path / "same", want, rev, tag, built=True), root) is None
    wrong = install.mathlib_problem(a_project(tmp_path / "wrong", "leanprover/lean4:v4.20.0", "abc", "master", built=True), root)
    assert wrong and "setup did not make (v4.20.0 with Mathlib master)" in wrong and f"Mathlib {tag} built for {want}" in wrong
    unbuilt = install.mathlib_problem(a_project(tmp_path / "unbuilt", want, rev, tag, built=False), root)
    assert unbuilt and "not built" in unbuilt
    assert install.mathlib_problem(a_project(tmp_path / "other-rev", want, "0" * 40, tag, built=True), root)


@pytest.mark.skipif(not shutil.which("bash"), reason="no bash")
def test_mathlib_sh_leaves_a_project_it_did_not_make_as_it_is(tmp_path):
    theirs = a_project(tmp_path / "theirs", "leanprover/lean4:v4.20.0", "abc", "master", built=False)
    before = {p.name: p.read_text() for p in theirs.iterdir() if p.is_file()}
    r = subprocess.run(["bash", str(ROOT / "kernel" / "tools" / "mathlib.sh"), str(theirs)], capture_output=True, text=True,
                       timeout=30, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 1 and "setup did not make it: left as it is" in r.stdout
    assert {p.name: p.read_text() for p in theirs.iterdir() if p.is_file()} == before and not (theirs / ".stevin-mathlib").exists()


def a_root(tmp_path, local: str | None) -> Path:
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config" / "endpoints.toml", tmp_path / "config" / "endpoints.toml")
    if local is not None:
        (tmp_path / "config" / "endpoints.local.toml").write_text(local)
    return tmp_path


@pytest.mark.parametrize("name", ["openrouter", "openai", "anthropic"])
def test_a_basic_install_s_configuration_as_the_loader_reads_it(tmp_path, name):
    cfg = load_config(a_root(tmp_path, install.basic_config(name, Path("/data/ml"))))
    assert cfg["proxy"]["upstream"] == name and cfg["kernel"]["mathlib_project"] == "/data/ml"
    ups = upstreams(cfg)
    assert ups["default"] == name and ups["upstreams"][name]["kind"] == install.UPSTREAMS[name]["kind"]
    assert ups["upstreams"][name]["key_file"].endswith("openrouter_ai" if name == "openrouter" else name)
    # no Loogle and no zbMATH mirror: the public LeanSearch through the gateway, zbMATH's API through it too
    assert cfg["search"]["loogle"]["url"] == "" and cfg["search"]["zbmath"]["url"] == ""
    ls = cfg["search"]["leansearch"]
    assert ls["url"] == "https://leansearch.net" and ls["via"] == "egress" and ls["controlled"] is False


def test_a_model_service_setup_does_not_offer_is_refused():
    with pytest.raises(ValueError, match="no model service 'mystery'"):
        install.basic_config("mystery", Path("/x"))


def test_an_existing_configuration_is_kept_unless_forced(tmp_path):
    path = tmp_path / "endpoints.local.toml"
    path.write_text("# mine\n")
    assert "kept as it is" in install.write_config("openrouter", Path("/m"), path=path)
    assert path.read_text() == "# mine\n"
    install.write_config("openai", Path("/m"), path=path, force=True)
    assert tomllib.loads(path.read_text())["proxy"]["upstream"] == "openai"


def test_the_key_is_copied_readable_by_this_account_alone(tmp_path):
    src = tmp_path / "pasted"
    src.write_text("sk-test-not-a-key\n")
    os.chmod(src, 0o644)
    dest = tmp_path / "apikeys" / "openai"
    install.install_key(str(src), str(dest))
    assert dest.read_text() == "sk-test-not-a-key\n" and stat.S_IMODE(dest.stat().st_mode) == 0o600
    src.write_text("")
    with pytest.raises(ValueError, match="empty"):
        install.install_key(str(src), str(tmp_path / "other"))


def test_the_committed_index_list_names_a_place_and_a_build_for_each_file_and_this_repositorys_releases():
    spec = tomllib.loads((ROOT / "config" / "indexes.toml").read_text())
    assert spec.get("repo") == "ThinkFlowLab/stevin"
    plan = install.index_plan(spec)
    assert [f["name"] for f in plan] == ["constants.jsonl.gz", "names.sqlite", "mathlib.sqlite"]
    assert all(f["build"] and str(f["dest"]).startswith(str(ROOT)) for f in plan)
    released = install.index_plan({**spec, "repo": "o/r", "tag": "2026.12-rc1"})
    assert released[0]["url"] == "https://github.com/o/r/releases/download/2026.12-rc1/constants.jsonl.gz"
    assert released[2]["url"] is None                     # the Mathlib index is always built here


def test_an_index_is_kept_downloaded_through_gh_or_built_in_that_order(tmp_path, monkeypatch):
    spec = tmp_path / "indexes.toml"
    spec.write_text('repo = "o/r"\ntag = "t"\n'
                    '[files."a"]\ndest = "x/a"\nsha256 = ""\nbuild = "b-a"\n'
                    '[files."b"]\ndest = "x/b"\nsha256 = ""\nbuild = "b-b"\n'
                    '[files."c"]\ndest = "x/c"\nbuild = "b-c"\nrelease = false\n')
    monkeypatch.setattr(install, "INDEXES", spec)
    monkeypatch.setattr(install, "ROOT", tmp_path)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "a").write_text("there")                               # a: in place
    asked = []
    monkeypatch.setattr(install, "_download", lambda url, dest, want, **kw: asked.append(("url", url)) or "HTTP Error 404")
    monkeypatch.setattr(install, "_gh_download", lambda repo, tag, name, dest, want: asked.append(("gh", name)) or "not signed in")
    built = []

    def build(f):
        built.append(f["build"])
        Path(f["dest"]).write_text("built")
        return 0
    lines = []
    assert install.indexes(log=lines.append, build=build) == 0
    assert asked == [("url", "https://github.com/o/r/releases/download/t/b"), ("gh", "b")] and built == ["b-b", "b-c"]
    assert lines[0] == "a: in place" and "always built here" in lines[-2] and lines[-1].startswith("c: built in ")


def test_a_download_whose_sha256_differs_is_not_kept(tmp_path, monkeypatch):
    src = tmp_path / "src.bin"
    src.write_bytes(b"what came")
    dest = tmp_path / "out" / "f.bin"
    why = install._download(src.as_uri(), dest, "0" * 64)
    assert "not the 000000000000" in why and not dest.exists()
    assert install._download(src.as_uri(), dest, install.sha256(src)) is None and dest.read_bytes() == b"what came"


def test_a_download_that_fails_says_its_url(tmp_path):
    url = (tmp_path / "missing.bin").as_uri()
    why = install._download(url, tmp_path / "out" / "f.bin", "")
    assert why.startswith(url + ": ") and "Error" in why


def test_a_progress_bar_says_the_time_left_at_this_computer_s_own_rate_and_a_pipe_gets_a_line_per_tenth():
    import io
    t = [0.0]
    out = io.StringIO()
    bar = install.Progress("constants.jsonl.gz: building", 1000, "written", out=out, tty=False, now=lambda: t[0])
    bar.update(0)                                       # loading: nothing written yet, nothing said
    t[0] = 300.0
    bar.update(10)                                      # the first items: the clock of the rate starts here
    for n in range(100, 1001, 50):
        t[0] = 300.0 + (n - 10) * 0.6                   # 0.6 s an item from then on
        bar.update(n)
    lines = out.getvalue().splitlines()
    assert len(lines) == 11 and "  1 % · 10 of 1 000 written" in lines[0] and "left" not in lines[0]
    assert "100 % · 1 000 of 1 000 written" in lines[-1]
    assert "about 9 min left" in lines[1]               # 900 to go at 0.6 s, the loading not counted


def test_on_a_terminal_the_bar_is_redrawn_in_place_and_the_build_s_own_lines_go_above_it():
    import io
    out = io.StringIO()
    bar = install.Progress("x: building", 4, "written", out=out, tty=True, now=lambda: 0.0)
    bar.update(1)
    bar.note("constants: 1 Lean side by side")
    bar.update(4)
    bar.end()
    v = out.getvalue()
    assert v.startswith("\r\033[Kx: building") and "\r\033[Kconstants: 1 Lean side by side\n" in v and v.endswith("\n")
    assert "100 % · 4 of 4 written" in v


def test_a_download_shows_its_progress_against_its_size(tmp_path, capsys):
    src = tmp_path / "src.bin"
    src.write_bytes(b"x" * 3_000_000)
    assert install._download(src.as_uri(), tmp_path / "out" / "f.bin", "", label="names.sqlite: its source") is None
    said = capsys.readouterr().out
    assert "names.sqlite: its source: downloading" in said and "100 % · 3 MB of 3 MB" in said


def test_a_build_with_progress_counts_the_lines_its_files_have_and_passes_its_own_lines_on(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(install, "ROOT", tmp_path)
    f = {"name": "c", "build": "mkdir -p .run/c && echo 'c: 1 Lean side by side' && for i in 1 2 3; do echo {} >> .run/c/p-0.jsonl; "
                               "sleep 0.2; done", "progress": ".run/c/p-*.jsonl", "count": 3}
    assert install._build(f, poll=0.05) == 0
    said = capsys.readouterr().out.splitlines()
    assert "c: 1 Lean side by side" in said
    assert said.index("c: 1 Lean side by side") < max(i for i, s in enumerate(said) if "c: building" in s)
    assert any("100 % · 3 of 3 written" in s for s in said)


def test_a_build_says_how_long_it_takes_before_it_starts_and_its_source_comes_first(tmp_path, monkeypatch):
    spec = tmp_path / "indexes.toml"
    spec.write_text('[files."n"]\ndest = "x/n"\nbuild = "b-n"\nrelease = false\ntakes = "about a minute"\n'
                    'source = { url = "https://example.org/src.json", dest = "x/src.json" }\n')
    monkeypatch.setattr(install, "INDEXES", spec)
    monkeypatch.setattr(install, "ROOT", tmp_path)
    events = []

    def fetch(url, dest, want, **kw):
        events.append(("source", url))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text("{}")
    monkeypatch.setattr(install, "_download", fetch)

    def build(f):
        events.append(("build", f["build"]))
        Path(f["dest"]).write_text("built")
        return 0
    assert install.indexes(log=lambda line: events.append(("said", line)), build=build) == 0
    assert [e[0] for e in events] == ["said", "source", "build", "said"] and events[-1][1].startswith("n: built in ")
    assert events[0][1].endswith("(b-n). It takes about a minute.")


def test_a_source_that_cannot_be_downloaded_is_said_and_nothing_is_built(tmp_path, monkeypatch):
    spec = tmp_path / "indexes.toml"
    spec.write_text('[files."n"]\ndest = "x/n"\nbuild = "b-n"\nrelease = false\n'
                    'source = { url = "https://example.org/src.json", dest = "x/src.json" }\n')
    monkeypatch.setattr(install, "INDEXES", spec)
    monkeypatch.setattr(install, "ROOT", tmp_path)
    monkeypatch.setattr(install, "_download", lambda url, dest, want, **kw: f"{url}: HTTPError: HTTP Error 403: Forbidden")
    said, built = [], []
    assert install.indexes(log=said.append, build=built.append) == 1
    assert not built and "its source could not be downloaded (https://example.org/src.json: HTTPError: HTTP Error 403" in said[-1]


def test_the_diagnosis_says_the_computer_and_keeps_a_proxy_s_credentials_out():
    """And no host is checked from a list: which one a network refused is in the failing download's own line."""
    files = {"/etc/os-release": 'PRETTY_NAME="Ubuntu 24.04.5 LTS"', "/proc/version": "Linux 6.6.87.2-microsoft-standard-WSL2",
             "/proc/cpuinfo": "model name\t: Some CPU 9000", "/proc/meminfo": "MemTotal: 16777216 kB\nMemAvailable: 8388608 kB",
             "/proc/sys/kernel/apparmor_restrict_unprivileged_userns": "1"}
    env = {"HTTPS_PROXY": "http://alice:s3cret@proxy.example.org:3128", "LANG": "C.UTF-8"}
    lines = install.diagnose(read=files.get, env=env, run=lambda cmd: f"{cmd[0]} 1.0")
    text = "\n".join(lines)
    assert "Ubuntu 24.04.5 LTS" in text and "WSL2" in text and "Some CPU 9000" in text and "16.0 GB" in text
    assert "apparmor userns:      1" in text and "C.UTF-8" in text
    assert "https_proxy=http://proxy.example.org:3128" in text and "alice" not in text and "s3cret" not in text
    assert not any(line.startswith("reaches") for line in lines)          # no list of hosts guessed beforehand


def test_setup_keeps_a_log_with_the_computer_each_step_s_time_and_where_it_stopped_and_never_the_key(tmp_path):
    """Setup in a copy of the clone, with stand-ins for step 1's check, for uv and for the Mathlib step, which stops it at
    step 4."""
    import shutil
    import subprocess
    home = tmp_path / "home"
    clone = home / "stevin"
    for part in ("server", "config", "kernel/tools", "scripts"):
        shutil.copytree(ROOT / part, clone / part, ignore=shutil.ignore_patterns("__pycache__", "*.local.toml", "consent.toml"))
    for f in ("stevinctl", "pyproject.toml", "kernel/lean/lean-toolchain"):
        (clone / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, clone / f)
    subprocess.run(["git", "init", "-q", str(clone)], check=True)   # a clone: setup adopts no download, so never fetches
    inst = clone / "server" / "install.py"                     # step 1 passes on any machine: this test is the log's
    inst.write_text(inst.read_text().replace('if __name__ == "__main__":', 'def check(**kw):\n    return []\n\n\nif __name__ == "__main__":'))
    (clone / "kernel" / "tools" / "mathlib.sh").write_text("echo 'mathlib: no network here'; exit 1\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "uv").write_text("#!/bin/sh\necho \"uv: $*\"\n")
    (fake / "uv").chmod(0o755)
    key = tmp_path / "key"
    key.write_text("sk-or-v1-not-a-real-key-0123456789\n")
    r = subprocess.run(["bash", str(clone / "stevinctl"), "setup", "--model-service", "openrouter", "--key-file", str(key),
                        "--no-start"], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                       env={"PATH": f"{fake}:/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8"})
    assert r.returncode == 1, r.stdout + r.stderr
    logs = sorted((clone / "logs").glob("setup-*.log"))
    assert len(logs) == 1 and not list((clone / "logs").glob("*.raw"))
    log = logs[0].read_text()
    assert "The setup log: ~/stevin/logs/setup-" in r.stdout
    assert "processor:" in log and "setup arguments:" in log
    assert "== setup: 1/8 done in " in log and "== setup: 3/8 done in " in log
    assert "model service: openrouter" in log and "uv: sync" in log and "mathlib: no network here" in log
    summary = log[log.index("== setup: summary"):]
    assert "  1/8 " in summary and "  4/8 " in summary and "total" in summary and "ended: stopped at step 4/8 (exit 1)" in summary
    assert "not-a-real-key" not in log and str(home) not in log and "~/stevin" in log


def _setup_functions(name: str) -> str:
    text = (ROOT / "stevinctl").read_text()
    i = text.index(f"      {name}() {{")
    j = text.index("\n      }\n", i) + 8 if text[i:].split("\n", 1)[0].endswith("{") else text.index("; }\n", i) + 4
    return text[i:j]


def _in_a_terminal(script) -> str:
    """What `bash <script>` prints in a terminal of its own (`script`, util-linux), its stdin held open until it ends.
    At the end of its stdin `script` sends the terminal's end-of-file character in, which is NUL where the tests have no
    terminal (CI), and a `script` inside (setup's `logged`) passes it to its step, whose terminal echoes it as `^@`
    before or after the step's first line, as the machine's load decides; a person's terminal sends nothing."""
    import threading
    p = subprocess.Popen(["script", "-qec", f"bash {script}", "/dev/null"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    timer = threading.Timer(60, p.kill)
    timer.start()
    try:
        out = p.stdout.read()
        p.wait()
    finally:
        timer.cancel()
        p.stdin.close()
        p.stdout.close()
    return out


def test_at_a_terminal_a_logged_step_has_one_of_its_own_and_the_log_keeps_each_redrawn_line_s_last_state(tmp_path):
    """uv, elan and lake draw their progress only on a terminal: behind the log's pipe they would draw none."""
    import shutil
    import subprocess
    if not shutil.which("script"):
        pytest.skip("no script (util-linux) on this machine")
    raw = tmp_path / "setup.raw"
    body = (_setup_functions("logged") + "\n" + _setup_functions("log_clean") + "\n"
            f'export STEVIN_SETUP_LOG={raw} STEVIN_SETUP_TTY=/dev/tty HOME=/home/someone\n'
            "logged sh -c '[ -t 1 ] && echo on a terminal; printf \"get 10%%\\rget 50%%\\rget 100%%\\n\\033[32mdone\\033[0m in /home/someone/x\\n\"; exit 3'\n"
            'echo "rc $?"\nlog_clean < "$STEVIN_SETUP_LOG"\n')
    script = tmp_path / "t.sh"
    script.write_text(body)
    out = _in_a_terminal(script).replace("\r\n", "\n")
    assert "rc 3" in out                                   # the step's own exit code
    log = out[out.index("rc 3") + 5:].splitlines()
    assert log == ["on a terminal", "get 100%", "done in ~/x"], log


def test_a_step_cut_off_leaves_the_terminal_as_setup_found_it_and_the_cursor_shown(tmp_path):
    """A tool drawing its progress hides the cursor, and cut off it never shows it again: the person had to type `reset`
    to see the cursor. (script puts the terminal's settings back itself when its step ends; setup puts them back too,
    for a script that is killed.)"""
    import shutil
    import subprocess
    if not shutil.which("script"):
        pytest.skip("no script (util-linux) on this machine")
    text = (ROOT / "stevinctl").read_text()
    saved = next(line for line in text.splitlines() if line.strip().startswith('setup_stty="$('))
    body = (f"export STEVIN_SETUP_LOG={tmp_path / 'raw'} STEVIN_SETUP_TTY=$(readlink /proc/$$/fd/1)\n" + saved + "\n"
            + _setup_functions("tty_restore") + "\n" + _setup_functions("logged") + "\n"
            "before=$(stty -g)\n"
            "logged sh -c 'stty raw -echo; printf \"\\033[?25l\"; kill -INT $$'\n"
            'echo "rc $?"\n[ "$(stty -g)" = "$before" ] && echo "terminal as before" || echo "terminal changed"\n')
    (tmp_path / "t.sh").write_text(body)
    out = _in_a_terminal(tmp_path / "t.sh")
    assert "terminal as before" in out, out
    assert out.rindex("\033[?25h") > out.index("\033[?25l")          # the cursor shown again after the step hid it


def _paste_into_key_prompt(tmp_path, path, key):
    """The key prompt run in a terminal of its own and a key pasted into it a character at a time with no pause, as a
    terminal may deliver a paste, then a Backspace and Enter: what the screen got, and the key the prompt read."""
    import os
    import pty
    import time
    (tmp_path / "t.sh").write_text(_setup_functions("read_secret") + '\nread_secret key "Key:"\necho "got <$key>"\n')
    pid, fd = pty.fork()
    if pid == 0:
        os.execve("/bin/bash", ["bash", str(tmp_path / "t.sh")], {"PATH": path, "TERM": "xterm"})
    out = b""
    end = time.time() + 10
    while b"Key:" not in out and time.time() < end:
        out += os.read(fd, 4096)
    time.sleep(0.3)
    for ch in key:
        os.write(fd, ch.encode())
    os.write(fd, b"\x7f\r")
    while time.time() < end:
        try:
            d = os.read(fd, 4096)
        except OSError:
            break
        if not d:
            break
        out += d
    os.waitpid(pid, 0)
    text = out.decode(errors="replace")
    return text[:text.index("got <")], text[text.index("got <") + 5:text.index(">", text.index("got <"))]


KEY = "sk-or-v1-" + "abcdefXYZ0123456789" * 5


def test_the_key_prompt_shows_a_mark_per_character_and_none_of_a_paste_that_comes_in_pieces(tmp_path):
    """bash's read -s turns echo off only while it waits for one character, so a paste arriving while it printed a mark
    showed those characters; systemd's prompt keeps echo off for the whole of it."""
    import shutil
    if not shutil.which("systemd-ask-password"):
        pytest.skip("no systemd-ask-password on this machine")
    shown, got = _paste_into_key_prompt(tmp_path, os.environ["PATH"], KEY)
    assert got == KEY[:-1]                                                    # the Backspace took the last one back
    assert not any(KEY[i:i + 3] in shown for i in range(len(KEY) - 2)), shown  # nothing of the key itself
    assert shown.count("\u2022") + shown.count("*") >= len(KEY) - 1, shown   # a mark per character


def test_the_key_prompt_without_systemd_is_hidden_and_shows_none_of_a_paste(tmp_path):
    shown, got = _paste_into_key_prompt(tmp_path, "/nonexistent", KEY)
    assert got == KEY[:-1], repr(got)                                         # the terminal took the Backspace
    assert not any(KEY[i:i + 3] in shown for i in range(len(KEY) - 2)), shown


def test_the_consent_preview_shows_each_component_and_where_it_goes_and_writes_nothing(tmp_path, monkeypatch, capsys):
    from server import consent
    monkeypatch.setattr(consent, "consent_path", lambda: tmp_path / "consent.toml")
    assert consent.main(["preview", "2"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n  on ") == 5 and out.count("\n  off ") == 4 and "outside:" in out
    assert not (tmp_path / "consent.toml").exists()


def test_a_release_is_stamped_into_the_index_list_with_its_comments_kept():
    text = (ROOT / "config" / "indexes.toml").read_text()
    out = install.stamp_release(text, "ThinkFlowLab/stevin", "2026.12-rc1", {"constants.jsonl.gz": "a" * 64, "names.sqlite": "b" * 64})
    spec = tomllib.loads(out)
    assert spec["repo"] == "ThinkFlowLab/stevin" and spec["tag"] == "2026.12-rc1"
    assert spec["files"]["constants.jsonl.gz"]["sha256"] == "a" * 64 and spec["files"]["names.sqlite"]["sha256"] == "b" * 64
    assert "release = false" in out and out.count("\n#") == text.count("\n#")


def test_a_user_manager_out_of_reach_is_said_with_lingering(monkeypatch):
    which_all(monkeypatch)
    out = install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None, user_units_ok=lambda: False,
                        user_bus=lambda: "no manager")
    assert len(out) == 1 and "loginctl enable-linger" in out[0]


def test_a_user_manager_without_its_bus_is_said_with_the_package_that_gives_it(monkeypatch):
    # Debian's cloud image: the user manager runs (lingering) but dbus-user-session is not installed
    which_all(monkeypatch)
    debian = {"/etc/os-release": 'ID=debian\nVERSION_ID="13"'}.get
    out = install.check(system="Linux", env=ALL_TOOLS, read=debian, user_units_ok=lambda: False, user_bus=lambda: "no bus")
    assert len(out) == 1 and "sudo apt install dbus-user-session" in out[0] and "systemctl --user start dbus.socket" in out[0]
    assert "linger" not in out[0]


def test_the_user_bus_is_told_apart_from_a_missing_user_manager(tmp_path):
    assert install._user_bus({"XDG_RUNTIME_DIR": str(tmp_path)}) == "no manager"
    (tmp_path / "systemd").mkdir()
    assert install._user_bus({"XDG_RUNTIME_DIR": str(tmp_path)}) == "no bus"
    (tmp_path / "bus").touch()                                  # a file nothing listens on
    assert install._user_bus({"XDG_RUNTIME_DIR": str(tmp_path)}) == "no bus"
    (tmp_path / "bus").unlink()
    import socket
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(str(tmp_path / "bus")); s.listen()
        assert install._user_bus({"XDG_RUNTIME_DIR": str(tmp_path)}) == "ok"


def test_systemd_off_under_wsl_is_said_with_wsl_conf(monkeypatch):
    which_all(monkeypatch)
    wsl = {"/proc/version": "Linux version 6.6.36.6-microsoft-standard-WSL2"}.get
    out = install.check(system="Linux", env=ALL_TOOLS, read=wsl, user_units_ok=lambda: False)
    assert len(out) == 1 and "systemd=true" in out[0] and "/etc/wsl.conf" in out[0] and "linger" not in out[0]


def test_no_systemd_at_all_is_said(monkeypatch):
    which_all(monkeypatch, missing=("systemd-run",))
    out = install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None)
    assert len(out) == 1 and "no systemd-run" in out[0]


def test_a_prefetch_asks_only_for_the_tools_and_the_disk_of_the_build(monkeypatch):
    # the computer that prefetches may build an image for another: its kernel, systemd and memory are not asked
    which_all(monkeypatch, missing=("bwrap", "systemd-run"))
    files = {"/proc/sys/kernel/unprivileged_userns_clone": "0"}
    assert install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: "absent", memory_gb=2,
                         free_gb=100, prefetch=True) == []
    which_all(monkeypatch, missing=("go",))
    out = install.check(system="Linux", env=ALL_TOOLS, read=lambda p: None, free_gb=10, prefetch=True)
    assert [o.split(":")[0] for o in out] == ["no go", "10 GB free where Mathlib goes, 25 GB needed"]
    # the same computer without --prefetch is asked everything
    which_all(monkeypatch, missing=("bwrap", "systemd-run"))
    assert len(install.check(system="Linux", env=ALL_TOOLS, read=files.get, landlock=lambda: "absent", memory_gb=2)) == 5


@pytest.mark.parametrize("extra", [["--tier", "2"], ["--key-file", "/dev/null"], ["--model-service", "openai"],
                                   ["--force-config"], ["--models", "agents=a,prover=b,critic=c"]])
def test_a_prefetch_refuses_what_belongs_to_the_setup_where_stevin_runs(extra):
    import subprocess
    r = subprocess.run([str(ROOT / "stevinctl"), "setup", "--prefetch", *extra], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "--prefetch writes no configuration" in r.stdout


def test_a_prefetch_skips_the_configuration_the_consent_and_the_start():
    text = (ROOT / "stevinctl").read_text()
    setup = text[text.index('step "1/8'):text.index("  models)")]
    pre = setup.index('if [ -n "$prefetch" ]; then\n        echo; echo "Prefetched')
    assert setup.index('step "6/8') < pre < setup.index('step "7/8') < setup.index("server.consent")
    assert '--prefetch) prefetch=--prefetch; start=0' in text
    assert 'link_mathlib "$mdir"' in setup        # no configuration to read the Mathlib project from


def test_what_setup_builds_reads_the_mathlib_it_installed_without_a_configuration(monkeypatch, tmp_path):
    # --prefetch writes no configuration, so the committed [kernel] mathlib_project would name a project that is not
    # there: the index files were built without Mathlib (no constants, no index, names without Mathlib's names)
    from kernel import mathlib_index
    proj = tmp_path / "mathlib-v4.35.0"
    monkeypatch.delenv("STEVIN_MATHLIB_PROJECT", raising=False)
    assert load_config()["kernel"]["mathlib_project"] != str(proj)
    monkeypatch.setenv("STEVIN_MATHLIB_PROJECT", str(proj))
    assert load_config()["kernel"]["mathlib_project"] == str(proj)
    assert mathlib_index.project_of() == proj
    # constants.sh asks the same loader in a process of its own
    out = subprocess.run(["python3", "-c", "import sys; sys.path.insert(0, '.'); from server.config import load_config; "
                          "print(load_config()['kernel']['mathlib_project'])"], cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.strip() == str(proj)
    text = (ROOT / "stevinctl").read_text()
    setup = text[text.index('step "1/8'):text.index("  models)")]
    assert setup.index('export STEVIN_MATHLIB_PROJECT="$mdir"') < setup.index('step "4/8')


def test_a_prefetch_stops_when_an_index_file_is_not_built():
    text = (ROOT / "stevinctl").read_text()
    step6 = text[text.index('step "6/8'):text.index('echo; echo "Prefetched')]
    assert 'if ! logged uv run python -m server.install indexes; then' in step6
    assert '[ -n "$prefetch" ] && {' in step6 and "exit 1" in step6


def test_setup_turns_the_basic_consent_on_at_enter_and_writes_none_without_a_terminal():
    """Enter takes the shown defaults (R-96), so that a setup asks nothing but the password and the key of a person who
    takes them; without a terminal nobody chose, and no consent is written."""
    text = (ROOT / "stevinctl").read_text()
    block = text[text.index("uv run python -m server.consent preview 2"):]
    block = block[:block.index("esac")]
    assert block.index("yes=n") < block.index("if [ -t 0 ]")
    assert "[Y/n] \" yes; yes=\"${yes:-y}\"; fi" in block
    assert 'y|Y|yes|Yes) say "consent: yes, a basic install\'s defaults"; logged uv run python -m server.consent tier 2' in block


def test_a_computer_without_which_is_told_to_install_it_since_lakes_comparator_finds_bwrap_with_it(monkeypatch):
    # openSUSE Leap 16's minimal cloud image: no `which`, and `lake comparator` then says bwrap was not found
    which_all(monkeypatch, missing=("which",))
    suse = {"/etc/os-release": 'ID="opensuse-leap"\nID_LIKE="suse opensuse"'}.get
    out = install.check(system="Linux", env=ALL_TOOLS, read=suse)
    assert len(out) == 1 and "sudo zypper install which" in out[0] and "bwrap" in out[0]
    assert install.check(system="Linux", env=ALL_TOOLS, read=suse, prefetch=True) == []



@pytest.mark.parametrize("uname,said", [("MINGW64_NT-10.0-26100", "Windows"), ("MSYS_NT-10.0-26100", "Windows"),
                                        ("CYGWIN_NT-10.0-26100", "Windows"), ("Darwin", "macOS")])
def test_setup_refuses_a_system_other_than_linux_before_it_writes_or_fetches_anything(tmp_path, uname, said):
    import shutil
    import subprocess
    clone, fake = tmp_path / "clone", tmp_path / "bin"
    clone.mkdir(); fake.mkdir()
    shutil.copy(ROOT / "stevinctl", clone / "stevinctl")
    for tool, body in [("uname", f"echo {uname}"), ("python3", f"touch {tmp_path}/python-ran; exit 1"),
                       ("uv", f"touch {tmp_path}/uv-ran; exit 1")]:
        (fake / tool).write_text(f"#!/bin/sh\n{body}\n"); (fake / tool).chmod(0o755)
    r = subprocess.run(["bash", str(clone / "stevinctl"), "setup"], capture_output=True, text=True, timeout=30,
                       env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)})
    assert r.returncode == 1
    assert r.stdout.strip().splitlines() == [f"setup: a basic install runs on Linux or on Windows under WSL2, not on {said}: "
                                             "the kernel and the sandbox are confined by Linux's own means (bubblewrap, Landlock)"]
    assert sorted(p.name for p in clone.iterdir()) == ["stevinctl"]
    assert not (tmp_path / "python-ran").exists() and not (tmp_path / "uv-ran").exists()


def test_a_model_service_setup_does_not_offer_is_said_in_one_sentence_not_a_traceback():
    import sys
    r = subprocess.run([sys.executable, "-m", "server.install", "config", "--model-service", "bla", "--dry-run"],
                       capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert r.returncode == 2 and "Traceback" not in r.stderr
    assert r.stdout.strip() == "setup: Stevin has no model service called 'bla' at setup; it offers openrouter, openai, anthropic"


@pytest.mark.parametrize("answers,chosen,refused", [("bla\nAnthropic \n", "anthropic", 1), ("\n", "openrouter", 0),
                                                    ("x\ny\nopenai\n", "openai", 2), ("bla\n", "openrouter", 1)])
def test_setup_asks_for_the_model_service_again_until_it_is_one_it_offers(answers, chosen, refused):
    """The question of `./stevinctl setup`, run as written there on the answers typed; at the end of input, the default."""
    text = (ROOT / "stevinctl").read_text()
    loop = text[text.index('            known="$(python3 -m server.install model-services)"'):]
    loop = loop[:loop.index("            done\n") + len("            done\n")]
    r = subprocess.run(["bash", "-c", loop + 'echo "chosen=$upstream"'], input=answers, capture_output=True, text=True,
                       timeout=60, cwd=ROOT)
    lines = r.stdout.splitlines()
    assert lines[-1] == f"chosen={chosen}"
    assert sum("Stevin has no model service called" in line for line in lines) == refused


@pytest.mark.parametrize("gib, answer, kept", [(15.5, "", 1), (31.0, " ", 2), (31.0, "1", 1), (15.5, "0", 0)])
def test_the_leans_kept_ready_are_those_confirmed_or_given(tmp_path, gib, answer, kept):
    import tomllib
    local = tmp_path / "endpoints.local.toml"
    local.write_text('[kernel]\nmathlib_project = "/m"   # kept\n')
    n, why = install.repls_proposal(gib)
    assert f"fits {n}" in why and "5 GB each" in why
    install.write_repls(answer, memory_gib=gib, path=local)
    assert tomllib.loads(local.read_text())["kernel"] == {"mathlib_project": "/m", "repls": kept} and "# kept" in local.read_text()
    with pytest.raises(ValueError):
        install.write_repls("two", memory_gib=gib, path=local)


@pytest.mark.parametrize("answers, given", [("3\n", ["3"]), ("\n", [""]), ("many\n2\n", ["many", "2"])])
def test_setup_asks_how_many_leans_to_keep_until_it_gets_a_number(tmp_path, answers, given):
    """The question of `./stevinctl setup`, run as written there at a terminal, with the installer's answers stood in for."""
    import pty
    text = (ROOT / "stevinctl").read_text()
    step = text[text.index("        IFS=$'\\t' read -r repls why"):]
    step = step[:step.index("        fi\n        say \"model service:") + len("        fi\n")]
    shim = f"""say() {{ echo "$*"; }}
logged() {{ echo "${{@: -1}}" >> {tmp_path}/given; [[ "${{@: -1}}" =~ ^[0-9]*$ ]]; }}
python3() {{ printf '2\\tthis fits 2\\n'; }}
"""
    a, b = pty.openpty()
    os.write(a, answers.encode())
    r = subprocess.run(["bash", "-c", shim + step], stdin=b, capture_output=True, text=True, timeout=30)
    os.close(a)
    os.close(b)
    assert r.returncode == 0 and "this fits 2" in r.stdout, r.stderr
    assert (tmp_path / "given").read_text().splitlines() == given


def test_stevinctl_finds_uv_where_its_installer_puts_it_without_the_profile_line(tmp_path):
    """The WSL distribution installs uv into ~/.local/bin with no profile line: `./stevinctl models` in a shell of the
    distribution said "uv: command not found"."""
    import subprocess
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    uv = home / ".local" / "bin" / "uv"
    uv.write_text('#!/bin/sh\necho "uv ran: $*"\n')
    uv.chmod(0o755)
    r = subprocess.run(["bash", str(ROOT / "stevinctl"), "models", "--help"], cwd=ROOT, capture_output=True, text=True,
                       env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, timeout=60)
    assert "uv ran: run python -m server.model_picker --help" in r.stdout, r.stdout + r.stderr


def test_a_key_is_taken_refused_or_not_checked_by_what_the_service_answers():
    """Setup checks a pasted key with its own service at once: a wrong key found later meant editing a file by hand."""
    import io
    import urllib.error
    from server import catalogue

    def answering(code):
        def opener(req, timeout):
            opener.req = req
            if code == 200:
                return io.BytesIO(b"{}")
            if code is None:
                raise urllib.error.URLError("no route to host")
            raise urllib.error.HTTPError(req.full_url, code, "no", {}, None)
        return opener

    o = answering(200)
    assert catalogue.check_key("https://openrouter.ai/api/v1", "openrouter", "k", opener=o) == (True, "")
    assert o.req.full_url == "https://openrouter.ai/api/v1/key" and o.req.get_header("Authorization") == "Bearer k"
    o = answering(401)
    assert catalogue.check_key("https://api.anthropic.com/v1", "anthropic", "k", opener=o) == (False, "HTTP 401")
    assert o.req.full_url == "https://api.anthropic.com/v1/models" and o.req.get_header("X-api-key") == "k"
    assert catalogue.check_key("https://api.openai.com/v1", "openai", "k", opener=answering(403))[0] is False
    assert catalogue.check_key("https://api.openai.com/v1", "openai", "k", opener=answering(500))[0] is None
    assert catalogue.check_key("https://api.openai.com/v1", "openai", "k", opener=answering(None))[0] is None


def test_models_left_in_place_that_the_service_does_not_offer_are_said():
    from server.model_picker import foreign
    openrouter_ids = {"model": "openai/gpt-6.1-terra", "prover_model": "deepseek/deepseek-v4.1-flash-1017",
                      "critic_model": "anthropic/claude-sonnet-5.5"}
    said = foreign("anthropic", "anthropic", openrouter_ids)
    assert "cannot work yet" in said and "openai/gpt-6.1-terra" in said and "./stevinctl models" in said
    assert foreign("openrouter", "openrouter", openrouter_ids) == ""
    assert foreign("anthropic", "anthropic", {"model": "claude-sonnet-5-5", "prover_model": "claude-sonnet-5-5",
                                             "critic_model": "claude-opus-5-5"}) == ""


# ---- the speech model: whether the model service transcribes, and how it spells the model ----

def _speech_opener(answers):
    """An opener that answers each transcription request in turn: a status code, or None for no route."""
    import io
    import urllib.error

    def opener(req, timeout):
        opener.reqs.append(req)
        code = answers[len(opener.reqs) - 1]
        if code == 200:
            return io.BytesIO(b'{"text": ""}')
        if code is None:
            raise urllib.error.URLError("no route to host")
        raise urllib.error.HTTPError(req.full_url, code, "no", {}, None)
    opener.reqs = []
    return opener


def test_the_speech_model_is_tried_as_written_then_without_its_maker_and_silence_is_what_is_sent():
    import wave
    import io
    from server import catalogue
    assert catalogue.spellings("openai/gpt-transcribe", "gpt-transcribe") == ["openai/gpt-transcribe", "gpt-transcribe"]
    assert catalogue.spellings("whisper-1") == ["whisper-1"]
    o = _speech_opener([400, 200])            # OpenAI's own API: the maker's prefix is an invalid model ID there
    got = catalogue.check_speech("https://api.openai.com/v1", "openai", "k", ["openai/gpt-transcribe", "gpt-transcribe"], opener=o)
    assert got == ("gpt-transcribe", "")
    r = o.reqs[-1]
    assert r.full_url == "https://api.openai.com/v1/audio/transcriptions" and r.get_method() == "POST"
    assert r.get_header("Authorization") == "Bearer k" and b'name="model"\r\n\r\ngpt-transcribe\r\n' in r.data
    wav = r.data[r.data.index(b"RIFF"):]
    with wave.open(io.BytesIO(wav)) as w:
        frames = w.readframes(w.getnframes())
    assert w.getnframes() == 16000 and set(frames) == {0}              # a second of silence, nothing of the mathematician's


def test_a_service_that_offers_no_speech_or_cannot_be_asked_is_told_apart():
    from server import catalogue
    models = ["openai/gpt-transcribe", "gpt-transcribe"]
    got, why = catalogue.check_speech("https://api.openai.com/v1", "openai", "k", models, opener=_speech_opener([404, 400]))
    assert got == "" and "openai/gpt-transcribe" in why
    o = _speech_opener([])
    assert catalogue.check_speech("https://api.anthropic.com/v1", "anthropic", "k", models, opener=o) == (
        "", "it has no speech recognition")
    assert o.reqs == []                                                 # Anthropic is not asked
    assert catalogue.check_speech("https://api.openai.com/v1", "openai", "k", models, opener=_speech_opener([401]))[0] is None
    assert catalogue.check_speech("https://api.openai.com/v1", "openai", "k", models, opener=_speech_opener([500]))[0] is None
    assert catalogue.check_speech("https://api.openai.com/v1", "openai", "k", models, opener=_speech_opener([None]))[0] is None


def _speech_root(tmp_path, service):
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "endpoints.toml").write_text((ROOT / "config" / "endpoints.toml").read_text())
    key = tmp_path / "key"
    key.write_text("k\n")
    (tmp_path / "config" / "endpoints.local.toml").write_text(install.basic_config(service, Path("/m"), key_file=str(key)))
    return tmp_path


def test_the_spelling_the_service_takes_is_written_and_one_it_lacks_turns_voice_off_with_why(tmp_path):
    from server import consent
    from server.config import load_config
    root = _speech_root(tmp_path / "a", "openai")
    said, asked = [], []
    check = lambda url, kind, key, models: asked.append((url, kind, key, models)) or ("gpt-transcribe", "")
    assert install.speech_step(load_config(root), root=root, say=said.append, check=check) == 0
    assert asked == [("https://api.openai.com/v1", "openai", "k", ["openai/gpt-transcribe", "gpt-transcribe"])]
    cfg = load_config(root)
    assert cfg["speech"]["model"] == "gpt-transcribe" and said == [
        "speech: a second of silence is sent to https://api.openai.com/v1/audio/transcriptions with your key, to check that "
        "openai transcribes speech", "speech: openai transcribes with gpt-transcribe (api.openai.com)"]
    assert consent.speech_table(cfg["speech"], {"speech": True})["model"] == "gpt-transcribe"
    # run again later (another service, or OpenRouter again): the shipped spelling is still tried first
    install.speech_step(cfg, root=root, say=said.append, check=check)
    assert asked[-1][3] == ["openai/gpt-transcribe", "gpt-transcribe"]

    root = _speech_root(tmp_path / "b", "anthropic")
    said = []
    assert install.speech_step(load_config(root), root=root, say=said.append,
                               check=lambda *a: ("", "it has no speech recognition")) == 3
    assert len(said) == 1 and "Voice will be unavailable" in said[0] and "greyed out" in said[0]      # nothing sent, none said
    cfg = load_config(root)
    off = consent.off_states(cfg, {"speech": True, "models": True})
    assert off["speech"] == "Speech is off: the speech model is unavailable at anthropic (it has no speech recognition)"
    # a Whisper of the mathematician's still takes the recordings
    cfg["speech"]["local"] = {"url": "http://127.0.0.1:8003/v1", "model": "whisper-large-v3", "controlled": True}
    assert consent.speech_table(cfg["speech"], {"speech": True})["url"] == "http://127.0.0.1:8003/v1"
    # a service that transcribes again clears it
    install.speech_step(load_config(root), root=root, say=said.append, check=lambda *a: ("openai/gpt-transcribe", ""))
    assert "speech" not in consent.off_states(load_config(root), {"speech": True, "models": True})


def test_a_speech_check_that_could_not_ask_or_has_no_key_writes_nothing(tmp_path):
    from server.config import load_config
    root = _speech_root(tmp_path, "openai")
    before = (root / "config" / "endpoints.local.toml").read_text()
    said = []
    assert install.speech_step(load_config(root), root=root, say=said.append, check=lambda *a: (None, "HTTP 503")) == 4
    assert "could not be checked" in said[-1] and (root / "config" / "endpoints.local.toml").read_text() == before
    (tmp_path / "key").unlink()
    assert install.speech_step(load_config(root), root=root, say=said.append,
                               check=lambda *a: pytest.fail("no key, no request")) == 4
    cfg = load_config(root)
    cfg["speech"]["via_proxy"] = False            # a Whisper of the mathematician's as [speech]: not this check's
    assert install.speech_step(cfg, root=root, say=said.append, check=lambda *a: pytest.fail("not asked")) == 0


@pytest.mark.parametrize("key,check,stops", [(None, None, True), ("sk-wrong", 3, True), ("sk-right", 0, False),
                                             ("sk-unasked", 4, False), ("-", None, False)])
def test_setup_stops_before_the_long_steps_without_a_key_the_service_takes(tmp_path, key, check, stops):
    """Setup's key step, run as written there without a terminal (as a script or an update runs it), with `uv` standing
    in for the key's check: no key, or a key the service refused, stops it at once; a key it took, one it could not be
    asked about, or a service that asks for none ("-": vLLM, SGLang on your own machines) go on."""
    text = (ROOT / "stevinctl").read_text()
    block = text[text.index('        rc=""                # the key check'):]
    block = block[:block.index("exit 1 ;; esac\n        fi\n") + len("exit 1 ;; esac\n        fi\n")]
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "uv").write_text(f'#!/bin/sh\necho "uv $*" >> {tmp_path}/uv.log\necho "key: checked"\nexit {check if check is not None else 9}\n')
    (bin_ / "uv").chmod(0o755)
    kf = "-" if key == "-" else str(tmp_path / "key")
    if key not in (None, "-"):
        (tmp_path / "key").write_text(key + "\n")
    script = f'say() {{ echo "$*"; }}\nkf="{kf}"\n' + block + 'echo "went on"\n'
    r = subprocess.run(["bash", "-c", script], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
                       env={"PATH": f"{bin_}:/usr/bin:/bin"})
    assert (r.returncode == 1 and "setup: stopped: Stevin needs a key" in r.stdout) if stops else \
        (r.returncode == 0 and r.stdout.rstrip().endswith("went on")), r.stdout + r.stderr
    log = (tmp_path / "uv.log").read_text() if (tmp_path / "uv.log").exists() else ""
    assert ("check-key" in log) is (key not in (None, "-")) and "--drop-refused" not in log   # no terminal: kept, never removed



def _key_step(tmp_path, check, answer):
    """Setup's key step at a terminal (stdin a pseudo-terminal), with a key in place and `uv` answering `check`."""
    import os
    import pty
    text = (ROOT / "stevinctl").read_text()
    block = text[text.index('        rc=""                # the key check'):]
    block = block[:block.index("exit 1 ;; esac\n        fi\n") + len("exit 1 ;; esac\n        fi\n")]
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "uv").write_text(f'#!/bin/sh\necho "uv $*" >> {tmp_path}/uv.log\necho "key: not asked"\nexit {check}\n')
    (bin_ / "uv").chmod(0o755)
    (tmp_path / "key").write_text("sk-x\n")
    script = f'say() {{ echo "$*"; }}\nkf="{tmp_path}/key"\n' + block + 'echo "went on"\n'
    main, sub = pty.openpty()
    os.write(main, answer.encode())
    r = subprocess.run(["bash", "-c", script], stdin=sub, capture_output=True, text=True, timeout=60,
                       env={"PATH": f"{bin_}:/usr/bin:/bin"})
    os.close(main)
    os.close(sub)
    return r


@pytest.mark.parametrize("answer,goes_on", [("\n", True), ("y\n", True), ("n\n", False), ("No\n", False)])
def test_a_key_the_service_could_not_be_asked_about_asks_whether_to_go_on_going_on_by_default(tmp_path, answer, goes_on):
    r = _key_step(tmp_path, 4, answer)
    assert "Continue the installation anyway? [Y/n]" in r.stderr, r.stderr
    assert (r.returncode == 0 and r.stdout.rstrip().endswith("went on")) if goes_on else \
        (r.returncode == 1 and "setup: stopped: run ./stevinctl setup again when the model service can be reached" in r.stdout), \
        r.stdout + r.stderr


def test_a_key_the_service_took_asks_nothing(tmp_path):
    r = _key_step(tmp_path, 0, "n\n")
    assert r.returncode == 0 and r.stdout.rstrip().endswith("went on") and "Continue the installation" not in r.stdout + r.stderr


# A stand-in `docker` that resolves its daemon as the real one does: DOCKER_HOST, else DOCKER_CONTEXT, else the selected
# context; a daemon answers where the file `daemons` names the address. `contexts/<name>` holds a context's address.
FAKE_DOCKER = r"""#!/bin/bash
S="$(dirname "$0")/../state"; echo "$*" >> "$S/args"
selected() { [ -n "$DOCKER_HOST" ] && echo default || echo "${DOCKER_CONTEXT:-$(cat "$S/current")}"; }
case "$1 $2" in
  "info "*) at="${DOCKER_HOST:-$(cat "$S/contexts/$(selected)")}"; grep -qxF "$at" "$S/daemons" || exit 1
            [ "$2" = --format ] && case "$at" in *run/docker.sock) echo '["name=seccomp","name=rootless"]' ;; *) echo '["name=seccomp"]' ;; esac; exit 0 ;;
  "context show") selected ;;
  "context inspect") [ -f "$S/contexts/$3" ] && cat "$S/contexts/$3" ;;
  "context create") [ ! -f "$S/contexts/$3" ] && echo "${5#host=}" > "$S/contexts/$3" ;;
  "context update") [ -f "$S/contexts/$3" ] && echo "${5#host=}" > "$S/contexts/$3" ;;
  "context use") [ -f "$S/contexts/$3" ] && echo "$3" > "$S/current" ;;
  "build "*) [ ! -f "$S/build-fails" ] ;;
  "load "*) [ ! -f "$S/load-fails" ] ;;
  "image inspect") [ ! -f "$S/load-fails" ] ;;
  *) exit 64 ;;
esac
"""
SYSTEM = "unix:///nonexistent/system/docker.sock"


class SageSetup:
    """`./stevinctl setup sage` in a bare clone, with FAKE_DOCKER and a socket where rootless Docker keeps it."""

    def __init__(self, tmp_path, *, rootless=None, selected="default", daemons=("rootless",), sock=True, **env):
        import socket
        self.clone, self.state, fake, run = tmp_path / "clone", tmp_path / "state", tmp_path / "bin", tmp_path / "run"
        for d in (self.clone / "config", self.state / "contexts", fake, run):
            d.mkdir(parents=True)
        shutil.copy(ROOT / "stevinctl", self.clone / "stevinctl")
        shutil.copy(ROOT / "config" / "endpoints.toml", self.clone / "config" / "endpoints.toml")
        (self.clone / "server").mkdir()                 # stevinctl reads the configuration through server/config.py
        for f in ("__init__.py", "config.py"):
            shutil.copy(ROOT / "server" / f, self.clone / "server" / f)
        (fake / "docker").write_text(FAKE_DOCKER)
        (fake / "docker").chmod(0o755)
        self.here = f"unix://{run}/docker.sock"
        (self.state / "contexts" / "default").write_text(SYSTEM + "\n")
        if rootless:
            (self.state / "contexts" / "rootless").write_text((self.here if rootless == "here" else rootless) + "\n")
        (self.state / "current").write_text(selected + "\n")
        (self.state / "daemons").write_text("".join({"rootless": self.here, "system": SYSTEM}[d] + "\n" for d in daemons))
        if sock:
            s = socket.socket(socket.AF_UNIX)
            s.bind(str(run / "docker.sock"))
            s.close()                       # the file stays, as a socket
        self.env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(run), **env}

    def run(self):
        return subprocess.run(["bash", str(self.clone / "stevinctl"), "setup", "sage"], capture_output=True, text=True, timeout=30,
                              env=self.env)

    def follow(self, said: str) -> list[str]:
        """Run the commands the advice prints, the indented lines, in one shell, and keep the environment they leave."""
        cmds = [line.strip() for line in said.splitlines() if line.startswith("  ")]
        left = subprocess.run(["bash", "-c", "set -e\n" + "\n".join(cmds) + "\nenv -0"], capture_output=True, text=True, env=self.env, check=True)
        self.env = dict(kv.split("=", 1) for kv in left.stdout.rsplit("\n", 1)[-1].split("\0") if "=" in kv)
        return cmds

    def built(self) -> bool:
        return any(a.startswith("build ") for a in (self.state / "args").read_text().splitlines())


@pytest.mark.parametrize("given, steps", [
    ({}, ["docker context create rootless"]),
    ({"rootless": "here"}, ["docker context use rootless"]),
    ({"rootless": "unix:///old/docker.sock", "selected": "rootless"}, ["docker context update rootless"]),
    ({"rootless": "here", "selected": "rootless", "DOCKER_HOST": "unix:///old/docker.sock"}, ["unset DOCKER_HOST"]),
    ({"rootless": "here", "selected": "rootless", "DOCKER_CONTEXT": "default"}, ["unset DOCKER_CONTEXT"]),
    ({"DOCKER_HOST": "unix:///old/docker.sock"}, ["unset DOCKER_HOST", "docker context create rootless"]),
], ids=["no context", "not selected", "a dead address", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_HOST and no context"])
def test_setup_sage_s_advice_followed_as_printed_reaches_the_rootless_daemon(tmp_path, given, steps):
    """Rootless Docker runs and `docker` does not reach it: each run says one step, and the last run builds."""
    s = SageSetup(tmp_path, **given)
    for step in steps:
        r = s.run()
        assert r.returncode == 1 and not s.built(), r.stdout + r.stderr
        assert s.follow(r.stdout)[0].startswith(step), r.stdout
    r = s.run()
    assert r.returncode == 0 and s.built(), r.stdout + r.stderr
    assert "docker: rootless daemon, context rootless" in r.stdout and "sandbox image:" in r.stdout


def test_setup_sage_says_when_no_daemon_runs_and_when_the_socket_is_dead(tmp_path):
    r = SageSetup(tmp_path / "a", daemons=(), sock=False).run()
    assert r.returncode == 1 and "no Docker daemon answers" in r.stdout and "systemctl --user start docker" in r.stdout
    s = SageSetup(tmp_path / "b", rootless="here", selected="rootless", daemons=())
    r = s.run()
    assert r.returncode == 1 and "systemctl --user restart docker" in r.stdout and not s.built()


def test_setup_sage_builds_on_the_system_s_daemon_and_says_so(tmp_path):
    s = SageSetup(tmp_path, daemons=("system",), sock=False)
    r = s.run()
    assert r.returncode == 0 and s.built() and "docker: the system's daemon, context default" in r.stdout


def test_setup_sage_fails_when_the_build_fails(tmp_path):
    s = SageSetup(tmp_path, daemons=("system",), sock=False)
    (s.state / "build-fails").touch()
    r = s.run()
    assert r.returncode != 0 and s.built() and "sandbox image:" not in r.stdout


def test_setup_sage_without_docker_says_how_to_install_it(tmp_path):
    """A PATH of links to the system's commands, `docker` left out."""
    s = SageSetup(tmp_path)
    tools = tmp_path / "tools"
    tools.mkdir()
    for d in ("/bin", "/usr/bin"):
        for f in Path(d).iterdir():
            if f.name != "docker" and not (tools / f.name).is_symlink():
                (tools / f.name).symlink_to(f)
    s.env["PATH"] = str(tools)
    r = s.run()
    assert r.returncode == 1 and "docker is not installed" in r.stdout and "rootless" in r.stdout


def test_setup_sage_loads_a_saved_image_its_configuration_names_instead_of_building(tmp_path):
    """A hosted worker's accounts load the image the admin saved once (hosted/sage-image.sh), not 5 GB each."""
    saved = tmp_path / "sage.tar.gz"
    saved.write_bytes(b"x")
    s = SageSetup(tmp_path / "a", daemons=("system",), sock=False)
    (s.clone / "config" / "endpoints.local.toml").write_text(f'[sandbox]\ndocker_image_file = "{saved}"\n')
    r = s.run()
    args = (s.state / "args").read_text()
    assert r.returncode == 0 and f"load -q -i {saved}" in args and not s.built() and "loaded from" in r.stdout, r.stdout
    s = SageSetup(tmp_path / "b", daemons=("system",), sock=False)
    (s.clone / "config" / "endpoints.local.toml").write_text(f'[sandbox]\ndocker_image_file = "{tmp_path}/gone.tar.gz"\n')
    r = s.run()
    assert r.returncode == 0 and "cannot be read" in r.stdout and s.built()          # named but not there: built
    s = SageSetup(tmp_path / "c", daemons=("system",), sock=False)
    (s.clone / "config" / "endpoints.local.toml").write_text(f'[sandbox]\ndocker_image_file = "{saved}"\n')
    (s.state / "load-fails").touch()
    r = s.run()
    assert r.returncode == 0 and "building it instead" in r.stdout and s.built()


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A tree with the committed configuration and a basic install's on OpenRouter laid over it, its key in place. HOME is
    the test's own: a key that goes to a default path (`~/.apikeys/<name>`) must never reach the account's real keys."""
    from server import install
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config" / "endpoints.toml", tmp_path / "config" / "endpoints.toml")
    key = tmp_path / "keys" / "openrouter_ai"
    key.parent.mkdir()
    key.write_text("sk-or-old\n")
    local = tmp_path / "config" / "endpoints.local.toml"
    local.write_text(install.basic_config("openrouter", tmp_path / "mathlib", key_file=str(key)))
    monkeypatch.setattr(install, "ROOT", tmp_path)
    monkeypatch.setattr(install, "LOCAL", local)
    return tmp_path, local, key


def _config(*args, tmp_path):
    from server import install
    return install.main(["config", "--mathlib", str(tmp_path / "mathlib"), *args])


def test_setup_over_a_kept_configuration_refuses_another_model_service_and_says_how(installed, capsys):
    tmp_path, local, key = installed
    before = local.read_text()
    new = tmp_path / "new-key"
    new.write_text("sk-ant-new\n")
    assert _config("--model-service", "anthropic", "--key-file", str(new), tmp_path=tmp_path) == 5
    said = capsys.readouterr().out
    assert said.startswith("setup: stopped: this installation uses the model service openrouter (config/endpoints.local.toml)")
    assert "./stevinctl setup --force-config --model-service anthropic --key-file FILE" in said and "asks for the models again" in said
    assert local.read_text() == before and key.read_text() == "sk-or-old\n" and not (tmp_path / "local").exists()
    # another key for the same service is refused too, and named where it goes; the same service alone goes on
    assert _config("--key-file", str(new), tmp_path=tmp_path) == 5
    assert f"put it in {key} (chmod 600)" in capsys.readouterr().out and key.read_text() == "sk-or-old\n"
    assert _config("--model-service", "openrouter", tmp_path=tmp_path) == 0
    assert "kept as it is (--force-config writes a basic install's)" in capsys.readouterr().out
    from server import install
    assert install.main(["model-service"]) == 0 and capsys.readouterr().out == "openrouter\n"   # setup's "model service:"


def test_setup_over_a_kept_configuration_takes_a_key_where_there_is_none_or_the_same_one(installed, capsys):
    # a script writes the configuration first and gives the key to setup after (scripts/fresh-install.sh); a VM's
    # setup is run again with the same key file (vm/distro/guest.sh)
    tmp_path, local, key = installed
    same = tmp_path / "same"
    same.write_text("sk-or-old\n")
    assert _config("--key-file", str(same), tmp_path=tmp_path) == 0 and key.read_text() == "sk-or-old\n"
    key.unlink()
    assert _config("--key-file", str(same), tmp_path=tmp_path) == 0
    assert key.read_text() == "sk-or-old\n" and f"key: copied to {key}" in capsys.readouterr().out


def _on(service: str, tmp_path, models: str = "") -> Path:
    """A tree with the committed configuration and a basic install's on `service` laid over it."""
    from server import install
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "config" / "endpoints.toml", tmp_path / "config" / "endpoints.toml")
    (tmp_path / "config" / "endpoints.local.toml").write_text(install.basic_config(service, tmp_path / "mathlib", key_file="-") + models)
    return tmp_path


def test_after_a_switch_the_strip_names_the_model_service_the_calls_go_to(tmp_path):
    from server.app import models_from_config
    from server.config import load_config
    root = _on("anthropic", tmp_path, '\n[agents.critic]\nmachine = "a machine of my own"\n')
    cfg = load_config(root)
    rows = {r["role"]: r["machine"] for r in models_from_config(cfg)}
    assert rows["formaliser"] == rows["genius"] == "api.anthropic.com (cloud, via proxy)", rows
    assert rows["critic"] == "a machine of my own"                     # a table's own machine stays
    assert cfg["speech"]["machine"] == "api.anthropic.com (cloud, via proxy)"
    assert load_config(_on("openrouter", tmp_path / "or"))["agents"]["genius"]["machine"] == "openrouter.ai (cloud, via proxy)"


def test_the_reader_follows_the_agents_model_unless_the_service_says_it_reads_no_images():
    from server.install import model_updates
    assert model_updates("a", "p", "c", vision=True)["agents.reader"] == {"model": "a"}
    assert model_updates("a", "p", "c", vision=None)["agents.reader"] == {"model": "a"}      # Anthropic's list does not say
    assert "agents.reader" not in model_updates("a", "p", "c", vision=False)


def test_a_shortlist_made_on_another_model_service_is_not_offered(tmp_path):
    from server.config import quick_models, save_quick_models
    from server.install import write_models
    root = _on("anthropic", tmp_path)
    write_models("claude-opus-5-5", "claude-haiku-5-5", "claude-opus-5-5", vision=None, path=root / "config" / "endpoints.local.toml")
    # saved on OpenRouter, before the service was written with it
    (root / "config" / "models.local.toml").write_text('[models]\nquick = ["anthropic/claude-opus-5.5", "openai/gpt-6.1-terra"]\n')
    assert quick_models(root) == ["claude-opus-5-5", "claude-haiku-5-5"]
    save_quick_models(["claude-opus-5-5", "claude-sonnet-5-5"], root)
    assert 'service = "anthropic"' in (root / "config" / "models.local.toml").read_text()
    assert quick_models(root) == ["claude-opus-5-5", "claude-sonnet-5-5"]
    assert quick_models(_on("openrouter", tmp_path / "or"))[0] == "openai/gpt-6.1-terra"     # [models] quick, OpenRouter's
