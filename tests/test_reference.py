"""A remembered reference checked part by part (R-150): the comparison is code, the zbMATH mirror is
always asked first and costs no lookup, outside services loosen the same way and count, a record found is a state of
its own that never gives `known`, and the fold computes the comparison again from the record (fast; nothing leaves)."""

import pytest

from agents import librarian
from agents.schemas import parse_genius
from corpus import reference
from corpus.reference import clean, compare, differs, same_work, venue_agrees
from server.store import validate
from tests.test_store import B, question_page, reply

ZHANG = {"authors": ["Y. Zhang"], "title": "Bounded gaps between primes", "venue": "Ann. of Math.", "volume": "179", "pages": "1121–1174", "year": 2014}
ZHANG_ZB = {"zbl": "1290.11128", "title": "Bounded gaps between primes", "authors": ["Zhang, Yitang.1"], "year": 2014,
            "source": "Annals of Mathematics Second Series", "doi": "10.4007/annals.2014.179.3.7", "arxiv": None, "url": "https://zbmath.org/6302171"}
ZHANG_REC = {"service": "zbmath", "id": "Zbl 1290.11128", "url": ZHANG_ZB["url"], "title": ZHANG_ZB["title"], "authors": ZHANG_ZB["authors"],
             "year": 2014, "venue": ZHANG_ZB["source"], "doi": ZHANG_ZB["doi"], "arxiv": None}


@pytest.mark.parametrize("given, record, ok", [
    ("Ann. of Math.", "Annals of Mathematics Second Series", True),
    ("Invent. Math.", "Inventiones Mathematicae", True),
    ("Proc. London Math. Soc.", "Proceedings of the London Mathematical Society Second Series", True),
    ("Res. Math. Sci.", "Research in the Mathematical Sciences", True),
    ("J. Reine Angew. Math.", "Journal für die reine und angewandte Mathematik", True),
    ("Acta Math.", "Annals of Mathematics", False),
    ("Duke Math. J.", "Inventiones Mathematicae", False),
])
def test_an_abbreviated_journal_agrees_with_its_full_name(given, record, ok):
    assert venue_agrees(given, record) is ok


def test_each_part_is_compared_and_a_wrong_one_is_named():
    rec = {**ZHANG_REC, "volume": "179", "pages": "1121-1174"}
    assert {k: e["status"] for k, e in compare(ZHANG, rec).items()} == {k: "agrees" for k in ("authors", "title", "venue", "volume", "pages", "year")}
    wrong = compare({**ZHANG, "year": 2013, "pages": "1-50"}, rec)
    assert differs(wrong) == ["pages", "year"] and wrong["year"] == {"given": 2013, "record": 2014, "status": "differs"}
    # the mirror has no volume and no pages: they are not in the record, which is no disagreement
    assert {k: e["status"] for k, e in compare(ZHANG, ZHANG_REC).items() if k in ("volume", "pages")} == {"volume": "not in the record", "pages": "not in the record"}
    # a part the step does not give is not compared
    assert set(compare({"title": ZHANG["title"]}, rec)) == {"title"}


def test_which_record_names_the_work_is_decided_by_code():
    assert same_work(ZHANG, ZHANG_REC)
    assert not same_work(ZHANG, {**ZHANG_REC, "title": "Negative moments of the gaps between consecutive primes"})
    assert not same_work(ZHANG, {**ZHANG_REC, "authors": ["Maynard, James"]})
    # a remembered subtitle-less title is the record's without its subtitle
    hl = clean({"authors": ["G. H. Hardy", "J. E. Littlewood"], "title": "Some problems of Partitio numerorum III", "year": 1923})
    assert same_work(hl, {"title": "Some problems of ''Partitio numerorum''. III: On the expression of a number as a sum of primes.",
                          "authors": ["Hardy, Godfrey Harold", "Littlewood, John Edensor"], "year": 1923})
    # without a title an author and a year name many works: Landau wrote three in 1912; the venue must agree too
    landau = clean({"authors": ["E. Landau"], "year": 1912, "doi": "10.1007/BF01456808"})
    assert not same_work(landau, {"title": "Über einige neuere Grenzwertsätze.", "authors": ["Landau, Edmund"], "year": 1912})


