"""One process at a time over a short read-change-write: `held(path)` takes an exclusive lock on the lock file `path`
(created if missing) and holds it until the block ends, waiting as long as another process holds it.

`flock` where the system has `fcntl` (Linux, macOS), released when the file is closed. Windows has no `fcntl`: there
`msvcrt.locking` locks the lock file's first byte, which excludes every other process that locks it the same way, and is
undone before the file is closed. The kernel is Linux only and keeps its own `flock` (`kernel/pool.py`).

Standard library only: the central log imports it, and the kernel and sandbox services import the central log."""

from __future__ import annotations

import contextlib
import errno
from pathlib import Path
from typing import Iterator

try:
    import fcntl
except ImportError:          # Windows
    fcntl = None
    import msvcrt


@contextlib.contextmanager
def held(path: Path | str) -> Iterator[None]:
    with open(path, "a") as f:
        if fcntl is not None:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield
            return
        f.seek(0)            # msvcrt.locking locks from the file's position: always byte 0, whatever the file holds
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                break
            except OSError as e:
                # LK_LOCK gives up after ten tries a second apart; the holder's step is short, so wait on
                if e.errno not in (errno.EDEADLK, errno.EACCES):
                    raise
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
