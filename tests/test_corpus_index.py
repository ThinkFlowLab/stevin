"""The local index: accents folded, names weighed, files re-read when they change, a miss never cached (fast)."""

import json
import os

from corpus import index


def paper(tmp_path, pid, paragraphs):
    tmp_path.mkdir(exist_ok=True)
    text = "\n\n".join(paragraphs)
    paras, pos = [], 0
    for i, p in enumerate(paragraphs):
        paras.append({"i": i, "start": pos, "end": pos + len(p), "text": p})
        pos += len(p) + 2
    (tmp_path / f"{pid}.json").write_text(json.dumps({"id": pid, "title": pid, "authors": "X", "year": 2000, "pages": [{"page": 1, "text": text, "paragraphs": paras}]}))


def test_accents_as_pypdf_writes_them_match_the_name(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "INDEX", tmp_path)
    paper(tmp_path, "gcd", ["For every positive integer the theorem holds for all distinct positive integers and sums of integers.",
                            "In the case α = 1, G´ al [18] proved that the GCD sum is at most c N (log log N)^2, and this is optimal."])
    assert index._tokens("G´ al and Gál and Gal") == ["gal", "gal", "gal"]
    hits = index.search("Gál's theorem: for any distinct positive integers the GCD sum is at most c N (log log N)^2", k=2)
    assert hits[0]["paragraph"] == 1, hits                     # the named terms outweigh the many common ones
    assert index.verify_passage("gcd", {"page": 1, "paragraph": 1}, "G´ al [18] proved that the GCD sum is at most c N (log log N)^2")


def test_a_paper_added_while_the_server_runs_is_found_and_a_miss_is_not_remembered(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "INDEX", tmp_path)
    assert index.load("late") is None and index.search("quasirandom groups", k=3) == []
    paper(tmp_path, "late", ["Quasirandom groups have no large product-free subsets."])
    assert index.load("late")["id"] == "late" and index.search("quasirandom groups", k=3)[0]["paperId"] == "late"
    paper(tmp_path, "late", ["Expander graphs mix rapidly."])
    os.utime(tmp_path / "late.json", (1, 2_000_000_000))        # a changed file is read again
    assert "Expander" in index.load("late")["pages"][0]["text"] and index.search("quasirandom groups", k=3) == []
    paper(tmp_path, "other", ["Quasirandom groups again."])
    assert [h["paperId"] for h in index.search("quasirandom groups", k=3, papers=["other"])] == ["other"]


def test_a_second_root_has_its_own_papers_and_caches(tmp_path, monkeypatch):
    """A page's papers live beside its log: searching them never evicts the shelf's index, and a passage is
    verified against the root it came from, with the source of its paragraph."""
    shelf, page = tmp_path / "shelf", tmp_path / "page"
    shelf.mkdir(), page.mkdir()
    monkeypatch.setattr(index, "INDEX", shelf)
    para = lambda text, src="text": {"i": 0, "start": 0, "end": len(text), "text": text, "source": src}
    (shelf / "s1.json").write_text(json.dumps({"pages": [{"page": 1, "text": "x", "paragraphs": [para("Every sum-free set of integers is small, says the shelf.")]}]}))
    (page / "p1.json").write_text(json.dumps({"pages": [{"page": 1, "text": "x", "paragraphs": [
        para("Lemma 4.1. Every sum-free subset of the page's paper is large, read from the image.", "reading")]}]}))
    assert index.available() == ["s1"] and index.available(page) == ["p1"]
    assert [h["paperId"] for h in index.search("sum-free")] == ["s1"]
    hits = index.search("sum-free", root=page)
    assert [h["paperId"] for h in hits] == ["p1"] and hits[0]["source"] == "reading"
    assert [h["paperId"] for h in index.search("sum-free")] == ["s1"], "the shelf's cache is still its own"
    loc = index.verify_passage("p1", {"page": 1, "paragraph": 0}, "Every sum-free subset of the page's paper is large", root=page)
    assert loc and loc["source"] == "reading"
    assert index.verify_passage("p1", {"page": 1, "paragraph": 0}, "Every sum-free subset of the page's paper is large") is None
    assert index.verify_passage("p1", {"page": "one", "paragraph": 0}, "Every sum-free subset", root=page) is None
