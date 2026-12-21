"""Editing notes (R-282): the Conjecturer reads a note on how the rows are to be arranged as such; the Chair writes its
section at once, in one call, or the note is flagged with why, once; the section stands on the note, and goes with it;
a note that would take a row another section holds is not applied."""

import asyncio
import json

from agents import editing
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import parse_claims
from server import sections
from server.marks import lane_of
from server.store import fold, validate
from tests.test_sections import BASE, page, refused, sec, stroke


def enote(cid, i, prose, about=("c1",)):
    return {"type": "claim", "id": cid, "author": "conjecturer", "strokeIds": [f"s-{i}"], "short": cid, "kind": "note",
            "prose": prose, "about": list(about), "editing": True}


EDIT = [stroke(5, 210), stroke(6, 260), enote("k-e1", 5, "Group d1 and c1: the radius first."),
        enote("k-e2", 6, "A section on c1 and c2.", ("c1", "c2"))]


def note_of(st, cid):
    return next(c for c in st["claims"] if c["id"] == cid)


def test_the_conjecturer_reads_an_editing_note_as_such():
    reply = json.dumps({"reading": "Group d1 and c1", "agrees_with_record": True, "disagreement": None, "claims": [
        {"short": "group", "prose": "Group d1 and c1: the radius first.", "symbols": {}, "depends_on": [], "kind": "note",
         "about": ["d1", "c1"], "editing": True},
        {"short": "hint", "prose": "Use the parametrisation.", "symbols": {}, "depends_on": [], "kind": "note", "about": ["c1"]}]})
    rows = parse_claims(reply)["claims"]
    assert rows[0]["editing"] is True and rows[0]["about"] == ["d1", "c1"] and "editing" not in rows[1]


def test_a_section_stands_on_its_editing_note_and_goes_with_it():
    log = page(*EDIT, sec("sec-1", "Radius", "k-d", "k-c", notes=["k-e1"]))
    st = fold(log)
    assert [(s["ref"], s["rows"], s["notes"]) for s in st["sections"]] == [("s1", ["k-d", "k-c"], ["k-e1"])]
    n = note_of(st, "k-e1")
    assert n["editing"] == {"section": "s1"} and n["smallPrint"] == "editing note · applied in s1"
    assert note_of(st, "k-e2")["editing"] == {"writing": True}                       # not read by the Chair yet
    gone = fold(page(*EDIT, sec("sec-1", "Radius", "k-d", "k-c", notes=["k-e1"]),
                     {"type": "forget", "id": "f-1", "author": "author1", "claimId": "k-e1"}))
    assert "sections" not in gone                                               # the note forgotten: its section goes


def test_a_note_not_applied_is_flagged_once_with_why():
    log = page(*EDIT, sec("sec-1", "Radius", "k-d", "k-c", notes=["k-e1"]),
               {"type": "section", "id": "sec-2", "author": "chair", "notes": ["k-e2"], "refused": "c1 is in s1 (Radius) already"})
    n = note_of(fold(log), "k-e2")
    assert n["editing"] == {"refused": "c1 is in s1 (Radius) already"} and n["smallPrint"] == "editing note · not applied: c1 is in s1 (Radius) already"
    assert "a refused section names" in validate({"type": "section", "id": "x", "seq": 1, "notes": ["k-e2"], "refused": "x", "body": []})


def test_an_undo_that_brings_a_note_back_after_its_rows_were_placed_again_does_not_take_them():
    log = page(*EDIT, sec("sec-1", "Radius", "k-d", "k-c", notes=["k-e1"]),
               {"type": "forget", "id": "f-1", "author": "author1", "claimId": "k-e1"},
               sec("sec-2", "Both", "k-c", "k-e", notes=["k-e2"]),
               {"type": "unforget", "id": "u-1", "author": "author1", "claimId": "k-e1"})
    st = fold(log)
    assert [(s["ref"], s["rows"]) for s in st["sections"]] == [("s2", ["k-c", "k-e"])]
    assert note_of(st, "k-e1")["editing"] == {"shadowed": "s2"}


def test_a_section_names_only_editing_notes():
    assert "n1 is not an editing note" in refused(page(*EDIT), sec("sec-1", "T", "k-d", notes=["k-n"]))
    assert refused(page(*EDIT), sec("sec-1", "T", "k-d", notes=["k-e1"])) is None


def test_the_section_is_the_chair_s_own_lane():
    assert lane_of("section") == "section"


class Bus:
    """The page as the server keeps it, refusing a section at its write as the server does."""

    def __init__(self, *extra):
        self.log = page(*EDIT, *extra)

    async def state(self):
        return fold(self.log)

    async def append(self, ev):
        ev = dict(ev, seq=len(self.log) + 1, ts=2000 + len(self.log), board="t", page="1")
        assert validate(ev) is None, validate(ev)
        if ev["type"] == "section" and (why := sections.write_refusal(fold(self.log), self.log, ev)):
            raise RuntimeError(f"refused: {why}")
        self.log.append(ev)
        return ev


def run(bus, reply):
    llm = FakeLLM([{"tag": "chair.section", "match": "", "reply": reply}], Ledger())
    ctx = {"bus": bus, "llm_for": lambda role: llm, "log": lambda *a: None}
    note = note_of(fold(bus.log), "k-e1")
    return asyncio.run(editing.write_section(ctx, note)), llm


