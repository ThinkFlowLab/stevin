"""A proved row's proof reused only when it compiles on the kernel's toolchain (agents/portable.py).

A proof certified on Lean v4.34.1 may no longer compile on v4.35.0; handed to every step of another row's tree as a fact,
it would break them all before a prover wrote a line."""

import asyncio

from server.store import fold, validate
from test_chair_task import Bus

OLD, NEW = "leanprover/lean4:v4.34.1", "leanprover/lean4:v4.35.0"
STEPS = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")]
LEAN = "import Mathlib\n\nnamespace Page\n\ntheorem claim_p : True := by\n  sorry\n\nend Page\n"
SOLUTION = "import Mathlib\n\nnamespace Page\n\ntheorem claim_p : True := by\n  exact old_lemma_name\n\nend Page\n"


def proved_row(bus: Bus, cid: str, toolchain: str | None) -> None:
    bus._put({"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": ["s-1"], "short": cid, "kind": "claim", "prose": "p"})
    bus._put({"type": "statement", "id": f"st-{cid}", "claimId": cid, "author": "formaliser", "name": "C" + cid.replace("-", "").capitalize() + "V1", "theorem": "claim_p",
              "lean": LEAN, "readback": "r"})
    bus._put({"type": "signature", "id": f"sg-{cid}", "claimId": cid, "statementId": f"st-{cid}", "author": "w", "signer": "w"})
    ce = {"type": "certificate", "id": f"ce-{cid}", "claimId": cid, "statementId": f"st-{cid}", "author": "kernel", "accepted": True,
          "steps": STEPS, "axioms": ["propext"], "seconds": {"comparator": 1.0}, "solution": SOLUTION,
          **({"env": {"toolchain": toolchain, "mathlib": "abc"}} if toolchain else {})}
    if toolchain:
        bus._put(ce)
    else:                                            # recorded before env was required: read, never written now
        bus.log.append(dict(ce, seq=len(bus.log) + 1, ts=1, board="t", page="1"))
    bus._put({"type": "breakdown", "id": f"b-{cid}", "claimId": cid, "certificateId": f"ce-{cid}", "author": "critic", "text": "why"})


class Kernel:
    def __init__(self, compiles: bool):
        self.compiles, self.calls = compiles, []

    async def info(self):
        return {"toolchain": NEW}

    async def compile(self, source, names=None, timeout_s=None, **kw):
        self.calls.append(source)
        await asyncio.sleep(0.02)
        if self.compiles:
            return {"messages": [], "axioms": {n: [] for n in names or []}}
        return {"messages": [{"severity": "error", "text": "Unknown identifier `old_lemma_name`"}], "axioms": {}}


def ctx_for(bus, kernel):
    logs = []
    return {"bus": bus, "kernel": kernel, "log": logs.append}, logs


def row(bus, cid):
    return next(c for c in fold(bus.log)["claims"] if c["id"] == cid)


async def test_a_proof_from_another_toolchain_that_does_not_compile_is_left_out_and_said_on_its_row():
    from agents import portable
    bus = Bus()
    proved_row(bus, "c-old", OLD)
    proved_row(bus, "c-new", NEW)
    proved_row(bus, "c-pre", None)                   # a certificate naming no environment (an old one)
    kernel = Kernel(compiles=False)
    ctx, logs = ctx_for(bus, kernel)
    claims = fold(bus.log)["claims"]
    got = await asyncio.gather(portable.usable(ctx, claims), portable.usable(ctx, claims))   # two jobs at once: one compile
    assert [c["id"] for c in got[0]] == [c["id"] for c in got[1]]
    kept = {c["id"] for c in got[0]}
    assert "c-old" not in kept and {"c-new", "c-d", "c-q"} <= kept
    assert len(kernel.calls) == 2, "c-old and c-pre compiled once each, c-new never"
    ports = [e for e in bus.log if e["type"] == "port"]
    assert all(validate(e) is None for e in ports) and {e["claimId"] for e in ports} == {"c-old", "c-pre"}
    old = row(bus, "c-old")
    assert old["marks"] == ["proved"], "the mark stands on its certificate (invariant 5)"
    assert old["record"]["port"]["compiles"] is False and old["record"]["certificate"]["toolchain"] == OLD
    assert old["smallPrint"].endswith("its proof, accepted on v4.34.1, does not compile on v4.35.0: no job builds on it · Prove proves it again")
    assert "Prove proves it again" not in row(bus, "c-new")["smallPrint"]
    # a later job reads the row's `port` and compiles nothing again
    again = await portable.usable(ctx_for(bus, kernel)[0], fold(bus.log)["claims"])
    assert "c-old" not in {c["id"] for c in again} and len(kernel.calls) == 2
    assert set(portable.left_out(claims, again)) == {old["ref"], row(bus, "c-pre")["ref"]}