def test_the_genius_gives_a_reference_as_parts_and_only_remembered_steps_keep_them():
    text = ('{"restated": "q", "outcome": "answered", "short": "s", "steps": ['
            '{"label": "remembered", "text": "Zhang bounded the gaps.", "source": "Zhang 2014", "ref": {"authors": "Y. Zhang", "title": "Bounded gaps between primes", '
            '"venue": "Ann. of Math.", "volume": 179, "year": "2014", "colour": "red"}},'
            '{"label": "derived", "text": "So the gaps are bounded.", "ref": {"title": "x"}},'
            '{"label": "remembered", "text": "Brun.", "source": "Brun 1919", "ref": {"authors": ["V. Brun"], "year": 1919}}], "further": []}')
    steps = parse_genius(text)["steps"]
    assert steps[0]["ref"] == {"authors": ["Y. Zhang"], "title": "Bounded gaps between primes", "venue": "Ann. of Math.", "volume": "179", "year": 2014}
    assert "ref" not in steps[1]                  # a derived step cites nothing
    assert "ref" not in steps[2]                  # neither a title nor an identifier: nothing to look for


class Bus:
    board, page = "t", "1"

    def __init__(self, lookups=0):
        self.lookups, self.events = lookups, []

    async def state(self):
        return {"settings": {}, "lookupCount": self.lookups, "claims": []}

    async def append(self, ev):
        self.events.append(ev)
        return ev


def mirror_of(records, calls):
    """A zbMATH mirror that answers when every word asked for occurs, as the real one does."""
    async def zbmath(*, au="", ti="", any_="", py="", n=8, reviewed=False, cfg=None):
        calls.append({k: v for k, v in (("au", au), ("ti", ti), ("py", py)) if v})
        def hit(r):
            authors, title = " ".join(r["authors"]).lower(), r["title"].lower()
            return (all(w.lower() in authors for w in au.split()) and all(w.lower() in title for w in ti.split())
                    and (not py or str(r["year"]) == py))
        return {"hits": [r for r in records if hit(r)][:n]}
    return zbmath


class Egress:
    """The gateway as the Librarian sees it: canned bodies by (service, what, query)."""
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def search(self, service, q, n=5):
        self.asked.append((service, "search", q))
        return {"status": 200, "body": self.answers.get((service, "search"), b"{}"), "url": f"https://{service}/?q={q}"}

    def paper(self, service, ident, what="pdf"):
        self.asked.append((service, what, ident))
        return {"status": 200, "body": self.answers.get((service, what), b"{}"), "url": f"https://{service}/{ident}"}


def crossref_work(**kw):
    import json
    item = {"DOI": "10.4007/annals.2014.179.3.7", "title": ["Bounded gaps between primes"], "author": [{"given": "Yitang", "family": "Zhang"}],
            "issued": {"date-parts": [[2014]]}, "container-title": ["Annals of Mathematics"], "short-container-title": ["Ann. Math."],
            "volume": "179", "page": "1121-1174", "type": "journal-article", **kw}
    return json.dumps({"message": item}).encode()


async def test_the_mirror_is_asked_first_and_loosens_a_wrong_year(monkeypatch):
    calls = []
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([ZHANG_ZB], calls))
    bus = Bus()
    ev = await librarian.check_reference(bus, "c1", clean({**ZHANG, "year": 2013}), online=None, log=lambda *_: None)
    assert calls[0] == {"au": "zhang", "ti": "bounded gaps between primes", "py": "2013"} and calls[1] == {"au": "zhang", "ti": "bounded gaps between primes"}
    assert ev["exists"] and ev["record"]["id"] == "Zbl 1290.11128" and differs(ev["elements"]) == ["year"]
    assert bus.events == []                      # the mirror is a machine the author controls: no lookup, nothing on the page
    assert validate({**B, **ev, "replyId": "rp1", "step": 2}) is None


