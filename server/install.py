"""The basic install (Tier 2, R-96): what `./stevinctl setup` does besides uv and Lean, written so that it runs before
any virtual environment exists (the standard library only) and so that each part can be tested without a machine to
install on.

    python3 -m server.install check [--mathlib DIR] [--prefetch]
        what this computer lacks for a basic install, one sentence each with what to do; exit 1 when anything does.
        It changes nothing and runs no sudo: what needs an administrator is printed for the person to run. With
        --prefetch, only what the downloads and builds need (the tools and the disk): the computer that prefetches
        builds an image for another, whose kernel, systemd and memory are asked by the setup that runs there.
    python3 -m server.install config --model-service NAME [--key-file FILE] [--mathlib DIR] [--force] [--dry-run]
        config/endpoints.local.toml for a basic install: the model service and its key, the Mathlib project, the public
        LeanSearch and zbMATH through the egress gateway, no Loogle. An existing file is left as it is unless --force.
    python3 -m server.install indexes [--dry-run]
        the index files the Librarian and the Lemma retriever read: downloaded from the release config/indexes.toml
        names, checked against their sha256, else built here. A download, and a build that names its output's
        `progress`, show a bar on a terminal and a line at every tenth elsewhere; a build first says how long it takes.
    python3 -m server.install diagnose
        what this computer is and has, for the setup log: the system, processor, memory and disk, the tools' versions,
        the kernel's settings the sandbox needs, and a proxy (its host only).
    python3 -m server.install check-key [--drop-refused]
        whether the model service takes the key in its file; exit 3 when it refuses it (removed with --drop-refused),
        4 when it could not be asked.
    python3 -m server.install check-speech
        whether the model service transcribes speech, and under which spelling of `[speech] model`: a second of silence
        is sent to its /audio/transcriptions with the key. The answer goes into config/endpoints.local.toml ([speech]
        model, or `unavailable` with why, which turns voice off on the page); exit 3 when it offers none, 4 when it
        could not be asked (nothing is written).
    python3 -m server.install mathlib-dir
        where the Mathlib project goes: [kernel] mathlib_project when the configuration names one that exists, else
        local/mathlib-<toolchain tag> in a self-contained installation, else ~/.local/share/stevin/mathlib-<tag>.
    python3 -m server.install release-files | release-repo | release-sha NAME | release-is REPO TAG
        for scripts/release.sh and vm/build-wsl.sh, from config/indexes.toml: the files a release carries (name, a tab,
        where it goes), the repository it names, a file's sha256, and whether it names that repository and tag (exit 1
        when not).

A self-contained installation is a clone with a directory local/ (git-ignored), which ./stevinctl makes when setup
starts without a configuration: Lean, Mathlib, the caches, a Python and the key go there, so that deleting the folder
removes Stevin. An installation configured before keeps the paths its configuration names.

Nothing here sends a page or a model call anywhere: the downloads are the release's files and the public datasets the
indexes are built from, the same for every installation, as the Lean toolchain and Mathlib are. The key goes only to
the model service it belongs to, with check-key and check-speech, and check-speech sends silence, never a recording.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / "config" / "endpoints.local.toml"
INDEXES = ROOT / "config" / "indexes.toml"
MIN_FREE_GB = 25          # Mathlib's cache and build (about 6 GB), the toolchain (about 1 GB), the indexes, and room to work
MIN_MEMORY_GB = 8         # one Lean with Mathlib's environment loaded holds about 5 GB
# What the kernel counts (MemTotal, GiB) on a computer or a VM of MIN_MEMORY_GB: less than its 8 GiB, since the memory
# the kernel reserves at boot is left out, and on a laptop the graphics' share too; a WSL VM given memory=8GB counts
# 7.76 GiB. The check refuses below this, not below MIN_MEMORY_GB.
MIN_MEMTOTAL_GIB = 7.0

# The model services a basic install offers at setup (config/endpoints.toml says what each kind takes, proxy/upstreams.py);
# any other is written by hand in config/endpoints.local.toml.
UPSTREAMS = {
    "openrouter": {"url": "https://openrouter.ai/api/v1", "kind": "openrouter"},
    "openai": {"url": "https://api.openai.com/v1", "kind": "openai"},
    "anthropic": {"url": "https://api.anthropic.com/v1", "kind": "anthropic"},
}


# ---- the check ----

def _which(tool: str, env: dict) -> bool:
    return shutil.which(tool, path=env.get("PATH")) is not None


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


# The package that supplies each tool, per package manager; a distribution is placed by /etc/os-release's ID and
# ID_LIKE. A distribution none of them fits is told the tool's name and to use its own package manager.
FAMILIES = {
    "apt": ("sudo apt install", {"debian", "ubuntu"}),
    "dnf": ("sudo dnf install", {"fedora", "rhel", "centos", "openeuler"}),
    "pacman": ("sudo pacman -S", {"arch"}),
    "zypper": ("sudo zypper install", {"suse", "opensuse"}),
}
PACKAGES = {
    "git": {"apt": "git", "dnf": "git", "pacman": "git", "zypper": "git"},
    "curl": {"apt": "curl", "dnf": "curl", "pacman": "curl", "zypper": "curl"},
    "go": {"apt": "golang-go", "dnf": "golang", "pacman": "go", "zypper": "go"},
    "bwrap": {"apt": "bubblewrap", "dnf": "bubblewrap", "pacman": "bubblewrap", "zypper": "bubblewrap"},
    "which": {"apt": "debianutils", "dnf": "which", "pacman": "which", "zypper": "which"},
    "dbus-user-session": {"apt": "dbus-user-session", "dnf": "dbus-broker", "pacman": "dbus", "zypper": "dbus-1"},
}
WHY = {"go": "landrun, the confinement of Lean's builds, is built with it",
       "bwrap": "the certificate check runs Lean inside it",
       "which": "Lean's lake comparator finds bwrap with it (openSUSE's minimal images lack it)"}
GO_MIN = (1, 21)   # from 1.21 an older go fetches the version landrun's go.mod names (GOTOOLCHAIN=auto); before, it fails
# a newer Go packaged beside the distribution's default: Ubuntu's and Debian's golang-1.N-go, in /usr/lib/go-1.N/bin
GO_BESIDE = "/usr/lib/go-1.*/bin/go"
LANDLOCK_SYSCALL = 444    # landlock_create_ruleset, the same number on every architecture (Linux's generic table)
LANDLOCK_VERSION = 1      # its flag LANDLOCK_CREATE_RULESET_VERSION: return the ABI version, create nothing


GO_VERSION_TIMEOUT = 60   # seconds: `go version` answers at once, but its first run on a busy machine's cold disk took over 20


def _go_version(go: str) -> tuple[int, int] | None:
    """The version of this go binary. Every go command writes Go's telemetry counters under the user's config
    directory, so it runs with that directory in a temporary one, removed after: setup leaves nothing outside the
    clone. GOTOOLCHAIN=local: the binary's own version, never a toolchain fetched for it."""
    import tempfile
    try:
        with tempfile.TemporaryDirectory(prefix="stevin-go-") as cfg:
            said = subprocess.run([go, "version"], capture_output=True, text=True, timeout=GO_VERSION_TIMEOUT,
                                  env={**os.environ, "XDG_CONFIG_HOME": cfg, "GOTOOLCHAIN": "local"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\bgo(\d+)\.(\d+)", said)
    return (int(m[1]), int(m[2])) if m else None


def gos(env: dict) -> list[tuple[str, tuple[int, int] | None]]:
    """Every Go on this computer that setup could build landrun with, with its version: the one on PATH first, then
    those packaged beside it, newest first."""
    import glob
    on_path = shutil.which("go", path=env.get("PATH"))
    beside = [g for g in glob.glob(GO_BESIDE) if os.access(g, os.X_OK)]
    found = [(g, _go_version(g)) for g in ([on_path] if on_path else []) + beside]
    return found[:1] + sorted(found[1:], key=lambda f: f[1] or (0, 0), reverse=True)


def go_bin(found: list[tuple[str, tuple[int, int] | None]]) -> str | None:
    """The folder of the Go setup builds landrun with: the one on PATH when it is new enough, else the newest beside it."""
    return next((str(Path(g).parent) for g, v in found if v and v >= GO_MIN), None)


def family(os_release: str | None) -> str | None:
    """The package manager of the distribution /etc/os-release describes, or None."""
    fields = {}
    for line in (os_release or "").splitlines():
        k, _, v = line.partition("=")
        fields[k.strip()] = v.strip().strip('"').lower()
    ids = {fields.get("ID", "")} | set(fields.get("ID_LIKE", "").split())
    ids |= {i.split("-")[0] for i in ids}                 # opensuse-tumbleweed, opensuse-leap
    return next((f for f, (_, names) in FAMILIES.items() if ids & names), None)


def install_line(tool: str, fam: str | None) -> str:
    if fam is None:
        return f"install {PACKAGES[tool]['apt']} (the package's name on Debian; yours may differ) with your distribution's package manager"
    return f"{FAMILIES[fam][0]} {PACKAGES[tool][fam]}"


def landlock_abi() -> int | str:
    """The kernel's Landlock ABI version (1 or more), or why there is none: 'absent' (a kernel before 5.13, or built
    without it) or 'disabled' (built in, not among the boot's security modules). Asked of the kernel directly, before
    anything is downloaded; landrun's own smoke test in kernel/tools/setup.sh comes later and checks that rules bite.
    Version 1 is too old (LANDLOCK_ABI_MIN)."""
    import ctypes
    import errno
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    n = libc.syscall(ctypes.c_long(LANDLOCK_SYSCALL), None, ctypes.c_size_t(0), ctypes.c_uint32(LANDLOCK_VERSION))
    if n >= 1:
        return int(n)
    return "disabled" if ctypes.get_errno() == errno.EOPNOTSUPP else "absent"


# Landlock's ABI 2 (Linux 5.19) brought the `refer` right. landrun grants it on every directory it is given read-write,
# and go-landlock's best effort, on ABI 1, cannot grant it and then applies no rule at all; the kernel's Lean runs always
# have such a directory (/dev/shm, the build's .lake), so on ABI 1 they would run without Landlock.
LANDLOCK_ABI_MIN = 2


def _newer_kernel(os_release: str | None) -> str:
    fields = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', os_release or "", re.M))
    if fields.get("ID") == "ubuntu" and fields.get("VERSION_ID") in ("20.04", "22.04"):
        return f"sudo apt install linux-generic-hwe-{fields['VERSION_ID']}, then restart"
    return "install a newer kernel of your distribution and restart"


def _landlock_problem(abi, wsl: bool, kernel: str, lsm: str | None, os_release: str | None = None) -> str | None:
    if isinstance(abi, int):
        if abi >= LANDLOCK_ABI_MIN:
            return None
        return (f"Landlock, which confines every Lean run (landrun), is too old in this kernel ({kernel}, Landlock ABI "
                f"{abi}): Linux 5.19 or later is needed, since on an older one landrun applies none of its rules; "
                + ("`wsl --update` in Windows gives a newer WSL kernel" if wsl else _newer_kernel(os_release)))
    if abi == "absent" and lsm and "landlock" in lsm.strip().split(","):
        # the kernel runs Landlock, yet the call is refused: a seccomp filter of the container or service around setup
        return ("Landlock, which confines every Lean run (landrun), is turned on in this kernel "
                f"({kernel}, /sys/kernel/security/lsm lists it) but refused to setup: something around it (a container, "
                "or a service with a system call filter) blocks landlock_create_ruleset; run setup outside it, or let "
                "it allow that call")
    what = ("Landlock, which confines every Lean run (landrun), "
            + ("is not in this kernel" if abi == "absent" else "is in this kernel but not turned on"))
    if wsl:
        return f"{what} ({kernel}): `wsl --update` in Windows gives a WSL kernel that has it"
    if abi == "absent":
        nums = re.match(r"(\d+)\.(\d+)", kernel)
        if nums and (int(nums[1]), int(nums[2])) >= (5, 13):      # new enough, built without it (openEuler's kernels)
            return (f"{what} ({kernel}): this kernel was built without it (CONFIG_SECURITY_LANDLOCK); a kernel of "
                    "this distribution or another built with Landlock is needed")
        return f"{what} ({kernel}): Linux 5.19 or later built with Landlock is needed; {_newer_kernel(os_release)}"
    now = f" (now {lsm})" if lsm else ""
    return (f"{what} ({kernel}): set the boot parameter lsm= to landlock followed by the list in "
            f"/sys/kernel/security/lsm{now}, then restart")


def check(*, system: str | None = None, env: dict | None = None, read=_read, free_gb: float | None = None,
          memory_gb: float | None = None, userns_ok=None, user_units_ok=None, user_bus=None, landlock=None,
          go=None, prefetch: bool = False) -> list[str]:
    """What this computer lacks for a basic install, one sentence each with what to do. Every input can be given, for a
    test; by default they are this computer's. With `prefetch`, only the tools and the disk: what the kernel offers
    (Landlock, user namespaces, the systemd user manager) and the memory belong to the computer that runs Stevin, which
    may be another (a virtual machine's image built here), and are asked by the setup that runs there."""
    env = dict(os.environ) if env is None else env
    system = system or platform.system()
    if system != "Linux":
        system = {"Darwin": "macOS"}.get(system, system)
        return [f"a basic install runs on Linux or on Windows under WSL2, not on {system}: the kernel and the sandbox are "
                "confined by Linux's own means (bubblewrap, Landlock)"]
    out = []
    fam = family(read("/etc/os-release"))
    wsl = "microsoft" in (read("/proc/version") or "").lower()
    found = go() if go else gos(env)
    for tool in ("git", "curl", "uv", "go") + (() if prefetch else ("bwrap", "which")):    # they run Lean, not the build
        if _which(tool, env) or (tool == "go" and go_bin(found)):
            continue
        how = ("curl -LsSf https://astral.sh/uv/install.sh | sh  (then open a new shell)" if tool == "uv"
               else install_line(tool, fam) + (f"  ({WHY[tool]})" if tool in WHY else ""))
        out.append(f"no {tool}: {how}")
    if _which("go", env) and not go_bin(found):
        have = found[0][1] if found and found[0][1] else None
        newer = {"apt": "sudo apt install golang-1.24-go (or another golang-1.N-go, 1.21 or later)"}.get(
            fam, "a Go of 1.21 or later from your distribution, or from go.dev/dl")
        out.append(f"go is {'%d.%d' % have if have else 'of a version setup cannot read'}, and landrun needs Go "
                   f"{GO_MIN[0]}.{GO_MIN[1]} or later: {newer}")
    if prefetch:
        return out + _disk(free_gb)
    abi = landlock() if landlock else landlock_abi()
    said = _landlock_problem(abi, wsl, (read("/proc/sys/kernel/osrelease") or "Linux ?"),
                             read("/sys/kernel/security/lsm"), read("/etc/os-release"))
    if said:
        out.append(said)
    if read("/proc/sys/user/max_user_namespaces") == "0":        # how RHEL and Fedora turn them off
        out.append("user namespaces are off (user.max_user_namespaces is 0), and bubblewrap needs them: "
                   "sudo sysctl -w user.max_user_namespaces=15000, and the same line in /etc/sysctl.d/60-stevin.conf "
                   "to keep it after a restart")
    if read("/proc/sys/kernel/unprivileged_userns_clone") == "0":
        out.append("unprivileged user namespaces are off, and bubblewrap needs them: "
                   "sudo sysctl -w kernel.unprivileged_userns_clone=1")
    if read("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == "1":
        ok = userns_ok() if userns_ok else _userns_work(env)
        if not ok:
            out.append("AppArmor keeps bubblewrap or unshare from making a user namespace (Ubuntu 24.04 and later): "
                       "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0, and the same line in "
                       "/etc/sysctl.d/60-stevin.conf to keep it after a restart")
    if not _which("systemd-run", env):
        out.append("no systemd-run, and the kernel confines every Lean run in a unit of your systemd user manager: "
                   + ("`[boot]` `systemd=true` in /etc/wsl.conf, then `wsl --shutdown` in Windows and open WSL again" if wsl
                      else "a basic install needs a distribution that runs systemd"))
    elif not (user_units_ok() if user_units_ok else _user_units_work(env)) and not wsl \
            and (user_bus() if user_bus else _user_bus(env)) == "no bus":
        out.append("your systemd user manager runs but has no D-Bus socket, which systemd-run --user needs (the kernel "
                   "confines every Lean run in a unit of it): " + install_line("dbus-user-session", fam)
                   + ", then systemctl --user start dbus.socket")
    elif not (user_units_ok() if user_units_ok else _user_units_work(env)):
        out.append("systemd-run --user does not reach your user manager, and the kernel confines every Lean run in a unit "
                   "of it: " + ("`[boot]` `systemd=true` in /etc/wsl.conf, then `wsl --shutdown` in Windows and open "
                                "WSL again" if wsl else
                                "on a server reached over SSH, `loginctl enable-linger` (or `sudo loginctl enable-linger "
                                "$USER`), then log in again"))
    out += _disk(free_gb)
    if memory_gb is not None and memory_gb < MIN_MEMTOTAL_GIB:
        out.append(f"{memory_gb:.1f} GiB of memory as the kernel counts it, {MIN_MEMORY_GB} GB needed: one Lean with "
                   "Mathlib loaded holds about 5 GB" + (f"; WSL gives all distributions at most half the computer's memory "
                   f"unless `memory={MIN_MEMORY_GB}GB` is under `[wsl2]` in %UserProfile%\\.wslconfig, then `wsl "
                   "--shutdown` in Windows" if wsl else ""))
    return out


def _disk(free_gb: float | None) -> list[str]:
    if free_gb is not None and free_gb < MIN_FREE_GB:
        return [f"{free_gb:.0f} GB free where Mathlib goes, {MIN_FREE_GB} GB needed: free some space, or name another "
                "place with --mathlib DIR"]
    return []


def _userns_work(env: dict) -> bool:
    """Both ways a Lean run or a program makes its user namespace: bubblewrap (the certificate check) and unshare with a
    root map (the sandbox's chain, sandbox/chain.py). Ubuntu's AppArmor profile lets bwrap through and not unshare."""
    runs = ([["bwrap", "--ro-bind", "/", "/", "--unshare-user", "true"]] if _which("bwrap", env) else []) \
        + [["unshare", "--user", "--map-root-user", "true"]]
    try:
        return all(subprocess.run(c, capture_output=True, timeout=20).returncode == 0 for c in runs)
    except (OSError, subprocess.TimeoutExpired):
        return False


def _user_units_work(env: dict) -> bool:
    try:
        return subprocess.run(["systemd-run", "--user", "--quiet", "--wait", "--collect", "true"], env=env,
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _user_bus(env: dict) -> str:
    """The user's D-Bus socket, which systemd-run --user talks through: 'ok'; 'no bus' when the user manager runs
    without one (Debian's cloud images: dbus-user-session is not installed); 'no manager' when no user manager runs."""
    import socket
    run = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    try:                                   # a socket file that nothing listens on (its package removed) is no bus either
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(2)
            s.connect(str(run / "bus"))
        return "ok"
    except OSError:
        return "no bus" if (run / "systemd").is_dir() else "no manager"


def _free_gb(path: Path) -> float:
    p = path
    while not p.exists():
        p = p.parent
    return shutil.disk_usage(p).free / 2**30


def _memory_gb() -> float | None:
    for line in (_read("/proc/meminfo") or "").splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) / 2**20
    return None


# ---- where Mathlib goes ----

def toolchain_tag(root: Path = ROOT) -> str:
    return (root / "kernel" / "lean" / "lean-toolchain").read_text().strip().split(":")[-1]


def local_dir(root: Path = ROOT) -> Path | None:
    """The folder's local/ of a self-contained installation (made by ./stevinctl at a first setup), else None."""
    p = root / "local"
    return p if p.is_dir() else None


def mathlib_dir(cfg: dict | None = None, home: Path | None = None, root: Path = ROOT) -> Path:
    """[kernel] mathlib_project when it names a project that exists, else local/mathlib-<tag> in a self-contained
    installation, else ~/.local/share/stevin/mathlib-<tag>."""
    named = str(((cfg or {}).get("kernel") or {}).get("mathlib_project") or "")
    if named:
        p = Path(named).expanduser()
        if (p / "lake-manifest.json").exists():
            return p
    local = local_dir(root)
    if local:
        return local / f"mathlib-{toolchain_tag(root)}"
    return (home or Path.home()) / ".local" / "share" / "stevin" / f"mathlib-{toolchain_tag(root)}"


def key_path(upstream: str, root: Path = ROOT) -> str:
    """Where setup puts the model service's key: local/keys/<name> in a self-contained installation, else
    ~/.apikeys/<name> (OpenRouter's named openrouter_ai)."""
    name = "openrouter_ai" if upstream == "openrouter" else upstream
    local = local_dir(root)
    return str(local / "keys" / name) if local else f"~/.apikeys/{name}"


def _our_lakefile(root: Path = ROOT) -> str:
    """The lakefile kernel/tools/mathlib.sh writes into a Mathlib project of its own."""
    text = (root / "hosted" / "mathlib-lakefile.toml").read_text()
    return re.sub(r'(?m)^rev = ".*"$', f'rev = "{toolchain_tag(root)}"', text).strip()


def mathlib_problem(d: Path, root: Path = ROOT) -> str | None:
    """Why the Mathlib project at `d` cannot be used, or None. Setup may write into a directory that is missing, empty
    or its own (the marker kernel/tools/mathlib.sh leaves, or the lakefile it writes); any other is someone's own Lean
    project, used as it is when it is built at the kernel's toolchain with Mathlib at the revision setup would fetch
    (the kernel project requires every package of it by path), and never written into."""
    if not d.is_dir() or not any(d.iterdir()) or (d / ".stevin-mathlib").exists():
        return None
    try:
        if (d / "lakefile.toml").read_text().strip() == _our_lakefile(root):
            return None
    except OSError:
        pass
    want = (root / "kernel" / "lean" / "lean-toolchain").read_text().strip()
    tag = toolchain_tag(root)
    try:
        toolchain = (d / "lean-toolchain").read_text().strip()
    except OSError:
        toolchain = "none"
    rev = input_rev = None
    try:
        packages = json.loads((d / "lake-manifest.json").read_text()).get("packages") or []
        m = next((p for p in packages if p.get("name") == "mathlib"), {})
        rev, input_rev = m.get("rev"), m.get("inputRev")
    except (OSError, ValueError):
        pass
    pinned = None
    try:
        pm = json.loads((root / "hosted" / f"mathlib-manifest-{tag}.json").read_text()).get("packages") or []
        pinned = next((p.get("rev") for p in pm if p.get("name") == "mathlib"), None)
    except (OSError, ValueError):
        pass
    built = (d / ".lake" / "packages" / "mathlib" / ".lake" / "build" / "lib" / "lean" / "Mathlib.olean").exists()
    if toolchain == want and (rev == pinned if pinned else input_rev == tag) and built:
        return None
    have = f"{toolchain.split(':')[-1]} with Mathlib {input_rev or rev or 'none'}" + ("" if built else ", not built")
    return (f"{d} is a Lean project setup did not make ({have}), and Stevin needs Mathlib {tag} built for {want}. "
            "Setup leaves it as it is: give --mathlib an empty or new directory, or a project at that version, "
            "or leave --mathlib out")


# ---- the configuration ----

def _q(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_q(x) for x in v) + "]"
    s = str(v)
    if any(c in s for c in '"\\\n'):
        raise ValueError(f"unsafe value {s!r}")
    return f'"{s}"'


def basic_config(upstream: str, mathlib: Path, *, key_file: str | None = None, root: Path = ROOT) -> str:
    """config/endpoints.local.toml for a basic install. The committed config/endpoints.toml stays as it is; this file
    is laid over it (server/config.load_config). In a self-contained installation the key and landrun (which
    kernel/tools/setup.sh builds into $GOPATH/bin) are in the folder's local/."""
    if upstream not in UPSTREAMS:
        raise ValueError(f"no model service {upstream!r} at setup; one of {', '.join(UPSTREAMS)}, or write [upstream.<name>] by hand")
    u = UPSTREAMS[upstream]
    local = local_dir(root)
    landrun = {"landrun": str(local / "go" / "bin" / "landrun")} if local else {}
    tables: list[tuple[str, dict]] = [
        ("proxy", {"upstream": upstream}),
        (f"upstream.{upstream}", {"url": u["url"], "kind": u["kind"], "controlled": False,
                                  "api_key_file": key_file or key_path(upstream, root)}),
        ("kernel", {"mathlib_project": str(mathlib), **landrun}),
        # The public LeanSearch through the egress gateway, under the consent to Mathlib search, keywords only, at most
        # one request in 10 s and 300 a day (config/egress.toml); no Loogle in a basic install (a local one holds about
        # 6.4 GB of memory beside the kernel, a public one answers from another Mathlib and carries the page's formulas),
        # and no zbMATH mirror: the Librarian asks zbMATH Open's API through the gateway
        ("search.leansearch", {"url": "https://leansearch.net", "controlled": False, "via": "egress",
                               "machine": "leansearch.net", "timeout_s": 60}),
        ("search.loogle", {"url": ""}),
        ("search.zbmath", {"url": ""}),
    ] + ([("sandbox", landrun)] if landrun else [])
    out = ["# Written by ./stevinctl setup (server/install.py) for a basic install. Laid over config/endpoints.toml;",
           "# edit it freely: setup leaves an existing file as it is unless asked with --force-config."]
    for name, t in tables:
        out += ["", f"[{name}]"] + [f"{k} = {_q(v)}" for k, v in t.items()]
    return "\n".join(out) + "\n"


# The three models a page offers (doc/spec/6-runtime/models.md, R-94) and the agents' tables each is written into, as
# server/config.role_config reads them. The reader takes the Agents' model unless that model reads no images.
AGENTS_ROLES = ("conjecturer", "formaliser", "sage", "librarian", "genius")
PROVER_ROLES = ("prover", "experimenter")        # [agents.prover] a `model` alone: laid over [agents.formaliser]
CRITIC_ROLES = ("critic", "verifier")


def _section_bounds(lines: list[str], table: str) -> tuple[int, int] | None:
    """Where table `[table]` starts (its header's line) and ends (the next header, or the end), or None."""
    start = None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            if start is not None:
                return start, i
            name = s[2:].split("]]", 1)[0] if s.startswith("[[") else s[1:].split("]", 1)[0]
            if not s.startswith("[[") and name.strip() == table:
                start = i
    return (start, len(lines)) if start is not None else None


def set_keys(text: str, updates: dict[str, dict]) -> str:
    """`text` (a TOML file) with each `[table] key = value` of `updates` set: the key's line replaced in a table that
    has it, added under a table that does not, the table added at the end when the file has none. Comments, order and
    every other table stay. Refused (ValueError) when the result does not read back with exactly these values."""
    lines = text.splitlines()
    for table, keys in updates.items():
        for key, value in keys.items():
            # a key that is not bare in TOML (a model id with a dot) is written quoted
            name = key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else '"' + key.replace("\\", "").replace('"', "") + '"'
            line = f"{name} = {_q(value)}"
            got = _section_bounds(lines, table)
            if got is None:
                lines += ([""] if lines and lines[-1].strip() else []) + [f"[{table}]", line]
                continue
            start, end = got
            at = next((i for i in range(start + 1, end) if lines[i].split("=", 1)[0].strip() in (key, name) and "=" in lines[i]), None)
            if at is not None:
                lines[at] = line
            else:
                last = max([i for i in range(start, end) if lines[i].strip()] or [start])
                lines.insert(last + 1, line)
    out = "\n".join(lines) + "\n"
    back = tomllib.loads(out)
    for table, keys in updates.items():
        t = back
        for part in table.split("."):
            t = t.get(part) or {}
        for key, value in keys.items():
            if t.get(key) != value:
                raise ValueError(f"[{table}] {key} would read back as {t.get(key)!r}, not {value!r}")
    return out


def model_updates(agents: str, prover: str, critic: str, *, vision: bool | None) -> dict[str, dict]:
    """The model keys setup writes for the three choices. The reader follows the Agents' model unless the catalogue
    says it reads no images: a service's list that does not say (Anthropic's, OpenAI's) would otherwise leave the
    reader on a model of the service before; then it keeps the model configured for it."""
    out = {f"agents.{r}": {"model": agents} for r in AGENTS_ROLES + (("reader",) if vision is not False else ())}
    out |= {f"agents.{r}": {"model": prover} for r in PROVER_ROLES}
    out |= {f"agents.{r}": {"model": critic} for r in CRITIC_ROLES}
    return out


def write_models(agents: str, prover: str, critic: str, *, vision: bool | None, path: Path = LOCAL) -> str:
    """config/endpoints.local.toml with the three models set; what was done, in one line."""
    text = path.read_text() if path.exists() else ""
    path.write_text(set_keys(text, model_updates(agents, prover, critic, vision=vision)))
    return (f"Saved in {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: Agents {agents}, Prover {prover}, "
            f"Critic {critic}.")


def write_prices(upstream: str, prices: dict[str, tuple[float, float]], *, source: str = "", path: Path = LOCAL) -> str:
    """[upstream.<name>.prices] in config/endpoints.local.toml: each model's (input, output) dollars per million tokens,
    which the metering proxy charges a reply that reports no cost (proxy/upstreams.py). What was done, in one line."""
    if not prices:
        return ""
    text = path.read_text() if path.exists() else ""
    table = f"upstream.{upstream}.prices"
    note = f"# the chosen models' prices, dollars per million tokens in and out: {source}" if source else ""
    if f"[{table}]" not in text:
        text = text.rstrip("\n") + ("\n\n" if text.strip() else "") + (note + "\n" if note else "") + f"[{table}]\n"
    elif note:                                  # the note above the table says where the latest prices came from
        lines = text.splitlines()
        at = lines.index(f"[{table}]")
        if at and lines[at - 1].startswith("# the chosen models' prices"):
            lines[at - 1] = note
        else:
            lines.insert(at, note)
        text = "\n".join(lines) + "\n"
    path.write_text(set_keys(text, {table: {m: [float(a), float(b)] for m, (a, b) in prices.items()}}))
    return "Prices saved: " + "; ".join(f"{m} ${a:g}/${b:g} per million tokens in/out" for m, (a, b) in prices.items()) + "."


def write_speech(model: str | None, why: str = "", *, path: Path = LOCAL) -> None:
    """[speech] in config/endpoints.local.toml: the spelling the model service transcribes with, or `unavailable`
    with why it does not (server/consent.py then turns voice off and the talk button says why); an empty `unavailable`
    when it does."""
    text = path.read_text() if path.exists() else ""
    keys = {"model": model, "unavailable": ""} if model else {"unavailable": why}
    path.write_text(set_keys(text, {"speech": keys}))


def shipped_speech_model(root: Path = ROOT) -> str:
    """[speech] model as config/endpoints.toml ships it: the first spelling tried, whatever an earlier check wrote."""
    try:
        return str(tomllib.loads((root / "config" / "endpoints.toml").read_text()).get("speech", {}).get("model") or "")
    except (OSError, ValueError):
        return ""


def speech_step(cfg: dict, *, root: Path = ROOT, say=print, check=None, announce: bool = True) -> int:
    """Whether the model service transcribes, with which spelling, written down (`write_speech`) and said: 0 it does,
    3 it does not (voice will be unavailable), 4 it could not be asked (nothing written). Only for a `[speech]` that
    goes through the metering proxy to the model service; a Whisper of the mathematician's is not this check's."""
    from server import catalogue
    from server.model_picker import service
    sp = cfg.get("speech") or {}
    if not sp.get("via_proxy"):
        return 0
    name, url, kind, key = service(cfg)
    if not key:
        return 4
    host = urllib.parse.urlsplit(url).hostname or url
    models = catalogue.spellings(*(m for m in (shipped_speech_model(root), str(sp.get("model") or "")) if m))
    if not models:
        return 0
    if announce and kind != "anthropic":       # R-96: what goes where, before it goes (Anthropic is not asked)
        say(f"speech: a second of silence is sent to {url.rstrip('/')}/audio/transcriptions with your key, to check that "
            f"{name} transcribes speech")
    got, why = (check or catalogue.check_speech)(url, kind, key, models)
    path = root / "config" / "endpoints.local.toml"
    if got:
        write_speech(got, path=path)
        say(f"speech: {name} transcribes with {got} ({host})")
        return 0
    if got is None:
        say(f"speech: whether {name} transcribes speech could not be checked ({host}: {why}); voice is left as it was. "
            "./stevinctl models checks again.")
        return 4
    write_speech(None, f"the speech model is unavailable at {name} ({why})", path=path)
    say(f"speech: {name} cannot transcribe speech: {why}. Voice will be unavailable, and the talk button is greyed out. "
        "Voice needs OpenRouter or OpenAI as the model service, or a Whisper server of your own ([speech.local]).")
    return 3


def write_config(upstream: str, mathlib: Path, *, key_file: str | None = None, force: bool = False,
                 path: Path = LOCAL, dry: bool = False) -> str:
    """What was done, in one line."""
    text = basic_config(upstream, mathlib, key_file=key_file)
    tomllib.loads(text)                                    # never write what the loader would refuse
    if path.exists() and not force:
        return f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: kept as it is (--force-config writes a basic install's)"
    if dry:
        return f"would write {path}:\n{text}"
    path.write_text(text)
    return f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: written for a basic install on {upstream}"


def repls_proposal(memory_gib: float) -> tuple[int, str]:
    """How many REPLs the kernel should keep here, and the line that says so (kernel/repl.py)."""
    from kernel.repl import pool_size
    n = pool_size(memory_gib)
    return n, (f"Stevin keeps Lean ready while a page is open, so that a proof does not wait for it to start: about 5 GB each. "
               f"This computer gives it {memory_gib:.0f} GB, which fits {n}; that many proofs run at once, others wait their turn.")


def write_repls(answer: str, *, memory_gib: float | None = None, path: Path = LOCAL) -> str:
    """[kernel] repls in config/endpoints.local.toml: the number given, or the one proposed; what was done, in one line."""
    from kernel.repl import visible_memory_gib
    n, _ = repls_proposal(visible_memory_gib() if memory_gib is None else memory_gib)
    answer = answer.strip()
    if answer and not (answer.isascii() and answer.isdigit()):
        raise ValueError(f"{answer!r} is no whole number")
    n = int(answer) if answer else n
    path.write_text(set_keys(path.read_text(), {"kernel": {"repls": n}}))
    return f"Leans kept ready: {n} ([kernel] repls in {path.name})"


def kept_config_refusal(current: str, asked: str | None, key: str | None, key_file: str, path: Path = LOCAL) -> str | None:
    """Why setup stops, or None, when a configuration is in place and is kept (no --force-config): a model service other
    than the configured one, or a key that would replace the one in place, would not be used, so setup says how to
    change them instead of reporting a switch that did not happen. Setup runs again over a configuration (an update, a rerun after a failed step), and the
    file holds the models chosen, their prices and the person's own edits, so it is rewritten only when asked."""
    if not (asked and asked != current) and not key:
        return None
    where = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    lines = [f"setup: stopped: this installation uses the model service {current} ({where}), and setup keeps that file as it is."]
    if asked and asked != current:
        lines.append(f"  To move to {asked}: ./stevinctl setup --force-config --model-service {asked} --key-file FILE. "
                     "It writes that file again and asks for the models again.")
    elif key_file == "-":
        lines.append(f"  The model service {current} is configured to take no key.")
    else:
        lines.append(f"  To use another key for {current}: put it in {key_file} (chmod 600) and run ./stevinctl setup again.")
    lines.append(f"  To change a single setting, edit {where}.")
    return "\n".join(lines)


def _replaces(src: str, dest: str) -> bool:
    """Whether putting the key in `src` at `dest` would replace another key there: not when `dest` has none yet, or has
    this key already (setup run again with the same --key-file)."""
    if dest == "-":
        return True
    try:
        there = Path(dest).expanduser().read_text().strip()
    except OSError:
        return False
    try:
        return bool(there) and there != Path(src).expanduser().read_text().strip()
    except OSError:
        return True


def install_key(src: str, dest: str) -> str:
    """The key copied where the configuration names it, readable by this account alone."""
    s, d = Path(src).expanduser(), Path(dest).expanduser()
    if d.exists() and s.resolve() == d.resolve():
        os.chmod(d, 0o600)
        return f"key: {d} (mode 600)"
    key = s.read_text().strip()
    if not key:
        raise ValueError(f"{s} is empty")
    d.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(d, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(key + "\n")
    os.chmod(d, 0o600)
    return f"key: copied to {d} (mode 600)"


# ---- the index files ----

def index_plan(spec: dict) -> list[dict]:
    """Each index file with where it goes, where it is downloaded from (None until a release names one, or for a file
    always built here, `release = false`), its sha256, the command that builds it, and what the build is told and
    watched by: `takes` (how long, said before it starts), `source` (a file downloaded before the build, with its
    progress), `progress` and `count` (the files the build writes one line per item to, and how many items there are)."""
    repo, tag = str(spec.get("repo") or ""), str(spec.get("tag") or "")
    out = []
    for name, f in (spec.get("files") or {}).items():
        url = (f"https://github.com/{repo}/releases/download/{tag}/{name}"
               if repo and tag and f.get("release", True) is not False else None)
        out.append({"name": name, "dest": ROOT / str(f["dest"]), "url": url, "sha256": str(f.get("sha256") or ""),
                    "build": str(f.get("build") or ""), "release": f.get("release", True) is not False,
                    "takes": str(f.get("takes") or ""), "source": f.get("source"),
                    "progress": str(f.get("progress") or ""), "count": int(f.get("count") or 0)})
    return out


def _say(line: str) -> None:
    # flushed at once: a build's own output goes straight to the same place, and the reason for a wait comes before it
    print(line, flush=True)


def _size(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


def _left(seconds: float) -> str:
    m = round(seconds / 60)
    if m < 1:
        return "under a minute left"
    return f"about {m // 60} h {m % 60} min left" if m >= 60 else f"about {m} min left"


class Progress:
    """A bar on a terminal, redrawn in place; in a file or a pipe, a line at every tenth. The time left is this
    computer's own rate so far, counted from the first item (a build may spend minutes before its first, loading),
    and said only once 2 % are done."""

    def __init__(self, label: str, total: int, unit: str = "", *, out=None, tty: bool | None = None, now=time.monotonic):
        self.label, self.total, self.unit, self.now = label, total, unit, now
        self.out = out or sys.stdout
        self.tty = self.out.isatty() if tty is None else tty
        self.notes, self.log = self.out, None
        if out is None and tty is None and os.environ.get("STEVIN_SETUP_TTY") and os.environ.get("STEVIN_SETUP_LOG"):
            # under ./stevinctl setup, whose output goes through the setup log: the bar to setup's own terminal (by its
            # device, past the log's pipe and the terminal a logged step is given), its lines at every tenth into the
            # log, the build's own lines through the log to the screen
            dev = os.environ["STEVIN_SETUP_TTY"]
            try:
                self.out, self.tty = open(dev if dev.startswith("/dev/") else "/dev/tty", "w"), True
                self.log = open(os.environ["STEVIN_SETUP_LOG"], "a")
            except OSError:
                self.out, self.tty, self.log = sys.stdout, False, None
        self.first: tuple[float, int] | None = None
        self.tenth, self.shown = -1, False

    def _amount(self, n: int) -> str:
        if self.unit == "bytes":
            return _size(n) + (f" of {_size(self.total)}" if self.total else "")
        return f"{n:,}".replace(",", " ") + (f" of {self.total:,}".replace(",", " ") if self.total else "") + \
            (f" {self.unit}" if self.unit else "")

    def line(self, done: int) -> str:
        t = self.now()
        if done and self.first is None:
            self.first = (t, done)
        if not self.total:
            return f"{self.label}: {self._amount(done)}"
        frac = min(done / self.total, 1.0)
        bar = "█" * int(frac * 24) + "░" * (24 - int(frac * 24))
        left = ""
        if self.first and 0.02 <= frac < 1 and done > self.first[1] and t > self.first[0]:
            rate = (done - self.first[1]) / (t - self.first[0])
            left = " · " + _left((self.total - done) / rate)
        return f"{self.label} ▕{bar}▏ {int(frac * 100):3d} % · {self._amount(done)}{left}"

    def update(self, done: int) -> None:
        if not done:                                    # nothing yet (a build loading): the line before said what runs
            return
        text = self.line(done)
        tenth = int(10 * done / self.total) if self.total else -1
        new_tenth = tenth > self.tenth or (not self.total and self.tenth < 0)
        if new_tenth:
            self.tenth = tenth
        if self.tty:
            self.out.write("\r\033[K" + text)
            self.shown = True
            if self.log and new_tenth:
                self.log.write(text + "\n")
                self.log.flush()
        elif new_tenth:
            self.out.write(text + "\n")
        self.out.flush()

    def note(self, line: str) -> None:
        """A line of the build's own, above the bar."""
        if self.tty and self.shown:
            self.out.write("\r\033[K")
            self.out.flush()
        self.shown = False
        self.notes.write(line.rstrip("\n") + "\n")
        self.notes.flush()

    def end(self) -> None:
        if self.tty and self.shown:
            self.out.write("\n")
            self.out.flush()
        self.shown = False


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _download(url: str, dest: Path, want: str, *, label: str | None = None) -> str | None:
    """None when the file came and matched; else why not. Its progress against the server's Content-Length."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "stevin-setup"}), timeout=60) as r, \
                open(tmp, "wb") as out:
            bar = Progress(f"{label or dest.name}: downloading", int(r.headers.get("Content-Length") or 0), "bytes")
            done, last = 0, 0.0
            for block in iter(lambda: r.read(1 << 20), b""):
                out.write(block)
                done += len(block)
                if time.monotonic() - last >= 0.5:
                    bar.update(done)
                    last = time.monotonic()
            bar.update(done)
            bar.end()
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        return f"{url}: {type(e).__name__}: {e}"         # the URL: a network that refuses a host is told by it
    got = sha256(tmp)
    if want and got != want:
        tmp.unlink(missing_ok=True)
        return f"sha256 {got[:12]}…, not the {want[:12]}… config/indexes.toml names"
    tmp.replace(dest)
    return None


def _gh_download(repo: str, tag: str, name: str, dest: Path, want: str) -> str | None:
    """The same file through `gh`, signed in: a private repository's release, before the project is public."""
    if not shutil.which("gh"):
        return "no gh"
    r = subprocess.run(["gh", "release", "download", tag, "--repo", repo, "--pattern", name, "--dir", str(dest.parent), "--clobber"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        lines = (r.stderr or r.stdout or "").strip().splitlines()
        return lines[-1] if lines else "gh failed"
    if want and sha256(dest) != want:
        dest.unlink(missing_ok=True)
        return "sha256 does not match"
    return None


def indexes(dry: bool = False, *, log=_say, build=None) -> int:
    """Every index file in place, in the order config/indexes.toml names them: kept when it is there (a file built here
    has a sha256 of its own: the index's status, server/indexes.py, says when one is stale), else downloaded from the
    release and checked against its sha256, else through gh, else built here: its source downloaded first, how long it
    takes said before it starts."""
    spec = tomllib.loads(INDEXES.read_text())
    build = build or _build
    failed = 0
    for f in index_plan(spec):
        dest, t0 = f["dest"], time.monotonic()
        if dest.exists():
            log(f"{f['name']}: in place")
            continue
        if dry:
            log(f"{f['name']}: would download {f['url'] or '(no release named yet)'}, else build it ({f['build']})")
            continue
        why = _download(f["url"], dest, f["sha256"], label=f["name"]) if f["url"] else (
            "always built here" if f.get("release") is False else "no release named in config/indexes.toml yet")
        if why and f["url"]:
            log(f"{f['name']}: not downloaded ({why}); trying gh")
            why = _gh_download(str(spec["repo"]), str(spec["tag"]), f["name"], dest, f["sha256"])
        if why is None:
            log(f"{f['name']}: downloaded and checked ({f['sha256'][:12]}…) in {time.monotonic() - t0:.0f} s")
            continue
        log(f"{f['name']}: {why}" + ("" if f.get("release") is False else "; building it here") + f" ({f['build']})"
            + (f". It takes {f['takes']}." if f.get("takes") else ""))
        src = f.get("source")
        if src and not (ROOT / str(src["dest"])).is_file():
            no = _download(str(src["url"]), ROOT / str(src["dest"]), str(src.get("sha256") or ""),
                           label=f"{f['name']}: its source")
            if no:
                log(f"{f['name']}: its source could not be downloaded ({no}); NOT BUILT")
                failed += 1
                continue
        if build(f) != 0 or not dest.exists():
            log(f"{f['name']}: NOT BUILT")
            failed += 1
        else:
            log(f"{f['name']}: built in {time.monotonic() - t0:.0f} s")
    return 1 if failed else 0


def _count_lines(files: dict[Path, tuple[int, int]], pattern: str) -> int:
    """Lines written so far to the files `pattern` matches, read on from where each was last read."""
    for p in ROOT.glob(pattern):
        off, n = files.get(p, (0, 0))
        try:
            with open(p, "rb") as fh:
                fh.seek(off)
                chunk = fh.read()
        except OSError:
            continue
        files[p] = (off + len(chunk), n + chunk.count(b"\n"))
    return sum(n for _, n in files.values())


def _build(f: dict, *, poll: float = 2.0) -> int:
    """The build command, its own lines passed on as they come; with `progress` and `count`, a bar of the lines its
    output files have so far."""
    if not (f.get("progress") and f.get("count")):
        return subprocess.run(["bash", "-c", f["build"]], cwd=ROOT).returncode
    p = subprocess.Popen(["bash", "-c", f["build"]], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         bufsize=1)
    bar = Progress(f"{f['name']}: building", f["count"], "written")
    lock = threading.Lock()

    def relay():
        for line in p.stdout:
            with lock:
                bar.note(line)
    t = threading.Thread(target=relay, daemon=True)
    t.start()
    seen: dict[Path, tuple[int, int]] = {}
    while p.poll() is None:
        n = _count_lines(seen, f["progress"])
        with lock:
            if n:
                bar.update(n)
        time.sleep(poll)
    t.join(timeout=5)
    with lock:
        bar.update(_count_lines(seen, f["progress"]))   # the last lines, written after the last look
        bar.end()
    return p.returncode


# ---- the setup log's diagnosis ----

def _first_line(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return ((r.stdout or r.stderr).strip().splitlines() or ["?"])[0].split(" (x86")[0].split(" libcurl/")[0][:120]
    except (OSError, subprocess.SubprocessError):
        return "not found"


def _proxy(value: str) -> str:
    """A proxy setting as its scheme, host and port: a user name or a password in it never goes into a log."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(value if "://" in value else "http://" + value)
        return f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port else "")
    except ValueError:
        return "set (unreadable)"


def diagnose(*, read=_read, env: dict | None = None, run=_first_line) -> list[str]:
    """What a maintainer needs to know of this computer to diagnose a failed installation: the system, the processor,
    memory and disk, the tools' versions, the kernel's settings the sandbox depends on, the user manager and a proxy.
    Which host a network refused is not guessed here from a list: each download says its URL when it fails, in the
    step's own output in the log. Nothing personal: no key, no user name in a path (the setup log writes the home
    folder as ~), a proxy as its host."""
    env = dict(os.environ) if env is None else env
    out = []
    say = lambda k, v: out.append(f"{k + ':':<22}{v}")
    osr = {}
    for line in (read("/etc/os-release") or "").splitlines():
        k, _, v = line.partition("=")
        osr[k] = v.strip().strip('"')
    version = (read("/proc/version") or "").lower()
    u = platform.uname()
    say("system", f"{osr.get('PRETTY_NAME') or u.system}, kernel {u.release}, {u.machine}")
    say("under", "WSL2" if "microsoft" in version else ("a container" if Path("/.dockerenv").exists() else "no WSL"))
    cpu = next((ln.split(":", 1)[1].strip() for ln in (read("/proc/cpuinfo") or "").splitlines()
                if ln.startswith("model name")), u.processor or "?")
    usable = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    say("processor", f"{cpu}, {os.cpu_count()} cores ({usable} usable)")
    mem = {ln.split(":")[0]: int(ln.split()[1]) for ln in (read("/proc/meminfo") or "").splitlines() if ln.split()[1:2]
           and ln.split()[1].isdigit()}
    if mem:
        say("memory", f"{mem.get('MemTotal', 0) / 1048576:.1f} GB, {mem.get('MemAvailable', 0) / 1048576:.1f} GB available, "
                      f"swap {mem.get('SwapTotal', 0) / 1048576:.1f} GB")
    for where in (ROOT, Path.home()):
        try:
            say("disk free", f"{shutil.disk_usage(where).free / 1e9:.0f} GB at {'the clone' if where == ROOT else '~'}")
        except OSError:
            pass
    say("python3", sys.version.split()[0])
    for tool, cmd in (("uv", ["uv", "--version"]), ("git", ["git", "--version"]), ("curl", ["curl", "--version"]),
                      ("bwrap", ["bwrap", "--version"]), ("elan", ["elan", "--version"]), ("go", ["go", "version"]),
                      ("gh", ["gh", "--version"]), ("systemd user manager", ["systemctl", "--user", "is-system-running"])):
        say(tool, run(cmd) if shutil.which(cmd[0]) else "not found")
    for key, path in (("userns clone", "/proc/sys/kernel/unprivileged_userns_clone"),
                      ("userns max", "/proc/sys/user/max_user_namespaces"),
                      ("apparmor userns", "/proc/sys/kernel/apparmor_restrict_unprivileged_userns"),
                      ("lsm", "/sys/kernel/security/lsm")):
        v = read(path)
        if v is not None:
            say(key, v.strip())
    say("locale", env.get("LC_ALL") or env.get("LANG") or "unset")
    proxies = {k.lower(): v for k, v in env.items() if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy") and v}
    say("proxy", ", ".join(f"{k}={_proxy(v) if k != 'no_proxy' else v[:80]}" for k, v in sorted(proxies.items())) or "none")
    return out


# ---- a release (scripts/release.sh) ----

def stamp_release(text: str, repo: str, tag: str, digests: dict[str, str]) -> str:
    """config/indexes.toml's text naming a release: its repository, its tag and each released file's sha256, the rest
    of the file (its comments) as it was. Checked by reading it back."""
    import re
    text = re.sub(r'(?m)^repo = ".*"$', f'repo = "{repo}"', text, count=1)
    text = re.sub(r'(?m)^tag = ".*"$', f'tag = "{tag}"', text, count=1)
    for name, digest in digests.items():
        head = f'[files."{name}"]'
        i = text.index(head)
        j = text.find("\n[", i + len(head))
        block = text[i:j if j >= 0 else len(text)]
        block = re.sub(r'(?m)^sha256 = ".*"$', f'sha256 = "{digest}"', block, count=1)
        text = text[:i] + block + (text[j:] if j >= 0 else "")
    back = tomllib.loads(text)
    assert back["repo"] == repo and back["tag"] == tag and all(back["files"][n]["sha256"] == d for n, d in digests.items())
    return text


def release_info(spec: dict, argv: list[str]) -> int:
    """`release-files`, `release-repo`, `release-sha NAME` and `release-is REPO TAG` (the module's docstring)."""
    cmd, args = argv[0], argv[1:]
    files = spec.get("files") or {}
    if cmd == "release-files" and not args:
        for name, f in files.items():
            if f.get("release", True) is not False:
                print(f"{name}\t{f['dest']}")
        return 0
    if cmd == "release-repo" and not args:
        print(str(spec.get("repo") or ""))
        return 0
    if cmd == "release-sha" and len(args) == 1 and args[0] in files:
        print(str(files[args[0]].get("sha256") or ""))
        return 0
    if cmd == "release-is" and len(args) == 2:
        return 0 if (spec.get("repo"), spec.get("tag")) == (args[0], args[1]) else 1
    print(__doc__)
    return 2


# ---- the command line ----

def _arg(argv: list[str], flag: str, default=None):
    return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else default


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "check"
    sys.path.insert(0, str(ROOT))
    from server.config import load_config
    cfg = load_config(ROOT)
    mathlib = Path(_arg(argv, "--mathlib") or mathlib_dir(cfg)).expanduser()
    if cmd == "check":
        have = (mathlib / "lake-manifest.json").exists()
        prefetch = "--prefetch" in argv
        problems = check(free_gb=None if have else _free_gb(mathlib), memory_gb=None if prefetch else _memory_gb(),
                         prefetch=prefetch)
        theirs = mathlib_problem(mathlib)
        if theirs:
            problems.append(theirs)
        for p in problems:
            print(f"setup: {p}")
        if not problems:
            print(f"setup: this computer has what {'a prefetch' if prefetch else 'a basic install'} needs ({platform.system()}"
                  f"{', WSL' if 'microsoft' in (_read('/proc/version') or '').lower() else ''})")
        return 1 if problems else 0
    if cmd == "go-bin":                       # the folder of the Go to build landrun with, or nothing
        print(go_bin(gos(dict(os.environ))) or "")
        return 0
    if cmd == "mathlib-dir":
        print(mathlib)
        return 0
    if cmd == "repls":                        # the Leans kept ready: `--ask` prints the proposal (nothing when one is set), else it is written
        from kernel.repl import visible_memory_gib
        if "--ask" in argv:
            if not LOCAL.exists() or "repls" not in (tomllib.loads(LOCAL.read_text()).get("kernel") or {}):
                print(*repls_proposal(visible_memory_gib()), sep="\t")
            return 0
        try:
            print(write_repls(argv[1] if len(argv) > 1 else ""))
        except ValueError as e:
            print(f"setup: {e}")
            return 2
        return 0
    if cmd == "model-services":               # the names setup offers, for its question
        print(" ".join(UPSTREAMS))
        return 0
    if cmd == "model-service":                # the one this installation is configured for, after `config`
        print(str((load_config(ROOT).get("proxy") or {}).get("upstream") or "?"))
        return 0
    if cmd == "config":
        asked = _arg(argv, "--model-service")
        upstream = asked or "openrouter"
        if upstream not in UPSTREAMS:          # said in one sentence, not as a traceback
            print(f"setup: Stevin has no model service called {upstream!r} at setup; it offers {', '.join(UPSTREAMS)}")
            return 2
        key = _arg(argv, "--key-file")
        if LOCAL.exists() and "--force" not in argv:
            from server.config import upstream as configured
            kept = str(configured(cfg).get("key_file") or "-")
            why = kept_config_refusal(str((cfg.get("proxy") or {}).get("upstream") or ""), asked,
                                      key if key and _replaces(key, kept) else None, kept, LOCAL)
            if why:
                print(why)
                return 5
            print(write_config(upstream, mathlib, key_file=None, path=LOCAL, dry="--dry-run" in argv))
            if key and kept != "-" and "--dry-run" not in argv:   # where the kept configuration has its key, none there yet
                print(install_key(key, kept))
            return 0
        dest = None
        if key:
            dest = key_path(upstream)
        print(write_config(upstream, mathlib, key_file=None, force="--force" in argv, path=LOCAL, dry="--dry-run" in argv))
        if key and "--dry-run" not in argv:
            print(install_key(key, dest))
        return 0
    if cmd == "check-key":                    # whether the model service takes the key in its file (setup, at the prompt)
        from server import catalogue
        from server.model_picker import service
        name, url, kind, key = service(cfg)
        if not key:
            print(f"key: none for {name} yet")
            return 3
        host = urllib.parse.urlsplit(url).hostname or url
        ok, why = catalogue.check_key(url, kind, key)
        if ok:
            print(f"key: {name} accepted it ({host})")
            return 0
        if ok is None:
            print(f"key: {name} could not be asked whether it takes the key ({host}: {why}); it is kept as pasted")
            return 4
        if "--drop-refused" in argv:
            from server.config import upstream
            Path(str(upstream(cfg)["key_file"])).expanduser().unlink(missing_ok=True)
        print(f"key: {name} refused it ({host}: {why}). Check that it is a key for {name}, copied whole.")
        return 3
    if cmd == "check-speech":                 # whether the model service transcribes, and how it spells the model
        return speech_step(cfg)
    if cmd == "diagnose":
        for line in diagnose():
            print(line)
        return 0
    if cmd == "indexes":
        return indexes(dry="--dry-run" in argv)
    if cmd.startswith("release-"):
        return release_info(tomllib.loads(INDEXES.read_text()), argv)
    if cmd == "stamp-release" and len(argv) == 3:
        spec = tomllib.loads(INDEXES.read_text())
        digests = {f["name"]: sha256(f["dest"]) for f in index_plan(spec) if f["release"]}
        INDEXES.write_text(stamp_release(INDEXES.read_text(), argv[1], argv[2], digests))
        print(f"config/indexes.toml: {argv[1]} {argv[2]}, " + ", ".join(f"{n} {d[:12]}…" for n, d in digests.items()))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
