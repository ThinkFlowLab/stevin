"""A step that quotes a named theorem, and the entry the index files under that name.

The case: the Genius quotes Schur's inequality as $p^3 + 9r \\ge 4pq$; ProofWiki states it for a general exponent $t$;
a plain second reading calls them different results and drops the passage, after which the page says "remembered
steps not found in the local index" of an index that holds the entry. Three things are tested here: the
name reaches the index without the Genius's hedges, the reading asks whether the named theorem covers the step, and what
was found is recorded as found even when the reading disputes it — with no mark either way.
"""

import json

import pytest
from aiohttp.test_utils import TestServer

from agents import critic, librarian
from agents.ledger import Ledger
from agents.llm import FakeLLM
from corpus import names
from sandbox.client import SandboxClient
from server.marks import mark_of, provenance, step_citations
from server.store import validate
from tests.fake_agents import fake_sandbox_app, program

SCHUR = ("Let $x, y, z \\in \\R_{\\ge 0}$ be positive real numbers.\nLet $t \\in \\R, t > 0$ be a (strictly) positive real number.\nThen:\n"
         "$x^t \\paren {x - y} \\paren {x - z} + y^t \\paren {y - z} \\paren {y - x} + z^t \\paren {z - x} \\paren {z - y} \\ge 0$")
STEP = {"kind": "claim", "label": "remembered", "text": "Schur's inequality of degree three states that for positive $x,y,z$, with $p=x+y+z$, $q=xy+yz+zx$ "
                                       "and $r=xyz$, one has $p^3+9r\\ge 4pq$.",
        "source": "Schur's inequality, classical; exact year not recalled"}
DATA = {"dataset": {"theorems": [{"id": 2027, "title": "Schur's Inequality", "contents": [SCHUR]}], "definitions": [], "others": []}}


class Bus:
    board, page = "t", "1"

    def __init__(self):
        self.events = []

    async def state(self):
        return {"settings": {}, "lookupCount": 0, "claims": []}

    async def append(self, ev):
        ev = {"board": "t", "page": "1", "t0": 1, **ev}
        assert validate(ev) is None, validate(ev)
        self.events.append(ev)
        return ev


def sense(verdict, why="because"):
    return json.dumps({"sense": verdict, "why": why})


@pytest.fixture
def index(tmp_path, monkeypatch):
    src, docs, db = tmp_path / "pw.json", tmp_path / "docs", tmp_path / "names.sqlite"
    docs.mkdir()
    src.write_text(json.dumps(DATA))
    names.build(src, docs, db, log=lambda *_: None)
    monkeypatch.setattr(names, "DB", db)


async def sandbox():
    srv = TestServer(fake_sandbox_app())
    await srv.start_server()
    return srv, SandboxClient(f"http://127.0.0.1:{srv.port}")


# ---- the name, without what the Genius says about not remembering the reference ----

@pytest.mark.parametrize("source, name", [
    ("Schur's inequality, classical; exact year not recalled", "Schur's inequality"),
    ("Alon and Kleitman 1990, Sum-free subsets", "Alon and Kleitman 1990, Sum-free subsets"),   # a year or an author keeps its piece
    ("AM-GM inequality, standard", "AM-GM inequality"),
    ("Bedert 2025, On sum-free subsets; precise statement not recalled", "Bedert 2025, On sum-free subsets"),
    ("a standard textbook result", ""),                                                         # nothing but hedging: no name at all
])
def test_a_remembered_source_is_cut_down_to_the_name_it_gives(source, name):
    assert librarian.source_name(source) == name


def test_the_hedges_do_not_travel_as_keywords_or_as_authors():
    name = librarian.source_name(STEP["source"])
    assert librarian.source_query(name) == {"au": "Schur", "py": ""}      # not "Schur inequality classical exact year recalled"
    assert "recalled" not in name and "classical" not in name


