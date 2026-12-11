"""`./stevinctl update`: an installed Stevin moved to the newest release after the one it is at, its pages, key,
settings and consent kept (doc/spec/7-platform/tiers-and-install.md, *Updating*).

    python3 -m server.update [--check] [--to TAG] [--yes]

A release is a tag `YYYY.MM` or `YYYY.MM-rcN` of the repository `origin` names. The update goes forward only: to a
release whose history holds this checkout's commit, so that nothing in the checkout is lost. A release candidate is
offered to an installation on a release candidate; one on a release is offered releases only (`--to` names any).
A checkout with changes to tracked files, or with commits of its own that no release has, is left as it is: `git
pull` is how a developer's checkout moves. A checkout of the branch `release` (the install from a clone, which
scripts/release.sh moves to every published release) is moved along it; any other is checked out at the release,
detached. A release downloaded as an archive (the release page's zip or tar.gz: its files, no `.git`) is first made
a checkout of the release its version names (`adopt`, which setup runs too). The steps: the plan said and asked, Stevin stopped (its systemd user
unit where it has one), the release checked out (detached), `./stevinctl setup --no-start` of that release, and Stevin
started again if it ran before.

Standard library only: it runs with the computer's python3, beside the environments setup changes.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNIT = "stevin.service"
RELEASE_BRANCH = "release"              # the branch at the newest published release (scripts/release.sh --publish)
TAG = re.compile(r"(20[0-9]{2})\.(0[1-9]|1[0-2])(?:-rc([1-9][0-9]*))?")
TOOLCHAIN = "kernel/lean/lean-toolchain"


def order(tag: str) -> tuple[int, int, int, int]:
    """A release's place: a month's release candidates in their order, then its release."""
    m = TAG.fullmatch(tag)
    if not m:
        raise ValueError(f"not a release: {tag}")
    return int(m[1]), int(m[2]), 0 if m[3] else 1, int(m[3] or 0)


def is_rc(tag: str) -> bool:
    m = TAG.fullmatch(tag)
    return bool(m and m[3])


class Git:
    def __init__(self, root: Path = ROOT):
        self.root = root

    def run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        p = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        if check and p.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {(p.stderr or p.stdout).strip().splitlines()[-1:]}")
        return p

    def out(self, *args: str) -> str:
        return self.run(*args).stdout.strip()

    def ok(self, *args: str) -> bool:
        return self.run(*args, check=False).returncode == 0


def version(root: Path = ROOT) -> str:
    """pyproject.toml's version, as `./stevinctl --version` says it."""
    m = re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text(), re.M)
    return m[1] if m else "?"


def tag_of(v: str) -> str:
    """pyproject.toml's version as its release's tag: 2026.12rc1 → 2026.12-rc1."""
    return re.sub(r"rc([0-9]+)$", r"-rc\1", v)


def adopt(root: Path = ROOT, url: str | None = None) -> tuple[bool, str]:
    """A release downloaded as an archive made a git checkout of that release, so that it can be updated: `.git`
    made, the release's tag fetched from the repository config/indexes.toml names, HEAD at it, the files left as
    they are. When they are not the release's (a branch's archive, or files changed since), `.git` goes again and
    the folder is as it was. (done, what to say)."""
    if (root / ".git").exists():
        return True, ""
    v = version(root)
    tag = tag_of(v)
    if not TAG.fullmatch(tag):
        return False, f"its version, {v}, is not a release's"
    repo = repository(root)
    url = url or (f"https://github.com/{repo}.git" if repo else "")
    if not url:
        return False, "config/indexes.toml names no repository to fetch the release from"
    git = Git(root)

    def undo(why: str) -> tuple[bool, str]:
        shutil.rmtree(root / ".git", ignore_errors=True)
        return False, why
    try:
        git.out("init", "--quiet")
        git.out("remote", "add", "origin", url)
        f = git.run("fetch", "--quiet", "origin", f"refs/tags/{tag}:refs/tags/{tag}", check=False)
        if f.returncode != 0:
            return undo(f"the release {tag} could not be fetched from {url}: "
                        f"{(f.stderr.strip().splitlines() or ['no answer'])[-1]}")
        git.out("update-ref", "--no-deref", "HEAD", f"{tag}^{{commit}}")
        git.out("reset", "--quiet")                           # the index from the release; the files are not touched
        differ = git.run("-c", "core.fileMode=false", "status", "--porcelain", "--untracked-files=no").stdout.splitlines()
        if differ:
            return undo(f"{len(differ)} of its files are not those of the release {tag} "
                        f"({', '.join(d[3:] for d in differ[:3])}{', …' if len(differ) > 3 else ''})")
        if git.out("status", "--porcelain", "--untracked-files=no"):
            git.out("checkout", "--quiet", "--", ".")         # the same contents, with the release's executable bits
    except RuntimeError as e:
        return undo(str(e))
    return True, f"This folder is now a git checkout of the release {tag}, so ./stevinctl update can move it to later releases."


