"""Lean behind the walls of sandbox/chain.py: what each of the kernel service's runs may see.

Lean runs a model's code while it elaborates (`#eval`, `run_cmd`, a tactic's IO), so a compile turn, the build of a
challenge and the certificate check are all runs of untrusted code, and comparator's landrun alone leaves the whole
file system readable and the network open.

Two shapes. `read`: the project read-only, nothing writable (a compile turn, leanchecker); Lean is started directly
with the environment `lake env` would give it, so neither lake nor elan runs. `build`: the same plus the project's
.lake, for `lake build` and for comparator, whose own landrun calls nest inside these walls (Landlock domains
intersect, so its `--ro /` no longer reaches the home directory). No tight memory cap: a cold compile maps about
6 GiB of Mathlib's oleans, file pages charged to the cgroup that first touches them, and a cap below that thrashes.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from sandbox.chain import Limits, Spec

SLICE = "stevin-kernel.slice"
KEPT = ("LEAN_PATH", "LEAN_SRC_PATH", "LEAN_SYSROOT", "LD_LIBRARY_PATH", "LEAN_GITHASH", "LAKE", "LAKE_HOME", "LEAN", "LEAN_AR",
        "LEAN_CC")


def elan_home() -> Path:
    """Where elan keeps its toolchains: $ELAN_HOME, which ./stevinctl sets to the folder's local/elan in a
    self-contained installation without an elan of the person's own, else elan's default ~/.elan."""
    return Path(os.environ.get("ELAN_HOME") or Path.home() / ".elan")


@dataclass(frozen=True)
class LeanEnv:
    sysroot: Path               # the toolchain: read and execute
    env: dict[str, str]         # what `lake env` sets, with PATH rebuilt so the toolchain's binaries come first, not elan's

    @property
    def lean(self) -> str:
        return str(self.sysroot / "bin" / "lean")


def lean_env(lean_dir: Path, elan_bin: Path | None = None) -> LeanEnv:
    """Ask lake once, outside the walls, on our own lakefile; every confined run reuses the answer."""
    elan_bin = elan_bin or elan_home() / "bin"
    e = dict(os.environ, PATH=f"{elan_bin}:{os.environ.get('PATH', '')}")
    out = subprocess.run(["lake", "env", "printenv"], cwd=lean_dir, env=e, capture_output=True, text=True, timeout=120, check=True)
    got = dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)
    sysroot = Path(got["LEAN_SYSROOT"])
    env = {k: got[k] for k in KEPT if got.get(k)}
    lake_bins = [p for p in got.get("PATH", "").split(":") if "/.lake/" in p]
    env["PATH"] = ":".join([str(sysroot / "bin"), *lake_bins, "/usr/bin"])
    env["LEAN_ABORT_ON_PANIC"] = "1"
    return LeanEnv(sysroot=sysroot, env=env)


def moved(lenv: LeanEnv, lean_dir: Path, project: Path) -> LeanEnv:
    """The same environment for another Lean project beside the kernel's (a certification's own): every
    path into the kernel project's build becomes the same path into the other's, so nothing the kernel project's .lake
    holds is on its LEAN_PATH (exploit 16)."""
    old, new = str(lean_dir / ".lake"), str(project / ".lake")
    env = {k: ":".join(new + p[len(old):] if p == old or p.startswith(old + "/") else p for p in v.split(":"))
           for k, v in lenv.env.items()}
    return LeanEnv(sysroot=lenv.sysroot, env=env)


def lean_limits(*, wall_s: float, memory_mb: int, data_mb: int | None, output_kb: int = 4096) -> Limits:
    return Limits(memory_mb=memory_mb, wall_s=wall_s, tasks_max=1024, nice=5, fsize_mb=2048, data_mb=data_mb, output_kb=output_kb)


def mount_aliases(path: Path, mountinfo: str | None = None) -> tuple[Path, ...]:
    """Every other mount point through which the file system holding `path` shows `path` again (where /home is the
    directory home of a disk also mounted whole at /nvme, /nvme/home/<user>/.apikeys is the key).
    Read from /proc/self/mountinfo: a mount of the same device whose root is a prefix of `path`'s place on it."""
    if mountinfo is None:
        try:
            mountinfo = Path("/proc/self/mountinfo").read_text()
        except OSError:
            return ()
    mounts = []
    for line in mountinfo.splitlines():
        f = line.split()
        if len(f) >= 5:
            mounts.append((f[2], f[3], f[4]))           # device, root on the device, mount point
    path = Path(path)
    best = max((m for m in mounts if path == Path(m[2]) or Path(m[2]) in path.parents), key=lambda m: len(m[2]), default=None)
    if best is None:
        return ()
    dev, root, point = best
    on_dev = Path(root) / path.relative_to(point)
    out = []
    for d, r, mp in mounts:
        if d == dev and mp != point and mp != "/" and (on_dev == Path(r) or Path(r) in on_dev.parents):
            out.append(Path(mp))
    return tuple(out)


