"""A page's sections (server/sections.py; R-279 to R-281): written by the Chair when asked, a row in one section at most,
decided at the write; a forgotten row taken out by code; a section removed and brought back like a row; the Chair's
tool `page.section` and what the Chair is told of the sections."""

import asyncio

from agents import chair
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import sections
from server.store import fold, validate
from tests.test_chair_task import Bus, call, say


def stroke(i, y):
    return {"type": "stroke", "id": f"s-{i}", "author": "author1", "t0": 1, "tool": "pen", "colour": "graphite",
            "points": [[10, y, 0.5, 0, 0, 0], [80, y + 10, 0.5, 0, 0, 16]]}


def row(cid, i, kind, prose):
    return {"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": [f"s-{i}"], "short": cid, "kind": kind, "prose": prose}


BASE = [stroke(1, 10), stroke(2, 60), stroke(3, 110), stroke(4, 160),
        row("k-d", 1, "definition", "Let $r$ be a radius function."),
        row("k-c", 2, "claim", "The mean curvature is the average of the principal curvatures."),
        row("k-e", 3, "claim", "A catenoid is minimal."),
        row("k-n", 4, "note", "Note to c1: use the parametrisation.")]


def sec(sid, title, *parts, **more):
    body = [{"row": p} if p.startswith("k-") else {"text": p} for p in parts]
    return {"type": "section", "id": sid, "author": "chair", "title": title, "body": body, **more}


def page(*extra):
    return [dict(e, seq=i + 1, ts=1000 + i, board="t", page="1") for i, e in enumerate(BASE + list(extra))]


def refused(log, ev):
    ev = dict(ev, seq=len(log) + 1, board="t", page="1")
    return validate(ev) or sections.write_refusal(fold(log), log, ev)


def test_a_page_starts_flat():
    assert fold(page()).get("sections") is None


def test_a_section_holds_its_rows_in_order_with_the_text_between_them():
    s = fold(page(sec("sec-1", "The surface", "The setting first.", "k-d", "Then its curvature.", "k-c")))["sections"]
    assert [(x["ref"], x["title"], x["rows"]) for x in s] == [("s1", "The surface", ["k-d", "k-c"])]
    assert s[0]["body"] == [{"text": "The setting first."}, {"row": "k-d"}, {"text": "Then its curvature."}, {"row": "k-c"}]
    assert s[0]["takenOut"] == []


def test_a_section_s_shape_is_checked():
    assert "title" in validate({**sec("x", "", "k-d"), "seq": 1})
    assert "at least one row" in validate({**sec("x", "T", "only words"), "seq": 1})
    assert "each row once" in validate({**sec("x", "T", "k-d", "k-d"), "seq": 1})
    assert "{text: str} or {row: claimId}" in validate({"type": "section", "id": "x", "title": "T", "body": [{"row": "k-d", "text": "y"}], "seq": 1})


def test_a_row_stands_in_one_section_decided_at_the_write():
    log = page(sec("sec-1", "The surface", "k-d", "k-c"))
    why = refused(log, sec("sec-2", "Curvature", "k-c", "k-e"))
    assert why.startswith("c1 is in s1 (The surface) already; a row stands in one section")
    assert refused(log, sec("sec-2", "Curvature", "k-e")) is None
    assert refused(log, sec("sec-3", "All", "k-d", "k-c", "k-e", replaces="sec-1")) is None      # written again in its place
    assert "no longer stands" in refused(log, sec("sec-3", "All", "k-e", replaces="sec-9"))


def test_a_note_is_not_placed_and_a_missing_row_is_refused():
    log = page()
    assert "n1 is a note" in refused(log, sec("sec-1", "T", "k-n"))
    assert "k-zz is not a row" in refused(log, sec("sec-1", "T", "k-zz"))


def test_a_section_written_again_keeps_its_identifier():
    s = fold(page(sec("sec-1", "The surface", "k-d"), sec("sec-2", "Minimal", "k-e"),
                  sec("sec-3", "The surface and its curvature", "k-d", "k-c", replaces="sec-1")))["sections"]
    assert sorted((x["ref"], x["id"], x["rows"][-1]) for x in s) == [("s1", "sec-3", "k-c"), ("s2", "sec-2", "k-e")]


def test_a_forgotten_row_is_taken_out_and_the_section_says_so():
    log = page(sec("sec-1", "The surface", "k-d", "k-c"), {"type": "forget", "id": "f-1", "author": "author1", "claimId": "k-c"})
    s = fold(log)["sections"][0]
    assert s["rows"] == ["k-d"] and s["takenOut"] == ["c1"]
    gone = page(sec("sec-1", "The surface", "k-c"), {"type": "forget", "id": "f-1", "author": "author1", "claimId": "k-c"})
    assert "sections" not in fold(gone)                                      # nothing left to hold


def test_a_section_is_removed_with_its_rows_kept_and_comes_back_on_its_undo():
    log = page(sec("sec-1", "The surface", "k-d", "k-c"))
    rm = {"type": "forget", "id": "f-1", "author": "author1", "sectionId": "sec-1"}
    assert refused(log, rm) is None
    log = page(sec("sec-1", "The surface", "k-d", "k-c"), rm)
    st = fold(log)
    assert "sections" not in st and {"k-d", "k-c"} <= {c["id"] for c in st["claims"]}
    back = {"type": "unforget", "id": "u-1", "author": "author1", "sectionId": "sec-1"}
    assert refused(log, back) is None
    assert [s["ref"] for s in fold(page(sec("sec-1", "The surface", "k-d", "k-c"), rm, back))["sections"]] == ["s1"]
    # its rows placed elsewhere meanwhile: the undo is refused, never two sections on one row
    taken = page(sec("sec-1", "The surface", "k-d", "k-c"), rm, sec("sec-2", "Other", "k-c"))
    assert refused(taken, back).startswith("c1 of it is in s2 (Other) now")
    assert "no such section" in refused(taken, {"type": "forget", "id": "f-2", "author": "author1", "sectionId": "sec-1"})


