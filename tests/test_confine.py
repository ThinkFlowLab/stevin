"""The confinement chain as argv (fast, runs nothing): sandbox/chain.py and kernel/confine.py."""

from pathlib import Path

from kernel import confine
from sandbox.chain import Limits, Spec, landrun_argv, unit_argv, unit_properties, walls_argv

LR = Path("/opt/landrun")


def spec(**kw) -> Spec:
    base = dict(unit="stevin-x", argv=("python", "main.py"), cwd=Path("/scratch/x/work"), meta=Path("/scratch/x/report.json"),
                rwx=(Path("/scratch/x/work"),), env={"HOME": "/scratch/x/work"})
    return Spec(**{**base, **kw})


def test_no_socket_family_but_netlink_and_no_io_uring():
    props = unit_properties(Limits())
    assert "RestrictAddressFamilies=AF_NETLINK" in props          # an allow-list: AF_UNIX, AF_INET, AF_VSOCK are all out
    assert any(p.startswith("SystemCallFilter=~io_uring_setup") for p in props)
    assert "MemorySwapMax=0" in props and "MemoryMax=1024M" in props and "OOMPolicy=continue" in props


def test_landrun_never_grants_the_home_or_tmp():
    argv = landrun_argv(spec(), LR)
    granted = [argv[i + 1] for i, a in enumerate(argv) if a in ("--ro", "--rox", "--rw", "--rwx")]
    assert "/scratch/x/work" in granted and "/usr" in granted
    home = str(Path.home())
    assert not any(g == "/" or g == home or g.startswith(home + "/.") or g in ("/tmp", "/dev", "/home") for g in granted), granted
    assert "--best-effort" in argv and argv[argv.index("--") + 1:] == ["python", "main.py"]


def test_the_system_git_config_is_read_only_and_only_where_it_exists(monkeypatch):
    """lake runs git inside the walls; a system config git cannot read stops it."""
    def pairs(argv):
        return [(a, argv[i + 1]) for i, a in enumerate(argv) if a in ("--ro", "--rox", "--rw", "--rwx")]
    monkeypatch.setattr("os.path.exists", lambda p: True)
    assert ("--ro", "/etc/gitconfig") in pairs(landrun_argv(spec(), LR))
    assert not any(p == "/etc/gitconfig" and f != "--ro" for f, p in pairs(landrun_argv(spec(), LR)))
    monkeypatch.setattr("os.path.exists", lambda p: p != "/etc/gitconfig")
    assert not any(p == "/etc/gitconfig" for _, p in pairs(landrun_argv(spec(), LR)))


def test_walls_drop_to_the_plain_user_after_the_private_shm():
    argv = walls_argv(spec(), LR, 1000, 1000)
    assert argv[:4] == ["unshare", "--user", "--map-root-user", "--mount"] and "--net" in argv and "--mount-proc" in argv
    sh = argv[argv.index("-c") + 1]
    assert "mount -t tmpfs -o size=64m" in sh and "/dev/shm" in sh
    assert "--map-user=1000" in argv and argv.index("--map-user=1000") > argv.index("-c")   # capabilities go at this exec


def test_the_unit_is_named_supervised_and_sliced():
    argv = unit_argv(spec(), landrun=LR, python=Path("/py"), supervise=Path("/sup.py"), uid=1000, gid=1000)
    assert "--unit=stevin-x" in argv and "--slice=stevin-sandbox.slice" in argv and "--pipe" not in argv
    i = argv.index("/sup.py")
    assert argv[i - 2:i] == ["/py", "-I"] and "--meta" in argv[i:] and "unshare" in argv[i:]


def test_lean_shapes(tmp_path):
    lenv = confine.LeanEnv(sysroot=Path("/toolchain"), env={"LEAN_PATH": "/x", "PATH": "/toolchain/bin:/usr/bin"})
    kw = dict(unit="stevin-k-1", lean_dir=tmp_path, lenv=lenv, packages=Path("/mathlib/.lake/packages"), tools=[Path("/tools")],
              meta=tmp_path / "m.json", limits=confine.lean_limits(wall_s=300, memory_mb=6144, data_mb=None))
    read = confine.spec("read", ["/toolchain/bin/lean", "--json", "Scratch/a.lean"], **kw)
    assert read.rwx == () and read.ro == (tmp_path, Path("/mathlib/.lake/packages")) and read.slice == "stevin-kernel.slice"
    assert read.env["HOME"] == "/nonexistent"
    build = confine.spec("build", ["lake", "build", "Challenges.A"], **kw)
    assert build.rwx == (tmp_path / ".lake",) and build.env["HOME"].startswith(str(tmp_path / ".lake"))
    assert "LimitDATA" not in " ".join(unit_properties(build.limits))      # Lean's thread stacks count as data; it cannot start


