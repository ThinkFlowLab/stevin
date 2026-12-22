"""What the Chair may do: jobs that only read or answer, started at
once as taps marked as the Chair's; proposals the mathematician taps (forget, a row, ink, an order), each taken once; undo
of a forget; a statement whose definition has since gone says so."""

import asyncio
import json

import pytest

from agents import chair
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver


def stroke(i, y):
    return {"type": "stroke", "id": f"s-{i}", "author": "author1", "t0": 1, "tool": "pen", "colour": "graphite",
            "points": [[10, y, 0.5, 0, 0, 0], [80, y + 10, 0.5, 0, 0, 16]]}


def claim(cid, sid, kind, prose, **kw):
    return {"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": [sid], "short": cid, "prose": prose, "kind": kind, **kw}


PAGE = [stroke(1, 10), stroke(2, 60), stroke(3, 110), stroke(4, 160),
        claim("c-d", "s-1", "definition", "Let $T \\in \\mathbb{N}$ and choices active before $T$."),
        claim("c-c", "s-2", "claim", "Exactly one entry above 1 remains."),
        claim("c-n", "s-3", "note", "Reformulate c1 using sets", about=["c1"]),
        claim("c-q", "s-4", "question", "How do I repair c1?")]


def logged(evs):
    return [dict(e, seq=i + 1, ts=1000 + i, board="t", page="1") for i, e in enumerate(evs)]


REPLY = """d1 is the fault.

```actions
[{"do": "ideas", "row": "c1"}, {"do": "attack", "row": "d1"}, {"do": "literature", "row": "c1"}, {"do": "ideas", "row": "q1"},
 {"propose": "forget", "row": "n1"}, {"propose": "forget", "row": "z9"},
 {"propose": "row", "kind": "definition", "text": "Choices stay active while two entries exceed $1$.", "beside": "d1", "replaces": "d1"},
 {"propose": "row", "kind": "note", "text": "Use the potential argument", "beside": "c1"},
 {"propose": "ink", "text": "∀ k, two entries > 1 → both chosen", "beside": "d1"},
 {"propose": "order", "rows": ["d1", "c1"]}, {"propose": "sign", "row": "c1"}]
```"""


def test_the_actions_are_checked_against_the_page():
    st = fold(logged(PAGE))
    text, jobs, props, dropped = chair.actions(REPLY, st["claims"])
    assert text == "d1 is the fault."
    assert dropped == ["attack d1 (only a claim or an example can be)", "start ideas on q1 (at most 2 jobs at a time)",
                       "propose forgetting it (z9 is not on the page)", "put text on the sheet for d1 (it is not something I may do)",
                       "sign it for c1 (that is yours to do)"]       # said, in plain words; the Chair puts no text on the sheet
    assert [(j["verb"], j["row"]) for j in jobs] == [("ideas", "c1"), ("literature", "c1")]      # attack only on a claim; two at most
    assert [p["kind"] for p in props] == ["forget", "row", "row", "order"]                  # z9, ink and "sign" dropped
    assert props[1]["replaces"] == "d1" and props[2]["about"] == ["c1"] and [p["id"] for p in props] == ["p1", "p2", "p3", "p4"]


def test_a_turn_starts_jobs_as_the_chairs_taps_and_proposes_the_rest():
    class Bus:
        page = "1"

        def __init__(self):
            self.log = logged(PAGE) + [{"type": "say", "id": "sy-1", "text": "?", "source": "button", "seq": 100, "ts": 2000, "board": "t", "page": "1"}]

        async def events(self): return list(self.log)
        async def state(self): return fold(self.log)
        async def state_of(self, p): return fold(self.log)
        async def pages(self): return ["1"]

        async def append(self, ev):
            ev = dict(ev, seq=len(self.log) + 200, ts=3000 + len(self.log), board="t", page="1")
            assert validate(ev) is None, validate(ev)
            self.log.append(ev)
            return ev
    bus = Bus()
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": REPLY}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    reqs = [e for e in bus.log if e["type"] == "request"]
    assert [(r["verb"], r["claimId"], r["by"]) for r in reqs] == [("ideas", "c-c", "chair"), ("literature", "c-c", "chair")]
    reply = next(e for e in bus.log if e["type"] == "chair")
    assert reply["text"].startswith("d1 is the fault.\n\nI could not attack d1 (only a claim or an example can be); nor start ideas") and len(reply["proposals"]) == 4
    assert reply["started"][0]["row"] == "c1"
    rec = next(c for c in fold(bus.log)["claims"] if c["id"] == "c-c")["record"]
    assert {r.get("by") for r in rec["requests"]} == {"chair"}            # the driver reads who tapped from here


