"""The index of named theorems (corpus/names.py) on a five-entry fixture in the dataset's shape: names with accents and
dashes, ranking, Mathlib's name maps, and a passage from an entry verified like a passage from a paper."""

import json

import pytest

from agents import librarian
from corpus import index, names
from server.marks import literature_row_due, mark_of

MVT = ["Let $f$ be a [[Definition:Real Function|real function]] which is [[Definition:Continuous Real Function|continuous]] on $\\closedint a b$ "
       "and differentiable on $\\openint a b$.", "Then:", ":$\\exists \\xi \\in \\openint a b: \\map {f'} \\xi = \\dfrac {\\map f b - \\map f a} {b - a}$"]
DATA = {"dataset": {"theorems": [
    {"id": 1270, "title": "Mean Value Theorem", "contents": MVT},
    {"id": 1165, "title": "Bolzano-Weierstrass Theorem", "contents": ["Every [[Definition:Bounded Sequence|bounded sequence]] of real numbers has a convergent subsequence."]},
    {"id": 7, "title": "Gál's Theorem on GCD Sums", "contents": ["Let $n_1 < \\dots < n_N$ be positive integers. Then the GCD sum is at most $c N (\\log \\log N)^2$."]},
    {"id": 8, "title": "Umbrella Page", "contents": ["{{:Umbrella Page/Proof 1}}"]}],
    "definitions": [{"id": 20872, "title": "Definition:Sum-Free Set", "contents": ["A set $A$ is '''sum-free''' {{iff}} no $x, y, z \\in A$ satisfy $x + y = z$."]}],
    "others": []}}
YAML_1000 = "# comment\nQ189136:\n  title: Mean value theorem\n  decls:\n    - exists_deriv_eq_slope\n    - exists_ratio_deriv_eq_ratio_slope # Cauchy's\n  authors: YK\nQ1:\n  title: Unformalised theorem\n"
YAML_100 = "75:\n  title  : The Mean Value Theorem\n  decl   : exists_deriv_eq_slope\n76:\n  title  : Pythagorean Theorem\n  decl   : EuclideanGeometry.pythagoras\n"
YAML_UG = "Analysis:\n  Sequences:\n    Bolzano-Weierstrass theorem: 'tendsto_subseq_of_bounded'\n    not yet: ''\n    a link: 'https://en.wikipedia.org/wiki/X'\n"


@pytest.fixture
def built(tmp_path, monkeypatch):
    src, docs, db = tmp_path / "pw.json", tmp_path / "docs", tmp_path / "names.sqlite"
    docs.mkdir()
    src.write_text(json.dumps(DATA))
    (docs / "1000.yaml").write_text(YAML_1000)
    (docs / "100.yaml").write_text(YAML_100)
    (docs / "undergrad.yaml").write_text(YAML_UG)
    counts = names.build(src, docs, db, log=lambda *_: None)
    monkeypatch.setattr(names, "DB", db)
    return counts


def test_names_meet_their_entries_whatever_the_accents_dashes_and_articles(built):
    assert built["theorem"] == 3 and built["definition"] == 1                  # the umbrella page has no statement of its own
    for asked in ("Mean Value Theorem", "the mean value theorem", "MEAN-VALUE THEOREM"):
        assert [e["id"] for e in names.find(asked)] == ["pw:1270"], asked
    assert names.find("Gal's theorem on GCD sums")[0]["id"] == "pw:7" and names.find("Bolzano–Weierstrass theorem")[0]["id"] == "pw:1165"
    assert names.find("Sum-free set")[0]["kind"] == "definition"              # "Definition:" is ProofWiki's namespace, not part of the name
    assert names.find("Fundamental Theorem of Everything") == []
    assert names.search("every bounded sequence has a convergent subsequence", k=2)[0]["id"] == "pw:1165"      # by its words, not its name
    assert names.search("mean value", k=3)[0]["id"] == "pw:1270"                                              # the title outweighs the text


def test_mathlibs_own_name_maps_travel_with_the_entries(built):
    assert names.mathlib("mean value theorem") == ["exists_deriv_eq_slope", "exists_ratio_deriv_eq_ratio_slope"]     # padded keys, a comment, two files
    assert names.mathlib("Bolzano-Weierstrass Theorem") == ["tendsto_subseq_of_bounded"]
    assert names.mathlib("Pythagorean theorem") == ["EuclideanGeometry.pythagoras"] and names.find("Pythagorean theorem")[0]["text"] == ""   # a name without a statement
    assert names.mathlib("Unformalised theorem") == [] and names.mathlib("not yet") == [] and names.mathlib("a link") == []