async def test_outside_comes_after_the_mirror_counts_and_completes_volume_and_pages(monkeypatch):
    calls = []
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([ZHANG_ZB], calls))
    eg = Egress({("crossref", "work"): crossref_work()})
    online = librarian.Online(egress=eg, sandbox_url="http://127.0.0.1:9")
    bus = Bus()
    ev = await librarian.check_reference(bus, "c1", clean(ZHANG), online=online, asked=True, reply_id="rp1", log=lambda *_: None)
    assert eg.asked == [("crossref", "work", ZHANG_ZB["doi"])]           # found in the mirror: only the volume and pages are asked
    assert ev["record"]["volume"] == "179" and ev["record"]["pages"] == "1121-1174" and ev["record"]["completedBy"].startswith("Crossref")
    assert {e["status"] for e in ev["elements"].values()} == {"agrees"}
    assert [e["type"] for e in bus.events] == ["lookup"] and bus.events[0]["purpose"] == "reference" and online.used["c1"] == 1


async def test_what_the_mirror_lacks_is_asked_outside_and_a_hit_that_is_not_the_work_is_passed_over(monkeypatch):
    """arXiv's third hit is the paper; the first two, which are not the work, are passed over."""
    import json
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([], []))
    items = [{"DOI": "10.1/a", "title": ["Negative moments of the gaps between consecutive primes"], "author": [{"family": "Wolf"}], "issued": {"date-parts": [[2018]]}},
             {"DOI": "10.1/b", "title": ["Digits of primes"], "author": [{"family": "Maynard"}], "issued": {"date-parts": [[2019]]}},
             {"DOI": "10.4007/annals.2015.181.1.7", "title": ["Small gaps between primes"], "author": [{"given": "James", "family": "Maynard"}],
              "issued": {"date-parts": [[2015]]}, "container-title": ["Annals of Mathematics"], "volume": "181", "page": "383-413"}]
    eg = Egress({("crossref", "search"): json.dumps({"message": {"items": items}}).encode()})
    online = librarian.Online(egress=eg, sandbox_url="http://127.0.0.1:9")
    given = clean({"authors": ["J. Maynard"], "title": "Small gaps between primes", "venue": "Ann. of Math.", "volume": "181", "pages": "383–413", "year": 2015})
    ev = await librarian.check_reference(Bus(), "c1", given, online=online, asked=True, log=lambda *_: None)
    assert ev["record"]["doi"] == "10.4007/annals.2015.181.1.7" and not differs(ev["elements"])
    assert eg.asked[0][0] == "crossref" and len(eg.asked) == 1


async def test_without_consent_or_a_tap_nothing_leaves_and_the_page_says_why(monkeypatch, tmp_path):
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([], []))
    eg = Egress({})
    ev = await librarian.check_reference(Bus(), "c1", clean(ZHANG), online=librarian.Online(egress=eg, sandbox_url=""), asked=False, log=lambda *_: None)
    assert eg.asked == [] and not ev["exists"] and "only on a tap" in ev["note"]
    online = librarian.Online(egress=eg, sandbox_url="", max_lookups=0)
    ev = await librarian.check_reference(Bus(), "c1", clean(ZHANG), online=online, asked=True, log=lambda *_: None)
    assert eg.asked == [] and "0 lookups" in ev["note"]


def ref_event(**kw):
    ev = {**B, "type": "reference", "id": "rf1", "claimId": "cq", "replyId": "rp1", "step": 2, "author": "librarian",
          "given": {**ZHANG, "year": 2013}, "record": {**ZHANG_REC, "volume": "179", "pages": "1121-1174"}, "exists": True, "elements": {}, "queries": [{}, {}]}
    return {**ev, **kw}


def test_a_record_found_is_its_own_state_on_the_step_and_in_the_small_print(tmp_path):
    st = question_page(tmp_path)
    st.append(reply())
    st.append(ref_event())
    c = st.state()["claims"][0]
    step = c["record"]["replies"]["answer"]["steps"][1]
    assert step["reference"]["exists"] and step["reference"]["label"] == "zbMATH Zbl 1290.11128"
    assert step["reference"]["differs"] == [{"part": "year", "given": 2013, "record": 2014}]
    assert "Librarian: 1 reference found, passage not checked (1 with parts that differ)" in c["smallPrint"]
    assert "not found in" not in c["smallPrint"]