async def test_a_proof_from_another_toolchain_that_compiles_is_reused():
    from agents import portable
    bus = Bus()
    proved_row(bus, "c-old", OLD)
    ctx, _ = ctx_for(bus, Kernel(compiles=True))
    assert "c-old" in {c["id"] for c in await portable.usable(ctx, fold(bus.log)["claims"])}
    r = row(bus, "c-old")
    assert r["record"]["port"]["compiles"] is True and "Prove proves it again" not in r["smallPrint"]


async def test_no_kernel_answer_leaves_out_nothing():
    from agents import portable

    class Silent(Kernel):
        async def info(self):
            raise OSError("down")
    bus = Bus()
    proved_row(bus, "c-old", OLD)
    ctx, _ = ctx_for(bus, Silent(compiles=False))
    assert "c-old" in {c["id"] for c in await portable.usable(ctx, fold(bus.log)["claims"])}


async def test_prove_on_a_row_whose_proof_does_not_compile_here_searches_from_the_old_file(monkeypatch):
    from agents import driver, search
    bus = Bus()
    proved_row(bus, "c-old", OLD)
    kernel = Kernel(compiles=False)
    seen = {}

    async def fake_search(bus_, llm, kernel_, ledger, claim, statement, **kw):
        seen.update(kw, statement=statement["id"])
        return None
    monkeypatch.setattr(search, "search", fake_search)

    class Ledger:
        max_turns_per_claim = 40
    ctx = {"bus": bus, "kernel": kernel, "log": lambda *a: None, "llm_for": lambda role: None, "ledger": Ledger(), "oracles": {},
           "budgets": {"formal": {}}}
    monkeypatch.setattr(driver, "prover_briefing", lambda *a: None)
    got = await driver.work_claim(ctx, row(bus, "c-old"), verb="prove")
    assert got == "search stopped"
    assert seen["start"] == SOLUTION and seen["statement"] == "st-c-old"
    assert "Unknown identifier `old_lemma_name`" in seen["notes"] and "v4.34.1" in seen["notes"]
    assert row(bus, "c-old")["marks"] == ["proved"], "a failed repair leaves the old mark standing"
    # a row whose proof compiles here is left as it is
    bus2 = Bus()
    proved_row(bus2, "c-ok", OLD)
    seen.clear()
    ctx2 = dict(ctx, bus=bus2, kernel=Kernel(compiles=True))
    assert await driver.work_claim(ctx2, row(bus2, "c-ok"), verb="prove") == "already" and not seen


def node_ev(cid, nid, item, sol):
    theorem = f"claim_p_{item}"
    return {"type": "subgoal", "id": f"sg-{nid}", "claimId": cid, "statementId": f"st-{cid}", "author": "formaliser", "node": nid,
            "parentNode": None, "level": 1, "item": item, "title": item, "theorem": theorem, "origin": "answer", "state": "closed",
            "lean": f"import Mathlib\n\nnamespace Page\n\ntheorem {theorem} : True := by\n  sorry\n\nend Page\n", "solution": sol}


