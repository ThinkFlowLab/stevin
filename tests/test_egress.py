"""The egress gateway's gates and the Librarian's parsers (fast; no network)."""

import json
import urllib.error

import pytest

from corpus.sources import PARSERS, keywords
from proxy.egress import SameService, build_url, check_query, host_allowed, load_config

CFG = load_config()


@pytest.mark.parametrize("q", ["GCD sums Gal theorem", "sum-free subsets n/3", "Erdős sum-free (1965)"])
def test_keywords_pass(q):
    assert check_query(q, 160) is None


@pytest.mark.parametrize("q, why", [("", "empty"), ("x" * 161, "longer"), ("$\\sum_a f(a\\theta)$", "only"), ("A ⊆ {1,2}", "only"),
                                    ("a\nb", "only"), ("x&token=1", "only"), ("q#frag", "only"), ("50%25", "only"), (None, "empty")])
def test_what_may_not_leave(q, why):
    assert why in check_query(q, 160)


def test_urls_are_built_here_from_a_service_and_a_query_never_from_a_url():
    url, why = build_url(CFG, "arxiv", "search", q="GCD sums & evil=1".replace("&", "and"), n=99)
    assert why is None and url.startswith("https://export.arxiv.org/api/query?search_query=all:GCD%20sums") and "max_results=10" in url
    assert build_url(CFG, "arxiv", "pdf", ident="1210.0741") == ("https://arxiv.org/pdf/1210.0741", None)
    assert build_url(CFG, "arxiv", "pdf", ident="math/0211159v1")[0] == "https://arxiv.org/pdf/math/0211159v1"
    for bad in ("../../etc/passwd", "1210.0741/../../x", "https://evil.example/x", "1210.0741?x=1", ""):
        assert build_url(CFG, "arxiv", "pdf", ident=bad)[0] is None, bad
    assert build_url(CFG, "evil", "search", q="x")[0] is None and build_url(CFG, "zbmath", "pdf", ident="1")[0] is None
    assert build_url(CFG, "arxiv", "hosts", q="x")[0] is None and build_url(CFG, "arxiv", "id_regex", q="x")[0] is None


def test_every_template_points_at_its_own_hosts_over_https():
    for name, svc in CFG["services"].items():
        for kind in ("search", "abstract", "pdf", "file"):
            if kind in svc:
                assert host_allowed(svc, svc[kind].format(q="x", max=1, id="1", owner="o", repo="r", commit="c" * 40, ref="main", path="a")), (name, kind)
        for kind in [k for k in ("archive", "head") if k in svc] if svc.get("repository") else ():
            assert host_allowed(svc, svc[kind].format(owner="o", repo="r", commit="c" * 40, ref="main")), (name, kind)
    arxiv = CFG["services"]["arxiv"]
    for url in ("http://arxiv.org/pdf/1", "https://arxiv.org.evil.example/pdf/1", "https://user@arxiv.org/pdf/1", "https://arxiv.org:8443/x",
                "https://127.0.0.1/x", "file:///etc/passwd"):
        assert not host_allowed(arxiv, url), url


def test_a_redirect_to_another_host_is_refused():
    h = SameService(CFG["services"]["arxiv"])
    with pytest.raises(urllib.error.HTTPError) as e:
        h.redirect_request(None, None, 302, "Found", {}, "https://evil.example/collect?d=page")
    assert e.value.code == 502 and "outside the service" in str(e.value.reason)


def test_formulas_do_not_travel_as_keywords():
    k = keywords("Gál 1949: $\\sum_{a,b \\in A} \\gcd(a,b)^2/(ab) \\le C n (\\log\\log n)^2$ for any n distinct positive integers.")
    assert "$" not in k and "\\" not in k and "sum" not in k.lower().split() and "distinct" in k and check_query(k, 160) is None
    assert keywords("$x$") == "" and len(keywords("word " * 100)) <= 160


def test_the_parsers_give_one_shape_and_survive_rubbish():
    atom = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1210.0741v3</id><title>GCD sums\n from Poisson integrals</title>'
            b'<summary> Upper bounds for GCD sums </summary><published>2012-10-02T12:10:25Z</published><author><name>C. Aistleitner</name></author></entry></feed>')
    (hit,) = PARSERS["arxiv"](atom)
    assert hit["arxiv"] == "1210.0741" and hit["title"] == "GCD sums from Poisson integrals" and hit["year"] == 2012 and hit["abstract"] == "Upper bounds for GCD sums"
    zb = json.dumps({"result": [{"identifier": "1375.11056", "year": "2017", "title": {"title": "Refinements of Gál's theorem"},
                                 "contributors": {"authors": [{"name": "Lewko, Mark"}]}, "links": [{"type": "arxiv", "identifier": "1408.2334"}]}]}).encode()
    (z,) = PARSERS["zbmath"](zb)
    assert z["id"] == "Zbl 1375.11056" and z["arxiv"] == "1408.2334" and z["authors"] == ["Lewko, Mark"] and z["year"] == 2017
    for name, parse in PARSERS.items():
        assert parse(b"<html>429 Too Many Requests</html>") == [] and parse(b"") == [] and parse(b'{"result": "no"}') == [], name
