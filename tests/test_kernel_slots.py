"""kernel/service.Kernel's slots: as many Lean runs at once as `[kernel] slots` says, one at a time per
challenge name, every answer naming the machine that ran it. The Lean runs are faked; the real ones are the slow suite."""

import asyncio

import pytest
import socket

from kernel.service import Kernel

CFG = {"comparator": "kernel/tools/none/a/b/c/comparator", "lean4export": "x", "landrun": "/nonexistent/landrun",
       "nanoda": "/nonexistent/nanoda", "mathlib_project": "/nonexistent", "sandbox": False}


def kernel(tmp_path, slots, **cfg):
    for d in ("Scratch", "Challenges", "Solutions"):
        (tmp_path / d).mkdir(exist_ok=True)
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")
    k = Kernel({**CFG, "slots": slots, **cfg}, tmp_path)
    k.running = k.peak = 0

    async def exec_(shape, argv, **kw):
        k.running += 1
        k.peak = max(k.peak, k.running)
        await asyncio.sleep(0.05)
        k.running -= 1
        return 0, "", 0.05
    k.exec = exec_
    k.run = lambda argv, **kw: exec_("build", argv)
    return k


async def test_compiles_run_up_to_the_slots_at_once(tmp_path):
    k = kernel(tmp_path, 3)
    await asyncio.gather(*[k.compile("theorem t : True := trivial", ["t"]) for _ in range(8)])
    assert k.peak == 3
    assert k.info_cache["slots"] == 3 and k.info_cache["machine"] == socket.gethostname()


async def test_one_slot_is_one_lean_at_a_time_as_on_the_laptop(tmp_path):
    k = kernel(tmp_path, 1)
    await asyncio.gather(*[k.compile("theorem t : True := trivial", ["t"]) for _ in range(4)])
    assert k.peak == 1


async def test_certifications_of_one_name_wait_for_each_other_and_others_do_not(tmp_path):
    k = kernel(tmp_path, 8)
    for n in ("CA", "CB"):
        (tmp_path / "Challenges" / f"{n}.lean").write_text("theorem t : True := sorry\n")
    out = await asyncio.gather(k.certify("CA", "s", ["t"]), k.certify("CA", "s", ["t"]), k.certify("CB", "s", ["t"]))
    assert k.peak == 2, "the two of CA one after the other, CB beside them"
    assert all(o["machine"] == socket.gethostname() for o in out)


async def test_two_kernels_share_the_machine_s_pool_of_lean_runs(tmp_path):
    """Each account's kernel has its slots, and a pool shared by all bounds the machine."""
    pool = tmp_path / "pool"
    ks = []
    for name in ("a", "b"):
        d = tmp_path / name
        d.mkdir()
        k = kernel(d, 4)
        ks.append(k)
    from kernel.pool import LeanPool
    for k in ks:
        k.pool = LeanPool(pool, 3, poll_s=0.01)
    running = {"n": 0, "peak": 0}

    async def exec_(shape, argv, **kw):
        running["n"] += 1
        running["peak"] = max(running["peak"], running["n"])
        await asyncio.sleep(0.05)
        running["n"] -= 1
        return 0, "", 0.05
    for k in ks:
        k.exec = exec_
    await asyncio.gather(*[k.compile("theorem t : True := trivial", ["t"]) for k in ks for _ in range(6)])
    assert running["peak"] == 3 and ks[0].pool.in_use() == 0
    assert ks[0]._info()["pool"]["size"] == 3


async def test_a_token_is_given_back_when_its_holder_dies(tmp_path):
    import os
    import subprocess
    import sys
    from kernel.pool import LeanPool
    pool = LeanPool(tmp_path, 1, poll_s=0.01)
    holder = subprocess.Popen([sys.executable, "-c", "import fcntl, os, sys, time\n"
                               f"fd = os.open({str(tmp_path / 'run-000.lock')!r}, os.O_RDWR | os.O_CREAT)\n"
                               "fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); time.sleep(30)"], stdout=subprocess.PIPE)
    assert holder.stdout.readline().strip() == b"held"
    assert pool.in_use() == 1
    holder.kill(); holder.wait()
    async with pool.token():
        assert pool.in_use() == 1
    assert pool.in_use() == 0


