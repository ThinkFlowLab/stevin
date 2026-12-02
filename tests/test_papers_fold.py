"""A page's papers in the fold (server/papers.py): their events, refs, merged state, forgetting, and what
part of a paper `paper.get` hands over."""

from server import papers
from server.refs import paper_refs, paper_refs_in, parse_ref, refs_in
from server.store import fold, validate

SHA = "a" * 64


def paper(pid, sha=SHA, **kw):
    return {"type": "paper", "id": pid, "sha256": sha, "ext": "pdf", "format": "pdf", "name": "bedert.pdf", "bytes": 1000,
            "source": {"kind": "upload", "value": "bedert.pdf"}, "author": "server", **kw}


def st(pid, **kw):
    return {"type": "paperState", "id": f"ps-{pid}-{len(kw)}-{sorted(kw)}", "paperId": pid, "author": "librarian", **kw}


def test_paper_events_are_checked():
    assert validate(paper("pa-1000-ab")) is None
    assert "id" in validate(paper("x"))
    assert "source" in validate({**paper("pa-1000-ab"), "source": {"kind": "email"}})
    assert validate(st("pa-1000-ab", state="reading", pagesRead=3, pagesTotal=40)) is None
    assert "state" in validate(st("pa-1000-ab", state="done"))
    assert "identified" in validate(st("pa-1000-ab", identified={"status": "famous"}))
    assert "mark" in validate(st("pa-1000-ab", outline={"results": [], "marks": ["known"]})), "no event carries a mark"
    assert validate({"type": "forget", "id": "f1", "paperId": "pa-1000-ab"}) is None
    assert validate({"type": "unforget", "id": "u1", "paperId": "pa-1000-ab"}) is None
    assert validate({"type": "told", "id": "t1", "claimId": "", "paperId": "pa-1000-ab", "lane": "papers", "agent": "Librarian",
                     "status": "read", "told": {"index": [], "definitions": [], "notes": [], "chars": 0}, "pulled": [], "calls": 1,
                     "cost": 0.0, "seconds": 1.0, "prompt": ""}) is None


def test_refs_count_papers_apart_from_rows_and_never_reuse_a_number():
    events = [paper("pa-1000-aa"), {"type": "claim", "id": "c1", "kind": "claim"}, paper("pa-1000-bb", "b" * 64),
              {"type": "forget", "id": "f", "paperId": "pa-1000-aa"}, paper("pa-1000-cc", "c" * 64)]
    assert paper_refs(events) == {"pa-1000-aa": "r1", "pa-1000-bb": "r2", "pa-1000-cc": "r3"}
    assert parse_ref("r1") is None, "a paper is never a row"
    assert refs_in("use Lemma 4.1 of r1 for c3") == ["c3"] and paper_refs_in("use Lemma 4.1 of r1 for c3, and r12; not $r2$") == ["r1", "r12"]


def test_the_fold_merges_states_in_order_and_says_what_failed():
    events = [paper("pa-1000-aa"), st("pa-1000-aa", state="reading"), st("pa-1000-aa", pagesTotal=40, pagesRead=0),
              st("pa-1000-aa", pagesRead=12, title="On sum-free subsets", authors=["B. Bedert"]),
              {"type": "progress", "id": "pg1", "claimId": "", "paperId": "pa-1000-aa", "lane": "papers", "agent": "Librarian",
               "text": "not read: the sandbox fell", "done": True, "error": "sandbox 503"}]
    (p,) = fold(events)["papers"]
    assert p["ref"] == "r1" and p["state"] == "failed" and p["error"] == "sandbox 503" and p["pagesRead"] == 12 and p["title"] == "On sum-free subsets"
    (p,) = fold(events + [st("pa-1000-aa", state="queued")])["papers"]
    assert p["state"] == "queued" and "error" not in p, "a retry clears the failure"
    (p,) = fold(events + [{"type": "forget", "id": "f", "paperId": "pa-1000-aa"}])["papers"]
    assert p["forgotten"] and papers.live([p]) == []
    (p,) = fold(events + [{"type": "forget", "id": "f", "paperId": "pa-1000-aa"}, {"type": "unforget", "id": "u", "paperId": "pa-1000-aa"}])["papers"]
    assert not p["forgotten"]


