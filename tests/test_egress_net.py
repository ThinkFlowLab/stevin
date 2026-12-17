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
