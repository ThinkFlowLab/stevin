"""kernel/repl.py: the pool of REPLs, whose turn it is, what is checked and what stops one, against a stand-in for
Repl.lean; and the sizes a machine's memory gives."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from kernel import repl
from kernel.repl import GIB, ReplPool, certifies_alone, pool_size

# Repl.lean's protocol, with the misbehaviour a model's file could cause in the real one, chosen by the file's text
FAKE = r'''
import json, os, sys, threading, time
headers, bad, lock = [], [False], threading.Lock()


def say(*objs):
    with lock:                                # an answer in one piece, as Repl.lean prints it
        for o in objs:
            print(json.dumps(o))
        sys.stdout.flush()


def answer(text, nonce):
    if "EXIT" in text:
        time.sleep(0.2 if "LATER" in text else 0)
        os._exit(3)
    for word, secs in (("SLEEP", 30), ("PAUSE", 1.0), ("SHORT", 0.3)):
        if word in text:
            time.sleep(secs)
    if "SPOIL" in text:
        bad[0] = True
    out = []
    if "FORGE" in text:
        out.append({"done": "0" * 32, "header": "warm"})
    if "exact?" in text:
        out.append({"severity": "information", "pos": {"line": 5, "column": 0}, "data": "Try this: exact Nat.lt_add_one_of_le h"})
    if "seen" in text or "replFalse" in text and not bad[0]:
        out.append({"severity": "error", "pos": {"line": 2, "column": 0}, "endPos": None, "data": f"{os.getpid()}"})
    say(*out, {"done": nonce, "header": "warm"})
    if "LATE" in text:
        time.sleep(0.2)
        say({"severity": "error", "pos": {"line": 1, "column": 0}, "data": "late"})


for line in sys.stdin:
    req = json.loads(line)
    text, nonce = req["text"], req["nonce"]
    head = text.split("\n", 1)[0]
    if headers and head != headers[0]:        # a Lean imports once: other imports are not elaborated here
        say({"done": nonce, "header": "other"})
        continue
    if not headers:                           # the imports, then each later file in a thread of its own
        headers.append(head)
        answer(text, nonce)
    else:
        threading.Thread(target=answer, args=(text, nonce), daemon=True).start()
'''


class Native:
    held = False

    def __init__(self):
        self.active, self.stopped = set(), []

    async def stop(self, unit):
        self.stopped.append(unit)

    def cgroup(self, unit):
        return None


def made(tmp_path: Path, size: int = 1, **kw) -> ReplPool:
    server = tmp_path / "fake_repl.py"
    server.write_text(FAKE)
    spec_for = lambda unit: SimpleNamespace(meta=tmp_path / f"{unit}.json")    # noqa: E731
    p = ReplPool(Native(), spec_for, size=size, log=lambda *a: None, argv_for=lambda spec: [sys.executable, str(server)],
                 **{"own_memory": lambda r: GIB, **kw})
    p.tick_s = 0.02
    return p


async def ask(p: ReplPool, job: str, text: str = "seen", patience: float | None = 5.0, **kw):
    return await p.elaborate(job, f"import Mathlib\n{text}", kw.pop("timeout", 10), patience=patience, **kw)


def pid(answer) -> str:
    return json.loads(answer[1].strip())["data"]


async def until(what, seconds: float = 8.0) -> None:
    for _ in range(int(seconds / 0.02)):
        if what():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("it did not come to that")


async def test_a_job_keeps_its_repl_and_the_next_job_gets_it_after_the_check(tmp_path):
    p = made(tmp_path)
    a, b = await ask(p, "a"), await ask(p, "a")
    assert (a[0], a[3]) == (1, "repl"), "an error reported: exit code 1, as a cold Lean"
    assert pid(a) == pid(b), "one job, one REPL"
    other = await p.elaborate("a", "import Lean\nx", 10)
    assert (other[1], other[3]) == ("", "other"), "other imports: nothing elaborated, the kernel compiles the file cold"
    await p.release("a")
    assert pid(await ask(p, "b")) == pid(a), "the same process serves the next job"
    assert (p.info()["started"], p.info()["reused"]) == (1, 1)
    await p.close()
    assert not p.repls and not p.native.active


async def test_the_jobs_wait_first_come_first_served_and_the_wait_holds_no_slot(tmp_path):
    slot = asyncio.Semaphore(1)
    p = made(tmp_path, gate=lambda: slot)
    first = await ask(p, "a")
    assert (await ask(p, "b", patience=0.05))[1:] == ("another job is using it", 0.0, "wait")
    assert (await ask(p, "c", patience=0.05))[3] == "wait"
    assert not slot.locked(), "a job that waits blocks no other Lean"
    got = []

    async def one(job):
        while (r := await ask(p, job, patience=0.05))[3] == "wait":
            pass
        got.append(job)
        assert pid(r) == pid(first)
        await p.release(job)
    waits = asyncio.gather(one("c"), one("b"))
    await asyncio.sleep(0.1)
    assert got == [] and p.info()["waiting"] == 2
    await p.release("a")
    await waits
    assert got == ["b", "c"], "in the order they first asked"
    await p.close()


async def test_a_waiting_job_that_stopped_asking_leaves_the_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(repl, "ASKED_S", 0.1)
    p = made(tmp_path)
    await ask(p, "a")
    await ask(p, "gone", patience=0.01)
    await until(lambda: not p.waiting)
    await p.close()


async def test_a_silent_job_gives_its_repl_up_only_while_another_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(repl, "YIELD_S", 0.2)
    p = made(tmp_path)
    p.here("driver")
    a = await ask(p, "a")
    await asyncio.sleep(0.4)
    assert p._of("a"), "nobody waits: it keeps it"
    b = await ask(p, "b")
    assert pid(a) == pid(b) and not p._of("a")
    await p.release("b")
    assert pid(await ask(p, "a")) == pid(a), "it queues again at its next file"
    await p.close()


async def test_a_job_whose_certificate_is_checked_gives_its_repl_to_one_that_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(repl, "CERTIFYING_S", 0.05)
    p = made(tmp_path)
    await ask(p, "a")
    async with p.certifying("a", alone=False):
        assert p._of("a"), "nobody waits"
        assert (await ask(p, "b"))[3] == "repl"
    await p.close()


async def test_on_a_small_machine_the_certificate_check_runs_alone_and_its_own_job_does_not_block_it(tmp_path):
    p = made(tmp_path)
    p.here("driver")
    await ask(p, "a")

    async def certify():
        async with p.certifying("a", alone=True):
            assert not p.repls, "every REPL stopped"
            assert (await ask(p, "b", patience=0.05))[1:] == ("a certificate check needs the machine's memory", 0.0, "wait")
    await asyncio.wait_for(certify(), 5)
    assert (await ask(p, "b"))[3] == "repl", "made again afterwards, for the job that waited"
    await p.close()


async def test_on_a_small_machine_the_check_waits_for_another_jobs_repl(tmp_path):
    p = made(tmp_path)
    await ask(p, "other")
    began = asyncio.Event()

    async def certify():
        async with p.certifying("a", alone=True):
            began.set()
    t = asyncio.create_task(certify())
    await asyncio.sleep(0.1)
    assert not began.is_set() and (await ask(p, "other"))[3] == "repl", "the job goes on to its end"
    await p.release("other")
    await asyncio.wait_for(t, 5)
    await p.close()


async def test_a_jobs_files_go_side_by_side_to_its_repl_up_to_its_number(tmp_path):
    import time
    p = made(tmp_path, files_at_once=4)
    await ask(p, "a")
    t0 = time.monotonic()
    got = await asyncio.gather(*[ask(p, "a", "seen SHORT") for _ in range(4)])
    assert time.monotonic() - t0 < 0.9, "four files of 0.3 s at once, not one after another"
    assert len({pid(x) for x in got}) == 1 and p.info()["started"] == 1
    assert p.info()["files by how many at once"] == {1: 2, 2: 1, 3: 1, 4: 1}, "the first file, then four at once"
    t0 = time.monotonic()
    await asyncio.gather(*[ask(p, "a", "seen SHORT") for _ in range(5)])
    assert time.monotonic() - t0 >= 0.6, "the fifth waits for a thread"
    await p.close()


async def test_a_stopped_step_leaves_the_repl_to_the_others(tmp_path):
    p = made(tmp_path)
    first = await ask(p, "a")
    step = asyncio.create_task(ask(p, "a", "seen PAUSE"))
    await until(lambda: p.repls and p.repls[0].pending)
    step.cancel()
    other = await ask(p, "a", "seen SHORT")
    assert pid(other) == pid(first) and not p.stopped
    await until(lambda: not p.repls[0].pending)
    assert pid(await ask(p, "a")) == pid(first) and not p.stopped, "its late answer was read and dropped"
    await p.close()


async def test_a_repl_that_ends_with_several_files_in_flight_leaves_them_to_a_cold_lean(tmp_path):
    p = made(tmp_path)
    await ask(p, "a")
    runaway, sibling = await asyncio.gather(ask(p, "a", "EXIT LATER"), ask(p, "a", "seen PAUSE"))
    assert runaway[3] == sibling[3] == "other", "whose doing it was is not known: both are compiled cold"
    assert p.stopped["its process ended"] == 1 and (await ask(p, "a"))[3] == "repl"
    await p.close()


async def test_a_repl_that_has_grown_takes_no_more_files_and_ends_when_its_last_is_answered(tmp_path):
    own = {"gib": 5.0}
    p = made(tmp_path, own_memory=lambda r: int(own["gib"] * GIB))
    first = await ask(p, "a")
    own["gib"] = 6.1
    slow = asyncio.create_task(ask(p, "a", "seen PAUSE"))
    await ask(p, "a", "seen")
    assert p.repls[0].retiring == "grown" and not p.stopped, "its file in flight goes on"
    own["gib"] = 5.0
    assert pid(await slow) == pid(first)
    await until(lambda: p.stopped["grown"] == 1)
    assert pid(await ask(p, "a")) != pid(first)
    await p.close()


async def test_the_steps_of_one_job_borrow_an_idle_repl_when_theirs_is_full_and_give_it_to_a_job_that_waits(tmp_path):
    p = made(tmp_path, size=2, files_at_once=1)
    p.here("driver")
    await ask(p, "a")
    await until(lambda: p.info()["idle"] == 1)
    x, y = await asyncio.gather(ask(p, "a", "seen SHORT"), ask(p, "a", "seen SHORT"))
    assert pid(x) != pid(y) and len(p._of("a")) == 2
    assert (await ask(p, "b"))[3] == "repl" and len(p._of("a")) == 1
    await p.close()


async def test_a_repl_that_fails_its_check_or_has_grown_serves_no_other_job(tmp_path):
    own = {"gib": 5.0}
    p = made(tmp_path, own_memory=lambda r: int(own["gib"] * GIB))
    a = await ask(p, "a", "seen SPOIL")
    await p.release("a")
    b = await ask(p, "b")
    assert pid(a) != pid(b) and p.stopped["failed its check"] == 1
    own["gib"] = 6.1
    await ask(p, "b")
    own["gib"] = 5.0
    assert p.stopped["grown"] == 1, "replaced between two files of one job too, so that a file has room"
    assert pid(await ask(p, "b")) != pid(b)
    await p.close()


async def test_a_repl_never_serves_two_installations(tmp_path):
    p = made(tmp_path)
    a = await ask(p, "a", owner="one")
    await p.release("a")
    assert pid(await ask(p, "b", owner="two")) != pid(a)
    await p.close()


async def test_the_pool_lives_while_a_driver_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(repl, "LEASE_S", 0.3)
    p = made(tmp_path, size=2)
    p.here("driver")
    await until(lambda: p.info()["idle"] == 2 and all(r.stage == 3 for r in p.repls))
    await until(lambda: not p.repls)
    assert p.stopped == {"no driver runs": 2}
    await p.close()


async def test_what_stops_a_repl_in_a_file(tmp_path):
    p = made(tmp_path)
    assert (await ask(p, "a", "EXIT"))[0] == 1
    assert (await ask(p, "a"))[0] == 1 and p.info()["started"] == 2, "a new one for the same job"
    assert (await ask(p, "a", "seen FORGE"))[3] == "other" and p.stopped["an answer out of turn"] == 1, "compiled cold"
    assert (await ask(p, "a", "seen LATE"))[3] == "repl"
    await asyncio.sleep(0.4)
    await until(lambda: p.stopped["it printed outside a request"] == 1)
    assert (await ask(p, "a"))[3] == "repl", "a new one"
    assert (await ask(p, "a", "SLEEP", timeout=0.5))[0] == 124 and p.stopped["past its clock"] == 1
    await p.close()


async def test_a_kernel_stops_the_repls_a_killed_one_left_and_no_others(tmp_path):
    import os
    p = made(tmp_path, tag="k1")
    left, live = "stevin-r-k1-999999999-aa", f"stevin-r-k1-{os.getpid()}-bb"

    async def units(pattern):
        assert pattern == "stevin-r-k1-*"
        return [left, live]
    p.native.units = units
    await p.clear()
    assert p.native.stopped == [left]


async def test_a_file_past_the_memory_cap_is_said_to_be(tmp_path):
    p = made(tmp_path)
    await ask(p, "a")
    p.repls[0].meta.write_text(json.dumps({"killed": "oom"}))
    rc, out, _, _ = await ask(p, "a", "EXIT")
    assert rc == 137 and "memory cap" in out and p.stopped["over its memory cap"] == 1
    await p.close()


async def test_files_are_compiled_cold_when_no_repl_can_be_made(tmp_path):
    p = made(tmp_path)
    p.argv_for = lambda spec: ["/nonexistent/lean"]
    assert (await ask(p, "a"))[3] == "other" and not p.repls and not p.waiting
    await p.close()


@pytest.mark.parametrize("gib, size, alone", [(7.7, 1, True), (15.0, 1, False), (15.5, 1, False), (31.0, 2, False), (47.0, 3, False), (63.0, 4, False)])
def test_a_machines_memory_sizes_the_pool(gib, size, alone):
    assert (pool_size(gib), certifies_alone(gib)) == (size, alone)


# ---- the kernel service and the agents' client on it ----

async def _served(tmp_path, monkeypatch, **cfg):
    """A kernel service without walls whose pool runs the stand-in, and a client of it."""
    from aiohttp.test_utils import TestServer

    from agents.kernel_client import KernelClient
    from kernel import service
    from tests.test_kernel_slots import CFG
    for d in ("Scratch", "Challenges", "Solutions"):
        (tmp_path / d).mkdir()
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")
    app = service.make_app({**CFG, **cfg}, tmp_path)
    k = app["kernel"]
    k.repls = made(tmp_path, gate=k.slot)
    server = TestServer(app)
    await server.start_server()
    return server, k, KernelClient(str(server.make_url("")), headers={})


async def test_a_client_is_told_that_it_waits_and_gets_its_answer_when_the_job_before_it_ends(tmp_path, monkeypatch):
    from kernel import service
    monkeypatch.setattr(service, "WAIT_S", 0.05)
    server, k, client = await _served(tmp_path, monkeypatch)
    said = []

    async def waiting(why):
        said.append(why)
    try:
        assert (await client.compile("import Mathlib\nok", session="a", waiting=waiting))["ok"]
        t = asyncio.create_task(client.compile("import Mathlib\nok", session="b", waiting=waiting))
        await until(lambda: "another job is using it" in said)
        assert (await client.info())["repls"]["waiting"] == 1
        await client.repls(release="a")
        assert (await asyncio.wait_for(t, 10))["ok"] and said[-1] is None
        assert (await client.repls(driver="drv-1"))["size"] == 1
    finally:
        await server.close()
    assert not k.repls.repls, "no REPL outlives the kernel"


async def test_a_jobs_freeze_is_checked_in_its_repl_without_a_build_and_a_refused_one_is_never_written(tmp_path, monkeypatch):
    """R-14: the statement elaborates in the job's REPL and only then is written read-only; a file with other imports, or
    a freeze that names no job, is built cold as before; while every REPL is in use the job waits, as for a compile."""
    from kernel import service
    monkeypatch.setattr(service, "WAIT_S", 0.05)
    server, k, client = await _served(tmp_path, monkeypatch)
    built = []

    async def exec_(shape, argv, **kw):
        built.append(argv[-1])
        return 0, "", 0.1
    monkeypatch.setattr(k, "exec", exec_)
    said = []

    async def waiting(why):
        said.append(why)
    path = lambda name: tmp_path / "Challenges" / f"{name}.lean"      # noqa: E731
    try:
        status, d = await client.add_challenge("CRepl", "import Mathlib\ntheorem t : True := by\n  sorry", session="a", waiting=waiting)
        assert status == 200 and d["built"] and d["repl"] and built == []
        assert path("CRepl").read_text() == "import Mathlib\ntheorem t : True := by\n  sorry\n"
        assert oct(path("CRepl").stat().st_mode & 0o777) == "0o444"
        status, d = await client.add_challenge("CSeen", "import Mathlib\nseen sorry", session="a")
        assert status == 200 and not d["built"] and d["repl"] and not path("CSeen").exists() and built == []
        status, d = await client.add_challenge("COther", "import Mathlib.Data.Nat.Basic\nsorry", session="a")
        assert status == 200 and d["built"] and not d["repl"] and built == ["Challenges.COther"]
        status, d = await client.add_challenge("CCold", "import Mathlib\nsorry")
        assert status == 200 and d["built"] and not d["repl"] and built[-1] == "Challenges.CCold"
        assert (await client.add_challenge("CRepl", "import Mathlib\nsorry", session="a"))[0] == 409
        t = asyncio.create_task(client.add_challenge("CNext", "import Mathlib\nsorry", session="b", waiting=waiting))
        await until(lambda: "another job is using it" in said)
        assert not path("CNext").exists(), "nothing is written while the job waits"
        await client.repls(release="a")
        status, d = await asyncio.wait_for(t, 10)
        assert status == 200 and d["built"] and d["repl"] and said[-1] is None and path("CNext").exists()
    finally:
        await server.close()


def test_the_number_of_repls_is_the_configured_one_or_the_memorys(tmp_path, monkeypatch, caplog):
    from kernel import service
    from tests.test_kernel_slots import CFG
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.33.0-rc2\n")
    monkeypatch.delenv("STEVIN_KERNEL_REPLS", raising=False)
    monkeypatch.setattr(service, "visible_memory_gib", lambda slice_=None: 31.0)
    on = {**CFG, "sandbox": True}
    monkeypatch.setattr(service.Kernel, "grading_env", lambda self: {})
    k = service.Kernel(on, tmp_path)
    assert (k.repls.size, k.repl_memory_mb, k.total_memory_mb, k.certify_alone) == (2, 9216, 30 * 1024, False)
    assert service.Kernel({**on, "repls": 5}, tmp_path).repls.size == 5
    assert service.Kernel(on, tmp_path).repls.files_at_once == 4 and service.Kernel({**on, "repl_threads": 2}, tmp_path).repls.files_at_once == 2
    monkeypatch.setattr(service, "visible_memory_gib", lambda slice_=None: 247.0)
    shared = {**on, "pool_dir": str(tmp_path / "pool"), "pool_size": 4}
    assert (service.Kernel(on, tmp_path).repls.size, service.Kernel(shared, tmp_path).repls.size) == (15, 2)
    assert service.Kernel({**shared, "repls": 4}, tmp_path).repls.size == 4
    assert service.Kernel({**on, "repls": 0}, tmp_path).repls is None
    with pytest.raises(ValueError, match="repls"):
        service.Kernel({**on, "repls": "many"}, tmp_path)
    service.Kernel({**on, "warm_sessions": 8}, tmp_path)
    assert "warm_sessions is no longer read" in caplog.text
    monkeypatch.setattr(service, "visible_memory_gib", lambda slice_=None: 7.7)
    small = service.Kernel(on, tmp_path)
    assert small.certify_alone and small.repl_memory_mb == small.total_memory_mb < 7 * 1024, "never more than the machine has"


async def test_a_jobs_file_takes_no_slot_of_the_kernel(tmp_path):
    """The kernel's slots are its cold runs': at one slot a search's file waited 224 s behind a certificate check when
    its files took a slot too. They take the machine's token only, where several kernels share it."""
    from tests.test_kernel_slots import kernel
    k = kernel(tmp_path, 1)
    p = k.repls = made(tmp_path, gate=k.token)
    async with k.lock:                              # every slot held by a cold run
        assert (await asyncio.wait_for(ask(p, "a"), 5))[3] == "repl"
    await p.close()


