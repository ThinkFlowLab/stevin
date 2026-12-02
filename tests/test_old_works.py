"""Old works: a remembered work of before 1950 looked for as a scan at the Internet Archive, else on
the web through OpenRouter's search; downloaded only when code finds it out of copyright; its passage searched with words
in its own language, verified verbatim, and read by the Critic. Under the consent to web search and downloads, in a
tapped job only (fast; nothing leaves: the gateway, the sandbox and the models are fakes)."""

import json

import pytest

from agents import librarian
from agents.ledger import Ledger
from agents.llm import FakeLLM
from corpus import fetch
from corpus.public_domain import out_of_copyright, us_cutoff
from corpus.sources import parse_archive, parse_archive_item
from tests.test_reference import Bus

PLATEAU = {"authors": ["Joseph Plateau"], "title": "Statique expérimentale et théorique des liquides soumis aux seules forces moléculaires",
           "year": 1873}
STEP = {"label": "remembered", "text": "A soap film spanning a wire takes the surface of least area that the wire bounds.",
        "source": "Plateau, Statique expérimentale et théorique des liquides (1873)", "ref": PLATEAU}
CLAIM = {"id": "cq", "short": "prior-work", "prose": "Did somebody do this before?"}
QUOTE = "la surface de la lame est un minimum d'étendue parmi toutes les surfaces terminées au même contour"
PAGES = [{"page": 1, "text": "STATIQUE EXPÉRIMENTALE ET THÉORIQUE DES LIQUIDES", "paragraphs": [
             {"i": 0, "start": 0, "end": 47, "text": "STATIQUE EXPÉRIMENTALE ET THÉORIQUE DES LIQUIDES", "source": "text"}]},
         {"page": 2, "text": f"On démontre que {QUOTE}, ce que l'expérience confirme.", "paragraphs": [
             {"i": 0, "start": 0, "end": 140, "text": f"On démontre que {QUOTE}, ce que l'expérience confirme.", "source": "text"}]}]
HIT = {"identifier": "statiqueexprime01platgoog", "title": PLATEAU["title"], "creator": "Plateau, Joseph Antoine Ferdinand, 1801-1883",
       "year": 1873, "language": "French"}
META = {"metadata": {"identifier": "statiqueexprime01platgoog", "title": PLATEAU["title"], "creator": "Plateau, Joseph Antoine Ferdinand, 1801-1883",
                     "date": "1873", "language": "fre", "possible-copyright-status": "NOT_IN_COPYRIGHT", "volume": "1"},
        "files": [{"name": "statiqueexprime01platgoog.pdf"}, {"name": "statiqueexprime01platgoog_text.pdf"},
                  {"name": "statiqueexprime01platgoog_page_numbers.json"}]}


class Library:
    """The gateway as the Librarian sees it: the Internet Archive's search, an item's metadata and files, and a page by URL."""

    def __init__(self, hits=(), meta=META, web=None):
        self.hits, self.meta, self.web, self.asked = list(hits), meta, web, []

    def search(self, service, q, n=5):
        self.asked.append((service, "search", q))
        return {"status": 200, "body": json.dumps({"response": {"docs": self.hits}}).encode(), "url": f"https://archive.org/?q={q}"}

    def paper(self, service, ident, what="pdf"):
        self.asked.append((service, what, ident))
        if what == "abstract":
            return {"status": 200, "body": json.dumps(self.meta).encode(), "url": f"https://archive.org/metadata/{ident}"}
        if what == "file":
            leaves = [{"leafNum": 1, "pageNumber": ""}, {"leafNum": 2, "pageNumber": "312"}]
            return {"status": 200, "body": json.dumps({"pages": leaves}).encode()}
        return {"status": 200, "body": b"%PDF-1.4 the scan", "url": f"https://archive.org/download/{ident}"}

    def fetch_web(self, url, timeout=300):
        self.asked.append(("web", "fetch", url))
        return {"status": 200, "body": self.web or b"<!DOCTYPE html><html>Plateau</html>", "url": url}


