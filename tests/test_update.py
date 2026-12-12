"""`./stevinctl update` (server/update.py) against a repository of its own with release tags, and kernel/tools/mathlib.sh
when an update moves Lean to a newer version."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from server import update

ROOT = Path(__file__).resolve().parent.parent

STEVINCTL = """#!/bin/sh
echo "stevinctl $*" >> "$T_LOG"
[ "$1" = setup ] && exit "${T_SETUP_RC:-0}"
exit 0
"""
SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "$T_LOG"
case "$2" in is-enabled|is-active) [ -n "$T_UNIT" ] ;; *) exit 0 ;; esac
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, version: str, toolchain: str = "v4.35.0", tag: str | None = None) -> None:
    (repo / "pyproject.toml").write_text(f'[project]\nname = "stevin"\nversion = "{version}"\n')
    (repo / "kernel" / "lean").mkdir(parents=True, exist_ok=True)
    (repo / "kernel" / "lean" / "lean-toolchain").write_text(f"leanprover/lean4:{toolchain}\n")
    (repo / "config").mkdir(exist_ok=True)
    (repo / "config" / "indexes.toml").write_text('repo = "Example/stevin"\n')
    (repo / "stevinctl").write_text(STEVINCTL)
    (repo / "stevinctl").chmod(0o755)
    (repo / "NEWS").write_text(f"{version}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", version)
    if tag:
        git(repo, "tag", tag)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """An origin with 2026.12-rc1, 2026.12-rc2 on a newer Lean, and a commit on main after it; an installation at
    rc1 as the WSL image has it: detached, with no tags and no branch of its own."""
    for k, v in {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "T",
                 "GIT_COMMITTER_EMAIL": "t@example.org", "GIT_CONFIG_GLOBAL": "/dev/null"}.items():
        monkeypatch.setenv(k, v)
    log = tmp_path / "calls.log"
    log.write_text("")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "systemctl").write_text(SYSTEMCTL)
    (bin_ / "systemctl").chmod(0o755)
    monkeypatch.setenv("T_LOG", str(log))
    monkeypatch.setenv("T_UNIT", "")
    monkeypatch.setenv("STEVIN_SYSTEMCTL", str(bin_ / "systemctl"))
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    commit(origin, "2026.12rc1", tag="2026.12-rc1")
    commit(origin, "2026.12rc2", toolchain="v4.36.0", tag="2026.12-rc2")
    commit(origin, "2026.12rc3.dev")
    inst = tmp_path / "inst"
    git(tmp_path, "clone", "-q", str(origin), str(inst))
    git(inst, "checkout", "-q", "--detach", "2026.12-rc1")
    git(inst, "branch", "-q", "-D", "main")
    for t in git(inst, "tag", "--list").split():
        git(inst, "tag", "-d", t)
    (inst / "server" / "pages").mkdir(parents=True)                  # git-ignored where Stevin runs: kept
    (inst / "server" / "pages" / "a page.jsonl").write_text("{}\n")
    return origin, inst, log


def calls(log: Path) -> list[str]:
    return log.read_text().splitlines()


def test_the_image_s_detached_release_is_updated_to_the_next_candidate_keeping_its_pages(world, capsys):
    origin, inst, log = world
    assert update.main(["--yes"], root=inst) == 0
    said = capsys.readouterr().out
    assert git(inst, "rev-parse", "HEAD") == git(origin, "rev-parse", "2026.12-rc2^{commit}")
    assert "Stevin 2026.12-rc1 → 2026.12-rc2 (1 commit)." in said, said     # its tag known once fetched
    assert "https://github.com/Example/stevin/releases/tag/2026.12-rc2" in said
    assert "Lean and Mathlib go from v4.35.0 to v4.36.0" in said and "Stevin is updated to 2026.12-rc2." in said
    assert calls(log)[-2:] == ["stevinctl stop", "stevinctl setup --no-start"]   # stopped first; not running before, so not started
    assert "was not running" in said
    assert (inst / "server" / "pages" / "a page.jsonl").read_text() == "{}\n"
    capsys.readouterr()
    assert update.main(["--yes"], root=inst) == 0                     # again: nothing newer
    assert "Stevin 2026.12-rc2 is the newest release." in capsys.readouterr().out


def test_with_a_systemd_unit_it_is_stopped_and_started_through_it(world, monkeypatch, capsys):
    origin, inst, log = world
    monkeypatch.setenv("T_UNIT", "1")
    assert update.main(["--yes"], root=inst) == 0
    c = [x for x in calls(log) if "is-" not in x]
    assert c == ["systemctl --user stop stevin.service", "stevinctl stop", "stevinctl setup --no-start",
                 "systemctl --user start --no-block stevin.service"], c
    assert "a job an agent is doing now stops" in capsys.readouterr().out


def test_check_and_a_no_change_nothing(world, monkeypatch, capsys):
    origin, inst, log = world
    head = git(inst, "rev-parse", "HEAD")
    assert update.main(["--check"], root=inst) == 0
    assert "→ 2026.12-rc2" in capsys.readouterr().out
    monkeypatch.setattr(update.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert update.main([], root=inst) == 3
    monkeypatch.setattr(update.sys.stdin, "isatty", lambda: False)
    assert update.main([], root=inst) == 3 and "--yes" in capsys.readouterr().out
    assert git(inst, "rev-parse", "HEAD") == head and not [c for c in calls(log) if c.startswith("stevinctl")]


def test_a_release_is_offered_releases_and_a_candidate_only_when_asked(world, capsys):
    origin, inst, log = world
    git(origin, "tag", "2026.12")                                    # the release, on main's last commit
    commit(origin, "2027.01rc1", tag="2027.01-rc1")
    git(inst, "fetch", "-q", "--tags", "origin")
    git(inst, "checkout", "-q", "--detach", "2026.12")
    assert update.main(["--yes"], root=inst) == 0
    said = capsys.readouterr().out
    assert "Stevin 2026.12 is the newest release." in said and "update --to 2027.01-rc1 tries it" in said, said
    assert update.main(["--yes", "--to", "2027.01-rc1"], root=inst) == 0
    assert git(inst, "rev-parse", "HEAD") == git(origin, "rev-parse", "2027.01-rc1^{commit}")


def test_a_candidate_goes_to_the_release_after_it(world, capsys):
    origin, inst, log = world
    git(origin, "tag", "2026.12")
    assert update.main(["--yes"], root=inst) == 0
    assert git(inst, "rev-parse", "HEAD") == git(origin, "rev-parse", "2026.12^{commit}")
    assert "→ 2026.12 (2 commits)" in capsys.readouterr().out


def test_a_linux_install_cloned_from_main_goes_to_the_next_release_that_holds_its_commit(world, capsys):
    """README's install: `git clone` (the branch main) and `./stevinctl setup`, with nothing of its own."""
    origin, inst, log = world
    git(inst, "fetch", "-q", "--tags", "origin")
    git(inst, "switch", "-q", "-c", "main", "2026.12-rc1")
    commit(inst, "2026.12rc1")                                         # main after rc1, pushed, before rc2
    git(inst, "push", "-q", "origin", "HEAD:refs/heads/between")
    git(inst, "fetch", "-q", "origin")
    git(origin, "tag", "-d", "2026.12-rc2")                            # rc2 not out yet
    git(inst, "tag", "-d", "2026.12-rc2")
    assert update.main(["--yes"], root=inst) == 0
    said = capsys.readouterr().out
    assert "came after the newest release, 2026.12-rc1" in said and "once it is out" in said, said
    git(origin, "merge", "-q", "--no-edit", "between")                 # rc2 is tagged on main, after this commit
    git(origin, "tag", "2026.12-rc2")
    assert update.main(["--yes"], root=inst) == 0
    said = capsys.readouterr().out
    assert "→ 2026.12-rc2" in said and "leaves the branch main for the release" in said, said
    assert git(inst, "rev-parse", "HEAD") == git(origin, "rev-parse", "2026.12-rc2^{commit}")
    assert calls(log)[-2:] == ["stevinctl stop", "stevinctl setup --no-start"]


