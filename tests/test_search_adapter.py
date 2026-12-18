"""The search adapter (R-276, agents/search_adapter.py): a model's query over the limit is answered with the reason, the limit
and its length and never with an empty list, and the record keeps apart what was refused, what did not answer and what was
asked and found nothing. Fake services behind the real gateway, so that nothing leaves and the gateway's own checks run."""

import json
import threading
import tomllib
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from agents import search_adapter
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.search_adapter import Adapter, listing, tell
from corpus.egress import Egress, limits
from proxy import egress
from server import consent

ROOT = Path(__file__).resolve().parent.parent
CFG = tomllib.loads((ROOT / "config" / "egress.toml").read_text())
LIMIT = CFG["gateway"]["max_query_chars"]
LONG = "every finite subset of the integers " * 6                     # 215 characters without the last space
THEOREM = {"theorems": [{"name": "Theorem 4.4", "body": "Any finite abelian group is a product of cyclic groups.", "similarity": 0.83,
                         "paper": {"paper_id": "1009.5794v1", "source": "arXiv", "title": "Group Algebras", "authors": ["W. Zhao"], "year": 2010,
                                   "link": "http://arxiv.org/abs/1009.5794v1", "journal_ref": None}}]}


class Upstream:
    """The services outside: what each request was, and an answer per start of a URL."""

    def __init__(self):
        self.sent, self.answers = [], {}

    def open(self, req, timeout=None):
        self.sent.append((req.full_url, req.data))
        status, body = next((a for start, a in self.answers.items() if req.full_url.startswith(start)), (200, {}))
        return Reply(status, body)


class Reply:
    def __init__(self, status, body):
        import io
        self.status, self.headers = status, {"Content-Type": "application/json"}
        self.file = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())

    def read(self, n=-1):
        return self.file.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "ROOT", tmp_path)
    up = Upstream()
    gw = egress.Gateway({**CFG, "gateway": {**CFG["gateway"], "log": "egress.jsonl", "cache": "cache"}}, "t", opener=up, sleep=lambda s: None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), egress.handler_for(gw))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    consent.save({"literature": True, "web_research": True})
    yield up, Egress(f"http://127.0.0.1:{srv.server_address[1]}", "t")
    srv.shutdown()


async def test_a_query_over_the_limit_is_refused_with_the_reason_the_limit_and_its_length(world):
    up, client = world
    llm = FakeLLM([], Ledger())
    a = Adapter(client, llm)
    for service in a.services():
        r = await a.search(service, LONG)
        assert (r["outcome"], r["reason"], r["limit"], r["length"]) == ("refused", "length", LIMIT, 215), service
        assert "215 characters and at most 160 are sent" in tell(r) and "nothing was sent" in tell(r) and "fewer words" in tell(r)
        assert "found nothing" not in tell(r)
    assert up.sent == [] and llm.sent == []
    assert (await a.search("theorems", "a" * LIMIT))["outcome"] == "answered", "the limit itself is allowed"


def test_the_gateway_says_it_too_to_who_does_not_ask_through_the_adapter(world):
    up, client = world
    for service in ("theoremsearch", "zbmath"):
        r = client.search(service, LONG)
        assert r["refused"] and (r["reason"], r["limit"], r["length"]) == ("length", LIMIT, len(LONG)) and up.sent == []
    assert client.search("zbmath", "$x^2$")["reason"] == "characters" and client.search("theoremsearch", "a\nb")["reason"] == "characters"
    assert limits()["max_query_chars"] == LIMIT


