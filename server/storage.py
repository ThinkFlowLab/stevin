"""One storage budget for the installation, and a hold on agent work when the workspace's data grows by a set share of it
while the mathematician is away (R-112, doc/spec/6-runtime/money-and-storage.md; the money hold's twin, server/spending.py).

    load / save        config/storage.toml (ignored by git; the gear's panel and `./stevinctl storage` write it): the budget in GB,
                       whether the hold is on, its share of the budget; every change a line of logs/storage.jsonl. Without
                       the file: 10 GB and the hold on at 10%.
    measure            what the workspace has written as it is used, on disk: the pages (logs, audio, kept outputs, the
                       trash), the Librarian's corpus, the logs, and the run directories of the sandbox and the workspace's
                       own kernel. Not what the author installs (Mathlib, the virtual environments, images, models).
    decide             the rule, pure: held at the share since the last checkpoint, or at the budget itself.
    Storage            the state the server keeps: what is used, what was used at the last checkpoint, the hold.

Nothing here deletes anything: a hold asks the mathematician, as the money hold does."""

from __future__ import annotations

import json
import os
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORAGE = ROOT / "config" / "storage.toml"
LOG = ROOT / "logs" / "storage.jsonl"
DEFAULT_GB = 10.0
DEFAULT_PERCENT = 10.0
GB = 2**30


def storage_path() -> Path:
    return Path(os.environ["STORAGE_FILE"]) if os.environ.get("STORAGE_FILE") else STORAGE


def load(path: Path | None = None) -> dict:
    """{budget_gb, hold, hold_percent}: the file's, else the defaults, each checked."""
    path = path or storage_path()
    try:
        raw = tomllib.loads(path.read_text()).get("storage") or {}
    except (OSError, ValueError):
        raw = {}
    gb, pct = raw.get("budget_gb"), raw.get("hold_percent", DEFAULT_PERCENT)
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)        # noqa: E731
    return {"budget_gb": float(gb) if num(gb) and gb > 0 else DEFAULT_GB, "hold": raw.get("hold", True) is not False,
            "hold_percent": float(pct) if num(pct) and 0 < pct <= 100 else DEFAULT_PERCENT}


def valid_change(change: object) -> str | None:
    if not isinstance(change, dict) or not change or any(k not in ("budget_gb", "hold", "hold_percent") for k in change):
        return "need some of budget_gb (gigabytes), hold (true or false), hold_percent (1 to 100)"
    g, h, p = change.get("budget_gb"), change.get("hold"), change.get("hold_percent")
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)        # noqa: E731
    if "budget_gb" in change and not (num(g) and 0 < g <= 100_000):
        return "budget_gb must be gigabytes, more than 0"
    if "hold" in change and not isinstance(h, bool):
        return "hold must be true or false"
    if "hold_percent" in change and not (num(p) and 0 < p <= 100):
        return "hold_percent must be between 1 and 100"
    return None


def save(change: dict, *, path: Path | None = None, log: Path | None = None, who: str = "?") -> dict:
    path = path or storage_path()
    log = log or (LOG if path == STORAGE else path.with_suffix(".jsonl"))
    before = load(path)
    now = {**before, **{k: (float(v) if k != "hold" else bool(v)) for k, v in change.items()}}
    body = ["# How much the workspace may write (R-112), written by the workspace (server/storage.py).",
            "# budget_gb: what the workspace's data may take on disk; hold_percent: the share of it the agents may add between",
            "# two actions of yours before all their work, running programs included, is held until you say continue or",
            "# cancel; hold = false: never. Nothing is ever deleted to make room.",
            "[storage]", f"budget_gb = {now['budget_gb']:g}", f"hold = {'true' if now['hold'] else 'false'}",
            f"hold_percent = {now['hold_percent']:g}"]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(body) + "\n")
    tmp.replace(path)
    changed = {k: now[k] for k in now if now[k] != before[k]}
    if changed:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "who": who, "changed": changed, "storage": now}) + "\n")
    return now