def test_a_tutor_page_takes_its_sections_from_its_syllabus():
    st = fold(page())
    st["page"] = {"kind": "tutor"}
    assert sections.write_refusal(st, [], {**sec("sec-1", "T", "k-d"), "seq": 99}) == "a tutor page's sections are its syllabus's"


def test_the_chair_is_told_the_sections_as_they_stand():
    st = fold(page(sec("sec-1", "The surface", "k-d", "k-c")))
    block = chair.rows_block(st)
    assert 'section s1 "The surface": d1, c1' in block and "a row stands in one section" in block   # never a bare s1, which a timeline line or a step could be


class SectionBus(Bus):
    """The test page with the server's refusal of a section at its write."""

    def __init__(self):
        super().__init__()
        self.log = page()

    async def append(self, ev):
        if ev["type"] == "section":
            why = refused(self.log, ev)
            if why:
                raise RuntimeError(f"refused: {why}")
        return await super().append(ev)


def test_asked_the_chair_writes_a_section_naming_rows_and_repairs_a_refusal():
    script = [call("page.section", title="Curvature", parts=[{"row": "c1"}, {"row": "n1"}]),
              call("page.section", title="The surface", parts=[{"text": "The setting, then the result."}, {"row": "d1"}, {"row": "c1"}]),
              call("page.section", title="Minimal surfaces", parts=["c2", {"row": "c1"}]),
              call("page.section", title="Minimal surfaces", parts=[{"row": "c2", "text": "Then the minimal ones."}, {"row": "", "text": "Last."}]),
              {"tag": "chair", "match": "", "reply": "Grouped as s1 and s2.", "once": True}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = SectionBus()
        bus.log.append(dict(say("Group d1 and c1 as the surface, c2 on its own"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        return bus, out
    bus, out = asyncio.run(go())
    results = [c["last"] for c in llm.calls[1:5]]
    assert "n1 is a note" in results[0]
    assert "s1 written" in results[1]
    assert "c1 is in s1 (The surface) already" in results[2]
    assert "s2 written" in results[3]
    secs = fold(bus.log)["sections"]
    assert [(s["ref"], s["rows"]) for s in secs] == [("s1", ["k-d", "k-c"]), ("s2", ["k-e"])]
    assert secs[0]["body"][0] == {"text": "The setting, then the result."} and secs[0]["chairId"] == out["id"]
    # a part with a sentence and a row is the sentence, then the row; a part with an empty row is a sentence
    assert secs[1]["body"] == [{"text": "Then the minimal ones."}, {"row": "k-e"}, {"text": "Last."}]
    assert out["steps"] == ["section s1: The surface", "section s2: Minimal surfaces"]


async def test_through_the_socket_a_section_is_the_chairs_and_a_second_on_its_rows_is_refused(aiohttp_client, tmp_path):
    from conftest import as_driver
    from server.app import make_app
    client = await aiohttp_client(make_app(pages_root=tmp_path, recogniser={}))
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json()
    await agent.receive_json()

    async def put(ws, ev):
        await ws.send_json({"board": "t", "page": "1", "t0": 1, **ev})
        while (m := await ws.receive_json())["type"] not in ("ack", "error") or m.get("id") != ev["id"]:
            pass
        return m
    for e in BASE:
        assert (await put(agent if e["type"] == "claim" else page, e))["type"] == "ack"
    assert (await put(page, sec("sec-0", "Mine", "k-d")))["type"] == "error"                     # the Chair's, not the page's
    assert (await put(agent, sec("sec-1", "The surface", "k-d", "k-c")))["type"] == "ack"
    m = await put(agent, sec("sec-2", "Curvature", "k-c"))
    assert m["type"] == "error" and "c1 is in s1 (The surface) already" in m["reason"]
    assert (await put(page, {"type": "forget", "id": "f-1", "author": "author1", "sectionId": "sec-1"}))["type"] == "ack"
    state = await (await client.get("/api/pages/t/1")).json()
    assert "sections" not in state and len(state["claims"]) == 4
    assert (await put(page, {"type": "unforget", "id": "u-1", "author": "author1", "sectionId": "sec-1"}))["type"] == "ack"
    assert [s["ref"] for s in (await (await client.get("/api/pages/t/1")).json())["sections"]] == ["s1"]
    await page.close()
    await agent.close()


def test_the_chair_reads_a_section_written_removed_and_brought_back_by_its_identifier():
    from server.timeline import lines_of
    log = page(sec("sec-1", "The surface", "k-d", "k-c"), sec("sec-2", "The surface", "k-d", "k-c", "k-e", replaces="sec-1"),
               {"type": "forget", "id": "f-1", "author": "author1", "sectionId": "sec-2"},
               {"type": "unforget", "id": "u-1", "author": "author1", "sectionId": "sec-2"})
    said = [line.split(" ", 3)[3] for _, _, line in lines_of(log)][-4:]
    assert said == ["section s1 written by chair: The surface; rows d1, c1",
                    "section s1 written again by chair: The surface; rows d1, c1, c2",
                    "section s1 removed, its rows kept", "section s1 brought back"]