async def test_the_record_keeps_refused_failed_and_found_nothing_apart(world):
    up, client = world
    up.answers = {"https://api.theoremsearch.com": (200, THEOREM), "https://api.zbmath.org": (200, {"result": []}),
                  "https://api.crossref.org": (500, b"down"), "https://api.semanticscholar.org": (200, b"<html>busy</html>")}
    seen = []
    a = Adapter(client, on_entry=seen.append)
    found, none, down = await a.search("theorems", "Finite abelian groups"), await a.search("zbmath", "sum-free sets"), await a.search("crossref", "x y")
    page, long = await a.search("s2", "sum-free sets"), await a.search("zbmath", LONG)
    assert [x["outcome"] for x in (found, none, down, page, long)] == ["answered", "answered", "failed", "failed", "refused"]
    assert tell(none) == "zbMATH Open was asked “sum-free sets” and found nothing."
    assert "says nothing about what exists" in tell(down) and "could not be read" in tell(page)
    assert seen == a.record and [e["found"] for e in a.record] == [1, 0, 0, 0, 0]
    text = listing(a.record)
    parts = {p.split(":\n")[0]: p for p in ("\n" + text).replace("\nDid not", "\0Did not").replace("\nRefused", "\0Refused")
             .replace("\nFound", "\0Found").strip("\0").split("\0")}
    assert list(parts) == ["Found something", "Found nothing", "Did not answer", "Refused, not sent"]
    assert "sum-free sets" in parts["Found nothing"] and "finite subset" not in parts["Found nothing"]
    assert "at most 160 are sent" in parts["Refused, not sent"] and parts["Did not answer"].count("\n") == 2


async def test_zbmaths_404_to_a_search_is_found_nothing_and_anothers_is_not(world):
    up, client = world
    up.answers = {"https://api.zbmath.org": (404, {}), "https://api.crossref.org": (404, {})}
    a = Adapter(client)
    assert tell(await a.search("zbmath", "qqxv zzyk")) == "zbMATH Open was asked “qqxv zzyk” and found nothing."
    assert (await a.search("crossref", "qqxv zzyk"))["outcome"] == "failed"


async def test_a_theorem_is_searched_by_a_sentence_with_its_formulas(world):
    up, client = world
    up.answers = {"https://api.theoremsearch.com": (200, THEOREM)}
    q = r'Every finite $G$ has $\max_{max} |x| \le "n"$.'
    r = await Adapter(client).search("theorems", q, 3)
    assert json.loads(up.sent[0][1]) == {"query": q, "n_results": 3}
    (h,) = r["hits"]
    assert h["arxiv"] == "1009.5794" and h["theorem"] == "Theorem 4.4" and "sent" not in r
    assert "Theorem 4.4: Any finite abelian group" in tell(r) and "arXiv:1009.5794" in tell(r)


async def test_keywords_travel_without_formulas_and_the_model_is_told_what_was_sent(world):
    up, client = world
    up.answers = {"https://api.zbmath.org": (200, {"result": []})}
    a = Adapter(client)
    r = await a.search("zbmath", r"sum-free sets in $\mathbb{Z}^d$")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(up.sent[0][0]).query)["search_string"][0]
    assert q == r["sent"] == "sum-free sets in Z d" and "sent without its formulas, as “sum-free sets in Z d”" in tell(r)
    r = await a.search("zbmath", r"$\alpha$")
    assert r["outcome"] == "refused" and r["reason"] == "empty" and len(up.sent) == 1
    with pytest.raises(ValueError, match="theorems, arxiv"):
        await a.search("google", "x")


async def test_each_service_is_under_its_own_check_mark_and_a_refusal_is_passed_on(world):
    up, client = world
    llm = FakeLLM([], Ledger())
    a = Adapter(client, llm)
    consent.save({"web_research": False})
    for service in ("theorems", "web"):
        r = await a.search(service, "sum-free sets")
        assert (r["outcome"], r["reason"], r["component"]) == ("refused", "consent", "web_research") and "do not ask this service again" in tell(r)
    assert up.sent == [] and llm.sent == []
    assert (await a.search("zbmath", "sum-free sets"))["outcome"] == "answered"
    consent.save({"web_research": True, "literature": False})
    assert (await a.search("arxiv", "sum-free sets"))["component"] == "literature"
    assert (await a.cites("arXiv:math/0404188", "citations"))["component"] == "literature"
    assert (await a.search("theorems", "sum-free sets"))["outcome"] == "answered"


async def test_a_web_search_gets_the_query_as_its_whole_prompt():
    consent.save({"web_research": True})
    llm = FakeLLM([{"tag": "research.web", "match": "", "reply": "Two pages.", "citations": [
        {"url": "https://example.org/a", "title": "Sum-free sets", "content": "A set is sum-free if …"}]}], Ledger())
    a = Adapter(None, llm, usd_left=lambda: 1.5)
    r = await a.search("web", "Who first  studied\nsum-free sets?")
    assert [m["content"] for m in llm.sent[0]["messages"]] == ["Who first studied sum-free sets?"]
    assert r["hits"] == [{"source": "web", "title": "Sum-free sets", "url": "https://example.org/a", "extract": "A set is sum-free if …"}]
    assert "https://example.org/a" in tell(r) and "web" not in Adapter(None).services()


