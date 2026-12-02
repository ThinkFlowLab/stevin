"""A page's paper fetched and identified through the live egress gateway: Bedert's arXiv source, which the
LaTeX parser reads, and its identification from arXiv's and Crossref's records. Skipped unless the gateway answers."""

import socket

import pytest

from corpus import identify as cid
from corpus.egress import Egress
from corpus.parsers import latex
from server import consent

pytestmark = pytest.mark.net


def _up(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


eg = Egress()
if not (_up(int(eg.url.rsplit(":", 1)[1])) and eg.token):
    pytest.skip("egress gateway not running", allow_module_level=True)


@pytest.fixture(autouse=True)
def real_consent(monkeypatch):
    monkeypatch.delenv("CONSENT_FILE", raising=False)
    if not consent.load().get("literature"):
        pytest.skip("literature search is not consented on this installation")


def test_bedert_comes_as_source_and_is_identified():
    r = eg.paper("arxiv", "2502.08624", "source")
    assert r.get("status") == 200, r.get("error")
    pages, meta = latex.parse(latex.unpack(r["body"]))
    labels = [p.get("label") for pg in pages for p in pg["paragraphs"] if p.get("label")]
    assert any(l.startswith(("Theorem", "Lemma")) for l in labels), labels[:20]
    ax = eg.paper("arxiv", "2502.08624", "abstract")
    got = cid.identify(meta.get("title") or "", meta.get("authors") or [], arxiv_id="2502.08624", arxiv=ax["body"])
    assert got["status"] in ("preprint", "published") and got["arxiv"] == "2502.08624"
    print("\nlabels:", labels[:12], "\nidentified:", got)
