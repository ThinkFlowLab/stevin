"""The replay of a recorded c1: the bench's closed proofs of every node, the plans, s3's
new main and both toolkits (`tests/fixtures/c1/`) put together by the driver's own `assembled_certificate`, the path a live
tree takes. The regression test of every gluing change: fast on the file's shape, `heavy` through the real certificate check."""

import json
import lzma
import re
from pathlib import Path

import pytest

from agents import assemble, driver

CLAIM = "c-rp-1792997735718-4c47-answer"


def events() -> list[dict]:
    return json.loads(lzma.decompress(Path("tests/fixtures/c1/tree.json.xz").read_bytes()))


class Bus:
    def __init__(self, evs):
        self.evs = evs

    async def events(self):
        return self.evs

    async def append(self, ev):
        self.evs.append(ev)
        return ev


class FakeKernel:
    async def compile(self, file, names=None, timeout_s=None, inspect=False):
        # every name asked for, declared where it should be: the assembly's check (well_formed) passes, as it does live
        return {"inspect": {n: {"line": 1} for n in names or []}, "messages": []}

    async def certify(self, name, whole, theorems, challenge=None, timeout_s=None):
        self.whole, self.timeout_s = whole, timeout_s
        return {"accepted": True, "steps": [], "seconds": {}}


def ctx(evs, kernel):
    return {"bus": Bus(evs), "kernel": kernel, "log": lambda *a: None}


def statement(evs):
    return next(e for e in evs if e["type"] == "statement")


async def assembled(kernel):
    evs = events()
    claim = {"id": CLAIM}
    how, cert, whole = await driver.assembled_certificate(ctx(evs, kernel), claim, statement(evs), [claim])
    return evs, how, cert, whole


async def test_c1_assembles_through_the_drivers_path_in_one_namespace_each_step_once():
    k = FakeKernel()
    evs, how, cert, whole = await assembled(k)
    assert how == "done"
    assert len(re.findall(r"^namespace Page\s*$", whole, re.M)) == 1
    assert whole.rstrip().endswith("end Page")
    from tests.fake_agents import declared
    names = declared(whole)
    assert len(names) == len(set(names)), [n for n in names if names.count(n) > 1][:5]
    for n in (e for e in evs if e["type"] == "subgoal" and e.get("level") == 1):
        assert re.search(rf"^theorem {re.escape(n['theorem'])}\b", whole, re.M), n["theorem"]
    options = re.findall(r"^set_option (\S+)[^\n]*(?<! in)$", whole, re.M)     # a scoped `… in` holds for its command only
    assert len(options) == len(set(options))


async def test_c1s_clock_is_sized_from_its_file():
    k = FakeKernel()
    await assembled(k)
    assert k.timeout_s >= 2 * 421, "comparator and leanchecker took 421 s on an idle kernel (2026-10-28)"


def test_both_toolkits_go_in_and_an_old_event_without_a_plan_counts():
    evs = [{"type": "toolkit", "claimId": "c", "statementId": "s", "file": "a"},
           {"type": "toolkit", "claimId": "c", "statementId": "s", "file": "b", "replyId": "r1"},
           {"type": "toolkit", "claimId": "c", "statementId": "s", "file": "c", "replyId": "r2"},
           {"type": "toolkit", "claimId": "other", "statementId": "s", "file": "d"}]
    assert driver.toolkit_files(evs, "c", "s") == ["a", "c"], "a dead plan's toolkit is left out"


@pytest.mark.heavy
async def test_c1_passes_the_whole_certificate_check():
    """About 10 minutes on the worker: `uv run pytest tests/test_c1_replay.py -m heavy`, against the running kernel."""
    from agents.kernel_client import KernelClient
    from server.config import load_config
    url = "http://127.0.0.1:" + str((load_config().get("kernel") or {}).get("port", 8600))
    evs = events()
    claim = {"id": CLAIM}
    # the check inline (R-272's switch): in the background, it would outlive this test, and nothing would be certified
    inline = {**ctx(evs, KernelClient(url)), "budgets": {"session": {"certify_later": False}}}
    how, cert, whole = await driver.assembled_certificate(inline, claim, statement(evs), [claim])
    assert how == "done" and cert["accepted"], cert.get("log")


async def test_notions_of_one_name_differing_only_in_words_pass_and_differing_by_hash_are_said():
    from agents import page_lean as pl

    class Hash:
        def __init__(self, table):
            self.table = table

        async def compile(self, file, names, inspect=False):
            return {"inspect": {"c_tau": {"hash": self.table["ascribed" if ": ℕ)" in file else "two" if ":= 2" in file else "plain"]}}}
    a = pl.page_file([], "def c_tau : ℕ := 1\n\ntheorem c_a : c_tau = 1 := rfl")
    b = pl.page_file([], "def c_tau : ℕ := (1 : ℕ)\n\ntheorem c_b : c_tau = 1 := rfl")
    c = pl.page_file([], "def c_tau : ℕ := 2\n\ntheorem c_c : c_tau = 2 := rfl")
    k = Hash({"plain": 7, "ascribed": 7, "two": 9})
    assert await driver.notions_differ(k, [a, b]) is None, "the same term in other words: the kernel's hash says so"
    assert "`c_tau`" in await driver.notions_differ(k, [a, c])


def test_a_namespaced_part_under_a_bare_own_is_refused_not_mis_glued():
    from agents import page_lean as pl
    with pytest.raises(ValueError):
        assemble.assemble([pl.page_file([], "theorem a : True := trivial")], "theorem b : True := trivial")


def test_a_helper_never_takes_another_nodes_name():
    file = "theorem c_s7_transfer : True := trivial\n\ntheorem c_s7 : True := c_s7_transfer"
    assert assemble.name_problems(file, "c_s7", []) is None, "it passes the prefix"
    assert "another step" in assemble.name_problems(file, "c_s7", [], taken=frozenset({"c_s7_transfer"}))
