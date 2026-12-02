"""Reading the ink without a recogniser (agents/conjecturer.read_ink, R-29):
the Conjecturer reads the image alone; its reading is the record (a `recognition` of the page's model) and the rows are
written from it; typed text held whole goes along as exact; a failure ends the region's wait."""

import asyncio
import json

from agents.conjecturer import read_ink
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server.store import validate


class Bus:
    def __init__(self, png=b"\x89PNG"):
        self.png, self.events = png, []

    async def render(self, ids):
        return self.png

    async def append(self, ev):
        ev = {"board": "t", "page": "1", "t0": 1, **ev}
        assert validate(ev) is None, validate(ev)
        self.events.append(ev)
        return ev


LASSO = {"lassoId": "l-1", "strokeIds": ["s-1", "s-2"]}
REPLY = json.dumps({"reading": "Let $f(x) = x^2$. Then $f$ is convex on $\\\\mathbb{R}$.", "agrees_with_record": False, "disagreement": "x",
                    "claims": [{"short": "f", "prose": "Let $f(x) = x^2$.", "kind": "definition"},
                               {"short": "convex", "prose": "$f$ is convex on $\\\\mathbb{R}$.", "kind": "claim", "depends_on": ["f"]}]})


def test_the_reading_is_the_record_and_the_rows_are_written_from_it():
    bus = Bus()
    llm = FakeLLM([{"tag": "conjecturer", "match": "", "reply": REPLY}], Ledger())
    rec, rows = asyncio.run(read_ink(bus, llm, LASSO, [], log=lambda *a: None))
    assert rec["type"] == "recognition" and rec["author"] == "conjecturer" and rec["lassoId"] == "l-1" and rec["strokeIds"] == ["s-1", "s-2"]
    assert rec["text"].startswith("Let $f(x) = x^2$") and rec["kind"] == "group"
    assert [r["kind"] for r in rows] == ["definition", "claim"] and all(r["recognitionId"] == rec["id"] for r in rows)
    assert [e["type"] for e in bus.events] == ["recognition", "claim", "claim"]           # no question: one reader, nothing to disagree with
    call = llm.calls[0]
    assert call["image"] and "There is no transcription" in call["last"] and "Never correct the mathematics" in call["last"]


def test_typed_text_goes_along_as_exact():
    bus = Bus()
    llm = FakeLLM([{"tag": "conjecturer", "match": "", "reply": REPLY}], Ledger())
    rec, _ = asyncio.run(read_ink(bus, llm, LASSO, [], known=[{"textId": "t-1", "source": "∀ x ∈ ℝ"}], log=lambda *a: None))
    assert "- ∀ x ∈ ℝ" in llm.calls[0]["last"] and rec["known"] == [{"textId": "t-1", "source": "∀ x ∈ ℝ"}]


def test_a_failure_ends_the_wait_with_its_reason():
    class Down:
        model = "down"

        async def chat(self, *a, **kw):
            return {"content": None, "error": "502 from the provider"}
    bus = Bus()
    rec, rows = asyncio.run(read_ink(bus, Down(), LASSO, [], log=lambda *a: None))
    assert rows == [] and rec["error"].startswith("the Conjecturer could not read it: 502")
    bus2 = Bus(png=None)
    rec2, _ = asyncio.run(read_ink(bus2, Down(), LASSO, [], log=lambda *a: None))
    assert rec2["error"] == "the ink could not be rendered"