def roots(pages_root: Path, root: Path = ROOT) -> dict[str, Path]:
    """What is counted, by name (the names the gear's panel shows)."""
    return {"pages": Path(pages_root), "corpus": root / "corpus", "logs": root / "logs", "runs": root / ".run"}


def disk_bytes(path: Path) -> int:
    """What a directory holds on disk (blocks, so a sparse file counts for what it takes)."""
    total, todo = 0, [str(path)]
    while todo:
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_blocks * 512
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def measure(where: dict[str, Path]) -> dict[str, int]:
    return {name: disk_bytes(p) for name, p in where.items()}


def decide(used: int, at_checkpoint: int, settings: dict) -> str | None:
    """Why all agent work must be held now, or None: "budget" at the budget itself; "share" when the data grew by the
    set share of the budget since the mathematician last acted (the hold on). Pure."""
    budget = settings["budget_gb"] * GB
    if used >= budget:
        return "budget"
    if settings["hold"] and used - at_checkpoint >= settings["hold_percent"] / 100 * budget:
        return "share"
    return None


class Storage:
    """The server's state of the storage budget. `tick` measures and returns a new hold when one begins; a checkpoint
    while held changes nothing (only the answer to the hold releases it, as with money)."""

    def __init__(self, pages_root: Path, *, path: Path | None = None, root: Path = ROOT):
        self.where = roots(pages_root, root)
        self.path = path
        self.by: dict[str, int] = {}
        self.used = 0
        self.at_checkpoint: int | None = None
        self.held: dict | None = None

    def settings(self) -> dict:
        return load(self.path)

    def tick(self) -> dict | None:
        self.by = measure(self.where)
        self.used = sum(self.by.values())
        if self.at_checkpoint is None:
            self.at_checkpoint = self.used
        if self.held:
            return None
        reason = decide(self.used, self.at_checkpoint, self.settings())
        if reason:
            self.held = {"reason": reason, "at": time.time(), "since_checkpoint": self.used - self.at_checkpoint, "used": self.used}
            return self.held
        return None

    def checkpoint(self) -> None:
        if not self.held:
            self.at_checkpoint = self.used

    def release(self) -> None:
        """Continue or cancel: the hold is lifted and the count starts again from here."""
        self.held = None
        self.at_checkpoint = self.used

    def report(self) -> dict:
        s = self.settings()
        budget = s["budget_gb"] * GB
        return {"used": self.used, "budget": int(budget), "percent": round(100 * self.used / budget, 1) if budget else None,
                "since_checkpoint": self.used - (self.at_checkpoint or self.used), "held": self.held, "by": self.by, **s}


def main(argv: list[str] | None = None) -> int:
    """./stevinctl storage [show] · budget <GB> · hold <percent>|off|on"""
    import sys
    a = list(sys.argv[1:] if argv is None else argv) or ["show"]
    change: dict | None = None
    isnum = lambda x: x.replace(".", "", 1).isdigit()            # noqa: E731
    if len(a) == 2 and a[0] == "budget":
        change = {"budget_gb": float(a[1])} if isnum(a[1]) else {}
    elif len(a) == 2 and a[0] == "hold":
        change = {"hold": False} if a[1] == "off" else {"hold": True} if a[1] == "on" else \
            ({"hold": True, "hold_percent": float(a[1])} if isnum(a[1]) else {})
    elif a != ["show"]:
        change = {}
    if change is not None:
        why = valid_change(change)
        if why:
            print(f"usage: ./stevinctl storage [show] | budget <GB> | hold <percent>|on|off  ({why})")
            return 2
        save(change, who="./stevinctl storage " + " ".join(a))
        print("written; the workspace server reads it at its next measure")
    s = load()
    by = measure(roots(ROOT / "server" / "pages"))
    used = sum(by.values())
    print(f"storage ({storage_path()}): {used / GB:.2f} of {s['budget_gb']:g} GB ({100 * used / (s['budget_gb'] * GB):.1f}%) · "
          + " · ".join(f"{k} {v / 2**20:.0f} MB" for k, v in sorted(by.items(), key=lambda kv: -kv[1])) + " · "
          + (f"all agent work held when it writes {s['hold_percent']:g}% of the budget while you are away" if s["hold"] else "no hold"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