def test_changes_to_tracked_files_or_commits_no_release_has_are_left_as_they_are(world, capsys):
    origin, inst, log = world
    head = git(inst, "rev-parse", "HEAD")
    (inst / "NEWS").write_text("mine\n")
    assert update.main(["--yes"], root=inst) == 2
    assert "changes to 1 tracked file(s) (NEWS)" in capsys.readouterr().out
    git(inst, "checkout", "-q", "NEWS")
    git(inst, "switch", "-q", "-c", "main", "origin/main")            # main after rc2, nothing of its own
    assert update.main(["--yes"], root=inst) == 0
    assert "came after the newest release, 2026.12-rc2" in capsys.readouterr().out
    commit(inst, "mine")                                               # a developer's commit
    assert update.main(["--yes"], root=inst) == 2
    assert "follows the branch main and has commits that no release has" in capsys.readouterr().out
    assert update.main(["--yes", "--to", "2026.12-rc1"], root=inst) == 2
    assert "An update goes forward only." in capsys.readouterr().out
    assert update.main(["--yes", "--to", "2026.13"], root=inst) == 2
    assert not [c for c in calls(log) if c.startswith("stevinctl")] and head


def test_a_setup_that_stops_says_how_to_go_on_or_back(world, monkeypatch, capsys):
    origin, inst, log = world
    head = git(inst, "rev-parse", "HEAD")
    monkeypatch.setenv("T_SETUP_RC", "1")
    assert update.main(["--yes"], root=inst) == 1
    said = capsys.readouterr().out
    assert "Run ./stevinctl setup again" in said and f"git checkout --detach {head[:12]} && ./stevinctl setup" in said


