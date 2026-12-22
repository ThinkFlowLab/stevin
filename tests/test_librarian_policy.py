"""The consent to literature search, the Librarian's choke point, and the library's two shelves (fast; nothing leaves)."""

import json
import os
import time

import pytest

from agents import librarian
from corpus import fetch, index
from server.marks import mark_of
from server.store import PageStore, validate

B = {"board": "t", "page": "1", "author": "a", "t0": 1}


class Bus:
    board, page = "t", "1"

    def __init__(self, settings=None, lookups=0):
        self.settings, self.lookups, self.events = settings or {}, lookups, []

    async def state(self):
        return {"settings": self.settings, "lookupCount": self.lookups, "claims": []}

    async def append(self, ev):
        self.events.append(ev)
        return ev


class NoEgress:
    def search(self, *a):
        raise AssertionError("a query left this machine")


def online(**kw):
    return librarian.Online(egress=NoEgress(), sandbox_url="http://127.0.0.1:9", **kw)


def no_literature(tmp_path, monkeypatch):
    p = tmp_path / "consent-none.toml"
    p.write_text("[consent]\nliterature = false\n")
    monkeypatch.setenv("CONSENT_FILE", str(p))


@pytest.mark.parametrize("consented, asked, allowed", [(True, True, True), (True, False, False), (False, True, False), (False, False, False)])
async def test_consent_and_a_tap_decide_who_may_ask_outside(consented, asked, allowed, tmp_path, monkeypatch):
    if not consented:
        no_literature(tmp_path, monkeypatch)
    ok, why = await librarian.may_look_outside(Bus(), online(), asked)
    assert ok is allowed, why
    if not asked:
        assert "only on a tap" in why
    elif not consented:
        assert "Literature search" in why and "Settings (the gear)" in why


async def test_a_refused_lookup_asks_nobody_and_a_page_has_a_cap(tmp_path, monkeypatch):
    assert await librarian.lookup(Bus(), "c1", "Gál GCD sums", online(), asked=False) == []
    ok, why = await librarian.may_look_outside(Bus(lookups=30), online(max_per_page=30), True)
    assert not ok and "30 lookups" in why
    ok, _ = await librarian.may_look_outside(Bus(), None, True)
    assert not ok
    no_literature(tmp_path, monkeypatch)
    assert await librarian.lookup(Bus(), "c1", "Gál GCD sums", online(), asked=True) == []


def test_the_withdrawn_lookups_setting_is_refused_and_an_old_one_changes_nothing(tmp_path):
    from server.migrate import header
    assert "setting" in validate({**B, "type": "setting", "id": "st1", "key": "lookups", "value": "auto"})
    assert "setting" in validate({**B, "type": "setting", "id": "st1", "key": "theme", "value": "dark"})
    import json as _json
    log = tmp_path / "t" / "1.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(_json.dumps(header()) + "\n"
                   + _json.dumps({**B, "type": "setting", "id": "st1", "key": "lookups", "value": "local", "seq": 1, "ts": 1}) + "\n")
    st = PageStore(tmp_path, "t", "1")                                 # a page from before the setting's change
    st.append({**B, "type": "lookup", "id": "l1", "claimId": "c", "service": "zbmath", "query": "x y", "hits": []})
    assert st.state()["settings"] == {} and st.state()["lookupCount"] == 1


def test_a_passage_answers_a_question_and_says_which_shelf_it_came_from():
    q = {"id": "cq", "prose": "can one get n/3 + c·n?", "kind": "question"}
    cite = {"type": "citation", "claimId": "cq", "id": "ci", "verified": True, "polarity": "negates", "authors": "Eberhard, Green, Manners", "year": 2014}
    m = mark_of(q, {"citation": [cite]})
    assert m.marks == ["known"] and m.small_print == "the answer is no · Eberhard, Green, Manners 2014"
    assert mark_of(q, {"citation": [{**cite, "polarity": "states"}]}).small_print == "answered · Eberhard, Green, Manners 2014"
    assert mark_of({"id": "cq", "prose": "x", "kind": "claim"}, {"citation": [cite]}).small_print == "false · Eberhard, Green, Manners 2014"
    fetched = {**cite, "polarity": "states", "shelf": {"by": "librarian", "at": "2026-09-17 12:00"}}
    assert mark_of(q, {"citation": [fetched]}).small_print.endswith("2014 · fetched by the Librarian")