async def test_a_token_is_taken_on_a_lock_file_this_account_cannot_write(tmp_path):
    # another account's lock file, 0644, would fail the self-test with EACCES on O_RDWR | O_CREAT
    from kernel.pool import LeanPool
    for i in range(2):
        (tmp_path / f"run-{i:03d}.lock").touch(mode=0o444)
    pool = LeanPool(tmp_path, 2, poll_s=0.01)
    async with pool.token():
        async with pool.token():
            assert pool.in_use() == 2
    assert pool.in_use() == 0


async def test_paranoid_kernels_run_at_once_and_every_one_must_accept(tmp_path):
    """--paranoid everywhere, its checks run in parallel: five `lake comparator`
    runs at once, each in a project of its own and configured with one kernel, each given the caller's clock; one
    rejection refuses the certificate at `replay_leanchecker`."""
    import json
    from kernel.confine import LeanEnv
    k = kernel(tmp_path, 8)
    k.checker, k.sandbox_on, k.paranoid, k.lenv = "lake", False, True, LeanEnv(sysroot=tmp_path / "tc", env={})
    seen, live = [], {"n": 0, "peak": 0}
    reject = {"name": None}

    async def run(argv, **kw):
        cfg = json.loads((kw["cwd"] / "comparator.json").read_text())
        (kname,) = cfg["external_kernels"]
        assert "enable_nanoda" not in cfg
        seen.append((kname, kw.get("timeout"), kw["cwd"]))
        live["n"] += 1
        live["peak"] = max(live["peak"], live["n"])
        await asyncio.sleep(0.05)
        live["n"] -= 1
        if kname == reject["name"]:
            return 1, f"Exporting #[t] from Solutions.C\n{kname} kernel rejected the solution\nerror: {kname} exited with 1\n", 0.1
        return 0, f"Exporting #[t] from Solutions.C\nRunning {kname} kernel on solution\n{kname} kernel accepts the solution\nYour solution is okay!\n", 0.1
    k.run = run
    (tmp_path / "Challenges" / "C.lean").write_text("theorem t : True := sorry\n")
    d = await k.certify("C", "theorem t : True := trivial", ["t"], timeout=300)
    from kernel.service import PARANOID_CLOCK
    assert d["accepted"] and live["peak"] == 5 and {t for _, t, _ in seen} == {300 * PARANOID_CLOCK}
    assert [n for n, _, _ in seen][0] == "nanoda" and len({c for _, _, c in seen}) == 5
    assert set(n for n, _, _ in seen) == {"nanoda", "Lean paranoid", "lean4lean", "con-leche", "con-ron"}
    assert not list((tmp_path / ".runs").iterdir())             # every project removed
    seen.clear()
    reject["name"] = "con-leche"
    d = await k.certify("C", "theorem t : True := trivial", ["t"], timeout=300)
    assert not d["accepted"] and d["steps"][-1] == {"name": "replay_leanchecker", "ok": False,
                                                   "detail": "con-leche rejected the solution"}