def test_an_origin_that_cannot_be_reached_is_said(world, capsys):
    origin, inst, log = world
    git(inst, "remote", "set-url", "origin", str(origin.parent / "gone"))
    assert update.main(["--yes"], root=inst) == 4
    assert "the releases could not be fetched from" in capsys.readouterr().out


def test_the_readme_installs_the_branch_release_of_the_repository_releases_come_from():
    """scripts/release.sh --publish moves `release`; ./stevinctl update moves an installation along it."""
    lines = re.findall(r"^git clone .*$", (ROOT / "README.md").read_text(), re.M)
    assert lines == [f"git clone --branch {update.RELEASE_BRANCH} https://github.com/{update.repository(ROOT)}.git"], lines
    assert "refs/heads/release" in (ROOT / "scripts" / "release.sh").read_text()


def test_the_readme_s_windows_install_is_the_script_of_the_release_the_index_files_come_from(tmp_path):
    """One address, at the release the branch `release` is at; scripts/release.sh --write moves it as that branch moves."""
    import tomllib
    spec = tomllib.loads((ROOT / "config" / "indexes.toml").read_text())
    readme = (ROOT / "README.md").read_text()
    lines = re.findall(r"^irm .*$", readme, re.M)
    assert len(lines) == 1, lines
    named = re.fullmatch(rf"irm https://github\.com/{re.escape(spec['repo'])}/releases/download/([^/]+)/install-stevin\.ps1 \| iex", lines[0])
    assert named, lines
    # as the branch `release`: the newest release, or the newest candidate while no release is out
    assert named.group(1) == spec["tag"] or ("-rc" in spec["tag"] and re.fullmatch(r"20\d\d\.[01]\d", named.group(1))), lines
    script = (ROOT / "scripts" / "release.sh").read_text()
    assert script.count("""[[ "$TAG" != *-rc* ]] || ! git tag --list '20[0-9][0-9].[01][0-9]' | grep -q .""") == 2    # one rule for both
    rule = re.search(r'run (sed -i -E "s#[^"]*install-stevin[^"]*") README\.md', (ROOT / "scripts" / "release.sh").read_text())
    assert rule, "release.sh --write no longer rewrites README.md's Windows install"
    copy = tmp_path / "README.md"
    copy.write_text(readme)
    subprocess.run(["bash", "-c", f'TAG=2099.01-rc9; {rule.group(1)} "$1"', "sh", str(copy)], check=True)
    assert f"/releases/download/2099.01-rc9/install-stevin.ps1 | iex" in copy.read_text()
    assert copy.read_text().count("2099.01-rc9") == 1
    # --publish refuses a release the README's command names and that carries no install script
    assert "there is no WSL build of this commit to attach" in (ROOT / "scripts" / "release.sh").read_text()