def paper(d, pid, added=None, age_days=0):
    d.mkdir(exist_ok=True)
    p = d / f"{pid}.json"
    p.write_text(json.dumps({"id": pid, "title": pid, "authors": "X", "year": 2000, "pages": [], **({"added": added} if added else {})}))
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))


def test_two_shelves_keep_remove_and_prune(tmp_path, monkeypatch):
    idx, papers, pages = tmp_path / "index", tmp_path / "papers", tmp_path / "pages"
    for mod in (index, fetch):
        monkeypatch.setattr(mod, "INDEX", idx)
    monkeypatch.setattr(fetch, "PAPERS", papers)
    papers.mkdir()
    paper(idx, "old-style")                                             # from before the shelves: the mathematician's
    paper(idx, "mine", {"by": "user"})
    lib = {"by": "librarian", "at": "2026-08-01 10:00", "query": "Gál GCD", "version": "v3"}
    paper(idx, "fresh", lib, age_days=2)
    paper(idx, "stale", lib, age_days=40)
    paper(idx, "stale-but-cited", lib, age_days=40)
    paper(idx, "stale-but-kept", lib, age_days=40)
    assert index.shelf("old-style") == {"by": "user"} and index.shelf("fresh")["by"] == "librarian" and index.shelf("fresh")["query"] == "Gál GCD"
    kept = json.loads((idx / "stale-but-kept.json").read_text())         # kept before keeping was retired
    (idx / "stale-but-kept.json").write_text(json.dumps({**kept, "added": {**kept["added"], "by": "user", "keptAt": "2026-09-20 10:00"}}))
    assert index.shelf("stale-but-kept")["by"] == "user"
    os.utime(idx / "stale-but-kept.json", (1, 1))
    (pages / "b").mkdir(parents=True)
    (pages / "b" / "1.jsonl").write_text(json.dumps({"type": "citation", "paperId": "stale-but-cited", "verified": True}) + "\n"
                                         + json.dumps({"type": "citation", "paperId": "stale", "verified": False}) + "\n")
    monkeypatch.setattr(fetch, "cited_ids", lambda root=None, real=fetch.cited_ids: real(pages))
    assert fetch.cited_ids() == {"stale-but-cited"}
    assert fetch.prune(days=30, log=lambda *_: None) == ["stale"]      # not the fresh one, not the cited one, not the kept one, never the mathematician's
    assert sorted(index.available()) == ["fresh", "mine", "old-style", "stale-but-cited", "stale-but-kept"]
    assert fetch.remove("fresh") and not fetch.remove("fresh")


