"""The second backend: a container, for the tools that have no wheel (SageMath, GAP, PARI/GP, Maxima, Singular).

The argv is a fixed template. The image comes from the configuration, never from a request: this service holds the
right to talk to dockerd, which is root. No network, the memory cap with swap equal to it (so none), a pid cap, a
read-only root, every capability dropped, the plain user, one writable directory. Pure except `Docker.run`.

Rootless Docker (dockerd run by the user, the Docker context `rootless` naming its socket) shifts user IDs: the container's uid 0 is the
user on the host, and any other uid a subordinate ID that owns nothing, so the bind-mounted work directory is writable
only by uid 0. There the container runs as 0:0, which is the plain user outside, every capability still dropped
(`Docker.user`).
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from sandbox.chain import Limits
from sandbox.supervise import disk_bytes

SAGE = "/home/sage/sage/sage"       # the image's PATH entry is a symlink to it
# language -> (file name, command inside the image); `sage -sh -c` sets the tools' environment. Each command keeps two
# promises an agent's program relies on (its last line is one JSON object): a long line is printed whole, where GAP and
# Maxima break it at 80 columns, and a program that fails exits non-zero, where PARI/GP and Singular go on to the next
# statement and Maxima exits 0. Singular has no switch for it, so its own error message is read from its output.
LANGUAGES = {
    "sage": ("main.sage", (SAGE, "main.sage")),
    "gap": ("main.g", (SAGE, "-sh", "-c", "gap -q -b -x 4096 --quitonbreak main.g < /dev/null")),
    "gp": ("main.gp", (SAGE, "-sh", "-c", "gp -q -D recover=0 main.gp < /dev/null")),
    "maxima": ("main.mac", (SAGE, "-sh", "-c", "maxima --very-quiet -r 'linel: 100000$ "
                              "if errcatch(batchload(\"main.mac\")) = [] then quit(1)$' < /dev/null")),
    "singular": ("main.sing", (SAGE, "-sh", "-c", "set -o pipefail; Singular -q main.sing < /dev/null | awk '{ print; fflush() } "
                                 "/^   \\? error occurred in or before /{ bad = 1 } END { exit bad }'")),
}


@dataclass(frozen=True)
class ContainerSpec:
    name: str
    image: str
    work: Path
    command: tuple[str, ...]
    limits: Limits
    cpus: float
    uid: int
    gid: int


def docker_argv(spec: ContainerSpec) -> list[str]:
    m = f"{spec.limits.memory_mb}m"
    return ["docker", "run", "--rm", "--name", spec.name, "--network", "none", "--memory", m, "--memory-swap", m,
            "--cpus", f"{spec.cpus:g}", "--cpu-shares", "20", "--pids-limit", str(spec.limits.tasks_max), "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", f"{spec.uid}:{spec.gid}",
            "--tmpfs", f"/tmp:size={spec.limits.shm_mb}m,mode=1777", "--shm-size", f"{spec.limits.shm_mb}m",
            "--ulimit", f"fsize={spec.limits.fsize_mb * 2**20}", "--ulimit", "core=0",
            "-e", "HOME=/work", "-e", "TMPDIR=/work", "-e", "MPLBACKEND=Agg", "-e", "MPLCONFIGDIR=/work",
            "-e", "DOT_SAGE=/work/.sage", "-e", "SAGE_NUM_THREADS=1",
            "-v", f"{spec.work}:/work", "-w", "/work", "--entrypoint", spec.command[0], spec.image, *spec.command[1:]]


def is_rootless(security_options: str) -> bool:
    """`docker info`'s security options (JSON, or Go's printed list) name `rootless` on a rootless daemon."""
    try:
        opts = json.loads(security_options)
    except ValueError:
        opts = security_options.split()
    return any(o == "name=rootless" or o.startswith("name=rootless,") for o in (opts or []) if isinstance(o, str))


def clip(data: bytes, keep: int) -> tuple[str, bool]:
    return data[:keep].decode("utf-8", "replace"), len(data) > keep


class Docker:
    def __init__(self, image: str | None, *, cpus: float):
        self.image = image
        self.cpus = cpus
        self.active: set[str] = set()       # the containers running now, which a hold pauses (R-112)
        self.rootless = False               # probe_rootless
        self.held = False
        self.thawed = asyncio.Event()

    def available(self) -> str | None:
        if not self.image:
            return "no [sandbox] docker_image configured"
        if shutil.which("docker") is None:
            return "docker not found"
        return None

    async def probe_rootless(self) -> bool:
        """Whether the daemon runs rootless (`docker info` lists `name=rootless` among its security options); kept for
        `user`. A daemon that does not answer is taken as rootful, as before."""
        proc = await asyncio.create_subprocess_exec("docker", "info", "--format", "{{json .SecurityOptions}}",
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await proc.communicate()
        self.rootless = proc.returncode == 0 and is_rootless(out.decode("utf-8", "replace"))
        return self.rootless

    def user(self, uid: int, gid: int) -> tuple[int, int]:
        """The container's user: the service's own under rootful Docker, 0:0 (the same user, outside) under rootless."""
        return (0, 0) if self.rootless else (uid, gid)

    async def has_image(self) -> bool:
        proc = await asyncio.create_subprocess_exec("docker", "image", "inspect", self.image, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        return await proc.wait() == 0

    async def _docker(self, *args: str) -> bool:
        proc = await asyncio.create_subprocess_exec("docker", *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        return await proc.wait() == 0

    async def freeze(self) -> list[str]:
        self.held = True
        return [n for n in list(self.active) if await self._docker("pause", n)]

    async def thaw(self) -> list[str]:
        self.held = False
        done = [n for n in list(self.active) if await self._docker("unpause", n)]
        self.thawed.set()
        self.thawed = asyncio.Event()
        return done

    async def kill(self, name: str) -> None:
        proc = await asyncio.create_subprocess_exec("docker", "kill", name, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        await proc.wait()

    async def run(self, spec: ContainerSpec) -> dict:
        """The same report as the native supervisor writes. OOM shows as exit 137 with the container's OOMKilled flag gone
        with --rm, so the memory events are read from the exit code and docker's own message."""
        while self.held:
            await self.thawed.wait()
        t0 = time.monotonic()
        proc = await asyncio.create_subprocess_exec(*docker_argv(spec), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        self.active.add(spec.name)
        killed = None
        done = asyncio.ensure_future(proc.communicate())
        # the run's own seconds: those it was held (paused) do not count; its directory is looked at every half second,
        # not only after the run, which could fill the disk within its wall clock
        cap = spec.limits.scratch_mb * 2**20
        try:
            left = spec.limits.wall_s
            while True:
                try:
                    out, err = await asyncio.wait_for(asyncio.shield(done), 0.5)
                    break
                except asyncio.TimeoutError:
                    if not self.held:
                        left -= 0.5
                    if cap and disk_bytes(str(spec.work), cap) > cap:
                        killed = "disk"
                        raise
                    if left <= 0:
                        raise
        except (asyncio.TimeoutError, asyncio.CancelledError) as e:
            await self.kill(spec.name)
            try:
                out, err = await asyncio.wait_for(asyncio.shield(done), 20)
            except asyncio.TimeoutError:
                proc.kill()
                out, err = b"", b""
            if isinstance(e, asyncio.CancelledError):
                raise
            killed = killed or "timeout"
        finally:
            self.active.discard(spec.name)
        keep = spec.limits.output_kb * 1024
        stdout, st = clip(out, keep)
        stderr, et = clip(err, keep)
        if killed is None and proc.returncode == 137:
            killed = "oom"
        return {"exit": proc.returncode, "killed": killed, "stdout": stdout, "stderr": stderr, "stdoutTruncated": st,
                "stderrTruncated": et, "wallS": round(time.monotonic() - t0, 3), "memPeakMb": None, "cpuS": None}


def describe(image: str) -> str:
    return json.dumps({"image": image})
