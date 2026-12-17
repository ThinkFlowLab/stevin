#!/usr/bin/env python3
"""The pids of this installation's processes whose command line matches a pattern: `stevin_pids` in scripts/lib.sh.

    python3 scripts/stevin_pids.py <regex> <caller's pid> line|prog <checkout> <its slow-suite copies>

`line` matches the whole command line, `prog` the program's name alone. Reads /proc directly and leaves out three
things (scripts/README.md, *Matching processes*): this helper and the script that called it, whose command lines hold
the pattern; a shell running a `-c` string, which holds it too; and a process of another account (its cwd unreadable)
or of another installation of this account (its cwd under that one's checkout or slow-suite copies). Standard library
only."""

from __future__ import annotations

import glob
import os
import re
import sys

SHELLS = {"bash", "sh", "dash", "zsh", "ksh", "ash"}


def under(path: str, roots: set[str]) -> bool:
    return any(path == r or path.startswith(r + "/") for r in roots)


def ppid_of(pid: str, proc: str = "/proc") -> str | None:
    try:
        # "pid (comm) state ppid …", and comm may hold spaces and parentheses
        stat = open(f"{proc}/{pid}/stat").read()
        return stat[stat.rindex(")") + 2:].split()[1]
    except (OSError, ValueError, IndexError):
        return None


def ancestors(*starts: str, proc: str = "/proc") -> set[str]:
    """The given pids and every parent of theirs up to init."""
    ours: set[str] = set()
    for start in starts:
        pid: str | None = start
        while pid and pid not in ("0", "1") and pid not in ours:
            ours.add(pid)
            pid = ppid_of(pid, proc)
    return ours


def installations(root: str, box: str, home: str) -> tuple[set[str], set[str]]:
    """(this installation's directories, the other installations' of this account)."""
    mine = {os.path.realpath(root), os.path.realpath(box)}
    others = {os.path.realpath(p) for p in [f"{home}/stevin", f"{home}/stevin-box", *glob.glob(f"{home}/stevin-wt/*"),
                                            *glob.glob(f"{home}/stevin-box-*")]} - mine
    return mine, others


def matches(rx: re.Pattern, how: str, mine: set[str], others: set[str], ours: set[str], proc: str = "/proc"):
    """The pids under `proc` that match, as `stevin_pids` reports them."""
    for pid in os.listdir(proc):
        if not pid.isdigit() or pid in ours:
            continue
        try:
            argv = [a for a in open(f"{proc}/{pid}/cmdline", "rb").read().decode("utf-8", "replace").split("\0") if a]
        except OSError:
            continue                                  # it went away, or is not ours
        if not argv:
            continue                                  # a kernel thread
        if os.path.basename(argv[0]) in SHELLS and "-c" in argv[1:2]:
            continue
        try:
            cwd = os.path.realpath(os.readlink(f"{proc}/{pid}/cwd"))
        except OSError:
            continue                                  # another account's: not ours to see
        if under(cwd, others) and not under(cwd, mine):
            continue                                  # another installation of this account's
        if rx.search(os.path.basename(argv[0]) if how == "prog" else " ".join(argv)):
            yield pid


def main(argv: list[str]) -> int:
    if len(argv) != 5 or argv[2] not in ("line", "prog"):
        print(__doc__, file=sys.stderr)
        return 2
    pattern, me, how, root, box = argv
    try:
        rx = re.compile(pattern)
    except re.error as e:
        print(f"stevin_pids: {pattern!r} is not a regex: {e}", file=sys.stderr)
        return 1
    mine, others = installations(root, box, os.path.expanduser("~"))
    # both this helper and the script that called it: the helper is handed the pattern on its own command line, so
    # without this it reports itself as a match every time
    for pid in matches(rx, how, mine, others, ancestors(me, str(os.getpid()))):
        print(pid)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