async def test_on_a_small_machine_every_cold_run_has_the_machine_alone(tmp_path, monkeypatch):
    """At 7 GiB a challenge's `lake build` beside a REPL that was priming took 300 s for its 12: under 16 GB a cold run
    waits until no other job has a REPL, stops the idle ones, and the next job waits with the reason; its own job's REPL
    is given back to it, never waited for."""
    from tests.test_kernel_slots import kernel
    monkeypatch.setattr(repl, "CERTIFYING_S", 0.05)
    k = kernel(tmp_path, 3)
    p = k.repls = made(tmp_path, gate=k.token)
    k.certify_alone = True
    await ask(p, "other")
    built = asyncio.Event()

    async def freeze():                             # a signed statement's build, no job of its own
        async with k.slot(None, "a signed statement's build"):
            assert not p.repls, "the idle REPLs stopped for it"
            assert (await ask(p, "next", patience=0.05))[1] == "a signed statement's build needs the machine's memory"
            built.set()
    t = asyncio.create_task(freeze())
    await asyncio.sleep(0.1)
    assert not built.is_set(), "it waits while another job has a REPL"
    await p.release("other")
    await asyncio.wait_for(t, 5)
    assert p.stopped["for a signed statement's build"] >= 1

    await ask(p, "a")
    async with asyncio.timeout(5):                  # a job's own cold run: its REPL goes back, nothing deadlocks
        async with k.slot("a", "a cold compile"):
            assert not p.repls
    await p.close()