# ---- through the socket: the mathematician's taps on proposals ----

@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path, recogniser={})


OLD_INK = [{"id": "p1", "kind": "ink", "text": "∀ k, two entries > 1 → both chosen", "beside": "d1"}]


async def page_with_reply(client, props=None):
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    page = await client.ws_connect("/ws?board=t&page=1")
    await agent.receive_json(); await page.receive_json()

    async def send(ws, ev):
        await ws.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    for e in PAGE:
        assert (await send(page if e["type"] == "stroke" else agent, e))["type"] == "ack"
    if props is None:
        _, _, props, _ = chair.actions(REPLY, (await (await client.get("/api/pages/t/1")).json())["claims"])
    assert (await send(agent, {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props}))["type"] == "ack"
    return page, send


async def test_a_proposed_row_is_written_by_the_server_with_the_ink_it_goes_with(aiohttp_client, app):
    client = await aiohttp_client(app)
    page, send = await page_with_reply(client)
    m = await send(page, {"type": "adopt", "id": "ad-1", "author": "author1", "via": "chair", "chairId": "ch-1", "proposal": "p2", "claimId": ""})
    assert m["type"] == "ack", m
    st = await (await client.get("/api/pages/t/1")).json()
    row = next(c for c in st["claims"] if c.get("proposedBy") == "chair")
    assert row["kind"] == "definition" and row["strokeIds"] == ["s-1"] and row["replaces"] == "d1" and row["marks"] == ["open"]
    # Replace replaces: d1 is forgotten with the adopt, and the ack names it for ctrl+z
    assert not any(c.get("ref") == "d1" for c in st["claims"]), "the replaced row stood on beside its replacement"
    assert len(m["replaced"]) == 1 and m["claimIds"] == [row["id"]]
    assert (await send(page, {"type": "unforget", "id": "uf-1", "author": "author1", "claimId": m["replaced"][0]}))["type"] == "ack"
    back = await (await client.get("/api/pages/t/1")).json()
    assert any(c.get("ref") == "d1" for c in back["claims"]), "ctrl+z brings the replaced row back"
    assert next(e for e in st["thread"] if e["id"] == "ch-1")["taken"] == ["p2"]
    again = await send(page, {"type": "adopt", "id": "ad-2", "author": "author1", "via": "chair", "chairId": "ch-1", "proposal": "p2", "claimId": ""})
    assert again["type"] == "error" and "already taken" in again["reason"]
    await page.close()


async def test_a_tap_on_an_older_replys_ink_proposal_is_refused(aiohttp_client, app):
    """A reply logged before the Chair stopped putting text on the sheet may carry a proposal to put typed ink under a
    row: the page does not offer it, and a tap on it is refused, with nothing written (R-104)."""
    client = await aiohttp_client(app)
    page, send = await page_with_reply(client, OLD_INK)
    m = await send(page, {"type": "text", "id": "t-1", "author": "author1", "via": "chair", "chairId": "ch-1", "proposal": "p1", "size": 20, "colour": "blue"})
    assert m["type"] == "error" and "no text on the sheet" in m["reason"]
    st = await (await client.get("/api/pages/t/1")).json()
    assert not [s for s in st["strokes"] if s.get("typed")]
    await page.close()


async def test_a_forget_via_the_chair_is_undone_by_unforget(aiohttp_client, app):
    client = await aiohttp_client(app)
    page, send = await page_with_reply(client)
    assert (await send(page, {"type": "forget", "id": "f-1", "author": "author1", "via": "chair", "chairId": "ch-1", "proposal": "p1", "claimId": "c-n"}))["type"] == "ack"
    refs = lambda st: [c["ref"] for c in st["claims"]]
    assert "n1" not in refs(await (await client.get("/api/pages/t/1")).json())
    assert (await send(page, {"type": "unforget", "id": "uf-1", "author": "author1", "claimId": "c-n"}))["type"] == "ack"
    st = await (await client.get("/api/pages/t/1")).json()
    assert "n1" in refs(st) and next(c for c in st["claims"] if c["ref"] == "n1")["prose"] == "Reformulate c1 using sets"
    await page.close()


