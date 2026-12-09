"""hosted/update.sh at the start of a new history: an account's checkout moves once onto a main whose one root was made
from exactly the commit the checkout is at, keeping every file git ignores; in every other case it is left alone."""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.org", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *args], env=ENV, check=True,
                          capture_output=True, text=True).stdout.strip()


def write(repo, files):
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def commit(repo, files, message):
    write(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


PUBLIC = {".gitignore": "pages/\n*.local.toml\n", "server/app.py": "print(1)\n", "uv.lock": "lock\n"}
PRIVATE = {"doc/plan/split.md": "the plan\n"}


@pytest.fixture
def checkout(tmp_path):
    """An account's checkout of the old history, at its newest commit, with what an installation keeps beside it."""
    old = tmp_path / "old"
    git(tmp_path, "init", "-q", "-b", "main", str(old))
    commit(old, {**PUBLIC, **PRIVATE}, "first")
    commit(old, {"server/app.py": "print(2)\n"}, "second")
    write(old, {"pages/board/1.jsonl": "{}\n", "config/endpoints.local.toml": "[proxy]\n", "notes.txt": "mine\n"})
    return old


def new_main(tmp_path, made_from, subject=None):
    """The new history: one commit of the public files, named after the commit it was made from."""
    new = tmp_path / "new"
    git(tmp_path, "init", "-q", "-b", "main", str(new))
    commit(new, {**PUBLIC, "server/app.py": "print(2)\n"}, subject or f"Stevin, from old-records@{made_from}")
    return new


def fetch(checkout, repo):
    git(checkout, "fetch", "-q", str(repo), "main")
    return git(checkout, "rev-parse", "FETCH_HEAD")


def history_of(checkout, ref):
    script = ("source <(sed -n '/^history_of()/,/^}/p' hosted/update.sh); as_user() { shift; \"$@\"; }; "
              f"history_of someone {checkout} {ref}")
    return subprocess.run(["bash", "-c", script], cwd=ROOT, env=ENV, capture_output=True, text=True,
                          check=True).stdout.strip()


def test_a_checkout_at_the_commit_the_new_history_was_made_from_moves_onto_it_and_keeps_what_git_ignores(checkout, tmp_path):
    ref = fetch(checkout, new_main(tmp_path, git(checkout, "rev-parse", "HEAD")))
    assert history_of(checkout, ref) == "new"
    # what update_one runs for it
    assert 'reset -q --keep "$ref"' in (ROOT / "hosted" / "update.sh").read_text()
    git(checkout, "reset", "-q", "--keep", ref)
    assert git(checkout, "rev-parse", "HEAD") == ref
    assert not (checkout / "doc/plan/split.md").exists()                  # what only the old history tracked goes
    assert (checkout / "pages/board/1.jsonl").read_text() == "{}\n"       # the records stay
    assert (checkout / "config/endpoints.local.toml").exists()
    assert (checkout / "notes.txt").read_text() == "mine\n"               # an untracked file stays too
    assert git(checkout, "status", "--porcelain", "--untracked-files=no") == ""
    # from then on an ordinary fast-forward
    new = tmp_path / "new"
    commit(new, {"server/app.py": "print(3)\n"}, "third")
    assert history_of(checkout, fetch(checkout, new)) == "same"


def test_a_checkout_behind_that_commit_is_left_alone(checkout, tmp_path):
    ref = fetch(checkout, new_main(tmp_path, git(checkout, "rev-parse", "HEAD")))
    git(checkout, "reset", "-q", "--keep", "HEAD~1")
    assert history_of(checkout, ref).startswith("foreign: main's new history was made from")


def test_a_checkout_with_a_tracked_file_changed_is_left_alone_but_the_lock_files_do_not_count(checkout, tmp_path):
    ref = fetch(checkout, new_main(tmp_path, git(checkout, "rev-parse", "HEAD")))
    write(checkout, {"uv.lock": "a mirror's addresses\n"})
    assert history_of(checkout, ref) == "new"
    write(checkout, {"server/app.py": "print('changed')\n"})
    assert history_of(checkout, ref) == "foreign: a tracked file is changed in this checkout"


@pytest.mark.parametrize("subject", ["Initial commit", "Stevin, from old-records@abc123"])
def test_a_new_history_that_names_no_commit_it_was_made_from_is_left_alone(checkout, tmp_path, subject):
    ref = fetch(checkout, new_main(tmp_path, "", subject=subject))
    assert history_of(checkout, ref).startswith("foreign: main has no history in common")


def test_a_main_that_shares_history_is_a_fast_forward(checkout, tmp_path):
    ahead = tmp_path / "ahead"
    git(tmp_path, "clone", "-q", str(checkout), str(ahead))
    commit(ahead, {"server/app.py": "print(4)\n"}, "fourth")
    assert history_of(checkout, fetch(checkout, ahead)) == "same"
