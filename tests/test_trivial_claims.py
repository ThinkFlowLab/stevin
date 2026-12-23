"""The trivial step (R-293): a signed trivial statement is proved by the step's tactics, dashed, its certificate after;
the record keeps the badge; a trivial statement says why."""

import asyncio

from agents import driver, formaliser, search as search_mod
from server.store import validate

STATEMENT = {"type": "statement", "id": "st-1", "claimId": "c2", "author": "formaliser", "version": 1, "name": "CTwoPlusTwoV1",
             "theorem": "claim_two_plus_two", "readback": "2 + 2 = 4", "trivial": {"why": "a sum of numerals"},
             "lean": "import Mathlib\n\nnamespace Page\n\ntheorem claim_two_plus_two : 2 + 2 = 4 := by\n  sorry\n\nend Page\n"}


class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = dict(ev, seq=len(self.events) + 1)
        self.events.append(ev)
        return ev


class Kernel:
    def __init__(self, ok=True):
        self.ok, self.compiled, self.certified = ok, [], []

    async def compile(self, source, names=None, **kw):
        self.compiled.append(source)
        return {"ok": self.ok, "messages": [] if self.ok else [{"severity": "error", "line": 5, "text": "norm_num failed"}],
                "axioms": {n: ["propext"] for n in names or []} if self.ok else {}}

    async def certify(self, name, solution, names, **kw):
        self.certified.append(solution)
        return {"accepted": True, "steps": [], "seconds": {"comparator": 1.0}}


def ctx(kernel, later):
    async def noop(*a, **kw):
        pass
    return {"kernel": kernel, "bus": Bus(), "log": lambda *a: None, "budgets": {"session": {"certify_later": later}}}, noop


def parts(monkeypatch):
    """Nothing stubbed: the statement's header is read as Lean reads it (recorded outlines), as on the page."""


def test_a_signed_trivial_statement_is_proved_dashed_by_its_tactics(monkeypatch):
    parts(monkeypatch)
    k = Kernel()
    c, progress = ctx(k, True)
    got = asyncio.run(driver.prove_trivial(c, {"id": "c2", "short": "two-plus-two"}, STATEMENT, progress))
    assert got["type"] == "search" and got["status"] == "compiled" and got["trivial"] is True
    assert "norm_num" in got["solution"] and "sorry" not in got["solution"] and got["solution"] == k.compiled[0]
    assert got["solution"].startswith("import Mathlib\n\nnamespace Page\n\ntheorem claim_two_plus_two : 2 + 2 = 4 := by\n  intros\n")
    assert got["solution"].endswith("\n\nend Page\n")


def test_without_the_background_check_its_certificate_comes_at_once(monkeypatch):
    parts(monkeypatch)
    k = Kernel()
    c, progress = ctx(k, False)
    got = asyncio.run(driver.prove_trivial(c, {"id": "c2", "short": "two-plus-two"}, STATEMENT, progress))
    assert got["type"] == "certificate" and got["accepted"] and got["trivial"] is True and k.certified == k.compiled


def test_a_trivial_proof_that_does_not_compile_leaves_the_row_to_the_search(monkeypatch):
    parts(monkeypatch)
    c, progress = ctx(Kernel(ok=False), True)
    assert asyncio.run(driver.prove_trivial(c, {"id": "c2", "short": "two-plus-two"}, STATEMENT, progress)) is None
    assert c["bus"].events == []


def test_a_trivial_statement_says_why():
    ev = {**STATEMENT, "board": "t", "page": "1"}
    assert validate(ev) is None
    assert "says why" in validate({**ev, "trivial": True})


def test_the_record_keeps_the_badge():
    from server.store import fold
    claim = {"type": "claim", "id": "c2", "short": "two-plus-two", "prose": "Prove that 2+2=4.", "kind": "claim", "author": "a"}
    row = next(c for c in fold([claim, STATEMENT])["claims"] if c["id"] == "c2")
    assert row["record"]["statement"]["trivial"] == {"why": "a sum of numerals"}