async def test_a_second_try_runs_the_kernels_one_at_a_time_and_stops_at_the_first_that_does_not_accept(tmp_path):
    """`one_at_a_time`: never two runs at once, every kernel still asked before the file is accepted, and a run cut by its
    clock is `runtime`, no verdict; a rejection beside a cut run is a verdict."""
    import json
    from kernel.confine import LeanEnv
    k = kernel(tmp_path, 8)
    k.checker, k.sandbox_on, k.paranoid, k.lenv = "lake", False, True, LeanEnv(sysroot=tmp_path / "tc", env={})
    seen, live, ends = [], {"n": 0, "peak": 0}, {}

    async def run(argv, **kw):
        (kname,) = json.loads((kw["cwd"] / "comparator.json").read_text())["external_kernels"]
        seen.append(kname)
        live["n"] += 1
        live["peak"] = max(live["peak"], live["n"])
        await asyncio.sleep(0.01)
        live["n"] -= 1
        if kname in ends:
            return ends[kname]
        return 0, f"Exporting #[t] from Solutions.C\n{kname} kernel accepts the solution\nYour solution is okay!\n", 0.1
    k.run = run
    (tmp_path / "Challenges" / "C.lean").write_text("theorem t : True := sorry\n")

    async def certify(**kw):
        seen.clear()
        return await k.certify("C", "theorem t : True := trivial", ["t"], timeout=300, **kw)
    d = await certify(one_at_a_time=True)
    assert d["accepted"] and live["peak"] == 1 and len(seen) == 5 and d["memory_gib"] > 0
    ends["Lean paranoid"] = (124, "timeout after 525 s", 525.0)
    d = await certify(one_at_a_time=True)
    assert not d["accepted"] and seen == ["nanoda", "Lean paranoid"] and d["failure"]["kind"] == "runtime"
    assert d["steps"][-1] == {"name": "replay_leanchecker", "ok": False, "detail": "Lean paranoid did not finish"}
    ends["con-ron"] = (1, "Exporting #[t] from Solutions.C\ncon-ron kernel rejected the solution\nerror: con-ron exited with 1\n", 0.1)
    d = await certify()
    assert not d["accepted"] and (d["failure"] or {}).get("kind") != "runtime", "one kernel rejected it: a verdict"


async def test_a_certifications_part_modules_are_written_into_every_run_and_named_by_hash(tmp_path):
    """Parts as modules: the modules go into the certification's own project, the same in each parallel
    run, their hashes in the environment; a module outside Parts.<Name>.<Name> is refused."""
    import json
    from aiohttp import web
    from kernel.confine import LeanEnv
    k = kernel(tmp_path, 8)
    k.checker, k.sandbox_on, k.paranoid, k.lenv = "lake", False, True, LeanEnv(sysroot=tmp_path / "tc", env={})
    seen = []

    async def run(argv, **kw):
        seen.append((kw["cwd"] / "Parts" / "C" / "P0.lean").read_text())
        return 0, "Exporting #[t] from Solutions.C\nYour solution is okay!\n", 0.1
    k.run = run
    (tmp_path / "Challenges" / "C.lean").write_text("theorem t : True := sorry\n")
    d = await k.certify("C", "import Parts.C.P0\ntheorem t : True := trivial", ["t"], parts={"Parts.C.P0": "theorem p : True := trivial"})
    assert d["accepted"] and len(seen) == 5 and set(seen) == {"theorem p : True := trivial\n"}
    assert list(d["env"]["partsSha"]) == ["Parts.C.P0"]
    for bad in ("Solutions.C", "Parts.C.p0", "Parts.C.P0.X", "Challenges.C", "Parts.C", "Mathlib.X.Y"):
        try:
            await k.certify("C", "x", ["t"], parts={bad: "x"})
            raise AssertionError(bad)
        except web.HTTPBadRequest:
            pass


async def test_compiles_with_one_key_and_different_stubs_never_read_each_other_s_modules(tmp_path):
    """A compile reads the stub modules it built: a second compile with the same key and other stubs builds them in a
    project of its own, never under the first one's running Lean."""
    k = kernel(tmp_path, 8)
    (tmp_path / "lakefile.toml").write_text("")
    read = []

    async def exec_(shape, argv, project=None, **kw):
        if argv[:2] == ["lake", "build"]:
            await asyncio.sleep(0.02)
            return 0, "", 0.02
        mine = (project / "Parts" / "T" / "Stubs.lean").read_text()
        await asyncio.sleep(0.05)                  # Lean reading while another compile builds
        read.append((mine, (project / "Parts" / "T" / "Stubs.lean").read_text()))
        return 0, "", 0.05
    k.exec = exec_
    sets = [{"Parts.T.Stubs": f"theorem s : {i} = {i} := rfl"} for i in (1, 2, 3)]
    await asyncio.gather(*[k.compile("import Parts.T.Stubs", [], modules=m, key="samekey") for m in sets for _ in range(2)])
    assert len(read) == 6 and all(before == after for before, after in read), "a module changed under a running read"
    assert len({b for b, _ in read}) == 3
    assert len(list((tmp_path / ".runs").glob("compile-samekey-*"))) == 3, "one project per set of modules"