def test_a_forget_after_an_unforget_wins():
    evs = logged(PAGE + [{"type": "forget", "id": "f1", "claimId": "c-n"}, {"type": "unforget", "id": "u1", "claimId": "c-n"},
                         {"type": "forget", "id": "f2", "claimId": "c-n"}])
    assert "n1" not in [c["ref"] for c in fold(evs)["claims"]]


# ---- a statement written with a definition since gone ----

def statement_log():
    st = {"type": "statement", "id": "st-1", "claimId": "c-c", "author": "formaliser", "name": "C", "theorem": "c", "lean": "theorem c : True := by sorry",
          "readback": "True", "preambleDecls": 0}
    told = {"type": "told", "id": "td-1", "claimId": "c-c", "author": "driver", "lane": "formal", "agent": "Formaliser", "verb": "formalise",
            "status": "statement", "told": {"index": [], "definitions": ["d1"], "notes": [], "chars": 10}, "pulled": [], "calls": 1,
            "cost": 0.0, "seconds": 1.0, "prompt": "x"}
    return PAGE + [st, told]


def test_forgetting_a_definition_the_statement_was_written_with_flags_it():
    base = logged(statement_log())
    c = lambda evs: next(x for x in fold(evs)["claims"] if x["id"] == "c-c")
    assert "stale" not in c(base)["record"]
    after = base + [dict({"type": "forget", "id": "f1", "claimId": "c-d"}, seq=500, ts=5000)]
    assert c(after)["record"]["stale"] == [{"ref": "d1", "why": "forgotten"}]
    assert c(after)["marks"] == c(base)["marks"]                         # not a mark


def test_replacing_it_by_an_adopted_row_flags_it_too():
    base = logged(statement_log())
    repl = dict(claim("c-new", "s-1", "definition", "better", proposedBy="chair", replaces="d1"), seq=600, ts=6000)
    st = fold(base + [repl])
    new_ref = next(x["ref"] for x in st["claims"] if x["id"] == "c-new")
    assert next(x for x in st["claims"] if x["id"] == "c-c")["record"]["stale"] == [{"ref": "d1", "why": f"replaced by {new_ref}"}]


# ---- asked to do something, the Chair does it, then checks the outcome ----

def test_an_ask_and_formalise_are_jobs_and_formalise_only_on_claims():
    st = fold(logged(PAGE))
    text, jobs, props, _ = chair.actions('Started.\n```actions\n[{"ask": "Draw the parabola $y = x^2$"}, {"do": "formalise", "row": "c1"}, '
                                      '{"do": "formalise", "row": "d1"}, {"ask": " "}]\n```', st["claims"])
    assert text == "Started." and props == []
    assert jobs == [{"verb": "ask", "text": "Draw the parabola $y = x^2$", "kind": "question"}, {"verb": "formalise", "row": "c1", "claimId": "c-c"}]