def test_probe_verdict_needs_every_line_refused():
    good = "\n".join(f"probe {k} REFUSED" for k in ("key", "localkey", "ssh", "home", "token", "write", "tmp", "tcp", "docker"))
    assert confine.probe_verdict(good)["ok"]
    assert not confine.probe_verdict(good.replace("probe key REFUSED", "probe key READ 73 bytes"))["ok"]
    assert not confine.probe_verdict(good.replace("probe tcp REFUSED\n", ""))["ok"]         # a missing line is a failure
    assert not confine.probe_verdict(good.replace("probe localkey REFUSED", "probe localkey LISTED 1"))["ok"]
    assert not confine.probe_verdict("")["ok"]


def test_a_certifications_project_has_no_path_into_the_kernel_projects_build(tmp_path):
    """exploit 16: a run's LEAN_PATH names its own build, never the shared .lake another run could write."""
    from kernel.confine import LeanEnv, moved
    lean, run = tmp_path / "lean", tmp_path / "lean" / ".runs" / "X-1"
    lenv = LeanEnv(sysroot=tmp_path / "tc", env={
        "LEAN_PATH": f"/srv/m/.lake/packages/mathlib/.lake/build/lib/lean:{lean}/.lake/build/lib/lean:{tmp_path}/tc/lib/lean",
        "PATH": f"{tmp_path}/tc/bin:{lean}/.lake/build/bin:/usr/bin", "LEAN_ABORT_ON_PANIC": "1"})
    got = moved(lenv, lean, run).env
    assert got["LEAN_PATH"].split(":") == ["/srv/m/.lake/packages/mathlib/.lake/build/lib/lean", f"{run}/.lake/build/lib/lean",
                                           f"{tmp_path}/tc/lib/lean"]
    assert f"{lean}/.lake" not in got["PATH"].replace(f"{run}/.lake", "")
    assert got["LEAN_ABORT_ON_PANIC"] == "1"


MOUNTINFO = """44 1 8:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw
239 44 259:1 / /nvme rw,noatime shared:206 - ext4 /dev/nvme0n1p1 rw
243 44 259:1 /home /home rw,noatime shared:206 - ext4 /dev/nvme0n1p1 rw
235 44 259:1 /srv /srv rw,noatime shared:206 - ext4 /dev/nvme0n1p1 rw
"""


def test_the_home_directory_is_found_wherever_else_its_disk_is_mounted():
    """Where /home is /nvme/home, a tmpfs over /home alone leaves /nvme/home/<user>/.apikeys readable."""
    assert confine.mount_aliases(Path("/home/user1"), MOUNTINFO) == (Path("/nvme"),)
    assert confine.mount_aliases(Path("/srv/stevin/mathlib"), MOUNTINFO) == (Path("/nvme"),)
    assert confine.mount_aliases(Path("/etc"), MOUNTINFO) == ()


