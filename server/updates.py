"""Updates when the mathematician is away (R-143; `hosted/update.sh --when-idle`).

The updater asks GET /api/idle whether an installation may be restarted: no action of the mathematician for a while and
no job at work on any page. After the restart every open page sees another commit in the socket's hello and reloads, and
GET /api/changes lists what changed since the notice the mathematician last dismissed. That commit is kept here, in
`.run/update-seen`, not in the browser: one installation is one person, who may read it on the tablet and the computer, and
several updates while they are away add up to one notice, since the notice is acknowledged only when it is dismissed.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

SEEN = "update-seen"
MAX_SUBJECTS = 30
HEX = re.compile(r"[0-9a-f]{7,40}")


def chair_pending(st: dict) -> bool:
    """The mathematician spoke to the Chair and its answer has not come: the thread ends on a `say`."""
    thread = [e for e in st.get("thread") or [] if e.get("role") != "notice"]      # a notice answers nobody
    return bool(thread) and thread[-1].get("type") == "say"


def read_seen(run_dir: Path) -> str | None:
    try:
        s = (run_dir / SEEN).read_text().strip()
    except OSError:
        return None
    return s if HEX.fullmatch(s) else None


def write_seen(run_dir: Path, commit: str) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    tmp = run_dir / f"{SEEN}.tmp"
    tmp.write_text(commit + "\n")
    tmp.replace(run_dir / SEEN)


def first_seen(run_dir: Path, commit: str | None) -> None:
    """At startup: an installation that never kept a commit starts at the one it runs, so its first page shows no notice."""
    if commit and read_seen(run_dir) is None:
        write_seen(run_dir, commit)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)


def changes(root: Path, seen: str | None, head: str | None) -> dict:
    """The subjects of the commits after `seen` up to `head`, newest first, at most MAX_SUBJECTS and how many more. Empty
    when either is unknown, or `seen` is not an ancestor of `head` (history rewritten): the notice then names the version only."""
    out = {"subjects": [], "more": 0}
    if not (seen and head and HEX.fullmatch(seen) and HEX.fullmatch(head)) or seen == head:
        return out
    try:
        if _git(root, "merge-base", "--is-ancestor", seen, head).returncode != 0:
            return out
        r = _git(root, "log", "--first-parent", "--format=%s", f"{seen}..{head}")
    except (OSError, subprocess.TimeoutExpired):
        return out
    if r.returncode != 0:
        return out
    subjects = [s for s in r.stdout.splitlines() if s.strip()]
    return {"subjects": subjects[:MAX_SUBJECTS], "more": max(0, len(subjects) - MAX_SUBJECTS)}


def release_at(root: Path, head: str | None) -> dict | None:
    """The release the running commit is, by its tag (YYYY.MM or YYYY.MM-rcN, the newest when several), with the
    address of its notes on the repository config/indexes.toml names: {"tag", "url"}, or None between releases."""
    from server import update as rel
    if not (head and HEX.fullmatch(head)):
        return None
    try:
        r = _git(root, "tag", "--points-at", head)
    except (OSError, subprocess.TimeoutExpired):
        return None
    tags = [t for t in r.stdout.split() if rel.TAG.fullmatch(t)] if r.returncode == 0 else []
    if not tags:
        return None
    tag = max(tags, key=rel.order)
    try:
        repo = rel.repository(root)
    except OSError:
        repo = ""
    return {"tag": tag, "url": f"https://github.com/{repo}/releases/tag/{tag}" if repo else ""}


def verdict(status: str, reply: str, idle_min: float) -> tuple[bool, str]:
    """hosted/update.sh --when-idle's choice from GET /api/idle's HTTP status and body: (update now?, why, for its log).
    A server that does not answer (status 000) is nobody's page, so it is updated. One that answers without /api/idle
    runs code older than R-143 and cannot say whether it is used: it is left for an update by hand."""
    import json
    if status == "000":
        return True, "the server does not answer"
    if status == "404":
        return False, "its server is older than /api/idle: update it once by hand (hosted/update.sh <account>) at a quiet hour"
    try:
        d = json.loads(reply)
        idle, busy = int(d["idleS"]), d.get("busy") or []
    except (ValueError, TypeError, KeyError):
        return False, f"/api/idle answered {status} with no verdict in it"
    if busy:
        return False, "at work on " + ", ".join(f"{b['board']}/{b['page']} ({', '.join(b.get('why') or [])})" for b in busy)
    if idle < idle_min * 60:
        return False, f"last action {idle // 60} min ago"
    return True, f"idle {idle // 60} min, nothing at work"


if __name__ == "__main__":       # python3 -I server/updates.py verdict <min> <status> < body: prints why, exits 0 to update, 1 to wait
    import sys
    if sys.argv[1:2] != ["verdict"] or len(sys.argv) != 4:
        sys.exit("usage: updates.py verdict <idle minutes> <http status> < body")
    ok, why = verdict(sys.argv[3], sys.stdin.read(), float(sys.argv[2]))
    print(why)
    sys.exit(0 if ok else 1)