@pytest.fixture
def sandbox(monkeypatch):
    parsed = []

    def parse_pdf(data, url, wall_s=120, *, max_pages=None, fmt="pdf"):
        parsed.append({"fmt": fmt, "max_pages": max_pages, "bytes": data[:9]})
        return json.loads(json.dumps(PAGES)), None
    monkeypatch.setattr(fetch, "parse_pdf", parse_pdf)
    return parsed


def models(*, sense="states", web=None, reading=1):
    ledger = Ledger()
    first = FakeLLM([{"tag": "librarian.terms", "match": "", "reply": json.dumps({"words": ["surface", "minimum", "étendue", "lame", "contour"]})},
                     {"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": 0, "quote": QUOTE, "polarity": "states",
                                                                            "restated": "A soap film is a surface of least area for its contour."})},
                     {"tag": "librarian.web", "match": "", "reply": "The full text is at the page found.", "citations": web or []},
                     {"tag": "librarian.work", "match": "", "reply": json.dumps({"record": reading, "why": "a transcription of the book"})}], ledger)
    second = FakeLLM([{"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": sense, "why": "it says the film has least area"})},
                      {"tag": "verifier.work", "match": "", "reply": json.dumps({"record": reading, "why": "the book's text"})}], ledger)
    return first, second


def tools_for(lib, first, second):
    return {"online": librarian.Online(egress=lib, sandbox_url="http://127.0.0.1:9"), "librarian_llm": first, "verifier_llm": second}


async def test_a_scan_at_the_archive_is_downloaded_read_in_french_and_its_passage_verified(sandbox):
    lib, (first, second), bus = Library(hits=[HIT]), models(), Bus()
    c = await librarian.old_work(bus, CLAIM, STEP, None, tools=tools_for(lib, first, second), asked=True, log=lambda *_: None)
    assert c and c["verified"] and c["passage"] == QUOTE and c["sense"]["agreed"]
    assert c["sourceKind"] == "public-domain" and c["paperId"] == "pd-archive-statiqueexprime01platgoog"
    assert "NOT_IN_COPYRIGHT" in c["licence"] and c["url"] == "https://archive.org/details/statiqueexprime01platgoog"
    assert c["restated"].startswith("A soap film")
    # the creator, the year and the title's words; the item's metadata; its OCR'd PDF and its page numbers
    assert lib.asked[0] == ("archive", "search", "creator:(plateau) AND year:(1873) AND title:(statique experimentale theorique)")
    assert ("archive", "abstract", "statiqueexprime01platgoog") in lib.asked and ("archive", "source", "statiqueexprime01platgoog") in lib.asked
    assert sandbox == [{"fmt": "pdf", "max_pages": 1200, "bytes": b"%PDF-1.4 "}]
    # searched with French words, and every request on the page
    assert [x["tag"] for x in first.calls][:1] == ["librarian.terms"] and "French" in first.prompts[0]
    looked = [e for e in bus.events if e["type"] == "lookup"]
    assert [e["service"] for e in looked] == ["archive", "archive", "archive"] and looked[-1]["fetched"] == ["pd-archive-statiqueexprime01platgoog"]
    idx = json.loads((fetch.INDEX / "pd-archive-statiqueexprime01platgoog.json").read_text())
    assert idx["kind"] == "public-domain" and idx["language"] == "fre" and idx["pages"][1]["printed"] == "312"


async def test_without_a_tap_or_the_consent_or_for_a_recent_work_nothing_is_asked(sandbox, tmp_path, monkeypatch):
    lib, (first, second) = Library(hits=[HIT]), models()
    assert await librarian.old_work(Bus(), CLAIM, STEP, None, tools=tools_for(lib, first, second), asked=False, log=lambda *_: None) is None
    recent = {**STEP, "ref": {**PLATEAU, "year": 1955}}
    assert await librarian.old_work(Bus(), CLAIM, recent, None, tools=tools_for(lib, first, second), asked=True, log=lambda *_: None) is None
    p = tmp_path / "consent.toml"
    p.write_text("[consent]\nmodels = true\nliterature = true\nweb = false\n")
    monkeypatch.setenv("CONSENT_FILE", str(p))
    assert await librarian.old_work(Bus(), CLAIM, STEP, None, tools=tools_for(lib, first, second), asked=True, log=lambda *_: None) is None
    assert lib.asked == [] and sandbox == [] and first.calls == []