def test_a_kernel_without_walls_is_refused_outside_the_test_suite(monkeypatch, tmp_path):
    """A model's Lean runs code while it elaborates; `[kernel] sandbox = false` would let it read the keys."""
    import pytest
    from kernel.service import Kernel
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.35.0\n")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    with pytest.raises(SystemExit, match="sandbox = false is refused"):
        Kernel(CFG, tmp_path)


async def test_a_cancelled_run_kills_its_process_group(tmp_path):
    """An unconfined Lean run whose caller is cancelled (a re-check stopped by SIGTERM, kernel/recheck.py) is killed with
    its children, as a run out of time is: it runs in a session of its own, where its caller's signals do not reach it."""
    for d in ("Scratch", "Challenges", "Solutions"):
        (tmp_path / d).mkdir()
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")
    k = Kernel({**CFG, "slots": 1}, tmp_path)
    pids = tmp_path / "pids"
    import sys
    script = ("import os, subprocess, sys, time; c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
              f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}'); time.sleep(60)")
    task = asyncio.ensure_future(k.run([sys.executable, "-c", script], timeout=60, cwd=tmp_path))
    for _ in range(200):
        if pids.exists() and pids.read_text():
            break
        await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()

    def gone(pid):
        try:
            return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] in ("Z", "X")
        except OSError:
            return True
    for _ in range(40):
        if all(gone(int(p)) for p in pids.read_text().split()):
            break
        await asyncio.sleep(0.05)
    assert all(gone(int(p)) for p in pids.read_text().split())


