"""The check for updates (R-268, doc/spec/7-platform/tiers-and-install.md): whether a release after this installation's
own is out, for the page's notice, which names it and the command that updates (`./stevinctl update`).

The workspace server asks once a day, and only under the consent "Check for updates" (invariant 6): through the
egress gateway, which builds the request to GitHub's list of releases from config/egress.toml and refuses it without
that consent. What it knows is kept in `.run/release-check.json`, so that a restart does not ask again; the release
whose notice was dismissed in `.run/release-seen`, on the server, so that the tablet and the computer show it once.
Not on a hosted account (`[instance] public_origin`): its person does not update the installation.

The page never updates Stevin itself: an update stops the server the page talks to and runs setup, which may ask at a
terminal.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from server import update

STATE = "release-check.json"
SEEN = "release-seen"
DAY_S = 86400
RETRY_S = 3600              # a check that failed (the gateway down, GitHub not answering) is tried again after an hour


def under_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def hosted(cfg: dict) -> bool:
    return bool((cfg.get("instance") or {}).get("public_origin"))


def newest(own_version: str, releases: list) -> dict | None:
    """The newest release after the installation's version, by the rule of `./stevinctl update`: a release candidate
    only for an installation on one. {"tag", "url"} or None."""
    own = update.tag_of(own_version)
    if not update.TAG.fullmatch(own):
        return None
    after = [r for r in releases if isinstance(r, dict) and not r.get("draft") and isinstance(r.get("tag_name"), str)
             and update.TAG.fullmatch(r["tag_name"]) and (update.is_rc(own) or not update.is_rc(r["tag_name"]))
             and update.order(r["tag_name"]) > update.order(own)]
    if not after:
        return None
    best = max(after, key=lambda r: update.order(r["tag_name"]))
    url = best.get("html_url")
    return {"tag": best["tag_name"], "url": url if isinstance(url, str) and url.startswith("https://github.com/") else None}


def read_state(run_dir: Path) -> dict:
    try:
        d = json.loads((run_dir / STATE).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(run_dir: Path, state: dict) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    tmp = run_dir / f".{STATE}.tmp"
    tmp.write_text(json.dumps(state))
    os.replace(tmp, run_dir / STATE)


def due(state: dict, now: float) -> bool:
    """Never asked, or a day since the last answer, or an hour since a failure."""
    if not state.get("at"):
        return True
    return now - float(state["at"]) >= (RETRY_S if state.get("error") else DAY_S)


def ask(egress, repo: str, now: float | None = None) -> dict:
    """One check through the gateway: the state to keep, {"at", "releases": [{tag_name, draft, prerelease, html_url}]}
    or {"at", "error"}."""
    now = time.time() if now is None else now
    r = egress.paper("releases", repo, "releases")
    if r.get("status") != 200:
        return {"at": now, "error": str(r.get("error") or f"answer {r.get('status')}")}
    try:
        got = json.loads(r["body"])
    except ValueError:
        return {"at": now, "error": "the answer was not JSON"}
    if not isinstance(got, list):
        return {"at": now, "error": "the answer was not a list of releases"}
    keep = ("tag_name", "draft", "prerelease", "html_url")
    return {"at": now, "releases": [{k: x.get(k) for k in keep} for x in got if isinstance(x, dict)]}


def read_seen(run_dir: Path) -> str | None:
    try:
        return (run_dir / SEEN).read_text().strip() or None
    except OSError:
        return None


def write_seen(run_dir: Path, tag: str) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / SEEN).write_text(tag + "\n")


def notice(run_dir: Path, own_version: str, root: Path, wsl: bool) -> dict:
    """What the page shows: {} when no later release is known, else {"tag", "url", "seen", "own", "dir", "wsl"}; `dir` is
    the installation's folder as the person types it (~ for the home folder)."""
    best = newest(own_version, read_state(run_dir).get("releases") or [])
    if not best:
        return {}
    home = str(Path.home())
    d = str(root)
    d = "~" + d[len(home):] if d == home or d.startswith(home + "/") else d
    return {**best, "seen": read_seen(run_dir) == best["tag"], "own": update.tag_of(own_version), "dir": d, "wsl": wsl}