async def test_a_background_check_waits_for_the_page_to_be_idle_and_holds_no_job_back(tmp_path):
    """A compiled proof's certificate (R-272) is waited for by nobody: on a machine where a check runs alone it waits
    until no job has a REPL and none waits for one, and a job that comes meanwhile still gets one."""
    p = made(tmp_path)
    p.here("driver")
    await ask(p, "a")
    began = asyncio.Event()

    async def certify():
        async with p.certifying(None, alone=True, background=True):
            assert not p.repls, "alone once it runs"
            began.set()
    t = asyncio.create_task(certify())
    await asyncio.sleep(0.1)
    assert not began.is_set() and p.checks == 0, "it waits without counting as a check"
    await p.release("a")
    assert (await ask(p, "b", patience=1.0))[3] == "repl", "a job that comes meanwhile gets a REPL"
    await asyncio.sleep(0.1)
    assert not began.is_set()
    await p.release("b")
    await asyncio.wait_for(t, 5)
    await p.close()


async def test_a_waiting_check_says_what_is_before_it_and_then_that_it_runs(tmp_path, monkeypatch):
    """R-292: through the service and its client: the job that has the REPL and the one that waits for it are before a
    background check, a second check has the first before it, and both are told when they run; the answer is the check's."""
    from agents import kernel_client
    monkeypatch.setattr(kernel_client, "WATCH_S", 0.02)
    server, k, client = await _served(tmp_path, monkeypatch)
    k.certify_alone, k.repls.gate = True, k.token         # as the kernel makes its pool: a REPL's file takes no slot
    go = asyncio.Event()

    async def certify_(name, *a, **kw):
        async with k.slot(why="a certificate check"):
            await go.wait()
        return {"accepted": True, "name": name, "steps": [], "seconds": {}, "failure": None}
    monkeypatch.setattr(k, "_certify", certify_)
    said = {"CA": [], "CB": []}

    async def check(name):
        async def say(now):
            said[name].append(now)
        with kernel_client.watched(say):
            return await client.certify(name, "theorem t : True := trivial", ["t"], background=True)
    try:
        await client.compile("import Mathlib\nseen", ["t"], session="a")
        first = asyncio.create_task(check("CA"))
        await until(lambda: said["CA"] == [{"state": "waiting", "checks": 0, "jobs": 1}])
        waits = asyncio.create_task(client.compile("import Mathlib\nseen", ["t"], session="b"))
        await until(lambda: said["CA"][-1]["jobs"] == 2)
        second = asyncio.create_task(check("CB"))
        await until(lambda: said["CB"] and said["CB"][-1] == {"state": "waiting", "checks": 1, "jobs": 2})
        await client.repls(release="a")
        await asyncio.wait_for(waits, 10)
        await client.repls(release="b")
        await until(lambda: said["CA"][-1] == {"state": "running"})
        go.set()
        assert (await asyncio.wait_for(first, 10))["accepted"] and (await asyncio.wait_for(second, 10))["accepted"]
        assert k.checking == {} and k.standing("nothing") is None
        assert (await client.certify("CA", "x", ["t"]))["accepted"], "nobody watches: the check alone"
    finally:
        go.set()
        await server.close()