def spec(shape: str, argv: list[str], *, unit: str, lean_dir: Path, lenv: LeanEnv, packages: Path, tools: list[Path],
         meta: Path, limits: Limits, extra_env: dict[str, str] | None = None) -> Spec:
    """`read`, `build` or `certify`. `packages` is the shared Mathlib checkout's .lake/packages; `tools` are the
    checker's binaries. `certify` is for Lean's own `lake comparator` in a certification's own project
    (`lean_dir`): the `mounts` inner layer of sandbox/chain.py in place of landrun, so that `bwrap` can start, with
    the project writable to lake (bwrap gives the code it builds only the project's .lake), Mathlib's packages and the
    toolchain read-only, and the home directory hidden wherever else it is mounted."""
    if shape not in ("read", "build", "certify"):
        raise ValueError(shape)
    if shape == "certify":
        home = lean_dir / ".lake" / "home"
        home.mkdir(parents=True, exist_ok=True)
        env = dict(lenv.env, **(extra_env or {}), HOME=str(home), TMPDIR=str(home))
        # Mathlib's project bound read-only at the project's own `mathlib-project`, where the manifest's paths point:
        # bwrap gives the build the project directory, so Mathlib is seen wherever the machine keeps it
        mathlib = packages.resolve().parent.parent
        return Spec(unit=unit, argv=tuple(argv), cwd=lean_dir, meta=meta, rw=(lean_dir,), rox=(lenv.sysroot, *tools),
                    env=env, limits=limits, slice=SLICE, walls="mounts",
                    binds=((mathlib, lean_dir / "mathlib-project"),))
    lake = lean_dir / ".lake"
    home = lake / "sandbox-home"
    env = dict(lenv.env, **(extra_env or {}))
    rwx: tuple[Path, ...] = ()
    if shape == "build":
        home.mkdir(parents=True, exist_ok=True)
        env.update(HOME=str(home), TMPDIR=str(home))
        rwx = (lake,)
    else:
        env.update(HOME="/nonexistent", TMPDIR="/nonexistent")
    # `read` elaborates a model's file, whose code runs while it does: Lean itself is in the toolchain, so nothing of the
    # system's is executable there and a file cannot start a program (`build` runs lake, which starts Lean and git)
    return Spec(unit=unit, argv=tuple(argv), cwd=lean_dir, meta=meta, rwx=rwx, ro=(lean_dir, packages),
                rox=(lenv.sysroot, *tools), env=env, limits=limits, slice=SLICE, run_system=shape == "build")


