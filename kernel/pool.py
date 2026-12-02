"""A pool of Lean runs shared by every account's kernel on one machine.

Where each account on a machine runs its own kernel with its own slots, nothing else bounds the machine as a whole:
five users starting a large tree at once would run 5 × 32 Lean runs on 128 threads. A Lean run takes a token
from the pool before its slot's run and waits for one otherwise. The pool is `size` lock files in a directory every
account can reach (`[kernel] pool_dir`, mode 1777); a token is an exclusive `flock` on one of them, so a kernel that dies
gives its tokens back with its file descriptors, and no daemon keeps the count. Off when no directory is set.

A lock file belongs to the account that made it first, mode 0644 under its umask, and in a sticky directory the kernel
refuses `O_CREAT` on another user's file (`fs.protected_regular`). `flock` needs no write access, so every file is
opened read-only and created only when it is missing (else the self-test fails on another account's file).

A run takes about 0.75 GB with 16 at once, the 6 GiB of Mathlib's oleans shared; 64 runs fit in 247 GiB many times
over."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import os
import random
from pathlib import Path


class LeanPool:
    def __init__(self, directory: str | Path, size: int = 64, *, poll_s: float = 0.1):
        self.dir = Path(directory).expanduser()
        self.size = max(1, int(size))
        self.poll_s = poll_s
        self.dir.mkdir(parents=True, exist_ok=True)
        self.waiting = 0
        self.held: list[list[int]] = []         # this kernel's tokens, each a list of its file descriptor, so that one can change

    def _open(self, i: int) -> int:
        p = self.dir / f"run-{i:03d}.lock"
        try:
            return os.open(p, os.O_RDONLY)
        except FileNotFoundError:
            try:
                return os.open(p, os.O_RDONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                return os.open(p, os.O_RDONLY)

    def _try(self) -> int | None:
        for i in random.sample(range(self.size), self.size):
            fd = self._open(i)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                os.close(fd)
        return None

    @contextlib.asynccontextmanager
    async def token(self):
        fd = self._try()
        if fd is None:
            self.waiting += 1
            try:
                while (fd := self._try()) is None:
                    await asyncio.sleep(self.poll_s)
            finally:
                self.waiting -= 1
        slot = [fd]
        self.held.append(slot)
        try:
            yield
        finally:
            self.held.remove(slot)
            if slot[0] >= 0:
                fcntl.flock(slot[0], fcntl.LOCK_UN)
                os.close(slot[0])

    def suspend(self) -> int:
        """A hold: this kernel's frozen runs give their tokens back, so that one account's hold stalls no other's Lean (race
        G3). They count for nothing while frozen: their memory stays, their CPU does not. Returns how many."""
        n = 0
        for slot in self.held:
            if slot[0] >= 0:
                fcntl.flock(slot[0], fcntl.LOCK_UN)
                os.close(slot[0])
                slot[0] = -1
                n += 1
        return n

    async def resume(self) -> None:
        """Every suspended run takes a token again, waiting as a new run does, before its unit is thawed."""
        for slot in self.held:
            while slot[0] < 0:
                fd = self._try()
                if fd is not None:
                    slot[0] = fd
                else:
                    await asyncio.sleep(self.poll_s)

    def in_use(self) -> int:
        """How many tokens are held now, by every account (a probe of each file)."""
        n = 0
        for i in range(self.size):
            p = self.dir / f"run-{i:03d}.lock"
            if not p.exists():
                continue
            fd = os.open(p, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            except BlockingIOError:
                n += 1
            finally:
                os.close(fd)
        return n