async def test_an_ask_is_a_question_row_with_nothing_on_the_sheet(aiohttp_client, app):
    client = await aiohttp_client(app)
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()

    async def send(ws, ev):
        await ws.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    await send(page, {"type": "view", "id": "v-1", "author": "author1", "x0": 1000, "y0": 2000, "x1": 1800, "y1": 2600})
    m = await send(agent, {"type": "text", "id": "t-ask", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "source": "Draw the parabola $y = x^2$"})
    assert m["type"] == "ack", m
    st = await (await client.get("/api/pages/t/1")).json()
    row = next(c for c in st["claims"] if c["id"] == "c-t-ask")
    assert row["kind"] == "question" and row["prose"] == "Draw the parabola $y = x^2$" and row["proposedBy"] == "chair" and row["ref"] == "q1"
    # a row only: nothing on the sheet, no ink to link it to (R-104, R-9), and no region of its own
    assert row["strokeIds"] == [] and not st["strokes"] and not st["regions"]
    assert not row["record"]["requests"], "written for nobody: answered unasked, as any question"
    # one written for the mathematician has its request, logged right after the row and before the ack
    m = await send(agent, {"type": "text", "id": "t-you", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "source": "Is $2$ prime?", "asked": True})
    assert m["type"] == "ack", m
    st = await (await client.get("/api/pages/t/1")).json()
    row = next(c for c in st["claims"] if c["id"] == "c-t-you")
    assert [(r["id"], r["verb"], r["by"]) for r in row["record"]["requests"]] == [("rq-t-you", "answer", "chair")]
    log = [json.loads(l) for l in (await (await client.get("/api/pages/t/1/export")).text()).splitlines()]
    ids = [e.get("id") for e in log]
    assert ids.index("rq-t-you") == ids.index("c-t-you") + 1
    assert (await send(agent, {"type": "text", "id": "t-d", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "source": "Let $n$ be even.",
                               "rowKind": "definition", "asked": True}))["type"] == "error", "only a question is asked"
    # an agent's typed text is refused otherwise, and the browser may not ask in the Chair's name
    assert (await send(agent, {"type": "text", "id": "t-x", "author": "chair", "x": 1, "y": 1, "size": 22, "source": "hi"}))["type"] == "error"
    assert (await send(page, {"type": "text", "id": "t-y", "via": "chair-ask", "chairId": "ch-1", "author": "author1", "source": "hi"}))["type"] == "error"
    await page.close(); await agent.close()


def test_the_work_has_ended_when_every_row_is_at_rest_with_a_job_since():
    reply = {"id": "ch-1", "t0": 5000, "started": [{"verb": "ask", "claimId": "c-q"}]}
    state = lambda rec: {"claims": [{"id": "c-q", "record": rec}]}
    assert not chair.finished(reply, state({"notes": [], "told": []}))                       # not yet taken up
    assert not chair.finished(reply, state({"notes": [{"agent": "Genius"}], "told": []}))      # at work
    assert not chair.finished(reply, state({"notes": [], "told": [{"t0": 4000}]}))             # only an older job
    assert chair.finished(reply, state({"notes": [], "told": [{"t0": 6000}]}))
    assert chair.finished(reply, {"claims": []})                                             # forgotten meanwhile


def test_a_follow_up_is_not_put_as_the_mathematicians_words():
    st = fold(logged(PAGE))
    msgs = chair.turn_messages(logged(PAGE), st, [], [{"id": "followup-ch-1", "text": "Work you started has ended", "followup": True}], page_calls=6)
    assert "Now, not from the mathematician:\nWork you started has ended" in msgs[1]["content"]


def test_asked_to_write_a_definition_on_an_empty_page_it_writes_one():
    """"Write this as a definition" on an empty page must not get "On it" and nothing, since a proposed row needs a row
    to stand beside: it writes the row at once; an action it cannot take is said in the reply."""
    text, jobs, props, dropped = chair.actions('On it.\n```actions\n[{"write": "definition", "text": "There are $2026$ integers $> 1$ on the board."},'
                                               ' {"propose": "row", "kind": "definition", "text": "x", "beside": "d1"}]\n```', [])
    assert jobs == [{"verb": "ask", "text": "There are $2026$ integers $> 1$ on the board.", "kind": "definition"}]
    assert props == [] and dropped == ["propose that row (d1 is not on the page)"]


async def test_a_written_definition_is_a_definition_row_in_the_view(aiohttp_client, app):
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await agent.receive_json()
    await agent.send_json({"board": "t", "page": "1", "t0": 1, "type": "text", "id": "t-w", "via": "chair-ask", "chairId": "ch-1",
                           "author": "chair", "source": "Let $N = 2026$.", "rowKind": "definition"})
    while (m := await agent.receive_json())["type"] not in ("ack", "error"):
        pass
    assert m["type"] == "ack", m
    row = next(c for c in (await (await client.get("/api/pages/t/1")).json())["claims"] if c["id"] == "c-t-w")
    assert row["kind"] == "definition" and row["ref"] == "d1" and row["prose"] == "Let $N = 2026$."
    await agent.close()