def test_the_certify_shape_is_an_allow_list_root_and_lets_bwrap_start(tmp_path):
    """bwrap's own sandbox is a deny-list and leaves the home directory readable at /nvme; the certify shape
    pivots into a new root that holds only what it lists, then drops to the plain user."""
    from sandbox.chain import mounts_script
    lenv = confine.LeanEnv(sysroot=Path("/home/u/.elan/toolchains/v4.35.0"), env={"PATH": "/home/u/.elan/toolchains/v4.35.0/bin:/usr/bin"})
    run = tmp_path / "run"
    sp = confine.spec("certify", ["lake", "comparator"], unit="stevin-c", lean_dir=run, lenv=lenv, packages=Path("/srv/m/.lake/packages"),
                      tools=[], meta=tmp_path / "m.json", limits=confine.lean_limits(wall_s=60, memory_mb=4096, data_mb=None))
    assert sp.walls == "mounts" and sp.rw == (run,) and sp.rwx == ()
    sh = mounts_script(sp)
    binds = [l.split()[-1] for l in sh.splitlines() if l.strip().startswith("mount --rbind")]
    assert all(b.startswith("/tmp/.root") for b in binds)                       # nothing bound but into the new root
    named = {b[len("/tmp/.root"):] for b in binds}
    assert {"/dev", "/usr", str(lenv.sysroot), str(run), f"{run}/mathlib-project"} <= named
    assert not any(n == "/" or n.startswith(("/home/u/.apikeys", "/nvme", "/srv/stevin", "/opt", "/mnt")) for n in named), named
    assert f"mount -o remount,bind,ro /tmp/.root{lenv.sysroot}" in sh and f"remount,bind,ro /tmp/.root{run}\n" not in sh + "\n"
    assert sh.index(f"/tmp/.root{run}/mathlib-project") > sh.index(f"/tmp/.root{run}\n") if f"/tmp/.root{run}\n" in sh else True
    lines = sh.splitlines()
    assert any("pivot_root" in l or "syscall" in l for l in lines) and lines[lines.index("umount -l /.old") - 1] == "cd /"
    assert lines[-1] == 'exec "$@"' and lines[-2] == f"cd {run}"
    argv = unit_argv(sp, landrun=LR, python=Path("/py"), supervise=Path("/sup.py"), uid=1000, gid=1000)
    assert "RestrictAddressFamilies=AF_NETLINK AF_INET" in argv and "/opt/landrun" not in argv
    assert argv.index("--map-user=1000") > argv.index("-c") and argv[-2:] == ["lake", "comparator"]
    rd = confine.spec("read", ["lean"], unit="stevin-r", lean_dir=run, lenv=lenv, packages=Path("/srv/m/.lake/packages"), tools=[],
                      meta=tmp_path / "m.json", limits=confine.lean_limits(wall_s=60, memory_mb=4096, data_mb=None))
    assert "RestrictAddressFamilies=AF_NETLINK" in unit_argv(rd, landrun=LR, python=Path("/py"), supervise=Path("/sup.py"), uid=1, gid=1)


def test_the_probe_tries_the_key_at_every_alias_and_bwraps_tmpfs_is_judged_by_what_persisted():
    src = confine.probe_source(Path("/home/u"), Path("/home/u/stevin"), aliases=(Path("/nvme"),), tag="c-")
    assert 'probe c-alias0 {← tryRead "/nvme/home/u/.apikeys/openrouter_ai"}' in src and "probe key" not in src
    out = "\n".join(f"probe c-{k} REFUSED" for k in ("key", "localkey", "ssh", "token", "tcp", "docker", "alias0")) + \
          "\nprobe c-home LISTED 2\nprobe c-write WROTE\nprobe c-tmp WROTE"
    assert not confine.probe_verdict(out, aliases=1, tag="c-")["ok"]                      # the landrun shapes: all REFUSED
    assert confine.probe_verdict(out, aliases=1, tag="c-", bwrap=True)["ok"]
    assert not confine.probe_verdict(out, aliases=1, tag="c-", bwrap=True, persisted=True)["ok"]
    assert not confine.probe_verdict(out.replace("c-alias0 REFUSED", "c-alias0 READ 37 bytes"), aliases=1, tag="c-", bwrap=True)["ok"]
    assert not confine.probe_verdict(out.replace("probe c-alias0 REFUSED\n", ""), aliases=1, tag="c-", bwrap=True)["ok"]


def test_the_probe_names_paths_outside_the_allow_list():
    src = confine.probe_source(Path("/home/u"), Path("/home/u/stevin"), outside=("/etc/hostname", "/srv"))
    assert 'probe outside0 {← tryRead "/etc/hostname"}' in src and 'probe outside1 {← tryList "/srv"}' in src
    base = "\n".join(f"probe {k} REFUSED" for k in ("key", "localkey", "ssh", "token", "tcp", "docker"))
    assert confine.probe_verdict(base + "\nprobe outside0 REFUSED\nprobe outside1 REFUSED", outside=2, bwrap=True)["ok"]
    assert not confine.probe_verdict(base + "\nprobe outside0 READ 9 bytes\nprobe outside1 REFUSED", outside=2, bwrap=True)["ok"]


def test_elan_is_found_where_elan_home_says_else_in_the_home(monkeypatch, tmp_path):
    monkeypatch.delenv("ELAN_HOME", raising=False)
    assert confine.elan_home() == Path.home() / ".elan"
    monkeypatch.setenv("ELAN_HOME", str(tmp_path / "local" / "elan"))       # a self-contained installation's (stevinctl)
    assert confine.elan_home() == tmp_path / "local" / "elan"


def test_both_self_tests_try_the_key_of_a_self_contained_installation():
    from sandbox import runner
    src = confine.probe_source(Path("/home/u"), Path("/home/u/stevin"))
    assert 'probe localkey {← tryList "/home/u/stevin/local/keys"}' in src
    assert '"readLocalKeys": refused(lambda: os.listdir(os.path.join(REPO, "local", "keys")))' in runner.SELF_TEST