async def test_an_assembled_proof_is_repaired_part_by_part(monkeypatch):
    """Of two steps only s2 breaks on a new toolchain: s2 alone is searched again from its own file, never certified
    alone, and the row's proof is put together from its new file."""
    from agents import driver, search
    bus = Bus()
    cid = "c-old"
    good = "import Mathlib\n\nnamespace Page\n\ntheorem claim_p_s1 : True := by\n  trivial\n\nend Page\n"
    bad = "import Mathlib\n\nnamespace Page\n\ntheorem claim_p_s2 : True := by\n  exact old_lemma_name\n\nend Page\n"
    bus._put({"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": ["s-1"], "short": cid, "kind": "claim", "prose": "p"})
    bus._put({"type": "statement", "id": f"st-{cid}", "claimId": cid, "author": "formaliser", "name": "CcoldV1", "theorem": "claim_p", "lean": LEAN, "readback": "r"})
    bus._put({"type": "signature", "id": f"sg-{cid}", "claimId": cid, "statementId": f"st-{cid}", "author": "w", "signer": "w"})
    bus._put(node_ev(cid, "nd-1", "s1", good))
    bus._put(node_ev(cid, "nd-2", "s2", bad))
    bus._put({"type": "search", "id": "se-cond", "claimId": cid, "statementId": f"st-{cid}", "author": "formaliser", "status": "conditional",
              "turn": 3, "maxTurns": 40, "assumes": ["nd-1", "nd-2"], "solution": LEAN})
    bus._put({"type": "certificate", "id": f"ce-{cid}", "claimId": cid, "statementId": f"st-{cid}", "author": "kernel", "accepted": True,
              "steps": STEPS, "axioms": ["propext"], "seconds": {"comparator": 1.0}, "solution": good + bad, "assembled": True,
              "assumes": ["nd-1", "nd-2"], "conditionalId": "se-cond", "env": {"toolchain": OLD, "mathlib": "abc"}})
    bus._put({"type": "breakdown", "id": f"b-{cid}", "claimId": cid, "certificateId": f"ce-{cid}", "author": "critic", "text": "why"})
    searched, assembled = [], []
    fixed = bad.replace("exact old_lemma_name", "trivial")

    async def fake_search(bus_, llm, kernel_, ledger, claim, statement, **kw):
        searched.append((statement["theorem"], kw.get("start"), kw.get("certify"), kw.get("notes")))
        return {"status": "closed", "solution": fixed}
    monkeypatch.setattr(search, "search", fake_search)

    async def fake_assembled(ctx, claim, statement, claims):
        nodes = driver.tree.latest([e for e in bus.log if e["type"] == "subgoal"], cid)
        assembled.append(nodes["nd-2"]["solution"])
        return "done", {"type": "certificate", "id": "ce-new", "accepted": True}, ""
    monkeypatch.setattr(driver, "assembled_certificate", fake_assembled)

    async def fake_breakdown(*a, **kw):
        return {"id": "b-new"}
    monkeypatch.setattr(driver.critic, "breakdown", fake_breakdown)
    monkeypatch.setattr(driver, "prover_briefing", lambda *a: None)

    class Broken(Kernel):
        async def compile(self, source, names=None, timeout_s=None, **kw):
            self.calls.append(source)
            if "old_lemma_name" in source:
                return {"messages": [{"severity": "error", "text": "Unknown identifier `old_lemma_name`"}], "axioms": {}}
            return {"messages": [], "axioms": {n: [] for n in names or []}}

    class Ledger:
        max_turns_per_claim = 40
    ctx = {"bus": bus, "kernel": Broken(compiles=False), "log": lambda *a: None, "llm_for": lambda role: None, "ledger": Ledger(),
           "oracles": {}, "budgets": {"formal": {}}}
    assert await driver.work_claim(ctx, row(bus, cid), verb="prove") == "proved"
    assert [(t, st, c) for t, st, c, _ in searched] == [("claim_p_s2", bad, False)], "only the broken step, from its own file, never certified alone"
    assert "Unknown identifier `old_lemma_name`" in searched[0][3]
    assert assembled == [fixed], "the row's proof put together from the step's new file"
    new = [e for e in bus.log if e["type"] == "subgoal" and e.get("node") == "nd-2"][-1]
    assert new["state"] == "closed" and new["solution"] == fixed and validate(new) is None


def test_a_type_hash_from_another_toolchain_is_not_compared():
    """Lean hashes the same type otherwise on another toolchain, so a step's hash from v4.34.1 is not compared on v4.35.0."""
    from agents import assemble
    ins = {"claim_p_s2": {"typeHash": "v4.35.0:111"}}
    assert assemble.postcondition(ins, {"claim_p_s2": "v4.34.1:222"}) is None
    assert "type hash changed" in assemble.postcondition(ins, {"claim_p_s2": "v4.35.0:222"})
    assert assemble.postcondition(ins, {"claim_p_s2": "v4.35.0:111"}) is None


