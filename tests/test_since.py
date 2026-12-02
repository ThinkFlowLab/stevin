"""Old text told to a model says what changed since in the rows it names (agents/since.py, R-221).

A plan that says "while `c4` is still open", told as written after c4 is proved, misleads a prover into declining."""

from agents import since
from agents.context import outcome_block, route_block
from server.store import fold
from test_chair_task import Bus
from test_portable import NEW, proved_row

PLAN = "Apply the lateral area formula from `c4` (assumed while `c4` is still open), with $c_1 x$ and the bound."


def row(ref, marks, signed="st-1", theorem="claim_x"):
    return {"ref": ref, "marks": marks, "signedStatementId": signed, "record": {"statement": {"theorem": theorem}}}


def test_a_row_proved_since_is_said_with_its_theorem_and_statement():
    line = since.since_line([row("c4", ["open"])], [row("c4", ["proved"])], [PLAN])
    assert line == ("Since this was written: c4 was `open` and is now `proved` (theorem `claim_x`: a closed fact of the "
                    "page you may use by name).")
    now = row("c4", ["proved"])
    now["record"]["statement"]["lean"] = "import Mathlib\n\nnamespace Page\n\ntheorem claim_x (a : ℕ) : a = a := by\n  sorry\n\nend Page\n"
    line = since.since_line([row("c4", ["open"])], [now], [PLAN])
    assert line.endswith("`claim_x` (c4), as signed:\n```lean\ntheorem claim_x (a : ℕ) : a = a := by\n  sorry\n```"), \
        "its signature, which a prover's compile turn cannot look up"


def test_nothing_changed_a_removed_row_a_new_signature_and_a_formula():
    assert since.since_line([row("c4", ["open"])], [row("c4", ["open"])], [PLAN]) == ""
    assert "c4 was `open` and has been removed from the page" in since.since_line([row("c4", ["open"])], [], [PLAN])
    assert since.since_line([row("c4", ["open"])], [row("c4", ["open"], signed="st-2")], [PLAN]) == \
        "Since this was written: c4 has a newly signed statement (still `open`)."
    assert since.since_line([row("c1", ["open"])], [row("c1", ["proved"])], ["only inside $c1$"]) == "", "a formula names no row"
    assert since.since_line([], [row("c4", ["proved"])], [PLAN]) == "", "not a row yet when written: nothing said of it"


def reply(cid, rid, text, objection):
    return {"type": "reply", "id": rid, "claimId": cid, "author": "genius", "mode": "ideas", "t0": 1, "outcome": "answered",
            "restated": "r", "short": text, "steps": [{"item": "s1", "label": "assumed", "text": text, "kind": "claim"}],
            "further": [], "objections": [{"id": "ob1", "step": 1, "round": 1, "text": objection}], "rounds": 1}


async def test_the_plan_s_route_and_the_next_ideas_say_c4_is_proved_now():
    bus = Bus()
    bus._put({"type": "claim", "id": "c-six", "author": "conjecturer", "strokeIds": ["s-1"], "short": "six", "kind": "claim", "prose": "p"})
    bus._put({"type": "claim", "id": "c-old", "author": "conjecturer", "strokeIds": ["s-1"], "short": "old", "kind": "claim", "prose": "q"})
    ref_old = next(c["ref"] for c in fold(bus.log)["claims"] if c["id"] == "c-old")
    plan = PLAN.replace("c4", ref_old)
    bus.log.append(dict(reply("c-six", "rp-plan", plan, f"{ref_old} is still open"), seq=len(bus.log) + 1, ts=2, board="t", page="1"))
    bus._put({"type": "select", "id": "se-1", "claimId": "c-six", "replyId": "rp-plan", "author": "w"})
    # then the old row is proved, after the plan was written
    for e in [x for x in _proof_of("c-old")]:
        bus._put(e)
    claims = fold(bus.log)["claims"]
    six = next(c for c in claims if c["id"] == "c-six")
    assert await since.enrich(bus, [six], now=claims) == 1
    want = f"{ref_old} was `open` and is now `proved` (theorem `claim_p`"
    assert want in route_block(six, claims)
    assert want in outcome_block(six, claims)


def _proof_of(cid):
    b = Bus()
    proved_row(b, cid, NEW)
    return [{k: v for k, v in e.items() if k not in ("seq", "ts", "board", "page")} for e in b.log
            if e.get("claimId") == cid and e["type"] != "claim"]