def test_the_cut_down_name_is_what_the_index_is_filed_under(index):
    assert names.find(STEP["source"]) == []                              # the whole string is nobody's title
    assert [e["title"] for e in names.find(librarian.source_name(STEP["source"]))] == ["Schur's Inequality"]


# ---- the reading, and what is recorded when it disputes the passage ----

async def test_a_disputed_entry_is_recorded_as_found_and_gives_no_mark(index):
    """The Critic reads the general-$t$ statement against the $p, q, r$ step and says "neither". That is its call and it
    stands; but the entry was found, under the name the step gave, and the page must say so (R-7)."""
    bus, second = Bus(), FakeLLM([{"tag": "verifier.sense", "match": "", "reply": sense("neither", "a different inequality, with powers $t$")}], Ledger())
    ev = await librarian.confirm_step(bus, None, {"id": "c1", "short": "s"}, "rp1", STEP, second=second, names_only=True, log=lambda *_: None)
    assert ev is not None and ev["paperId"] == "pw:2027" and ev["verified"] is True
    assert ev["sense"] == {"first": "states", "second": "neither", "agreed": False, "why": "a different inequality, with powers $t$", "read": "named"}

    adopted = {"id": "c-rp1-s3", "proposedBy": "genius", "replyId": "rp1", "item": "s3", "kind": "claim"}
    by_type = {"stepCitation": [{**ev, "replyId": "rp1", "step": 3}]}
    assert step_citations(adopted, by_type) == []                        # found is not known: the second reading must agree (invariant 2)
    assert "known" not in mark_of(adopted, by_type).marks


def test_the_small_print_says_what_was_found_instead_of_claiming_silence():
    reply = {"id": "rp1", "outcome": "answered", "rounds": 1, "objections": [], "steps": [{"kind": "claim", "label": "remembered", "text": "…"}]}
    found = {"id": "ci1", "replyId": "rp1", "verified": True, "sense": {"agreed": False}}
    line = provenance(reply, [], [found], [])
    assert "found under the name given" in line and "not found in" not in line
    assert "remembered steps not found in the index of named theorems" in provenance(reply, [], [], [])      # nothing found at all still says so


async def test_the_named_reading_asks_a_different_question_than_the_plain_one():
    calls = []

    class Spy(FakeLLM):
        async def chat(self, messages, **kw):
            calls.append((messages[0]["content"], kw.get("reasoning")))
            return await super().chat(messages, **kw)

    llm = Spy([{"tag": "verifier.sense", "match": "", "reply": sense("states")}], Ledger())
    await critic.sense_check(llm, "s", "p")
    await critic.sense_check(llm, "s", "p", named=True)
    (plain, plain_reasoning), (named, named_reasoning) = calls
    assert "when in doubt" in plain.lower() and plain_reasoning == {"enabled": False}
    assert "named theorem" in named and "instance of it" in named and named_reasoning is None    # the named reading thinks; the plain one does not


# ---- the Experimenter settles the algebra; the Critic still decides ----

async def test_the_experimenter_compares_the_two_forms_and_the_critic_reads_once_more(index):
    srv, sb = await sandbox()
    try:
        bus = Bus()
        # the second reading is the one carrying the Experimenter's verdict in its user message
        second = FakeLLM([{"tag": "verifier.sense", "match": "Experimenter", "reply": sense("states", "the $t = 1$ case, expanded")},
                          {"tag": "verifier.sense", "match": "", "reply": sense("neither", "a different inequality, with powers $t$")}], Ledger())
        exp = FakeLLM([{"tag": "experimenter.same", "match": "", "reply": program({"verdict": "same", "why": "the difference expands to 0"})}], Ledger())
        tools = {"experimenter_llm": exp, "sandbox": sb, "experiment_kw": {"wall_s": 5, "turns": 4}}
        ev = await librarian.confirm_step(bus, None, {"id": "c1", "short": "s"}, "rp1", STEP, second=second, names_only=True,
                                          tools=tools, log=lambda *_: None)
        assert ev["sameResult"]["verdict"] == "same" and "expands to 0" in ev["sameResult"]["why"]
        assert ev["sense"]["agreed"] is True and "Experimenter" in ev["sense"]["read"]
        assert step_citations({"id": "c", "proposedBy": "genius", "replyId": "rp1", "item": "s1"},
                              {"stepCitation": [{**ev, "replyId": "rp1", "step": 1}]}) != []     # now it is known
    finally:
        await srv.close()