def test_the_fold_compares_again_and_does_not_take_the_events_word(tmp_path):
    st = question_page(tmp_path)
    st.append(reply())
    st.append(ref_event(record={**ZHANG_REC, "title": "Digits of primes", "authors": ["Maynard, James"]}, elements={"title": {"status": "agrees"}}))
    c = st.state()["claims"][0]
    assert c["record"]["replies"]["answer"]["steps"][1]["reference"]["exists"] is False
    assert "remembered steps not found in the index of named theorems, the papers here or the zbMATH mirror (2 queries)" in c["smallPrint"]


def test_a_reference_that_exists_never_makes_an_adopted_step_known(tmp_path):
    st = question_page(tmp_path)
    st.append(reply())
    st.append(ref_event(given=ZHANG))
    st.append({**B, "type": "claim", "id": "c-rp1-s2", "strokeIds": ["s1"], "prose": "Gál", "short": "s2", "kind": "claim",
               "proposedBy": "genius", "replyId": "rp1", "item": "s2"})
    adopted = st.state()["claims"][1]
    assert adopted["marks"] == ["open"]


def test_the_critic_is_told_the_publication_exists_and_that_its_words_were_not_seen():
    from agents.critic import written
    ans = {"restated": "q", "outcome": "answered", "short": "s", "steps": [{"kind": "claim", "label": "remembered", "text": "Zhang bounded the gaps.", "source": "Zhang 2014"}]}
    rec = {**ZHANG_REC, "volume": "179", "pages": "1121-1174"}
    text = written(ans, {1: {"reference": {"given": {**ZHANG, "year": 2013}, "record": rec, "elements": compare({**ZHANG, "year": 2013}, rec)}}})
    assert "the reference exists (zbMATH Zbl 1290.11128)" in text and "year: remembered 2013, the record 2014" in text
    assert "no passage of it was read" in text


def test_a_reference_event_without_its_parts_is_refused():
    assert "reference needs" in validate({**B, "type": "reference", "id": "rf", "claimId": "cq", "given": ZHANG})
    assert reference.folded({"given": ZHANG, "record": None})["exists"] is False


def test_cases_from_the_live_run_on_the_copy_of_algebra_1():
    """A remark on a paper is not the paper; a title's formulas are not its words; a series
    may follow its publisher; of a work's records the closest is meant."""
    from corpus.reference import closeness
    ss = clean({"authors": ["Andrzej Schinzel", "Wacław Sierpiński"], "title": "Sur certaines hypothèses concernant les nombres premiers", "year": 1958})
    assert not same_work(ss, {"title": "Remarks on the paper ''Sur certaines hypothéses concernant les nombres premiers''", "authors": ["Schinzel, Andrzej"], "year": 1961})
    brun = clean({"authors": ["Viggo Brun"], "title": "La série 1/5 + 1/7 + 1/11 + 1/13 + ... est convergente ou finie", "year": 1919})
    assert same_work(brun, {"title": "La série \\( \\frac 15 + \\frac 17 + \\frac {1}{11} \\) où les dénominateurs sont nombres premiers jumeaux est convergente ou finie",
                            "authors": ["Brun, Viggo"], "year": 1919})
    assert venue_agrees("American Mathematical Society Colloquium Publications", "Colloquium Publications American Mathematical Society")
    assert not venue_agrees("Ann. Sci.", "Science Annals")
    assert venue_agrees("Bulletin des Sciences Mathématiques", "Bulletin des Sciences Mathmatiques Deuxime Srie")    # the mirror lost the accents
    gauss = clean({"authors": ["Carl Friedrich Gauss"], "title": "Disquisitiones Arithmeticae", "venue": "Leipzig", "year": 1801})
    translation = {"title": "Disquisitiones arithmeticae. Transl. from the Latin", "authors": ["Gauss, Carl Friedrich"], "year": 1995, "venue": "Colección"}
    original = {"title": "Disquisitiones arithmeticae", "authors": ["Gauss, Carl Friedrich"], "year": 1801, "venue": "Leipzig"}
    assert closeness(gauss, original) > closeness(gauss, translation)


