"""A signed statement the page has proved already, up to notation, is closed from that row before any search
(agents/search.close_from_page: a claim may be another with `midpoint` for `(1/2) • (A + D)`). The fit is
tried with the other statement as a stub; the certified file carries its accepted proof, never a `sorry`. Fast."""

import asyncio

from agents import search
from agents.page_lean import page_file
from server.store import validate

ST = {"id": "st-1", "name": "H6", "theorem": "claim_h6",
      "lean": page_file([], "theorem claim_h6 (A D T : EuclideanSpace ℝ (Fin 2)) (hT : T = midpoint ℝ A D) : T = T := by\n  sorry")}
C31 = {"short": "c13-h7", "ref": "c31", "theorem": "claim_h7",
       "lean": page_file([], "theorem claim_h7 (A D T : EuclideanSpace ℝ (Fin 2)) (hT : T = (1/2 : ℝ) • (A + D)) : T = T := by\n  sorry"),
       "solution": page_file([], "theorem claim_h7 (A D T : EuclideanSpace ℝ (Fin 2)) (hT : T = (1/2 : ℝ) • (A + D)) : T = T := by\n  rfl")}
OTHER = {**C31, "short": "x", "ref": "c2", "theorem": "claim_x", "lean": C31["lean"].replace("claim_h7", "claim_x"),
         "solution": C31["solution"].replace("claim_h7", "claim_x")}


class Kernel:
    """claim_h7 fits; claim_x does not."""

    def __init__(self):
        self.compiled, self.certified = [], []

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.compiled.append(source)
        if "apply claim_h7" in source:
            return {"messages": [], "axioms": {"claim_h6": ["propext"] + (["sorryAx"] if "sorry" in source else [])}}
        return {"messages": [{"severity": "error", "line": 9, "text": "apply failed"}], "axioms": {"claim_h6": ["sorryAx"]}}

    async def certify(self, name, solution, names, challenge=None, **kw):
        self.certified.append(solution)
        return {"accepted": True, "steps": [{"name": "build_solution", "ok": True}], "env": {"toolchain": "leanprover/lean4:v4.33.0-rc2", "mathlib": "fake"}}


class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        self.events.append(ev)
        return ev


def test_the_statement_closes_from_the_row_that_fits_and_the_certified_file_carries_its_proof():
    k, bus = Kernel(), Bus()
    cert = asyncio.run(search.close_from_page(bus, k, {"id": "c37", "short": "h6"}, ST, [OTHER, C31], log=lambda *_: None))
    assert cert and cert["accepted"] and cert["fromPage"] == "c31" and cert["turns"] == 0
    quick = k.compiled[:2]
    assert all(s.count("sorry") == 1 and "apply" in s for s in quick), "the fit is tried against the other statement as a stub"
    whole = k.certified[0]
    assert "sorry" not in whole and "  rfl" in whole and whole.index("theorem claim_h7") < whole.index("theorem claim_h6 ")
    assert whole.startswith("import Mathlib\n") and whole.count("import Mathlib") == 1
    assert validate({"board": "t", "page": "1", "t0": 1, **cert}) is None


def test_with_the_check_in_the_background_the_row_is_proved_dashed_at_once_and_certified_after():
    """R-272: the file that fits, well formed, is recorded `compiled` (the row proved, dashed), its certificate in the
    background names it and says it came from the page."""
    from agents import tentative
    k, bus, handed = Kernel(), Bus(), []
    got = asyncio.run(search.close_from_page(bus, k, {"id": "c37", "short": "h6"}, ST, [OTHER, C31], log=lambda *_: None,
                                             later=lambda ev, check: handed.append((ev, check))))
    assert search.is_compiled(got) and got["fromPage"] == "c31" and got["axioms"] == ["propext"] and "sorry" not in got["solution"]
    assert k.certified == [] and handed == [(got, handed[0][1])], "nothing certified yet: handed to the background"
    assert validate({"board": "t", "page": "1", "t0": 1, **got}) is None
    cert = asyncio.run(tentative.certify(bus, k, {"id": "c37", "short": "h6"}, ST, got, check=handed[0][1], log=lambda *_: None))
    assert cert["accepted"] and cert["compiledId"] == got["id"] and cert["fromPage"] == "c31" and k.certified == [got["solution"]]


def test_nothing_fits_nothing_is_written_and_a_row_never_closes_from_itself():
    k, bus = Kernel(), Bus()
    assert asyncio.run(search.close_from_page(bus, k, {"id": "c37", "short": "h6"}, ST, [OTHER], log=lambda *_: None)) is None
    assert bus.events == [] and k.certified == []
    same = {**C31, "theorem": "claim_h6"}
    assert asyncio.run(search.close_from_page(bus, k, {"id": "c37", "short": "h6"}, ST, [same], log=lambda *_: None)) is None
    assert k.compiled == k.compiled[:1]


def test_the_page_offers_every_proved_statement_with_its_lean_when_asked_for_all():
    claims = [{"id": f"c{i}", "ref": f"c{i}", "short": f"s{i}", "marks": ["proved"],
               "record": {"statement": {"theorem": f"t{i}", "lean": "L"}, "certificate": {"solution": "S", "t0": i}}} for i in range(9)]
    assert len(search.proved_on_page(claims)) == search.PROVED_LEMMAS
    every = search.proved_on_page(claims, exclude="c3", limit=None)
    assert len(every) == 8 and every[0]["lean"] == "L" and every[0]["ref"] == "c8"