async def test_a_scan_the_archive_does_not_say_is_free_and_of_a_year_still_in_copyright_is_not_downloaded(sandbox):
    meta = {**META, "metadata": {**META["metadata"], "possible-copyright-status": None, "date": "1949"}}
    late = {**STEP, "ref": {**PLATEAU, "year": 1949}}
    lib, (first, second) = Library(hits=[{**HIT, "year": 1949}], meta=meta), models()
    assert await librarian.old_work(Bus(), CLAIM, late, None, tools=tools_for(lib, first, second), asked=True, log=lambda *_: None) is None
    assert sandbox == [] and not [a for a in lib.asked if a[1] in ("pdf", "source")]


async def test_a_passage_the_critic_reads_otherwise_is_kept_as_found_and_gives_no_mark(sandbox):
    lib, (first, second) = Library(hits=[HIT]), models(sense="neither")
    c = await librarian.old_work(Bus(), CLAIM, STEP, None, tools=tools_for(lib, first, second), asked=True, log=lambda *_: None)
    assert c and c["verified"] and c["sense"]["agreed"] is False


async def test_nothing_at_the_archive_asks_the_web_and_two_readers_pick_the_page(sandbox):
    web = [{"url": "https://fr.wikisource.org/wiki/Statique_exp%C3%A9rimentale", "title": "Statique expérimentale et théorique des liquides — Wikisource",
            "content": "Texte intégral du livre de Joseph Plateau"},
           {"url": "https://example.org/review", "title": "A review of Plateau's work", "content": "about the book"}]
    lib, (first, second), bus = Library(hits=[]), models(web=web), Bus()
    c = await librarian.old_work(bus, CLAIM, STEP, None, tools=tools_for(lib, first, second), asked=True, log=lambda *_: None)
    assert c and c["verified"] and c["sourceKind"] == "public-domain" and c["paperId"].startswith("pd-web-")
    assert c["url"] == web[0]["url"] and "published in 1873" in c["licence"]
    web_call = next(x for x in first.calls if x["tag"] == "librarian.web")
    assert web_call["plugins"] == [{"id": "web", "max_results": 5}]
    assert ("web", "fetch", web[0]["url"]) in lib.asked and sandbox[0]["fmt"] == "html"
    searched = next(e for e in bus.events if e.get("service") == "web search")
    assert [h["url"] for h in searched["hits"]] == [w["url"] for w in web]
    # no reader taking a page: nothing is downloaded
    lib2, (f2, s2) = Library(hits=[]), models(web=web, reading=None)
    assert await librarian.old_work(Bus(), CLAIM, STEP, None, tools=tools_for(lib2, f2, s2), asked=True, log=lambda *_: None) is None
    assert not [a for a in lib2.asked if a[0] == "web"]


def test_out_of_copyright_is_decided_by_code():
    jan_2026 = 1767225600          # 1 January 2026, 00:00 UTC
    assert us_cutoff(jan_2026) == 1931
    assert out_of_copyright(1873, today=jan_2026)[0] and out_of_copyright(1930, today=jan_2026)[0]
    assert not out_of_copyright(1931, today=jan_2026)[0] and not out_of_copyright(None)[0]
    assert out_of_copyright(1955, "NOT_IN_COPYRIGHT")[0]                 # the library's word for its scan
    assert "possibly still in copyright" in out_of_copyright(1950, today=jan_2026)[1]


def test_the_archive_s_answers_are_parsed():
    hits = parse_archive(json.dumps({"response": {"docs": [HIT, {"title": "no identifier"}]}}).encode())
    assert hits == [{"source": "archive", "id": "statiqueexprime01platgoog", "arxiv": None, "doi": None, "title": PLATEAU["title"],
                     "authors": ["Plateau, Joseph Antoine Ferdinand, 1801-1883"], "year": 1873, "venue": None, "abstract": None, "language": "French"}]
    meta = parse_archive_item(json.dumps(META).encode())
    assert meta["copyright"] == "NOT_IN_COPYRIGHT" and meta["year"] == 1873 and "statiqueexprime01platgoog_text.pdf" in meta["files"]
    assert parse_archive(b"not json") == [] and parse_archive_item(b"{}") is None