def test_a_repl_runs_in_the_kernels_own_slice(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from kernel import confine
    k = kernel(tmp_path, 2)
    k.native.slice = "stevin-wt3-kernel.slice"           # a worktree slot's, as Native is given it
    monkeypatch.setattr(confine, "lean_env", lambda lean: SimpleNamespace(sysroot=tmp_path, env={}, lean=str(tmp_path / "lean")))
    k.lenv = None
    assert k.repl_spec("stevin-r-1").slice == "stevin-wt3-kernel.slice", "never the default installation's slice"


def machine(tmp_path, monkeypatch, gib: float, cores: int):
    """The kernel's machine, as kernel/repl.py reads it, made to be `gib` and `cores`."""
    from kernel import service
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")
    monkeypatch.delenv("STEVIN_KERNEL_REPLS", raising=False)
    monkeypatch.delenv("STEVIN_KERNEL_DERIVE", raising=False)
    monkeypatch.setattr(service.Kernel, "grading_env", lambda self: {})
    monkeypatch.setattr(service, "visible_memory_gib", lambda slice_=None: gib)
    monkeypatch.setattr(service, "visible_cores", lambda slice_=None: cores)


@pytest.mark.parametrize("gib, cores, slots, lean_threads, repls, alone", [
    (7.7, 8, 3, 2, 1, True),        # 8 GB: Lean on 2 threads fits 3 cold runs, on 4 only 1; the REPL stopped for each
    (15.5, 8, 4, 4, 1, False),      # 16 GB: 4 beside one REPL; 5 finish no more and read Mathlib from the disk again
    (31, 8, 5, 4, 2, False),        # 32 GB: 5 beside two, the cores the limit
    (31, 4, 2, 4, 2, False),        # never more than 5 for 8 cores
    (31, 1, 1, 4, 2, False),
    (47, 128, 12, 4, 3, False),     # above 32 GB, not measured: 4 more for every 16 GB
    (63, 128, 16, 4, 4, False),
])
def test_the_kernels_numbers_follow_from_the_machine(tmp_path, monkeypatch, gib, cores, slots, lean_threads, repls, alone):
    """Measured on simulated machines of 8 cores, a REPL's files outside the slots (kernel/repl.machine_settings)."""
    machine(tmp_path, monkeypatch, gib, cores)
    k = Kernel({**CFG, "sandbox": True}, tmp_path)
    assert (k.slots, k.lean_threads, k.repl_threads, k.repls.size if k.repls else 0, k.certify_alone) == \
        (slots, lean_threads, 4, repls, alone)
    assert k.repls.files_at_once == 4, "as many of a job's files at once as the REPL has threads"
    assert k.repls.gate == k.token, "a REPL's file takes the machine's token only, never a slot"
    info = k.info_cache
    assert (info["slots"], info["lean_threads"], info["cores"], info["set_by_hand"]) == (slots, lean_threads, cores, [])


def test_what_the_configuration_sets_wins_except_in_a_simulated_machine(tmp_path, monkeypatch, caplog):
    machine(tmp_path, monkeypatch, 7.7, 8)
    k = Kernel({**CFG, "slots": 6, "lean_threads": 3, "repl_threads": 8, "repl_files": 2}, tmp_path)
    assert (k.slots, k.lean_threads, k.repl_threads) == (6, 3, 8)
    assert k.info_cache["set_by_hand"] == ["lean_threads", "repl_threads", "slots"]
    assert "repl_files is no longer read" in caplog.text
    monkeypatch.setenv("STEVIN_KERNEL_DERIVE", "1")      # scripts/bench.py: the simulated machine and nothing else
    k = Kernel({**CFG, "slots": 6, "lean_threads": 3}, tmp_path)
    assert (k.slots, k.lean_threads, k.info_cache["set_by_hand"]) == (3, 2, [])


def test_lean_runs_on_the_threads_of_its_machine(tmp_path, monkeypatch):
    """`exact?`'s first call builds its index on every thread Lean is given: on 128 hardware threads it took 239 CPU-s
    for the 34 it takes on 2 or 4, in about the same wall clock. So every cold Lean a prover runs gets `-j<lean_threads>`;
    a REPL, whose files share its threads, gets `-j<repl_threads>`, as many as the files it takes at once."""
    from types import SimpleNamespace

    from kernel import confine
    monkeypatch.setattr(confine, "lean_env", lambda lean: SimpleNamespace(sysroot=tmp_path, env={}, lean=str(tmp_path / "lean")))
    machine(tmp_path, monkeypatch, 7.7, 8)
    k = kernel(tmp_path, 1)
    assert (k.lean_threads, k.repl_threads) == (2, 4)
    assert "-j4" in k.repl_spec("stevin-r-1").argv
    other = kernel(tmp_path, 1, repl_threads=8)
    assert "-j8" in other.repl_spec("stevin-r-1").argv
    with pytest.raises(ValueError, match="repl_threads"):
        kernel(tmp_path, 1, repl_threads=0)
    seen = []

    async def exec_(shape, argv, **kw):
        seen.append(argv)
        return 0, "", 0.0
    k.exec = exec_
    asyncio.run(k.compile("theorem t : True := trivial", ["t"]))
    assert seen and "-j2" in seen[-1]


def test_a_module_build_runs_on_the_threads_configured(tmp_path):
    (tmp_path / "lakefile.toml").write_text('name = "stevin-kernel"\n\n[leanOptions]\nautoImplicit = false\n')
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")    # no `lake` called at start, as on CI
    k = Kernel({**CFG, "lean_threads": 3}, tmp_path)
    assert k.lean_threads == 3
    lakefile = (k.compile_project("k1") / "lakefile.toml").read_text()
    import tomllib
    assert tomllib.loads(lakefile)["moreLeanArgs"] == ["-j3"]      # a key of the package, before its first table
    assert tomllib.loads(lakefile)["leanOptions"] == {"autoImplicit": False}


def test_lean_threads_must_be_a_positive_whole_number(tmp_path):
    import pytest
    for bad in (0, -1, "4", 2.5, True):
        with pytest.raises(ValueError, match="lean_threads"):
            Kernel({**CFG, "lean_threads": bad}, tmp_path)
