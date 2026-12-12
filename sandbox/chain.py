"""The confinement chain for anything a model wrote (pure: builds argv, runs nothing).

One chain serves the sandbox service and the kernel service:

  systemd-run --user   a transient service in stevin-sandbox.slice: the memory cap with swap forbidden, the task cap,
                       nice and idle I/O, and a seccomp filter that refuses every socket family (so neither
                       docker.sock nor the user bus nor WSL's vsock can be reached: Landlock below ABI v9 does not
                       police connect() on socket files) and io_uring, which would make sockets past that filter
  supervise.py         trusted, outside the walls: wall clock, clipped output, memory peak and OOM from its cgroup
  unshare (root map)   user, mount, network, IPC and PID namespaces with a fresh /proc; mounts a private, size-capped
                       tmpfs on /dev/shm (multiprocessing needs it; its pages are charged to the unit's cgroup)
  unshare (user map)   a second user namespace mapped to the plain user, so every capability is gone at exec
  landrun              Landlock: only the listed paths exist; the home directory is not among them

Every step fails closed: if a namespace or a rule cannot be set up the payload does not run.

A second inner layer, `mounts`, for Lean's own `lake comparator`, which confines the code it builds with
`bwrap`: `bwrap` cannot start under Landlock (it is refused the mount changes it needs), so in place of landrun the
root-mapped mount namespace builds a new root that holds only what landrun would grant (an allow-list: /usr, a few
system files, /dev, a fresh /proc, the listed paths), pivots into it, and only then drops to the plain user. bwrap's own
sandbox is a deny-list (`--ro-bind / /`, then tmpfs over /home, /tmp, …), which here left the home directory readable
at a disk mounted whole (/nvme); inside this root there is nothing else to see. The unit allows AF_INET besides AF_NETLINK: `bwrap` looks up `lo` in its own network namespace through an
AF_INET socket, and in the empty network namespace of these walls such a socket reaches nothing. AF_UNIX stays
refused.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path

SLICE = "stevin-sandbox.slice"
BLOCKED_SYSCALLS = "~io_uring_setup io_uring_enter io_uring_register"
# /etc/gitconfig: lake runs git inside the walls, and git stops on a system config it cannot read (git-lfs puts
# one there). Absent files are skipped below.
# /etc/texmf and /var/lib/texmf: TeX Live's configuration and format files, for the report's compile (artifact mode);
# pdflatex runs with no shell escape and openin_any=p, and reads nothing else outside /usr.
SYSTEM_RO = ("/etc/ld.so.cache", "/etc/localtime", "/etc/fonts", "/etc/gitconfig", "/dev/urandom", "/dev/zero", "/dev/random",
             "/etc/texmf", "/var/lib/texmf")
SYSTEM_ROX = ("/usr",)      # /bin, /lib and /lib64 are symlinks into /usr on this system


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 1024
    wall_s: float = 60.0
    tasks_max: int = 256
    nice: int = 19
    fsize_mb: int = 256
    data_mb: int | None = None      # RLIMIT_DATA: private writable memory, not read-only file mappings (Lean's oleans)
    shm_mb: int = 64
    output_kb: int = 64
    scratch_mb: int = 0             # the run's directory looked at every half second, the run killed past it (0: not looked at)


@dataclass(frozen=True)
class Spec:
    unit: str                       # stevin-<id>: the name the service stops on timeout or cancel
    argv: tuple[str, ...]           # the payload
    cwd: Path                       # working directory, normally the scratch directory
    meta: Path                      # where supervise.py writes its report; the payload cannot reach it
    rwx: tuple[Path, ...] = ()
    rw: tuple[Path, ...] = ()
    rox: tuple[Path, ...] = ()
    ro: tuple[Path, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    limits: Limits = Limits()
    proc: bool = True
    stdin: Path | None = None
    slice: str = SLICE          # the kernel's Lean runs have a slice of their own: their cap is not the sandbox's
    walls: str = "landrun"      # the inner layer: "landrun", or "mounts" for a payload that runs bwrap itself
    binds: tuple[tuple[Path, Path], ...] = ()   # "mounts": (source, target) bound read-only at another place
    run_system: bool = True     # landrun: /usr executable; False for a payload that starts no program of the system's
    pipe: bool = False          # the payload's stdin and stdout are the caller's (a warm Lean the kernel talks to: kernel/warm.py)


MOUNTS_FAMILIES = "AF_NETLINK AF_INET"


def slice_properties(total_memory_mb: int, cpu_quota_percent: int, cpu_weight: int) -> list[str]:
    """What `systemctl --user set-property --runtime stevin-sandbox.slice …` takes: the sum over all runs."""
    return [f"MemoryMax={total_memory_mb}M", "MemorySwapMax=0", f"CPUQuota={cpu_quota_percent}%", f"CPUWeight={cpu_weight}"]


def unit_properties(limits: Limits, families: str = "AF_NETLINK") -> list[str]:
    props = [f"MemoryMax={limits.memory_mb}M", "MemorySwapMax=0", f"TasksMax={limits.tasks_max}", f"Nice={limits.nice}",
             "IOSchedulingClass=idle", "LimitCORE=0", f"LimitFSIZE={limits.fsize_mb}M",
             f"RuntimeMaxSec={int(limits.wall_s) + 15}", "OOMPolicy=continue", "KillMode=control-group",
             # an allow-list of one family that an empty network namespace makes harmless; `none` is refused over the bus
             f"RestrictAddressFamilies={families}", "SystemCallArchitectures=native",
             f"SystemCallFilter={BLOCKED_SYSCALLS}", "SystemCallErrorNumber=EPERM"]
    if limits.data_mb:
        props.append(f"LimitDATA={limits.data_mb}M")
    return props


def landrun_argv(spec: Spec, landrun: Path) -> list[str]:
    argv = [str(landrun), "--best-effort", "--ldd", "--add-exec"]
    system = (SYSTEM_ROX, ()) if spec.run_system else ((), SYSTEM_ROX)
    for flag, paths in (("--rox", system[0] + tuple(map(str, spec.rox))), ("--ro", system[1] + SYSTEM_RO + tuple(map(str, spec.ro))),
                        ("--rw", ("/dev/null", "/dev/shm") + tuple(map(str, spec.rw))), ("--rwx", tuple(map(str, spec.rwx)))):
        for p in paths:
            if flag in ("--ro", "--rox") and not os.path.exists(p):
                continue        # a rule on a missing path makes landrun refuse; an optional system file may be absent
            argv += [flag, p]
    if spec.proc:
        argv += ["--ro", "/proc"]   # the fresh procfs of the PID namespace: the payload's own processes only
    for k in spec.env:
        argv += ["--env", k]
    return argv + ["--", *spec.argv]


def walls_argv(spec: Spec, landrun: Path, uid: int, gid: int) -> list[str]:
    """Namespaces, the private /dev/shm, the drop to the plain user, then Landlock."""
    inner = ["unshare", "--user", f"--map-user={uid}", f"--map-group={gid}", "--", *landrun_argv(spec, landrun)]
    mount = f"mount -t tmpfs -o size={spec.limits.shm_mb}m,nosuid,nodev,mode=1777 tmpfs /dev/shm && exec \"$@\""
    return ["unshare", "--user", "--map-root-user", "--mount", "--net", "--ipc", "--pid", "--fork", "--kill-child",
            "--mount-proc", "--", "/bin/sh", "-c", mount, "sh", *inner]


# "mounts": what the new root holds besides the run's own paths, as landrun's SYSTEM_ROX and SYSTEM_RO do, and the
# account files lake and git look a user up in
MOUNTS_RO = SYSTEM_RO + ("/etc/passwd", "/etc/group", "/etc/nsswitch.conf", "/etc/hosts",
                         "/etc/alternatives")     # Debian's links: /usr/bin/which, which Lake runs to find bwrap, git, env
LINKS = ("/bin", "/sbin", "/lib", "/lib64", "/lib32", "/libx32")
# the empty mount points bwrap covers with tmpfs of its own and cannot make in a read-only root
BWRAP_POINTS = ("/home", "/root", "/run/user", "/tmp", "/var", "/run")
# pivot_root(2) by number: there is no pivot_root program here, and a chroot would forbid bwrap its user namespace
PIVOT = ("import ctypes, os, platform; n = {'x86_64': 155, 'aarch64': 41}[platform.machine()]; "
         "libc = ctypes.CDLL(None, use_errno=True); "
         "r = libc.syscall(n, b'.', b'.old'); "
         "os._exit(0) if r == 0 else (print('pivot_root:', os.strerror(ctypes.get_errno())), os._exit(1))")


def mounts_script(spec: Spec) -> str:
    """The shell the root-mapped namespace runs for the `mounts` layer: an allow-list, as landrun's rules
    are. A new, empty root (a tmpfs) gets the private /dev/shm and /dev, a fresh /proc, /usr and its links, the few
    system files of MOUNTS_RO, and the spec's own paths (read-only unless writable; `binds` read-only at another place);
    then pivot_root makes it the root and the old one is detached, so nothing else of the file system can be named.
    A path to bind back that does not exist stops the run (fail closed); an optional system file is skipped."""
    q = shlex.quote
    R = "/tmp/.root"
    lines = ["set -e", f"mount -t tmpfs -o size={spec.limits.shm_mb}m,nosuid,nodev,mode=1777 tmpfs /dev/shm",
             "mount -t tmpfs -o mode=0755 tmpfs /tmp", f"mkdir {R}", f"mount -t tmpfs -o mode=0755 tmpfs {R}",
             f"mkdir {R}/dev {R}/proc", f"mount --rbind /dev {R}/dev", f"mount -t proc proc {R}/proc"]
    for link in LINKS:
        lines.append(f"if [ -L {link} ]; then ln -s \"$(readlink {link})\" {R}{link}; fi")

    def bind(src: str, dst: str, rw: bool, optional: bool = False) -> None:
        body = [f"if [ -d {q(src)} ]; then mkdir -p {q(R + dst)}; else mkdir -p \"$(dirname {q(R + dst)})\"; touch {q(R + dst)}; fi",
                f"mount --rbind {q(src)} {q(R + dst)}"] + ([] if rw else [f"mount -o remount,bind,ro {q(R + dst)}"])
        lines.extend([f"if [ -e {q(src)} ]; then", *("  " + b for b in body), "fi"] if optional else body)
    for d in SYSTEM_ROX:
        bind(d, d, False)
    for f in MOUNTS_RO:
        bind(f, f, False, optional=True)
    for p in (*spec.rox, *spec.ro):
        bind(str(p), str(p), False)
    for p in (*spec.rwx, *spec.rw):
        bind(str(p), str(p), True)
    for a, b in spec.binds:                                      # after the project, so a target inside it stays
        bind(str(a), str(b), False)
    lines += [f"mkdir -p {' '.join(R + d for d in BWRAP_POINTS)}", f"chmod 1777 {R}/tmp",
              f"cd {R}", "mkdir .old", f"/usr/bin/python3 -I -c {q(PIVOT)}", "cd /", "umount -l /.old", "rmdir /.old",
              f"cd {q(str(spec.cwd))}", 'exec "$@"']
    return "\n".join(lines)


def mounts_walls_argv(spec: Spec, uid: int, gid: int) -> list[str]:
    inner = ["unshare", "--user", f"--map-user={uid}", f"--map-group={gid}", "--", *spec.argv]
    return ["unshare", "--user", "--map-root-user", "--mount", "--net", "--ipc", "--pid", "--fork", "--kill-child",
            "--mount-proc", "--", "/bin/sh", "-c", mounts_script(spec), "sh", *inner]


def unit_argv(spec: Spec, *, landrun: Path, python: Path, supervise: Path, uid: int | None = None,
              gid: int | None = None) -> list[str]:
    uid = os.getuid() if uid is None else uid
    gid = os.getgid() if gid is None else gid
    argv = ["systemd-run", "--user", "--wait", "--collect", "--quiet", *(["--pipe"] if spec.pipe else []), f"--unit={spec.unit}",
            f"--slice={spec.slice}", f"--working-directory={spec.cwd}"]
    for p in unit_properties(spec.limits, MOUNTS_FAMILIES if spec.walls == "mounts" else "AF_NETLINK"):
        argv += ["-p", p]
    for k, v in spec.env.items():
        argv += ["-E", f"{k}={v}"]
    argv += ["--", str(python), "-I", str(supervise), "--meta", str(spec.meta), "--wall", str(spec.limits.wall_s),
             "--output-kb", str(spec.limits.output_kb)]
    if spec.limits.scratch_mb:
        argv += ["--scratch", str(spec.cwd), "--scratch-mb", str(spec.limits.scratch_mb)]
    if spec.stdin:
        argv += ["--stdin", str(spec.stdin)]
    if spec.pipe:
        argv += ["--pipe"]
    walls = mounts_walls_argv(spec, uid, gid) if spec.walls == "mounts" else walls_argv(spec, landrun, uid, gid)
    return argv + ["--", *walls]


def shown(argv: list[str]) -> str:
    return " ".join(shlex.quote(a) for a in argv)