def test_a_fetched_paper_waits_for_its_file_and_a_duplicate_is_left_out():
    fetched = {**paper("pa-1000-bb", sha=None), "ext": None, "format": None, "source": {"kind": "arxiv", "value": "2502.08624"}}
    fetched = {k: v for k, v in fetched.items() if v is not None}
    assert validate(fetched) is None
    (p,) = fold([fetched])["papers"]
    assert p["state"] == "fetching"
    ps = fold([paper("pa-1000-aa"), fetched, st("pa-1000-bb", state="duplicate", of="pa-1000-aa")])["papers"]
    assert [x["id"] for x in ps] == ["pa-1000-aa"]


def test_sniffing_by_bytes_then_by_name():
    assert papers.sniff(b"%PDF-1.7 ...") == "pdf" and papers.sniff(b"%!PS-Adobe-3.0") == "ps"
    assert papers.sniff(b"\xff\xd8\xff\xe0") == "jpg" and papers.sniff(b"\x89PNG\r\n\x1a\n...") == "png"
    assert papers.sniff(b"\x1f\x8b\x08...") == "latex"
    assert papers.sniff(b"PK\x03\x04....word/document.xml", "notes.docx") == "docx"
    assert papers.sniff(b"<!DOCTYPE html><html>") == "html" and papers.sniff(b"\\documentclass{amsart}") == "latex"
    assert papers.sniff(b"just text", "notes.txt") is None and papers.sniff(b"MZ\x90\x00", "a.exe") is None


IDX = {"pages": [
    {"page": 1, "text": "", "paragraphs": [
        {"i": 0, "start": 0, "end": 0, "text": "1 Introduction", "kind": "heading", "label": "Section 1", "source": "text"},
        {"i": 1, "start": 0, "end": 0, "text": "Lemma 1.1. Every set is fine.", "label": "Lemma 1.1", "kind": "result", "source": "text"},
        {"i": 2, "start": 0, "end": 0, "text": "Proof. Obvious.", "kind": "proof", "source": "text"},
        {"i": 3, "start": 0, "end": 0, "text": "Theorem 1.2. More.", "label": "Theorem 1.2", "kind": "result", "source": "text"}]},
    {"page": 2, "text": "", "paragraphs": [
        {"i": 0, "start": 0, "end": 0, "text": "2 Main", "kind": "heading", "label": "Section 2", "source": "text"},
        {"i": 1, "start": 0, "end": 0, "text": "Body of two.", "source": "text"}]}]}
READ = {"pages": [{"page": 3, "text": "", "paragraphs": [
    {"i": 0, "start": 0, "end": 0, "text": "Lemma 4.1. For all $x$, $x^2 \\ge 0$.", "source": "reading"},
    {"i": 1, "start": 0, "end": 0, "text": "Proof. Squares.", "source": "reading"},
    {"i": 2, "start": 0, "end": 0, "text": "Lemma 4.2. Next.", "source": "reading"},
    {"i": 3, "start": 0, "end": 0, "text": "Lemrna 4.1 For all x, x2 > 0", "source": "text"}]}]}


def test_a_part_by_label_section_or_page():
    got = papers.part_of(IDX, "lemma 1.1")
    assert got["text"] == "Lemma 1.1. Every set is fine.\n\nProof. Obvious." and got["page"] == 1
    assert papers.part_of(IDX, "§2")["text"] == "2 Main\n\nBody of two."
    assert papers.part_of(IDX, "Section 1")["text"].endswith("Theorem 1.2. More.")
    assert papers.part_of(IDX, "p. 2")["text"] == "2 Main\n\nBody of two."
    assert papers.part_of(IDX, "Lemma 9.9") is None and papers.part_of(IDX, "") is None


def test_a_reading_is_preferred_and_the_outline_locates_a_result_without_labels():
    outline = {"results": [{"label": "Lemma 4.1", "page": 3}]}
    got = papers.part_of(READ, "Lemma 4.1", outline=outline)
    assert got["source"] == "reading" and got["text"] == "Lemma 4.1. For all $x$, $x^2 \\ge 0$.\n\nProof. Squares."
    assert papers.part_of(READ, "p. 3")["source"] == "reading"


def test_a_latex_result_ends_with_its_proof():
    idx = {"pages": [{"page": 2, "text": "", "paragraphs": [
        {"i": 0, "start": 0, "end": 0, "text": "Theorem 1.2. There is $c>0$.", "label": "Theorem 1.2", "kind": "result", "source": "text"},
        {"i": 1, "start": 0, "end": 0, "text": "We further prove a structural result.", "source": "text"}]}]}
    assert papers.part_of(idx, "Theorem 1.2")["text"] == "Theorem 1.2. There is $c>0$."