def test_releases_are_ordered_candidates_before_their_release():
    tags = ["2026.12", "2027.01-rc1", "2026.12-rc10", "2026.12-rc2", "2026.11"]
    assert sorted(tags, key=update.order) == ["2026.11", "2026.12-rc2", "2026.12-rc10", "2026.12", "2027.01-rc1"]
    with pytest.raises(ValueError):
        update.order("v1.0")


@pytest.mark.skipif(not shutil.which("bash"), reason="no bash")
def test_mathlib_sh_replaces_the_manifest_of_a_project_it_made_for_an_older_lean(tmp_path):
    """After an update to a release on a newer Lean, the project setup made keeps its place, and its manifest for
    the older toolchain is replaced by the one for the kernel's."""
    root = tmp_path / "root"
    (root / "kernel" / "tools").mkdir(parents=True)
    (root / "kernel" / "lean").mkdir(parents=True)
    (root / "hosted").mkdir()
    shutil.copy(ROOT / "kernel" / "tools" / "mathlib.sh", root / "kernel" / "tools" / "mathlib.sh")
    shutil.copy(ROOT / "hosted" / "mathlib-lakefile.toml", root / "hosted" / "mathlib-lakefile.toml")
    (root / "kernel" / "lean" / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    (root / "hosted" / "mathlib-manifest-v4.36.0.json").write_text(json.dumps({"packages": [{"name": "mathlib", "rev": "new"}]}))
    (root / "hosted" / "lake-prefetch.sh").write_text('echo "prefetch $(cat "$1/lake-manifest.json")" >> "$T_LOG"\n')
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "elan").write_text("#!/bin/sh\nexit 0\n")
    (bin_ / "lake").write_text('#!/bin/sh\necho "lake $*" >> "$T_LOG"\n'
                               '[ "$*" = "build Mathlib" ] && mkdir -p .lake/packages/mathlib/.lake/build/lib/lean '
                               '&& touch .lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean\nexit 0\n')
    for f in bin_.iterdir():
        f.chmod(0o755)
    made = tmp_path / "mathlib-v4.35.0"                                # setup's, built for the older Lean
    made.mkdir()
    (made / ".stevin-mathlib").write_text("made by Stevin's kernel/tools/mathlib.sh: it may write here\n")
    (made / ".stevin-mathlib-built").write_text("v4.35.0\n")
    (made / "lean-toolchain").write_text("leanprover/lean4:v4.35.0\n")
    (made / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "mathlib", "rev": "old"}]}))
    log = tmp_path / "log"
    r = subprocess.run(["bash", str(root / "kernel" / "tools" / "mathlib.sh"), str(made)], capture_output=True, text=True,
                       timeout=30, env={"HOME": str(tmp_path), "PATH": f"{bin_}:/usr/bin:/bin", "T_LOG": str(log),
                                        "ELAN_HOME": str(tmp_path / "elan")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Mathlib for leanprover/lean4:v4.35.0 is replaced by Mathlib v4.36.0" in r.stdout
    assert json.loads((made / "lake-manifest.json").read_text())["packages"][0]["rev"] == "new"
    assert '"rev": "new"' in log.read_text().splitlines()[0]          # Lake was given the new commits from the start
    assert (made / ".stevin-mathlib-built").read_text().strip() == "v4.36.0"


def test_a_clone_of_the_branch_release_moves_along_it(world, capsys):
    """README's install: `git clone --branch release`, which scripts/release.sh moves to every published release."""
    origin, inst, log = world
    git(origin, "branch", "release", "2026.12-rc1")
    git(inst, "fetch", "-q", "origin")
    git(inst, "switch", "-q", "-c", "release", "origin/release")
    assert update.main(["--yes"], root=inst) == 0
    said = capsys.readouterr().out
    assert "→ 2026.12-rc2" in said and "leaves the branch" not in said, said
    assert git(inst, "symbolic-ref", "--short", "HEAD") == "release"            # still on it, fast-forwarded
    assert git(inst, "rev-parse", "HEAD") == git(origin, "rev-parse", "2026.12-rc2^{commit}")


def archive(origin: Path, ref: str, dest: Path) -> Path:
    """The release page's tar.gz, as GitHub makes it: the tree at the tag, no .git."""
    dest.mkdir()
    tar = subprocess.run(["git", "-C", str(origin), "archive", ref], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar, check=True)
    return dest


def test_a_downloaded_release_is_made_a_checkout_of_it_and_then_updated(world, tmp_path, capsys):
    origin, inst, log = world
    dl = archive(origin, "2026.12-rc1", tmp_path / "stevin-2026.12-rc1")
    (dl / "stevinctl").chmod(0o644)                                     # an unzip that dropped the executable bit
    (dl / "server" / "pages").mkdir(parents=True)
    (dl / "server" / "pages" / "a page.jsonl").write_text("{}\n")
    assert update.main(["--check"], root=dl) == 0 and not (dl / ".git").exists()
    assert "a downloaded release (2026.12-rc1) without git" in capsys.readouterr().out
    assert update.main(["--yes"], root=dl, origin=str(origin)) == 0
    said = capsys.readouterr().out
    assert "now a git checkout of the release 2026.12-rc1" in said and "→ 2026.12-rc2" in said, said
    assert git(dl, "rev-parse", "HEAD") == git(origin, "rev-parse", "2026.12-rc2^{commit}")
    assert (dl / "server" / "pages" / "a page.jsonl").exists() and (dl / "stevinctl").stat().st_mode & 0o111


def test_setup_s_adoption_leaves_a_folder_that_is_not_the_release_s_as_it_was(world, tmp_path, capsys):
    origin, inst, log = world
    ok = archive(origin, "2026.12-rc1", tmp_path / "ok")
    assert update.main(["--adopt"], root=ok, origin=str(origin)) == 0 and (ok / ".git").is_dir()
    assert update.main(["--adopt"], root=ok, origin=str(origin)) == 0          # again: nothing to do
    changed = archive(origin, "2026.12-rc1", tmp_path / "changed")
    (changed / "NEWS").write_text("mine\n")
    branch = archive(origin, "main", tmp_path / "branch")                      # "Download ZIP" of main: rc3.dev
    gone = archive(origin, "2026.12-rc1", tmp_path / "gone")
    capsys.readouterr()
    assert update.main(["--adopt"], root=changed, origin=str(origin)) == 1
    assert "1 of its files are not those of the release 2026.12-rc1 (NEWS)" in capsys.readouterr().out
    assert update.main(["--adopt"], root=branch, origin=str(origin)) == 1
    assert "2026.12rc3.dev, is not a release's" in capsys.readouterr().out
    assert update.main(["--adopt"], root=gone, origin=str(tmp_path / "nowhere")) == 1
    assert "could not be fetched" in capsys.readouterr().out
    assert update.main(["--yes"], root=gone, origin=str(tmp_path / "nowhere")) == 2
    assert "install the new release with git clone" in capsys.readouterr().out.lower()
    assert not any((d / ".git").exists() for d in (changed, branch, gone))
    assert (changed / "NEWS").read_text() == "mine\n"


def test_adoption_uses_the_folder_s_own_git_never_a_repository_around_it(world, tmp_path):
    origin, inst, log = world
    home = tmp_path / "home"
    home.mkdir()
    git(home, "init", "-q")                                             # a home folder kept in git (dotfiles)
    dl = archive(origin, "2026.12-rc1", home / "stevin")
    assert update.main(["--adopt"], root=dl, origin=str(origin)) == 0
    assert (dl / ".git").is_dir() and git(dl, "rev-parse", "--show-toplevel") == str(dl)
    assert not git(home, "tag", "--list")


def test_a_version_becomes_its_release_s_tag():
    assert [update.tag_of(v) for v in ("2026.12rc1", "2026.12", "2027.01rc12")] == ["2026.12-rc1", "2026.12", "2027.01-rc12"]