async def test_with_every_step_compiling_the_repair_only_puts_the_proof_together(monkeypatch):
    """s6 proved again by a tap before, every step compiling: the repair puts the proof together instead of searching
    the whole 1 200-line file with the cheaper prover."""
    from agents import driver, search
    bus = Bus()
    cid = "c-old"
    good = "import Mathlib\n\nnamespace Page\n\ntheorem claim_p_s1 : True := by\n  trivial\n\nend Page\n"
    bus._put({"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": ["s-1"], "short": cid, "kind": "claim", "prose": "p"})
    bus._put({"type": "statement", "id": f"st-{cid}", "claimId": cid, "author": "formaliser", "name": "CcoldV1", "theorem": "claim_p", "lean": LEAN, "readback": "r"})
    bus._put({"type": "signature", "id": f"sg-{cid}", "claimId": cid, "statementId": f"st-{cid}", "author": "w", "signer": "w"})
    bus._put(node_ev(cid, "nd-1", "s1", good))
    bus._put({"type": "search", "id": "se-cond", "claimId": cid, "statementId": f"st-{cid}", "author": "formaliser", "status": "conditional",
              "turn": 3, "maxTurns": 40, "assumes": ["nd-1"], "solution": LEAN})
    bus._put({"type": "certificate", "id": f"ce-{cid}", "claimId": cid, "statementId": f"st-{cid}", "author": "kernel", "accepted": True,
              "steps": STEPS, "axioms": ["propext"], "seconds": {"comparator": 1.0}, "solution": good + "old_lemma_name", "assembled": True,
              "assumes": ["nd-1"], "conditionalId": "se-cond", "env": {"toolchain": OLD, "mathlib": "abc"}})
    bus._put({"type": "breakdown", "id": f"b-{cid}", "claimId": cid, "certificateId": f"ce-{cid}", "author": "critic", "text": "why"})
    searched, assembled = [], []

    async def fake_search(*a, **kw):
        searched.append(kw.get("start"))
        return None
    monkeypatch.setattr(search, "search", fake_search)

    async def fake_assembled(*a, **kw):
        assembled.append(True)
        return "done", {"type": "certificate", "id": "ce-new", "accepted": True}, ""
    monkeypatch.setattr(driver, "assembled_certificate", fake_assembled)

    async def fake_breakdown(*a, **kw):
        return {"id": "b-new"}
    monkeypatch.setattr(driver.critic, "breakdown", fake_breakdown)
    monkeypatch.setattr(driver, "prover_briefing", lambda *a: None)

    class Broken(Kernel):
        async def compile(self, source, names=None, timeout_s=None, **kw):
            if "old_lemma_name" in source:
                return {"messages": [{"severity": "error", "text": "Unknown identifier `old_lemma_name`"}], "axioms": {}}
            return {"messages": [], "axioms": {n: [] for n in names or []}}

    class Ledger:
        max_turns_per_claim = 40
    ctx = {"bus": bus, "kernel": Broken(compiles=False), "log": lambda *a: None, "llm_for": lambda role: None, "ledger": Ledger(),
           "oracles": {}, "budgets": {"formal": {}}}
    assert await driver.work_claim(ctx, row(bus, cid), verb="prove") == "proved"
    assert searched == [] and assembled == [True], "no search at all: put together and certified"


async def test_steps_of_a_removed_residue_run_again_at_prove():
    """The residue of steps that failed on an old toolchain's proof is removed: Prove on the row finds no step unfinished
    and must not wait for good."""
    from agents import driver, tree
    bus = Bus()
    cid = "c-par"
    bus._put({"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": ["s-1"], "short": "par", "kind": "claim", "prose": "p"})
    for nid, item, rid in (("nd-1", "s1", "c-gone"), ("nd-2", "s2", "c-gone"), ("nd-3", "s3", "c-d")):
        n = node_ev(cid, nid, item, None)
        n.pop("solution")
        bus._put({**n, "state": "residue", "residue": {"claimId": rid, "theorem": "claim_p_residue", "k": 1, "n": 2}})
    claims = fold(bus.log)["claims"]                  # c-gone is no row of the page; c-d is
    assert await driver.release_residue(bus, {"id": cid, "short": "par"}, claims) == 2
    nodes = tree.latest([e for e in bus.log if e["type"] == "subgoal"], cid)
    assert tree.unfinished(nodes["nd-1"]) and tree.unfinished(nodes["nd-2"]) and not nodes["nd-1"].get("residue")
    assert nodes["nd-3"]["state"] == "residue", "a residue whose row stands is left as it is"
    assert all(validate(e) is None for e in bus.log if e["type"] == "subgoal")
    assert await driver.release_residue(bus, {"id": cid, "short": "par"}, claims) == 0, "once"