def test_a_written_row_has_nothing_to_wait_for():
    reply = {"id": "ch-1", "t0": 5000, "started": [{"verb": "write", "claimId": "c-d", "wrote": True}]}
    assert chair.finished(reply, {"claims": [{"id": "c-d", "record": {"notes": [], "told": []}}]})


def test_a_replacement_goes_with_the_row_it_replaces():
    """A replacement for d1 that names no row to stand beside stands beside d1, not dropped as "row"."""
    st = fold(logged(PAGE))
    _, _, props, dropped = chair.actions('x\n```actions\n[{"propose": "row", "kind": "definition", "text": "Better.", "replaces": "d1"}]\n```', st["claims"])
    assert dropped == [] and props[0]["beside"] == "d1" and props[0]["replaces"] == "d1"


def test_the_chairs_text_is_wrapped_to_the_view():
    from server import typed
    src = "For a prime $p$ and an integer $m>1$, let $v_p(m)$ be the exponent of $p$ in $m$. " * 3
    ev = typed.materialise({"type": "text", "id": "t", "x": 0, "y": 0, "size": 22, "colour": "graphite", "source": src, "wrap": 900})
    assert ev["box"]["x1"] <= 900 and len({s["line"] for s in ev["strokes"]}) > 2 and ev["source"] == src


def test_a_request_is_ended_by_its_told_unless_the_job_was_cancelled():
    req = {"type": "request", "id": "rq-1", "claimId": "c-c", "author": "author1", "verb": "reformalise"}
    told = {"type": "told", "id": "td-2", "claimId": "c-c", "author": "driver", "lane": "formal", "agent": "Formaliser", "verb": "reformalise",
            "status": "no statement", "requestId": "rq-1", "told": {"index": [], "definitions": [], "notes": [], "chars": 0}, "pulled": [],
            "calls": 1, "cost": 0.0, "seconds": 1.0, "prompt": "x"}
    reqs = lambda evs: next(x for x in fold(logged(evs))["claims"] if x["id"] == "c-c")["record"]["requests"]
    assert "ended" not in reqs(statement_log() + [req])[0]
    assert reqs(statement_log() + [req, told])[0]["ended"] is True
    assert "ended" not in reqs(statement_log() + [req, {**told, "status": "cancelled"}])[0]


# ---- what an agent wrote with definitions changed since ----

def told(tid, lane, verb, defs, rid=None, status="done"):
    return {"type": "told", "id": tid, "claimId": "c-c", "author": "driver", "lane": lane, "agent": "x", "verb": verb, "status": status,
            "told": {"index": [], "definitions": defs, "notes": [], "chars": 1}, "pulled": [], "calls": 1, "cost": 0.0, "seconds": 1.0,
            "prompt": "x", **({"requestId": rid} if rid else {})}


def answer_log(defs=("d1",)):
    rp = {"type": "reply", "id": "rp-1", "claimId": "c-c", "author": "genius", "mode": "ideas", "stage": "full", "requestId": "rq-i",
          "restated": "r", "outcome": "ill-posed", "short": "d1 is at fault", "steps": []}
    ex = {"type": "evidence", "id": "ev-1", "claimId": "c-c", "author": "experimenter", "requestId": "rq-t", "purpose": "test", "status": "ok", "text": "ok"}
    return statement_log() + [rp, told("td-i", "genius", "ideas", list(defs), "rq-i"), ex, told("td-t", "experimenter", "test examples", list(defs), "rq-t")]


def row(evs):
    return next(x for x in fold(logged(evs))["claims"] if x["id"] == "c-c")


def test_an_answer_and_a_test_written_with_a_definition_since_forgotten_are_outdated():
    """The Genius's answer blaming d1 is marked outdated once d1 is forgotten, not only at the next Ideas tap."""
    before = row(answer_log())["record"]
    assert "outdated" not in before["replies"]["ideas"] and "outdated" not in before["evidence"][0]
    after = row(answer_log() + [{"type": "forget", "id": "f1", "claimId": "c-d"}])
    assert after["record"]["replies"]["ideas"]["outdated"] == [{"ref": "d1", "why": "forgotten"}]
    assert after["record"]["evidence"][0]["outdated"] == [{"ref": "d1", "why": "forgotten"}]
    assert after["marks"] == row(answer_log())["marks"]                   # not a mark
    again = answer_log() + [{"type": "forget", "id": "f1", "claimId": "c-d"}, {"type": "unforget", "id": "u1", "claimId": "c-d"}]
    assert "outdated" not in row(again)["record"]["replies"]["ideas"]     # undone, it is current again


