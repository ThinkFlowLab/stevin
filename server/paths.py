"""A file path built from a name Stevin did not choose itself: a route's input, an archive's manifest, a record, a
service's reply, a program's request. Every such path is built here, where it is built, and never left to a caller's
check, so that the check is visible at the line that uses the path whoever the caller is.

`inside(base, *names)` joins a directory and names, each of which must be one entry of the directory above it (not
empty, no `/` or `\\`, not `.` or `..`, no NUL), and refuses the result unless it lies strictly inside `base` once
normalised. The second check repeats the first on purpose: it is the form a reader, and a static analyser such as
CodeQL, recognises at a glance. A refusal is a `ValueError`, which a route turns into a 400 and a worker into a
skipped item."""

from __future__ import annotations

import os
from pathlib import Path

_BAD_IN_NAME = ("/", "\\", "\x00")


def one_entry(name: object) -> bool:
    """Whether `name` names one entry of a directory: a non-empty string, not `.` or `..`, without a separator or NUL."""
    return isinstance(name, str) and name not in ("", ".", "..") and not any(c in name for c in _BAD_IN_NAME)


def inside(base: str | os.PathLike, *names: str) -> Path:
    """`base/names…` as an absolute path, or `ValueError` when a name is not one entry or the result leaves `base`.
    Symbolic links are not followed: a link Stevin made inside `base` (a shared Mathlib, a page root elsewhere) stays
    usable, and no name given here can make one."""
    for n in names:
        if not one_entry(n):
            raise ValueError(f"not a single file or folder name: {n!r}")
    root = os.path.normpath(os.path.abspath(os.fspath(base)))
    full = os.path.normpath(os.path.join(root, *names))
    if not full.startswith(root + os.sep):
        raise ValueError(f"{full!r} is not inside {root!r}")
    return Path(full)