def test_the_chair_writes_the_section_an_editing_note_asks_for():
    bus = Bus()
    status, llm = run(bus, json.dumps({"title": "The radius", "parts": [{"text": "First the radius."}, {"row": "d1"}, {"row": "c1", "text": "Then the claim."}]}))
    assert status == "section s1"
    s = fold(bus.log)["sections"][0]
    assert s["body"] == [{"text": "First the radius."}, {"row": "k-d"}, {"text": "Then the claim."}, {"row": "k-c"}] and s["notes"] == ["k-e1"]
    told = llm.calls[0]["last"]
    assert "The editing note n2: Group d1 and c1" in told and "- c1 (claim): The mean curvature" in told and "n3" not in told.split("rows of the page")[1]
    assert [e["lane"] for e in bus.log if e["type"] == "progress"] == ["section"]          # a wait on the note, visible


def test_a_note_whose_rows_another_section_holds_is_flagged_not_applied():
    bus = Bus(sec("sec-0", "Taken", "k-c", notes=["k-e2"]))
    status, _ = run(bus, json.dumps({"title": "The radius", "parts": [{"row": "d1"}, {"row": "c1"}]}))
    assert status == "not applied: c1 is in s1 (Taken) already, and a row stands in one section: remove s1 first, or leave c1 out of this note"
    st = fold(bus.log)
    assert note_of(st, "k-e1")["editing"]["refused"] == status.removeprefix("not applied: ")
    assert [s["ref"] for s in st["sections"]] == ["s1"]


def test_a_note_the_chair_cannot_write_or_a_reply_out_of_shape_is_flagged():
    status, _ = run(Bus(), json.dumps({"cannot": "It asks for an order, and names no row."}))
    assert status == "not applied: It asks for an order, and names no row."
    status, _ = run(Bus(), "I would group them so.")
    assert status.startswith("not applied: the Chair wrote no section")
    status, _ = run(Bus(), json.dumps({"title": "X", "parts": [{"row": "c9"}]}))
    assert status == "not applied: it names c9, which is not a row of this page"


def test_a_section_written_again_in_the_conversation_still_stands_on_its_editing_note():
    from agents import chair
    from tests.test_chair_task import call, say
    from tests.test_sections import SectionBus
    llm = FakeLLM([call("page.section", title="The radius, again", parts=[{"row": "c1"}, {"row": "d1"}], replaces="section s1"),
                   {"tag": "chair", "match": "", "reply": "s1 is written again.", "once": True}], Ledger())

    async def go():
        bus = SectionBus()
        bus.log = page(*EDIT, sec("sec-1", "Radius", "k-d", "k-c", notes=["k-e1"]))
        bus.log.append(dict(say("Put c1 first in s1"), seq=len(bus.log) + 1, ts=9000, board="t", page="1"))
        await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        return bus
    st = fold(asyncio.run(go()).log)
    assert [(s["ref"], s["rows"], s.get("notes")) for s in st["sections"]] == [("s1", ["k-c", "k-d"], ["k-e1"])]
    assert note_of(st, "k-e1")["editing"] == {"section": "s1"}       # not waiting again, so no driver writes it once more


def test_on_a_tutor_page_a_note_is_never_an_editing_note():
    log = page(*EDIT)
    log.insert(0, {"type": "page", "id": "pg-1", "seq": 0, "kind": "tutor", "subject": "groups", "author": "server", "board": "t", "page": "1"})
    st = fold(log)
    assert "editing" not in note_of(st, "k-e1") and "editing" not in note_of(st, "k-e2")


def test_a_note_forgotten_while_the_chair_writes_ends_the_job_without_a_fault():
    bus = Bus()
    note = note_of(fold(bus.log), "k-e1")

    class Forgets(FakeLLM):
        async def chat(self, messages, **kw):              # the mathematician forgets the note while the Chair writes
            bus.log.append(dict({"type": "forget", "id": "f-9", "author": "author1", "claimId": "k-e1"}, seq=len(bus.log) + 1, ts=3000,
                                board="t", page="1"))
            return await super().chat(messages, **kw)
    llm = Forgets([{"tag": "chair.section", "match": "", "reply": json.dumps({"title": "R", "parts": [{"row": "d1"}]})}], Ledger())
    status = asyncio.run(editing.write_section({"bus": bus, "llm_for": lambda role: llm, "log": lambda *a: None}, note))
    assert status.startswith("not written: ") and "is not an editing note" in status
    assert [e for e in bus.log if e["type"] == "section"] == []
    log = bus.log + [dict({"type": "unforget", "id": "u-9", "author": "author1", "claimId": "k-e1"}, seq=len(bus.log) + 1, ts=3001, board="t", page="1")]
    assert note_of(fold(log), "k-e1")["editing"] == {"writing": True}            # brought back, it waits again


def test_the_chair_reads_an_editing_note_not_applied():
    from server.timeline import lines_of
    log = page(*EDIT, {"type": "section", "id": "sec-9", "author": "chair", "notes": ["k-e1"], "refused": "it names no row"},
               sec("sec-1", "Radius", "k-d", "k-c", notes=["k-e2"]))
    said = [line.split(" ", 3)[3] for _, _, line in lines_of(log)][-2:]
    assert said == ["editing note n2 not applied: it names no row", "section s1 written by chair: Radius; rows d1, c1"]