def test_definitions_reordered_since_make_an_answer_outdated_and_a_new_answer_is_current():
    d2 = [stroke(5, 210), claim("c-d2", "s-5", "definition", "Let $N = 2026$.")]
    base = PAGE[:4] + [stroke(5, 210)] + PAGE[4:] + d2[1:] + answer_log(("d1", "d2"))[len(PAGE):]
    assert "outdated" not in row(base)["record"]["replies"]["ideas"]
    moved = base + [{"type": "order", "id": "o1", "rows": ["c-d2", "c-d"]}]
    assert row(moved)["record"]["replies"]["ideas"]["outdated"] == [{"ref": "d1, d2", "why": "reordered"}]
    fresh = moved + [{"type": "reply", "id": "rp-2", "claimId": "c-c", "author": "genius", "mode": "ideas", "stage": "full", "requestId": "rq-j",
                      "restated": "r", "outcome": "answered", "short": "s", "steps": []}, told("td-j", "genius", "ideas", ["d2", "d1"], "rq-j")]
    assert "outdated" not in row(fresh)["record"]["replies"]["ideas"]


def test_a_re_formalize_that_wrote_nothing_since_is_said_beside_the_flag():
    evs = statement_log() + [{"type": "forget", "id": "f1", "claimId": "c-d"}, told("td-r", "formal", "reformalise", [], "rq-r", "no statement")]
    rec = row(evs)["record"]
    assert rec["stale"] == [{"ref": "d1", "why": "forgotten"}] and rec["staleTried"] == "no statement"
    assert "staleTried" not in row(statement_log() + [{"type": "forget", "id": "f1", "claimId": "c-d"}])["record"]


async def test_a_chair_note_on_rows_is_on_their_cards_without_ink(aiohttp_client, app):
    """A note the Chair writes about a row is in that row's detail: it carries the row's ink and places none of its own."""
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await agent.receive_json()

    async def send(ev):
        await agent.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await agent.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    assert (await send({"type": "text", "id": "t-c", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "source": "Let $n > 1$; then $n^2 > n$.",
                        "rowKind": "claim"}))["type"] == "ack"
    assert (await send({"type": "text", "id": "t-n", "via": "chair-ask", "chairId": "ch-1", "author": "chair", "rowKind": "note",
                        "source": "Prove c1 in one piece.", "about": ["c1"]}))["type"] == "ack"
    st = await (await client.get("/api/pages/t/1")).json()
    c1 = next(c for c in st["claims"] if c["id"] == "c-t-c")
    note = next(c for c in st["claims"] if c["id"] == "c-t-n")
    assert note["onCards"] and note["kind"] == "note" and note["strokeIds"] == c1["strokeIds"]
    assert not [s for s in st["strokes"] if s.get("typed") == "t-n"]
    await agent.close()


# ---- a row with no ink (R-9, R-104) ----

def test_a_note_about_an_inked_row_and_an_ink_less_row_stands_while_either_stands():
    """A note stands while any row it is about stands: with an ink-less row among them it carries no ink, so erasing the
    other row's ink does not take it away."""
    from server.app import on_rows_ink
    state = {"claims": [{"ref": "c1", "strokeIds": ["s-1", "s-2"]}, {"ref": "c2", "strokeIds": []}, {"ref": "c3", "strokeIds": ["s-3"]}]}
    assert on_rows_ink(state, ["c1", "c2"]) == []
    assert on_rows_ink(state, ["c1", "c3"]) == ["s-1", "s-2", "s-3"]

