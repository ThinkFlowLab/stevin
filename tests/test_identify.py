"""Whether a page's paper is published, a preprint or neither (corpus/identify.py), on recorded answers."""

import json

from corpus import identify as cid


def atom(*entries) -> bytes:
    body = "".join(f"""<entry><id>http://arxiv.org/abs/{e['id']}{e.get('v', 'v2')}</id><title>{e['title']}</title>
<published>2025-02-12T00:00:00Z</published>{''.join(f'<author><name>{a}</name></author>' for a in e['authors'])}
{f'<arxiv:journal_ref>{e["jr"]}</arxiv:journal_ref>' if e.get('jr') else ''}{f'<arxiv:doi>{e["doi"]}</arxiv:doi>' if e.get('doi') else ''}
<summary>…</summary></entry>""" for e in entries)
    return f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">{body}</feed>'.encode()


def crossref(*items, one=False) -> bytes:
    recs = [{"DOI": i["doi"], "title": [i["title"]], "author": [{"given": a.split()[0], "family": a.split()[-1]} for a in i["authors"]],
             "type": i.get("type", "journal-article"), "container-title": [i.get("venue", "Annals of Mathematics")],
             "issued": {"date-parts": [[i.get("year", 2026)]]}} for i in items]
    return json.dumps({"message": recs[0] if one else {"items": recs}}).encode()


BEDERT = {"id": "2502.08624", "title": "On sum-free subsets of the integers", "authors": ["Benjamin Bedert"]}


def test_an_arxiv_record_without_a_journal_is_a_preprint_with_its_version():
    got = cid.identify("On sum-free subsets of the integers", ["B. Bedert"], arxiv=atom(BEDERT))
    assert got == {"status": "preprint", "by": "arxiv", "arxiv": "2502.08624", "version": "v2", "title": "On sum-free subsets of the integers"}


def test_asked_by_its_own_arxiv_id_the_record_counts_whatever_title_was_read():
    got = cid.identify("", [], arxiv_id="2502.08624v1", arxiv=atom(BEDERT))
    assert got["status"] == "preprint" and got["arxiv"] == "2502.08624"


def test_a_journal_named_only_by_arxiv_is_published_and_self_reported():
    got = cid.identify(BEDERT["title"], ["Benjamin Bedert"], arxiv=atom({**BEDERT, "jr": "Ann. of Math. 203 (2026) 1-40"}))
    assert got["status"] == "published" and got["selfReported"] and got["journalRef"] == "Ann. of Math. 203 (2026) 1-40"


def test_crossref_makes_it_published_by_title_and_author_or_by_the_doi_arxiv_names():
    cr = crossref({"doi": "10.4007/annals.2026.203.1.1", "title": "On sum-free subsets of the integers", "authors": ["Benjamin Bedert"]})
    got = cid.identify(BEDERT["title"], ["Bedert"], crossref=cr)
    assert got["status"] == "published" and got["by"] == "crossref" and got["doi"] == "10.4007/annals.2026.203.1.1"
    assert got["journalRef"] == "Annals of Mathematics, 2026" and "selfReported" not in got
    other_title = crossref({"doi": "10.4007/x", "title": "Sum-free sets: the full version", "authors": ["Benjamin Bedert"]}, one=True)
    got = cid.identify("", [], arxiv_id="2502.08624", arxiv=atom({**BEDERT, "doi": "10.4007/x"}), crossref_work=other_title)
    assert got["status"] == "published" and got["arxiv"] == "2502.08624", "the DOI arXiv gives ties the record to the paper"


def test_a_near_title_by_someone_else_or_a_posted_content_is_not_it():
    near = crossref({"doi": "10.1/a", "title": "On sum-free subsets of the integers", "authors": ["Someone Else"]})
    assert cid.identify(BEDERT["title"], ["Benjamin Bedert"], crossref=near)["status"] == "unidentified"
    posted = crossref({"doi": "10.1/b", "title": BEDERT["title"], "authors": ["Benjamin Bedert"], "type": "posted-content"})
    assert cid.identify(BEDERT["title"], ["Benjamin Bedert"], crossref=posted)["status"] == "unidentified"
    other = cid.identify("On sum-free subsets of the rationals", ["Benjamin Bedert"], arxiv=atom(BEDERT))
    assert other["status"] == "unidentified"


def test_nothing_found_says_why():
    assert cid.identify("", [])["why"].startswith("no title")
    assert "no arXiv or Crossref record" in cid.identify("Notes on sums", ["A. Colleague"])["why"]


def test_ids_a_paper_names_on_its_first_pages():
    text = "arXiv:2502.08624v2 [math.NT] 12 Feb 2025 … doi:10.4007/annals.2026.203.1.1."
    assert cid.found_ids(text) == {"arxiv": "2502.08624", "doi": "10.4007/annals.2026.203.1.1"}
    assert cid.found_ids("https://arxiv.org/abs/1301.4579") == {"arxiv": "1301.4579"}
    assert cid.family_names(["Bedert, Benjamin", "J. Gál"]) == {"bedert", "gal"}