# ---- a quick answer's references: the mirror only, and the page says where it looked ----

DOCARMO_ZB = {"zbl": "0326.53001", "title": "Differential geometry of curves and surfaces", "authors": ["Do Carmo, Manfredo Perdigao"],
              "year": 1976, "source": None, "doi": "10.1/docarmo", "arxiv": None, "url": "https://zbmath.org/3511136"}
DOCARMO = {"authors": ["M. do Carmo"], "title": "Differential Geometry of Curves and Surfaces", "year": 1976}


async def test_a_quick_answers_reference_is_looked_up_in_the_mirror_and_nothing_leaves(monkeypatch):
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([DOCARMO_ZB], []))
    eg = Egress({("crossref", "work"): crossref_work()})
    online = librarian.Online(egress=eg, sandbox_url="")
    bus = Bus()
    ev = await librarian.check_reference(bus, "c1", clean(DOCARMO), online=online, asked=True, mirror_only=True, log=lambda *_: None)
    assert ev["exists"] and ev["record"]["id"] == "Zbl 0326.53001"
    assert eg.asked == [] and bus.events == []          # not even Crossref for the pages: a quick answer asks nothing outside
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([], []))
    ev = await librarian.check_reference(bus, "c1", clean(DOCARMO), online=online, asked=True, mirror_only=True, log=lambda *_: None)
    assert not ev["exists"] and eg.asked == [] and "note" not in ev and {q["where"] for q in ev["queries"]} == {"zbmath mirror"}


def test_not_found_says_where_it_was_looked_for():
    from server.marks import not_found_in
    assert not_found_in(True, []) == "not found in the index of named theorems · Try harder looks further"
    mirror = {"queries": [{"where": "zbmath mirror"}, {"where": "zbmath mirror"}]}
    assert not_found_in(True, [mirror]) == "not found in the index of named theorems or the zbMATH mirror (2 queries) · Try harder looks further"
    assert not_found_in(True, [mirror], hint=False).endswith("(2 queries)")
    outside = {"queries": [{"where": "zbmath mirror"}, {"where": "crossref"}, {"where": "arxiv"}], "note": "the Librarian asks outside only on a tap"}
    assert not_found_in(False, [outside]) == ("not found in the index of named theorems, the papers here, the zbMATH mirror, Crossref or arXiv "
                                              "(3 queries) · the Librarian asks outside only on a tap")


def test_a_quick_answers_step_says_where_it_was_not_found_and_a_found_one_says_found(tmp_path):
    st = question_page(tmp_path)
    st.append(reply(stage="quick", rounds=0, objections=[], steps=[
        {"kind": "claim", "label": "remembered", "text": "Euler found the catenoid.", "source": "Euler 1744"},
        {"kind": "claim", "label": "remembered", "text": "do Carmo proves it.", "source": "do Carmo 1976"}]))
    st.append(ref_event(step=2, given=clean(DOCARMO), record=None, exists=False, queries=[{"where": "zbmath mirror"}]))
    steps = st.state()["claims"][0]["record"]["replies"]["answer"]["steps"]
    assert steps[0]["notFound"] == "not found in the index of named theorems · Try harder looks further"
    assert steps[1]["notFound"] == "not found in the index of named theorems or the zbMATH mirror (1 query) · Try harder looks further"
    st.append(ref_event(id="rf2", step=2, given=clean(DOCARMO), queries=[{"where": "zbmath mirror"}],
                        record={"service": "zbmath mirror", "id": "Zbl 0326.53001", "title": DOCARMO_ZB["title"], "authors": DOCARMO_ZB["authors"], "year": 1976}))
    step = st.state()["claims"][0]["record"]["replies"]["answer"]["steps"][1]
    assert step["reference"]["exists"] and "notFound" not in step


# ---- a work under another title: by the authors and the year, two readers, code checks ----