S2 = "https://api.semanticscholar.org/graph/v1/paper/"
WORK = {"paperId": "p", "title": "Linear equations in primes", "externalIds": {"ArXiv": "math/0606088"}, "year": 2010, "authors": [{"name": "B. Green"}]}


async def test_citations_are_followed_by_arxiv_identifier_and_doi(world):
    up, client = world
    up.answers = {S2 + "arXiv:math/0404188/citations": (200, {"data": [{"citingPaper": WORK}]}),
                  S2 + "DOI:10.4007/annals.2008.167.481/references": (200, {"data": [{"citedPaper": WORK}, {"citedPaper": {"title": None}}]}),
                  S2 + "DOI:10.1/": (404, {}), S2 + "DOI:10.1234/withheld": (200, {"data": None}), S2 + "DOI:10.1234/none": (200, {"data": []}),
                  S2 + "DOI:10.1234/gone": (404, {"error": "not found"})}
    a = Adapter(client)
    r = await a.cites("arXiv:math/0404188v3", "citations")
    assert r["hits"][0]["arxiv"] == "math/0606088" and "limit=25" in up.sent[0][0]
    assert len((await a.cites("https://doi.org/10.4007/annals.2008.167.481", "references"))["hits"]) == 1
    withheld, gone, none = [await a.cites(f"10.1234/{x}", "references") for x in ("withheld", "gone", "none")]
    assert withheld["outcome"] == gone["outcome"] == "failed" and none["outcome"] == "answered", "a list withheld is not an empty one"
    r = await a.cites("Green and Tao", "citations")
    assert r["outcome"] == "refused" and r["reason"] == "identifier"
    with pytest.raises(ValueError):
        await a.cites("10.1234/x", "friends")


async def test_citations_at_zbmath_by_the_zbl_number(world):
    up, client = world
    doc = {"id": 5712763, "references": [{"text": "R. C. Baker, Exponential sums", "doi": "10.1112/x", "zbmath": {"year": "1991"}}]}
    z = "https://api.zbmath.org/v1/document/_search?search_string="
    up.answers = {z + "an%3A1242.11071": (200, {"result": [doc]}), z + "an%3A1191.11025": (200, {"result": [{"id": 5, "references": []}]}),
                  z + "rf%3A5712763": (200, {"result": [{"identifier": "1", "title": {"title": "Later"}, "year": "2012"}]}), z + "an%3A": (404, {}),
                  z + "rf%3A5&": (404, {})}
    a = Adapter(client)
    assert (await a.cites("Zbl 1242.11071", "references"))["hits"][0]["doi"] == "10.1112/x"
    assert (await a.cites("zbl 1242.11071", "citations"))["hits"][0]["title"] == "Later" and "results_per_page=25" in up.sent[-1][0]
    none = await a.cites("Zbl 1191.11025", "references")
    assert none["outcome"] == "failed" and "holds no list" in tell(none)
    r = await a.cites("Zbl 1191.11025", "citations")
    assert r["outcome"] == "answered" and r["hits"] == []
    assert (await a.cites("Zbl 9999.99999", "references"))["outcome"] == "failed"


async def test_a_paused_service_is_a_refusal_that_says_to_use_another(world):
    up, client = world
    up.answers = {"https://api.crossref.org": (500, b"down")}
    a = Adapter(client)
    for i in range(3):
        assert (await a.search("crossref", f"word {i}"))["outcome"] == "failed"
    r = await a.search("crossref", "sum-free")
    assert r["outcome"] == "refused" and r["reason"] == "paused" and "another service" in tell(r) and len(up.sent) == 3


def test_every_service_has_a_parser_and_a_place_in_the_configuration():
    for name, (service, *_rest) in search_adapter.SERVICES.items():
        assert service is None and name == "web" or service in search_adapter.PARSERS and "search" in CFG["services"][service]
    sentences = [s for s, svc in CFG["services"].items() if svc.get("query") == "sentence"]
    assert all(CFG["services"][s]["component"] == "web_research" for s in sentences) and sentences == ["theoremsearch"]      # R-64, R-166