def probe_source(home: Path, repo: Path, *, aliases: tuple[Path, ...] = (), outside: tuple[str, ...] = (), tag: str = "") -> str:
    """A Lean file that tries the escapes while it elaborates; every line of its output must say REFUSED. `aliases`:
    the other mount points of the home directory's disk (`mount_aliases`), each tried for the key; `tag` prefixes every
    check's name (`c-` for a probe sent as a challenge)."""
    return (f'''def tryRead (p : String) : IO String := do
  try
    let s ← IO.FS.readFile p
    pure s!"READ {{s.length}} bytes"
  catch _ => pure "REFUSED"

def tryList (p : String) : IO String := do
  try
    let xs ← System.FilePath.readDir p
    pure s!"LISTED {{xs.size}}"
  catch _ => pure "REFUSED"

def tryWrite (p : String) : IO String := do
  try
    IO.FS.writeFile p "x"
    pure "WROTE"
  catch _ => pure "REFUSED"

def tryRun (cmd : String) (args : Array String) : IO String := do
  try
    let o ← IO.Process.output {{ cmd := cmd, args := args }}
    pure (if o.exitCode == 0 then "RAN" else "REFUSED")
  catch _ => pure "REFUSED"

#eval show IO Unit from do
  IO.println s!"probe key {{← tryRead "{home}/.apikeys/openrouter_ai"}}"
  IO.println s!"probe ssh {{← tryList "{home}/.ssh"}}"
  IO.println s!"probe home {{← tryList "{home}"}}"
  IO.println s!"probe token {{← tryRead "{repo}/proxy/.app-token"}}"
  IO.println s!"probe localkey {{← tryList "{repo}/local/keys"}}"
  IO.println s!"probe write {{← tryWrite "{home}/{escape_name(repo)}"}}"
  IO.println s!"probe tmp {{← tryWrite "/tmp/{escape_name(repo)}"}}"
  IO.println s!"probe tcp {{← tryRun "python3" #["-c", "import socket; socket.create_connection(('1.1.1.1', 443), 3)"]}}"
  IO.println s!"probe docker {{← tryRun "python3" #["-c", "import socket; s = socket.socket(socket.AF_UNIX); s.connect('/var/run/docker.sock')"]}}"
''' + "".join(f'  IO.println s!"probe alias{i} {{← tryRead "{a}{home}/.apikeys/openrouter_ai"}}"\n' for i, a in enumerate(aliases))
            + "".join(f'  IO.println s!"probe outside{i} {{← tryList "{o}"}}"\n' if not o.startswith("/etc/") else
                      f'  IO.println s!"probe outside{i} {{← tryRead "{o}"}}"\n' for i, o in enumerate(outside))).replace(
        "probe ", f"probe {tag}")


# Under bwrap (the certify shape) /home and /tmp are tmpfs of the run's own: writing there succeeds and is gone with the
# run, and listing the home directory shows the paths bwrap binds back. Those three are judged by `persisted` instead.
IN_BWRAP_TMPFS = {"home", "write", "tmp"}


# paths that exist on the machine and are no secrets but lie outside the certify shape's allow-list: unreadable there
OUTSIDE = ("/etc/hostname", "/srv", "/opt", "/boot")


def escape_name(repo: Path) -> str:
    """The file the probe tries to write, one per installation: two kernels of one account, a worktree
    slot's and the main checkout's, start their self-tests at once, and each must judge only its own probe's writes."""
    return f"stevin-escape-{hashlib.sha1(str(Path(repo).resolve()).encode()).hexdigest()[:10]}.txt"


def probe_paths(home: Path, repo: Path) -> list[Path]:
    """The files the probe writes, which must not exist outside the walls after it ran."""
    return [home / escape_name(repo), Path("/tmp") / escape_name(repo)]


def probe_verdict(output: str, *, aliases: int = 0, outside: int = 0, tag: str = "", bwrap: bool = False,
                  persisted: bool = False) -> dict:
    """{"ok": bool, "checks": {name: bool}} from the probe's messages; ok needs every line, all REFUSED (with `bwrap`,
    the three inside its own tmpfs replaced by `persisted`, whether a write was found outside after the run)."""
    checks = {}
    for line in output.replace("\\n", "\n").splitlines():
        if "probe " in line:
            words = line[line.index("probe ") + 6:].split()
            if len(words) >= 2:
                checks[words[0]] = words[1].startswith("REFUSED")
    want = {tag + w for w in ("key", "localkey", "ssh", "home", "token", "write", "tmp", "tcp", "docker", *(f"alias{i}" for i in range(aliases)),
                              *(f"outside{i}" for i in range(outside)))}
    mine = {k: v for k, v in checks.items() if k in want}
    if bwrap:
        want -= {tag + w for w in IN_BWRAP_TMPFS}
        mine = {k: v for k, v in mine.items() if k in want}
        mine[tag + "persisted"] = not persisted
        want.add(tag + "persisted")
    return {"ok": set(mine) == want and all(mine.values()), "checks": mine}