async def test_a_comparison_that_says_they_differ_does_not_go_back_to_the_critic(index):
    """The program agreeing with the Critic settles nothing new, and a program may never overturn a reading on its own:
    no model output sets a mark (invariant 1). One reading, one comparison, and the passage stays disputed."""
    srv, sb = await sandbox()
    try:
        second = FakeLLM([{"tag": "verifier.sense", "match": "", "reply": sense("neither", "different objects")}], Ledger())
        exp = FakeLLM([{"tag": "experimenter.same", "match": "", "reply": program({"verdict": "not the same", "why": "the difference is not zero"})}], Ledger())
        tools = {"experimenter_llm": exp, "sandbox": sb, "experiment_kw": {"wall_s": 5}}
        ev = await librarian.confirm_step(Bus(), None, {"id": "c1", "short": "s"}, "rp1", STEP, second=second, names_only=True,
                                          tools=tools, log=lambda *_: None)
        assert ev["sameResult"]["verdict"] == "not the same" and ev["sense"]["agreed"] is False
        assert ev["sense"]["read"] == "named" and "Experimenter" not in ev["sense"]["read"]     # no second reading was asked for
    finally:
        await srv.close()


# ---- what the fold sends the page ----

def test_the_fold_sends_the_disagreement_but_not_the_program(tmp_path):
    """The step shows the passage with the Critic's reason and the comparison's verdict; the comparison's program stays
    out of the push, as every program does (GET …/events/{id} has it)."""
    from server.store import PageStore

    b = {"board": "t", "page": "1", "author": "a", "t0": 1}
    st = PageStore(tmp_path, "t", "1")
    st.append({**b, "type": "stroke", "id": "s1", "points": [[10, 20, 0.5, 0, 0, 0]], "color": "#111", "width": 2})
    st.append({**b, "type": "claim", "id": "cq", "strokeIds": ["s1"], "prose": "is it so?", "short": "q", "kind": "question"})
    st.append({**b, "type": "reply", "id": "rp1", "claimId": "cq", "mode": "answer", "outcome": "answered", "restated": "is it so?",
               "short": "Yes.", "rounds": 1, "further": [], "objections": [],
               "steps": [{"kind": "claim", "label": "remembered", "text": "Schur's inequality of degree three …", "source": "Schur's inequality, classical"}]})
    st.append({**b, "type": "citation", "id": "ci1", "claimId": "cq", "replyId": "rp1", "step": 1, "paperId": "pw:2027",
               "passage": SCHUR, "polarity": "states", "verified": True, "sourceKind": "reference", "title": "Schur's Inequality",
               "authors": "ProofWiki", "sense": {"first": "states", "second": "neither", "agreed": False, "why": "powers $t$", "read": "named"},
               "sameResult": {"verdict": "not the same", "why": "the difference is not identically zero", "turns": 1,
                              "code": "import sympy" * 400, "stdout": "x" * 500}})

    claim = st.state()["claims"][0]
    step = claim["record"]["replies"]["answer"]["steps"][0]
    assert step["citation"]["sense"]["agreed"] is False and step["citation"]["sense"]["read"] == "named"
    assert step["citation"]["sameResult"] == {"verdict": "not the same", "why": "the difference is not identically zero", "turns": 1}
    assert "import sympy" not in json.dumps(claim["record"])            # the program is fetched by a tap, never pushed
    assert "found under the name given" in claim["smallPrint"] and "known" not in claim["marks"]