async def test_a_passage_both_readers_take_the_same_way_is_known_and_a_disputed_one_is_only_found(tmp_path, monkeypatch):
    """A sentence about n/3 + c log log n must not be read as answering a question about n/3 + c n."""
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    monkeypatch.setattr(index, "INDEX", tmp_path)
    near = "We show that any set A of n integers contains a sum-free subset of size at least n/3 + c log log n for a constant c."
    right = "For every ε > 0 there is a set A of n integers such that every subset of size at least (1/3 + ε) n contains x + y = z; a linear gain is impossible."
    (tmp_path / "p.json").write_text(json.dumps({"id": "p", "title": "T", "authors": "EGM", "year": 2014, "pages": [{"page": 1, "text": near + "\n\n" + right, "paragraphs": [
        {"i": 0, "start": 0, "end": len(near), "text": near}, {"i": 1, "start": len(near) + 2, "end": len(near) + 2 + len(right), "text": right}]}]}))
    q = {"id": "cq", "short": "linear-gain", "kind": "question", "prose": "Can one always get a sum-free subset of size n/3 + c n for some constant c > 0?", "symbols": {}}
    ledger = Ledger()
    first = FakeLLM([{"tag": "librarian", "match": "", "once": True, "reply": json.dumps({"paragraph": 0, "quote": near, "polarity": "states"})},
                     {"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": 0, "quote": right, "polarity": "negates"})}], ledger)
    second = FakeLLM([{"tag": "verifier.sense", "match": "log log n", "reply": json.dumps({"sense": "neither", "why": "c log log n is not c n"})},
                      {"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "negates", "why": "it says a linear gain is impossible"})}], ledger)
    bus = Bus()
    ev = await librarian.cite(bus, first, q, online=None, second=second)
    assert ev["polarity"] == "negates" and ev["sense"]["agreed"] and ev["passage"] == right and len(bus.events) == 1      # the disputed one was set aside
    assert mark_of(q, {"citation": [{**ev, "verified": True}]}).small_print == "the answer is no · EGM 2014"
    # when nothing better is found, the disputed passage goes on the record as found, and gives no mark
    (tmp_path / "p.json").write_text(json.dumps({"id": "p", "title": "T", "authors": "EGM", "year": 2014, "pages": [{"page": 1, "text": near, "paragraphs": [
        {"i": 0, "start": 0, "end": len(near), "text": near}]}]}))
    only = FakeLLM([{"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": 0, "quote": near, "polarity": "states"})}], ledger)
    never = FakeLLM([{"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "neither", "why": "another growth rate"})}], ledger)
    bus = Bus()
    ev = await librarian.cite(bus, only, q, online=None, second=never)
    assert ev["sense"] == {"first": "states", "second": "neither", "agreed": False, "why": "another growth rate"}
    m = mark_of(q, {"citation": [{**ev, "verified": True}]})
    assert m.marks == ["open"] and m.small_print == "a passage was found, but the Critic reads its sense differently"


async def test_a_literature_tap_always_ends_in_its_summary_and_a_tap_is_asked(tmp_path, monkeypatch):
    """Every path ends in a `literature` event carrying the tap's id: found, nothing found, and a search that broke."""
    from agents.driver import request_done
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    monkeypatch.setattr(index, "INDEX", tmp_path)
    text = "Every set of n nonzero integers contains a sum-free subset of size greater than n/3, by an averaging argument over dilates."
    (tmp_path / "p.json").write_text(json.dumps({"id": "p", "title": "T", "authors": "AK", "year": 1990, "pages": [{"page": 1, "text": text, "paragraphs": [
        {"i": 0, "start": 0, "end": len(text), "text": text}]}]}))
    claim = {"id": "c1", "short": "third", "kind": "claim", "prose": "Every set of n nonzero integers has a sum-free subset of size more than n/3.", "symbols": {}}
    ledger = Ledger()
    picks = FakeLLM([{"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": 0, "quote": text, "polarity": "states"})}], ledger)
    agrees = FakeLLM([{"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "states", "why": "the same statement"})}], ledger)
    bus = Bus()
    summary = await librarian.literature(bus, picks, claim, request_id="rq-1", online=None, second=agrees)
    cite, last = bus.events[0], bus.events[-1]
    assert [e["type"] for e in bus.events] == ["citation", "literature"] and last is summary and validate({**B, **last}) is None
    assert cite["requestId"] == "rq-1" and last["requestId"] == "rq-1" and last["found"] == [cite["id"]]
    assert last["searched"] == [{"where": "shelf", "query": last["searched"][0]["query"], "hits": 1}] and last["note"] is None
    assert request_done({"id": "rq-1", "verb": "literature"}, {"literature": [last]}) and not request_done({"id": "rq-2", "verb": "literature"}, {"literature": [last]})

    nothing = FakeLLM([{"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": None})}], ledger)
    bus = Bus()
    summary = await librarian.literature(bus, nothing, claim, request_id="rq-2", online=None, second=agrees)
    assert [e["type"] for e in bus.events] == ["literature"] and summary["found"] == [] and validate({**B, **summary}) is None

    class Broken:
        async def chat(self, *a, **kw):
            raise RuntimeError("the model is gone")
    bus = Bus()                                     # a failure ends in the summary too, saying why
    await librarian.literature(bus, Broken(), claim, request_id="rq-3", online=None, second=agrees)
    assert [e["type"] for e in bus.events] == ["literature"] and "the model is gone" in bus.events[0]["note"] and validate({**B, **bus.events[0]}) is None

    # a tap is asked: with consent the lookup goes out (here it meets the egress that refuses, which proves it was tried)
    bus = Bus()
    summary = await librarian.literature(bus, nothing, claim, request_id="rq-4", online=online(), second=agrees)
    assert "a query left this machine" in summary["note"]
    no_literature(tmp_path, monkeypatch)
    bus = Bus()
    summary = await librarian.literature(bus, nothing, claim, request_id="rq-5", online=online(), second=agrees)
    assert summary["note"] is None and summary["found"] == []


def test_the_literature_event_is_validated():
    ok = {**B, "type": "literature", "id": "lt-1", "claimId": "c1", "requestId": "rq-1", "found": [], "note": None,
          "searched": [{"where": "names", "query": "mean value theorem", "hits": 3}]}
    assert validate(ok) is None and validate({**B, "type": "request", "id": "rq", "claimId": "c1", "verb": "literature"}) is None
    assert "requestId" in validate({**ok, "requestId": None})
    assert "where" in validate({**ok, "searched": [{"where": "the web", "query": "x", "hits": 1}]})
    assert "found" in validate({**ok, "found": "ci-1"})
    assert "mark" in validate({**ok, "searched": [{"where": "names", "query": "x", "hits": 1, "marks": ["known"]}]})


async def test_the_restatement_travels_with_the_citation_and_is_read_a_second_time(tmp_path, monkeypatch):
    """The row the server will write states the passage in the Librarian's typesetting; the Critic must accept it as faithful."""
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    from server.marks import literature_row_due
    monkeypatch.setattr(index, "INDEX", tmp_path)
    text = "Theorem 1.1. Every set of n nonzero integers contains a sum-free subset of size greater than n/3."
    (tmp_path / "p.json").write_text(json.dumps({"id": "p", "title": "T", "authors": "AK", "year": 1990, "pages": [{"page": 1, "text": text, "paragraphs": [
        {"i": 0, "start": 0, "end": len(text), "text": text}]}]}))
    claim = {"id": "c1", "short": "third", "kind": "claim", "prose": "A sum-free third exists.", "symbols": {}}
    ledger = Ledger()
    good = "Every set of $n$ nonzero integers contains a sum-free subset of size greater than $n/3$."
    picks = FakeLLM([{"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": 0, "quote": text, "polarity": "states", "restated": good})}], ledger)
    for second_says, due in (("states", True), ("neither", False)):
        second = FakeLLM([{"tag": "verifier.sense", "match": "faithful restatement", "reply": json.dumps({"sense": second_says, "why": "w"})},
                          {"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "states", "why": "the claim"})}], ledger)
        bus = Bus()
        await librarian.literature(bus, picks, claim, request_id="rq", online=None, second=second)
        ci = bus.events[0]
        assert ci["restated"] == good and ci["restatedSense"] == {"second": second_says, "agreed": due, "why": "w"} and ci["sense"]["agreed"]
        assert literature_row_due({**ci, "verified": True}) is due and validate({**B, **ci}) is None
        assert [c["tag"] for c in second.calls] == ["verifier.sense", "verifier.sense"]
    assert not literature_row_due({**ci, "verified": True, "requestId": None}) and not literature_row_due({**ci, "verified": False})
    # the Genius's and the old unasked path carry no requestId: no restatement reading is spent on them
    bus = Bus()
    await librarian.cite(bus, picks, claim, online=None, second=second)
    assert "restatedSense" not in bus.events[0]


async def test_a_review_from_the_zbmath_mirror_becomes_a_local_document_a_passage_is_verified_against(tmp_path, monkeypatch):
    """The full text may be behind a publisher's wall; zbMATH's review is on a machine the author controls, is copied
    to this machine, and a passage from it is verbatim like any other. No outside lookup is made for it."""
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    from server.marks import cite_label, literature_row_due
    monkeypatch.setattr(index, "INDEX", tmp_path)
    monkeypatch.setattr(fetch, "INDEX", tmp_path)
    review = "The authors show that every set of \\(n\\) nonzero integers contains a sum-free subset of size greater than \\(n/3\\)."
    asked = []

    async def mirror(**kw):
        asked.append(kw)
        assert kw.get("reviewed") is True
        return {"licence": "zbMATH Open, CC BY-SA 4.0", "hits": [
            {"zbl": "0718.11006", "de": 4183487, "title": "Sum-free subsets", "authors": ["Alon, Noga", "Kleitman, Daniel J"], "year": 1990, "source": "A tribute to Paul Erdős",
             "doi": None, "arxiv": None, "url": "https://zbmath.org/4183487", "review": {"text": review, "aspect": "review", "reviewer": "Volkmann, Bodo"}},
            {"zbl": "0000.00000", "title": "Unlicensed", "authors": [], "year": 1991, "review": None}]}
    monkeypatch.setattr(librarian.services, "zbmath", mirror)
    claim = {"id": "c1", "short": "third", "kind": "claim", "prose": "Every set of n nonzero integers has a sum-free subset of size more than n/3.", "symbols": {}}
    ledger = Ledger()
    picks = FakeLLM([{"tag": "librarian", "match": "zbl-0718.11006", "reply": json.dumps({"paragraph": 0, "quote": review[17:], "polarity": "states",
                                                                                          "restated": "Every set of $n$ nonzero integers contains a sum-free subset of size greater than $n/3$."})}], ledger)
    agrees = FakeLLM([{"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "states", "why": "same"})}], ledger)
    no_literature(tmp_path, monkeypatch)                              # nothing outside is consented: the mirror is not outside
    bus = Bus()
    summary = await librarian.literature(bus, picks, claim, request_id="rq", online=online(), second=agrees)
    ci = bus.events[0]
    assert [s["where"] for s in summary["searched"]] == ["shelf", "zbmath"] and summary["found"] == [ci["id"]] and not [e for e in bus.events if e["type"] == "lookup"]
    assert ci["paperId"] == "zbl-0718.11006" and ci["verified"] and ci["authors"] == "Alon, Kleitman" and ci["year"] == 1990 and ci["restatedSense"]["agreed"]
    doc = index.load("zbl-0718.11006")
    assert doc["kind"] == "review" and doc["reviewer"] == "Volkmann, Bodo" and "CC BY-SA" in doc["licence"] and index.shelf("zbl-0718.11006")["by"] == "librarian"
    assert not (tmp_path / "zbl-0000.00000.json").exists()                                    # no review text, no document
    assert literature_row_due({**ci, "sourceKind": "review"}) and cite_label({**ci, "sourceKind": "review"}) == "zbMATH review of Alon, Kleitman 1990"
    assert librarian.source_query("Alon and Kleitman 1990, Sum-free subsets") == {"au": "Alon Kleitman", "py": "1990"}
    assert librarian.source_query("the Mean Value Theorem") == {"au": "Mean Value", "py": ""}
