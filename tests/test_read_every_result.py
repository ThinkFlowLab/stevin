"""What an agent reads of a row is whole or can be read past (R-111): the next Ideas is told its earlier answers whole,
and page.get reads every Experimenter result, the record holding only the latest."""
import asyncio

from agents.context import outcome_block, row_out
from agents.tools import page_tools
from server.app import make_app
from server.store import EVIDENCE_SHOWN, evidence_of, fold, validate
from tests.test_ws import stroke

B = {"board": "t", "page": "1", "author": "x"}


def claim(i="1"):
    return {**B, "type": "claim", "id": f"c-{i}", "t0": 1, "strokeIds": ["s-1"], "short": f"c{i}", "prose": "a claim", "kind": "claim"}


def result(n, **kw):
    return {**B, "type": "evidence", "id": f"ev-{n}", "claimId": "c-1", "author": "experimenter", "t0": 10 + n,
            "purpose": "refute", "status": "no counterexample", "text": f"no counterexample up to {n}", "bound": f"n ≤ {n}", **kw}


def test_the_next_ideas_is_told_an_earlier_answer_whole():
    short = "The arc (1/3, 2/3) is sum-free: " + "two of its points sum into (2/3, 4/3), which misses it mod 1; " * 14
    row = {"id": "c-1", "ref": "c1", "kind": "claim", "prose": "p",
           "record": {"answers": [{"id": "rp-1", "short": short, "steps": [{"item": "1", "text": "a step"}]},
                                  {"id": "rp-2", "short": "the selected one", "steps": [{"item": "1", "text": "s"}]}],
                      "selected": "rp-2", "replies": {"ideas": {"id": "rp-2", "short": "the selected one"}}}}
    text = outcome_block(row, [row], [])
    assert len(short) > 600 and short in text and "[cut:" not in text


def test_the_record_holds_the_latest_results_and_says_how_many_came_before():
    events = [stroke(1), claim(), *[result(n) for n in range(1, 9)], result(99, node="n1")]
    assert all(validate(e) is None for e in events)
    rec = next(c for c in fold(events)["claims"] if c["id"] == "c-1")["record"]
    assert len(rec["evidence"]) == EVIDENCE_SHOWN and rec["evidenceEarlier"] == 3 and rec["evidence"][-1]["id"] == "ev-8"
    every = evidence_of(events, "c-1")
    assert [e["id"] for e in every] == [f"ev-{n}" for n in range(1, 9)], "a tree node's own result is the node's"


def test_page_get_reads_every_result():
    events = [stroke(1), claim(), *[result(n) for n in range(1, 9)]]
    st = fold(events)

    class Bus:
        page = "1"

        async def state(self):
            return st

        async def evidence_of(self, page, claim_id):
            return evidence_of(events, claim_id)

    get = next(t for t in page_tools(Bus()) if t.name == "page.get")
    out = asyncio.run(get.handler({"ref": "c1"}))
    text = out.text if hasattr(out, "text") else str(out)
    assert "no counterexample up to 1" in text and "no counterexample up to 8" in text and "earlier" not in text
    # and when the log could not be read, the record's own five, and how many were not read
    rec = next(c for c in st["claims"] if c["id"] == "c-1")
    assert "and 3 earlier Experimenter results, not read here" in row_out(rec, claims=st["claims"]).text


async def test_the_route_gives_every_result(aiohttp_client, tmp_path):
    app = make_app(pages_root=tmp_path)
    client = await aiohttp_client(app)
    store = app["pages"].store("t", "1")
    for e in [stroke(1), claim(), *[result(n) for n in range(1, 9)]]:
        store.append(e)
    r = await client.get("/api/pages/t/1/evidence/c-1")
    assert r.status == 200 and [e["id"] for e in (await r.json())["evidence"]] == [f"ev-{n}" for n in range(1, 9)]
    assert (await client.get("/api/pages/t/..%2F1/evidence/c-1")).status in (400, 404)
