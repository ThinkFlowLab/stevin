"""One real query per service through the running gateway (`./stevinctl test net`; needs ./stevinctl start and the network)."""

import pytest

from corpus.egress import Egress
from corpus.sources import PARSERS

pytestmark = pytest.mark.net
eg = Egress()
if eg.stats().get("error"):
    pytest.skip("egress gateway not running; ./stevinctl start", allow_module_level=True)


@pytest.mark.parametrize("service", ["zbmath", "crossref", "arxiv"])
def test_a_keyword_search_answers_with_hits(service):
    r = eg.search(service, "sum-free subsets integers", 3)
    if r.get("status") in (406, 429, 502, 504):
        pytest.skip(f"{service} is throttling: {r.get('error')}")
    assert r["status"] == 200 and PARSERS[service](r["body"]), r.get("error")
    assert r["url"].startswith("https://")


def test_the_gateway_refuses_what_is_not_a_keyword_search():
    assert eg.search("arxiv", "$\\int_0^1 f$", 3)["status"] == 400
    assert eg.search("pastebin", "the whole page", 3)["status"] == 400
    assert eg.paper("arxiv", "../../x")["status"] == 400
    assert Egress(token="wrong").search("zbmath", "x y", 1)["status"] == 401


def test_the_internet_archive_answers_a_search_by_creator_and_year_and_an_items_metadata():
    """Plateau 1873, two volumes out of copyright, through the gateway."""
    from corpus.sources import parse_archive_item
    r = eg.search("archive", "creator:(plateau) AND year:(1873) AND title:(statique)", 10)
    if r.get("status") in (429, 502, 503, 504):
        pytest.skip(f"the Internet Archive is throttling: {r.get('error')}")
    hits = PARSERS["archive"](r["body"])
    assert r["status"] == 200 and any(h["id"].startswith("statiqueexprime") and h["year"] == 1873 for h in hits), hits
    meta = parse_archive_item(eg.paper("archive", hits[0]["id"], "abstract")["body"])
    assert meta["copyright"] == "NOT_IN_COPYRIGHT" and f"{hits[0]['id']}_djvu.xml" in meta["files"]


def test_a_page_of_the_web_is_read_over_https_and_a_search_engine_is_not():
    """The research fetch route (R-275) over a real TLS connection to the address it checked."""
    if not eg.token_file.with_name(".egress-research-token").exists():
        pytest.skip("no research token: the gateway was started by an earlier version")
    r = eg.read_page("https://www.rfc-editor.org/rfc/rfc2606.txt")
    if r.get("reason") in ("consent", "zone"):
        pytest.skip("web research is off in this installation")
    if r.get("status") in (429, 502, 503, 504):
        pytest.skip(f"the site does not answer: {r.get('error')}")
    assert r["status"] == 200 and b"Reserved Top Level DNS Names" in r["body"] and r["url"].startswith("https://www.rfc-editor.org/")
    r = eg.read_page("https://www.google.com/search?q=lemma")
    assert r["status"] == 403 and r["refused"] and r["reason"] == "search-page"


def answered_here(r):
    """Skips where the installation's own consent, which the gateway reads, is not given, or the service is throttling."""
    if r["outcome"] == "refused" and r["reason"] in ("consent", "zone", "paused", "capped"):
        pytest.skip(f"not asked: {r['error']}")
    if r["outcome"] == "failed" and r["error"].startswith(("Too Many Requests", "HTTP 5", "Service Unavailable", "Bad Gateway", "Gateway Time-out")):
        pytest.skip(f"the service does not answer: {r['error']}")


async def test_a_theorem_is_found_by_what_it_says():
    """TheoremSearch through the search adapter (R-276)."""
    from agents.search_adapter import Adapter
    r = await Adapter(eg).search("theorems", "Every finite abelian group is a direct product of cyclic groups of prime power order.", 3)
    answered_here(r)
    assert r["outcome"] == "answered" and any("abelian" in h["statement"] and h["arxiv"] for h in r["hits"]), r


@pytest.mark.parametrize("work, way", [("arXiv:math/0404188", "citations"), ("10.4007/annals.2010.171.1753", "references"),
                                       ("Zbl 1242.11071", "references"), ("Zbl 1191.11025", "citations")])
async def test_citations_are_followed(work, way):
    from agents.search_adapter import Adapter
    r = await Adapter(eg).cites(work, way)
    answered_here(r)
    assert r["outcome"] == "answered" and len(r["hits"]) >= 5 and all(h["title"] for h in r["hits"]), r