def toolchain_at(git: Git, ref: str | None) -> str:
    text = (git.root / TOOLCHAIN).read_text() if ref is None else git.out("show", f"{ref}:{TOOLCHAIN}")
    return text.strip().split(":")[-1]


def plan(git: Git, to: str | None = None) -> dict:
    """What an update would do: {"state": "update" | "current" | "refused", "lines": what to say, and for an update
    "tag", "from", "head"}. Reads the tags already fetched."""
    changed = git.run("status", "--porcelain", "--untracked-files=no").stdout.splitlines()   # "XY path": unstripped
    if changed:
        return {"state": "refused", "lines": [
            f"This checkout has changes to {len(changed)} tracked file(s) ({', '.join(c[3:] for c in changed[:3])}"
            f"{', …' if len(changed) > 3 else ''}), which an update would overwrite. Commit or undo them first."]}
    head = git.out("rev-parse", "HEAD")
    releases = sorted((t for t in git.out("tag", "--list").split() if TAG.fullmatch(t)), key=order)
    here = [t for t in releases if git.out("rev-parse", f"{t}^{{commit}}") == head]
    current = here[-1] if here else None
    name = current or f"{version(git.root)} ({head[:12]})"
    branch = git.run("symbolic-ref", "--quiet", "--short", "HEAD", check=False).stdout.strip()
    if to is not None:
        if to not in releases:
            return {"state": "refused", "lines": [f"There is no release {to}; the releases are: "
                                                  f"{', '.join(releases[-5:]) or 'none yet'}."]}
        targets = [to]
    else:
        on_rc = is_rc(current) if current else "rc" in version(git.root)
        after = [t for t in releases if current is None or order(t) > order(current)]
        targets = [t for t in after if on_rc or not is_rc(t)]
    ahead = [t for t in targets if git.out("rev-parse", f"{t}^{{commit}}") != head
             and git.ok("merge-base", "--is-ancestor", "HEAD", t)]
    if to is not None and not ahead:
        if git.out("rev-parse", f"{to}^{{commit}}") == head:
            return {"state": "current", "lines": [f"Stevin is at {to} already."]}
        return {"state": "refused", "lines": [
            f"This checkout has commits that {to} does not have, so going to it would lose them. "
            "An update goes forward only."]}
    if not ahead:
        newer = [t for t in targets if not git.ok("merge-base", "--is-ancestor", "HEAD", t)]
        if newer or (current is None and branch):
            published = [r.strip() for r in git.out("branch", "--remotes", "--contains", "HEAD").splitlines()
                         if "->" not in r]          # not origin/HEAD, which only points at a branch
            if published and releases:          # a clone of main after a release, with nothing of its own: the next one
                return {"state": "current", "lines": [
                    f"This checkout is at a commit of {published[0]} that came after the newest release, {releases[-1]}. "
                    "The next release will hold it: ./stevinctl update moves it there once it is out."]}
            return {"state": "refused", "lines": [
                f"This checkout{f' follows the branch {branch} and' if branch else ''} has commits that no release has, "
                f"so it is not an installation from a release: {'git pull' if branch else 'git'} moves it."]}
        lines = [f"Stevin {name} is the newest release."]
        candidates = [t for t in after if is_rc(t)] if to is None and not on_rc else []
        if candidates:
            lines.append(f"A release candidate is out, {candidates[-1]}: ./stevinctl update --to {candidates[-1]} tries it.")
        return {"state": "current", "lines": lines}
    tag = ahead[-1]
    count = git.out("rev-list", "--count", f"HEAD..{tag}")
    lines = [f"Stevin {name} → {tag} ({count} commit{'' if count == '1' else 's'})."]
    repo = repository(git.root)
    if repo:
        lines.append(f"What changed: https://github.com/{repo}/releases/tag/{tag}")
    old, new = toolchain_at(git, None), toolchain_at(git, tag)
    if old != new:
        lines.append(f"Lean and Mathlib go from {old} to {new}: setup downloads Lean (about 1 GB) and Mathlib's built "
                     "files (about 6 GB, from cache.mathlib.org), which can take an hour. "
                     f"Mathlib for {old} is replaced.")
    else:
        lines.append(f"Lean and Mathlib stay at {old}.")
    lines.append("Your pages, your key, your settings and your consent stay as they are.")
    if branch and branch != RELEASE_BRANCH:
        lines.append(f"This checkout leaves the branch {branch} for the release (git switch {branch} goes back).")
    return {"state": "update", "lines": lines, "tag": tag, "from": name, "head": head, "branch": branch}


def repository(root: Path) -> str:
    """The public repository the releases are on (config/indexes.toml's `repo`), or ""."""
    m = re.search(r'^repo = "([^"]*)"', (root / "config" / "indexes.toml").read_text(), re.M)
    return m[1] if m else ""