DJVU = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE DjVuXML>
<DjVuXML><BODY>
<OBJECT data="x.djvu"><HIDDENTEXT><PAGECOLUMN><REGION><PARAGRAPH><LINE><WORD coords="1">STATIQUE</WORD><WORD coords="2">EXPÉRIMENTALE</WORD></LINE></PARAGRAPH></REGION></PAGECOLUMN></HIDDENTEXT></OBJECT>
<OBJECT data="x.djvu"><HIDDENTEXT><PAGECOLUMN><REGION>
<PARAGRAPH><LINE><WORD>la</WORD><WORD>surface</WORD><WORD>de</WORD><WORD>la</WORD></LINE><LINE><WORD>lame</WORD><WORD>est</WORD><WORD>un</WORD><WORD>minimum</WORD></LINE></PARAGRAPH>
<PARAGRAPH><LINE><WORD>Seconde</WORD><WORD>remarque.</WORD></LINE></PARAGRAPH>
</REGION></PAGECOLUMN></HIDDENTEXT></OBJECT>
</BODY></DjVuXML>"""


def test_the_archives_ocr_is_read_leaf_by_leaf_with_its_paragraphs_and_lines(tmp_path, monkeypatch):
    from corpus.parsers import djvu
    monkeypatch.chdir(tmp_path)
    (tmp_path / "paper.djvu.xml").write_text(DJVU, encoding="utf8")
    djvu.main()
    pages = json.loads((tmp_path / "0pages.json").read_text())
    assert [p["page"] for p in pages] == [1, 2] and pages[0]["paragraphs"][0]["text"] == "STATIQUE EXPÉRIMENTALE"
    para = pages[1]["paragraphs"][0]
    assert para["text"] == "la surface de la\nlame est un minimum" and pages[1]["text"][para["start"]:para["end"]] == para["text"]
    assert pages[1]["paragraphs"][1]["text"] == "Seconde remarque."
    (tmp_path / "paper.djvu.xml").write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
    with pytest.raises(SystemExit):
        djvu.main()


def test_an_item_without_an_ocr_pdf_is_read_from_its_ocr_file(sandbox):
    from proxy.egress import build_url, load_config
    assert build_url(load_config(), "archive", "text", ident="statiqueexprime01platgoog")[0].endswith("statiqueexprime01platgoog_djvu.xml")

    class Djvu(Library):
        def paper(self, service, ident, what="pdf"):
            if what == "text":
                self.asked.append((service, what, ident))
                return {"status": 200, "body": DJVU.encode()}
            return super().paper(service, ident, what)
    lib = Djvu()
    idx, why = fetch.add_public_domain("archive", "statiqueexprime01platgoog", record={"title": "Statique", "authors": ["Plateau, J"], "year": 1873},
                                       licence="public domain", egress=lib, files=["statiqueexprime01platgoog_djvu.xml"], log=lambda *_: None)
    assert why is None and ("archive", "text", "statiqueexprime01platgoog") in lib.asked and sandbox[0]["fmt"] == "djvu"


def test_a_passage_from_a_scan_stands_as_published_and_says_where_it_is():
    from server.marks import source_print, standing
    c = {"paperId": "pd-archive-statiqueexprime01platgoog", "sourceKind": "public-domain", "verified": True,
         "licence": "public domain: the Internet Archive marks the scan NOT_IN_COPYRIGHT", "url": "https://archive.org/details/statiqueexprime01platgoog",
         "locator": {"page": 457, "paragraph": 5, "printed": "441"}}
    assert standing(c) == "published"
    line = source_print(c)
    assert "a scan out of copyright, as its OCR text reads, printed p. 441" in line and "NOT_IN_COPYRIGHT" in line and c["url"] in line