PLATEAU = {"authors": ["Joseph Plateau"], "title": "Statique expérimentale et théorique des liquides soumis aux seules forces moléculaires", "year": 1873}
PLATEAU_ZB = [{"zbl": "06.0098.03", "title": "On an arithmetical recreation (second note)", "authors": ["Plateau, J"], "year": 1873, "source": None,
               "doi": None, "arxiv": None, "url": "https://zbmath.org/2716535", "review": None},
              {"zbl": "06.0516.03", "title": "On the experimental and theoretic static of liquids based only on molecular forces.", "authors": ["Plateau, J"],
               "year": 1873, "source": None, "doi": None, "arxiv": None, "url": "https://zbmath.org/2717225",
               "review": {"text": "Das Buch enthält die Zusammenstellung der Untersuchungen über den Gleichgewichtszustand von Flüssigkeiten"}}]


def readers(first, second):
    import json
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    ledger = Ledger()
    return (FakeLLM([{"tag": "librarian.work", "match": "", "reply": json.dumps({"record": first, "why": "the same book, its title translated"})}], ledger),
            FakeLLM([{"tag": "verifier.work", "match": "", "reply": json.dumps({"record": second, "why": "statics of liquids under molecular forces"})}], ledger))


async def test_a_title_found_nowhere_is_asked_for_by_author_and_year_and_two_readers_take_the_translation(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of(PLATEAU_ZB, calls))
    first, second = readers(2, 2)
    ev = await librarian.check_reference(Bus(), "cq", clean(PLATEAU), mirror_only=True, llm=first, second=second, log=lambda *_: None)
    assert calls[-1] == {"au": "plateau", "py": "1873"}
    assert ev["exists"] and ev["record"]["id"] == "Zbl 06.0516.03" and ev["translation"]["agreed"]
    assert [c["tag"] for c in first.calls] == ["librarian.work"] and [c["tag"] for c in second.calls] == ["verifier.work"]
    assert "Das Buch" in first.calls[0]["last"] and "Statique" in second.calls[0]["last"]        # the review shown, the remembered title
    f = reference.folded(ev)
    assert f["exists"] and f["otherTitle"].startswith("On the experimental") and f["elements"]["title"]["status"] == "another title"
    assert f["differs"] == [] and "read by two models as the same work" in f["line"]
    st = question_page(tmp_path)
    st.append(reply(stage="quick", rounds=0, objections=[], steps=[{"kind": "claim", "label": "remembered", "text": "Plateau's book.", "source": "Plateau 1873"}]))
    st.append({**B, **ev, "replyId": "rp1", "step": 1})
    step = st.state()["claims"][0]["record"]["replies"]["answer"]["steps"][0]
    assert step["reference"]["exists"] and step["reference"]["otherTitle"].startswith("On the experimental") and "notFound" not in step


async def test_one_reader_disagreeing_takes_no_record(monkeypatch):
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of(PLATEAU_ZB, []))
    for a, b in ((2, None), (2, 1), (None, None)):
        first, second = readers(a, b)
        ev = await librarian.check_reference(Bus(), "cq", clean(PLATEAU), mirror_only=True, llm=first, second=second, log=lambda *_: None)
        assert not ev["exists"] and ev["record"] is None and not ev["translation"]["agreed"]
    # without the two models (a caller that has none) no record under another title is taken
    ev = await librarian.check_reference(Bus(), "cq", clean(PLATEAU), mirror_only=True, log=lambda *_: None)
    assert not ev["exists"] and "translation" not in ev


def test_the_fold_takes_a_translation_only_where_code_finds_the_authors_and_the_year():
    rec = {"service": "zbmath", "id": "Zbl 06.0516.03", "title": PLATEAU_ZB[1]["title"], "authors": ["Plateau, J"], "year": 1873}
    ev = {"given": PLATEAU, "record": rec, "exists": True, "translation": {"first": 2, "second": 2, "agreed": True}}
    assert reference.folded(ev)["exists"]
    assert not reference.folded({**ev, "record": {**rec, "year": 1874}})["exists"]
    assert not reference.folded({**ev, "record": {**rec, "authors": ["Faraday, M"]}})["exists"]
    assert not reference.folded({**ev, "translation": {"first": 2, "second": 1, "agreed": True}})["exists"]
    assert not reference.folded({**ev, "translation": None})["exists"]