def systemctl(*args: str) -> subprocess.CompletedProcess:
    cmd = os.environ.get("STEVIN_SYSTEMCTL", "systemctl")    # tests put a stand-in here
    try:
        return subprocess.run([cmd, "--user", *args], capture_output=True, text=True)
    except FileNotFoundError:
        return subprocess.CompletedProcess([cmd], 127, "", "")


def running(root: Path) -> bool:
    """Whether a service of this installation runs: a live pid in .run/."""
    for f in (root / ".run").glob("*.pid"):
        try:
            os.kill(int(f.read_text().strip()), 0)
            return True
        except (ValueError, OSError):
            continue
    return False


def main(argv: list[str] | None = None, root: Path = ROOT, origin: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog="./stevinctl update", description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="say what an update would do, and change nothing")
    ap.add_argument("--to", metavar="TAG", help="this release rather than the newest")
    ap.add_argument("--yes", action="store_true", help="update without asking")
    ap.add_argument("--adopt", action="store_true", help=argparse.SUPPRESS)    # setup's: a downloaded release made a checkout
    a = ap.parse_args(argv)
    if a.adopt:
        done, said = adopt(root, origin)
        if said:
            print(said if done else f"setup: this folder stays without git, since {said}; ./stevinctl update needs a "
                                    "git clone (README.md).")
        return 0 if done else 1
    if a.to is not None and not TAG.fullmatch(a.to):
        print(f"update: {a.to} is not a release (YYYY.MM or YYYY.MM-rcN)")
        return 2
    git = Git(root)
    if a.check and not (root / ".git").exists():
        print(f"This folder is a downloaded release ({tag_of(version(root))}) without git: ./stevinctl update first "
              "makes it a git checkout of that release, then looks for a later one.")
        return 0
    done, said = adopt(root, origin)                   # its own .git: never a repository around the folder
    if not done:
        print(f"update: this folder is not a git checkout and cannot be made one, since {said}. Install the new "
              "release with git clone (README.md); your pages are in server/pages/ to copy over.")
        return 2
    if said:
        print(said)
    url = git.run("remote", "get-url", "origin", check=False).stdout.strip()
    f = git.run("fetch", "--quiet", "--tags", "origin", check=False)
    if f.returncode != 0:
        why = (f.stderr.strip().splitlines() or ["no answer"])[-1]
        print(f"update: the releases could not be fetched from {url or 'origin (none is set)'}: {why}")
        return 4
    p = plan(git, a.to)
    for line in p["lines"]:
        print(line)
    if p["state"] != "update":
        return 0 if p["state"] == "current" else 2
    unit = systemctl("is-enabled", "--quiet", UNIT).returncode == 0
    was = running(root) or systemctl("is-active", "--quiet", UNIT).returncode == 0
    if was:
        print("Stevin is stopped while it updates: a job an agent is doing now stops; ask again on the page afterwards.")
    if a.check:
        return 0
    if not a.yes:
        if not sys.stdin.isatty():
            print("update: no terminal to ask at; ./stevinctl update --yes updates without asking.")
            return 3
        if input(f"Update to {p['tag']} now? [y/N] ").strip().lower() not in ("y", "yes"):
            print("update: nothing was changed.")
            return 3
    stevinctl = str(root / "stevinctl")
    if unit:
        systemctl("stop", UNIT)
    subprocess.run([stevinctl, "stop"], cwd=root, capture_output=True)
    c = (git.run("merge", "--quiet", "--ff-only", p["tag"], check=False) if p["branch"] == RELEASE_BRANCH
         else git.run("checkout", "--quiet", "--detach", p["tag"], check=False))
    if c.returncode != 0:
        print(f"update: {p['tag']} could not be checked out: {c.stderr.strip()}; Stevin stays at {p['from']}.")
        restart(root, unit, was)
        return 1
    print(f"\nStevin's code is at {p['tag']}; setup now brings the rest up to it.")
    if subprocess.run([stevinctl, "setup", "--no-start"], cwd=root).returncode != 0:
        print(f"\nupdate: setup stopped. Run ./stevinctl setup again: it goes on where it stopped. To go back to "
              f"{p['from']} instead: git checkout --detach {p['head'][:12]} && ./stevinctl setup")
        return 1
    restart(root, unit, was)
    print(f"\nStevin is updated to {p['tag']}.")
    return 0


def restart(root: Path, unit: bool, was: bool) -> None:
    """Stevin started again as it ran before: through its systemd user unit where it has one, which `./stevinctl
    status` follows; not at all when it was not running."""
    if not was:
        print("Stevin was not running; ./stevinctl start starts it.")
    elif unit:
        systemctl("start", "--no-block", UNIT)
        print("Stevin is starting; ./stevinctl status says how far it is.")
    else:
        subprocess.run([str(root / "stevinctl"), "start"], cwd=root)


if __name__ == "__main__":
    sys.exit(main())