def test_an_entry_is_a_local_copy_a_passage_is_verified_against(built, tmp_path, monkeypatch):
    monkeypatch.setattr(index, "INDEX", tmp_path / "papers")
    doc = index.load("pw:1270")
    assert doc["kind"] == "reference" and doc["authors"] == "ProofWiki" and doc["url"] == "https://proofwiki.org/wiki/Mean_Value_Theorem" and "CC BY-SA" in doc["licence"]
    text = doc["pages"][0]["text"]
    assert "[[" not in text and "real function which is continuous" in text and text.endswith("{b - a}$")       # links reduced to their words
    assert index.verify_passage("pw:1270", {"page": 1, "paragraph": 0}, text.splitlines()[-1])["charEnd"] == len(text)
    assert index.verify_passage("pw:1270", {"page": 1, "paragraph": 0}, "f is continuous, hence differentiable somewhere") is None
    assert index.load("pw:99999") is None and index.load("pw:8") is None and index.shelf("pw:1270") == {"by": "reference"}
    assert index.available() == [] and index.search("mean value theorem") == []        # the papers' shelf and their BM25 know nothing of it


async def test_a_literature_tap_finds_a_named_theorem_and_no_model_words_stand_under_the_mark(built, tmp_path, monkeypatch):
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    monkeypatch.setattr(index, "INDEX", tmp_path / "papers")

    class Bus:
        board, page, events = "t", "1", []

        async def state(self):
            return {"settings": {}, "lookupCount": 0, "claims": []}

        async def append(self, ev):
            self.events.append(ev)
            return ev
    quote = index.load("pw:1165")["pages"][0]["text"]
    ledger = Ledger()
    picks = FakeLLM([{"tag": "librarian", "match": "pw:1165", "reply": json.dumps({"paragraph": 0, "quote": quote, "polarity": "states", "restated": "a model's words"})}], ledger)
    agrees = FakeLLM([{"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "states", "why": "the same"})}], ledger)
    claim = {"id": "c1", "short": "bw", "kind": "claim", "prose": "Every bounded sequence of real numbers has a convergent subsequence.", "symbols": {}}
    bus = Bus()
    summary = await librarian.literature(bus, picks, claim, request_id="rq", online=None, second=agrees)
    ci = bus.events[0]
    assert summary["searched"][0]["where"] == "names" and summary["found"] == [ci["id"]] and len(summary["searched"]) == 1       # found: the shelf was not asked
    assert ci["paperId"] == "pw:1165" and ci["sourceKind"] == "reference" and ci["verified"] and "restated" not in ci and "restatedSense" not in ci
    assert literature_row_due(ci) and len(agrees.calls) == 1                                                    # one reading: how it bears on the claim
    row = {"id": "c-lit", "prose": quote, "kind": "claim", "proposedBy": "librarian"}
    copy = {**ci, "id": "x", "claimId": "c-lit", "requestId": None, "typeset": False}
    assert mark_of(row, {"citation": [copy]}).small_print == "from the literature · ProofWiki · Bolzano-Weierstrass Theorem"


async def test_a_statement_in_symbols_is_found_under_the_name_the_librarian_gives_it(built, tmp_path, monkeypatch):
    """The claim's words ("continuous", "differentiable", "point") match many unrelated pages. The model names,
    code looks the name up, and the entry is quoted and verified like any passage; outside, the name is the query."""
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    monkeypatch.setattr(index, "INDEX", tmp_path / "papers")
    symbols = {"id": "c1", "short": "mvt", "kind": "claim", "symbols": {}, "prose": "$g'(c) = (g(q) - g(p))/(q - p)$"}
    assert not [c for c in librarian._named_candidates([], symbols["prose"]) if c["paperId"] == "pw:1270"]          # its words do not find it
    assert librarian._named_candidates(["Mean Value Theorem", "Lagrange's theorem"], symbols["prose"])[0]["paperId"] == "pw:1270"
    ledger = Ledger()
    llm = FakeLLM([{"match": "librarian.names", "reply": json.dumps({"names": ["Mean Value Theorem", 7, "  "]})}], ledger)
    assert await librarian._names_for(llm, symbols, log=lambda *_: None) == ["Mean Value Theorem"]
    assert await librarian._names_for(FakeLLM([], ledger, fallback="no idea"), symbols, log=lambda *_: None) == []