def test_a_row_without_ink_stands_until_forgotten_after_the_inked_rows():
    """A row the Chair or a program writes has no ink: it is valid, it stands whatever is erased, it comes after the rows
    with ink in the order it was written, and it goes only when it is forgotten. A row whose ink is all erased still goes."""
    from server.store import reading_order
    bare = lambda cid, prose: {"type": "claim", "id": cid, "author": "server", "strokeIds": [], "short": cid, "prose": prose,
                               "kind": "claim", "proposedBy": "chair"}
    assert validate(dict(bare("c-w1", "x"), board="t", page="1", t0=1)) is None
    evs = logged(PAGE + [bare("c-w1", "First written."), bare("c-w2", "Second written."),
                         {"type": "erase", "id": "e-1", "author": "author1", "strokeIds": ["s-1", "s-2", "s-3", "s-4"]}])
    st = fold(evs)
    assert [c["id"] for c in st["claims"]] == ["c-w1", "c-w2"]        # the inked rows went with their ink; these stand
    both = fold(logged(PAGE + [bare("c-w1", "First written."), bare("c-w2", "Second written.")]))
    strokes = {s["id"]: s for s in both["strokes"]}
    assert [c["id"] for c in reading_order(both["claims"], strokes, [])][-2:] == ["c-w1", "c-w2"]
    gone = fold(evs + [dict({"type": "forget", "id": "f-w", "claimId": "c-w1"}, seq=900, ts=9000, board="t", page="1")])
    assert [c["id"] for c in gone["claims"]] == ["c-w2"]


# ---- a research task: proposed by the Chair, started by the mathematician's tap (R-65) ----

RESEARCH = """A long search may find it.

```actions
[{"propose": "research", "row": "c1", "question": "Is the one entry above 1 known as a theorem on choice processes?"},
 {"propose": "research", "row": "n1"}, {"propose": "research", "row": "z9"}, {"do": "research", "row": "c1"}]
```"""


def test_a_research_task_is_proposed_never_started_and_carries_its_target():
    st = fold(logged(PAGE))
    _, jobs, props, dropped = chair.actions(RESEARCH, st["claims"])
    assert jobs == [] and [p["kind"] for p in props] == ["research"]
    (p,) = props
    assert p["row"] == "c1" and p["question"].startswith("Is the one entry") and p["usd"] == 2.0 and p["minutes"] == 20.0
    assert any("z9 is not on the page" in d for d in dropped) and any(d.startswith("research for c1") or "research" in d for d in dropped)
    long = RESEARCH.replace("Is the one entry", "x" * chair.RESEARCH_QUESTION_MAX)
    assert chair.actions(long, st["claims"])[2] == [] and "write a shorter one" in chair.actions(long, st["claims"])[3][0]


async def test_a_tap_on_a_research_proposal_is_the_mathematicians_request_for_that_row(aiohttp_client, app):
    client = await aiohttp_client(app)
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    page = await client.ws_connect("/ws?board=t&page=1")
    await agent.receive_json(); await page.receive_json()

    async def send(ws, ev):
        await ws.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    for e in PAGE:
        assert (await send(page if e["type"] == "stroke" else agent, e))["type"] == "ack"
    _, _, props, _ = chair.actions(RESEARCH, (await (await client.get("/api/pages/t/1")).json())["claims"])
    assert (await send(agent, {"type": "chair", "id": "ch-r", "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props}))["type"] == "ack"
    via = {"via": "chair", "chairId": "ch-r", "proposal": "p1", "author": "author1"}
    wrong = await send(page, {"type": "request", "id": "rq-w", "claimId": "c-d", "verb": "research", **via})
    assert wrong["type"] == "error" and "a research task on c1" in wrong["reason"]
    m = await send(page, {"type": "request", "id": "rq-r", "claimId": "c-c", "verb": "research", "question": "something else", **via})
    assert m["type"] == "ack", m
    st = await (await client.get("/api/pages/t/1")).json()
    req = next(r for r in next(c for c in st["claims"] if c["id"] == "c-c")["record"]["requests"] if r["id"] == "rq-r")
    assert req["question"].startswith("Is the one entry") and "by" not in req, "the proposal's question, and the tap is the mathematician's"
    assert next(e for e in st["thread"] if e["id"] == "ch-r")["taken"] == ["p1"]
    again = await send(page, {"type": "request", "id": "rq-r2", "claimId": "c-c", "verb": "research", **via})
    assert again["type"] == "error" and "already taken" in again["reason"]
    await page.close(); await agent.close()
