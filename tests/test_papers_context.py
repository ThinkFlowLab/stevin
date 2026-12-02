"""What a job is told of the page's papers: the outline checked by code, the papers block in the index, the
results a note names handed in full, the paper tools in a pool of their own, and the prover's briefing turn with them."""

import asyncio
import json

from agents import context as ctxmod
from agents.context import note_block, page_context, papers_block, set_page_papers
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.told import Told
from agents.tools import Tool, paper_tools, run_with_tools
from corpus import outline
from server.papers import named_results

PAGES = [{"page": 1, "paragraphs": [{"text": "1 Introduction", "kind": "heading", "label": "Section 1"},
                                    {"text": "Theorem 1.2. Every set of $n$ integers has a sum-free subset.", "source": "reading"},
                                    {"text": "Theorem 1.2. Every set of n integers has", "source": "text"}]},
         {"page": 3, "paragraphs": [{"text": "Lemma 3.3 (Key). For all $x$, $x^2 \\ge 0$.", "source": "reading"},
                                    {"text": "Proof. Squares are nonnegative.", "source": "reading"}]}]
PAPER = {"id": "pa-1000-aa", "ref": "r1", "state": "ready", "title": "Large sum-free subsets", "authors": ["B. Bedert"],
         "identified": {"status": "preprint", "arxiv": "2502.08624", "version": "v1"},
         "outline": {"results": [{"label": "Theorem 1.2", "page": 1}, {"label": "Lemma 3.3", "page": 3}]}}


def test_the_outline_keeps_only_labels_that_stand_on_their_page():
    by_code = outline.from_text(PAGES)
    assert [(r["label"], r["page"]) for r in by_code] == [("Theorem 1.2", 1), ("Lemma 3.3", 3)]
    assert by_code[0]["statement"].startswith("Theorem 1.2. Every set of $n$"), "the reading's paragraph, with its formulas"
    model = [{"label": "Lemma 3.3", "page": 3}, {"label": "Lemma 4.1", "page": 3, "statement": "made up"},
             {"label": "Proof", "page": 3}, {"label": "Theorem 1.2", "page": 2}]
    got = outline.merge(by_code[:1], model, PAGES)
    assert [r["label"] for r in got["results"]] == ["Theorem 1.2", "Lemma 3.3"]
    assert got["notFound"] == ["Lemma 4.1", "Proof"], "a made-up label and one that is no result are dropped and said"


def test_the_papers_block_says_what_each_paper_is_and_what_it_proves():
    set_page_papers([PAPER, {**PAPER, "id": "pa-2", "ref": "r2", "state": "reading", "pagesRead": 3, "pagesTotal": 40, "outline": None,
                             "identified": {"status": "published", "journalRef": "Ann. of Math. 203 (2026)", "selfReported": True}}])
    block = papers_block()
    assert "- r1 “Large sum-free subsets” — B. Bedert · preprint, arXiv:2502.08624v1" in block
    assert "results: Theorem 1.2 (p. 1), Lemma 3.3 (p. 3)" in block
    assert "r2" in block and "published in Ann. of Math. 203 (2026) (as its authors say)" in block and "3 of 40 pages" in block
    told = Told()
    text = page_context({"id": "c1"}, [{"id": "c1", "ref": "c1", "prose": "x"}], told=told, tools=True)
    assert "Papers the mathematician attached" in text and "paper.search and paper.get" in text
    assert told.papers == ["r1", "r2"] and told.event()["told"]["papers"] == ["r1", "r2"]
    set_page_papers([])
    assert papers_block() == "" and "Papers the mathematician" not in page_context({"id": "c1"}, [])


def test_a_note_that_names_a_result_hands_it_over_in_full():
    note = {"id": "n-1", "ref": "n1", "kind": "note", "prose": "use Lemma 3.3 of r1 for c1, and Lemma 9.9 of r1"}
    named = named_results(note["prose"], [PAPER])
    assert [(r["label"], r.get("why")) for r in named] == [("Lemma 3.3", None), ("Lemma 9.9", "not in r1's outline")]
    named[0]["text"], named[0]["source"] = "Lemma 3.3 (Key). For all $x$, $x^2 \\ge 0$.\n\nProof. Squares are nonnegative.", "reading"
    set_page_papers([PAPER], {"n-1": named})
    claim = {"id": "c1", "ref": "c1", "record": {"brief": [{"id": "n-1", "ref": "n1", "appliesTo": ["c1"]}]}}
    block = note_block(claim, [claim, note])
    assert "r1, Lemma 3.3 (named in n1), as the paper states it (as read from its page):\nLemma 3.3 (Key)." in block
    assert "n1 names r1, Lemma 9.9: not in r1's outline." in block
    set_page_papers([])


def test_three_phrasings_name_the_same_result():
    for prose in ("use Lemma 3.3 of r1", "r1:Lemma 3.3", "see r1, lemma 3.3"):
        (r,) = named_results(prose, [PAPER])
        assert (r["ref"], r["label"], r.get("why")) == ("r1", "Lemma 3.3", None), prose


class Bus:
    http, board, page = "http://test", "b", "1"

    class session:          # noqa: N801  (only its presence is asked for here)
        pass


def test_the_paper_tools_come_only_with_papers_and_count_apart_from_the_page_tools():
    set_page_papers([])
    assert paper_tools(Bus()) == []
    set_page_papers([PAPER])
    assert [t.name for t in paper_tools(Bus())] == ["paper.search", "paper.get"]
    assert {t.pool for t in paper_tools(Bus())} == {"paper"}
    set_page_papers([])
    ran = []

    async def handler(args):
        ran.append(args)
        return "ok"
    tools = [Tool("page.get", handler, counted=False, kind="row"), Tool("paper.get", handler, pool="paper", kind="paper")]
    script = [{"tag": "t", "match": "No page lookups are left", "reply": "done"},
              {"tag": "t", "match": "", "reply": json.dumps([{"tool": "paper.get", "args": {"paper": "r1", "at": "Lemma 3.3"}},
                                                 {"tool": "paper.get", "args": {"paper": "r1", "at": "p. 3"}},
                                                 {"tool": "page.get", "args": {"ref": "c1"}},
                                                 {"tool": "page.get", "args": {"ref": "c2"}}])[1:-1].replace("}, {", "}\n{"), "once": True},
              {"tag": "t", "match": "", "reply": '{"tool": "page.get", "args": {"ref": "c3"}}'}]
    llm = FakeLLM(script, Ledger())
    llm.native_tools = False
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "go"}], tools, tag="t", page_calls=1, paper_calls=2))
    assert r["content"] == "done"
    assert [a.get("at") or a.get("ref") for a in ran] == ["Lemma 3.3", "p. 3", "c1"], "two paper reads and one row: two pools"


def test_the_provers_briefing_turn_is_given_the_paper_tools():
    from agents import driver

    class Kernel:
        pass
    set_page_papers([PAPER])
    try:
        b = driver.prover_briefing({"budgets": {"session": {"briefing_calls": 6}}, "log": print}, Bus(), Kernel())
        assert {"paper.search", "paper.get", "mathlib.search", "page.get"} <= {t.name for t in b["tools"]}
    finally:
        set_page_papers([])
    assert ctxmod.page_papers() == []


def test_a_statement_is_cut_outside_its_formulas():
    words = "word " * 50
    assert outline.clip_tex("short $x$", 300) == "short $x$"
    got = outline.clip_tex("word " * 10 + "we have \\begin{align*} a &= b \\\\ c &= d" + " + e" * 60 + " \\end{align*} and then " + words, 260, 600)
    assert got.endswith("\\end{align*} …"), "a formula that runs past n is finished when little comes before it"
    got = outline.clip_tex("word " * 10 + "we have \\begin{align*} " + "x + " * 300 + " \\end{align*} end", 260, 600)
    assert got.endswith("we have …"), "one that runs past `most` is cut before"
    got = outline.clip_tex(words + "$a + b$ " * 40, 300, 300)
    assert got.count("$") % 2 == 0 and got.endswith(" …")


def test_a_results_statement_in_full_stops_before_its_proof():
    from server.papers import results_of
    idx = {"pages": [{"page": 3, "paragraphs": [
        {"text": "Lemma 1.2. A long statement " + "x " * 400, "label": "Lemma 1.2", "kind": "result"},
        {"text": "Proof. Easy.", "kind": "proof"}, {"text": "Theorem 1.3. Next.", "label": "Theorem 1.3", "kind": "result"}]}]}
    outline_ = {"results": [{"label": "Lemma 1.2", "page": 3, "statement": "Lemma 1.2. A long …"},
                            {"label": "Remark 9", "page": 4, "statement": "Remark 9. cut …"}]}
    got = results_of(idx, outline_)
    assert got[0] == {"label": "Lemma 1.2", "page": 3, "statement": idx["pages"][0]["paragraphs"][0]["text"], "source": "text"}
    assert got[1] == {"label": "Remark 9", "page": 4, "statement": "Remark 9. cut …", "source": "outline"}


def test_results_are_in_the_papers_order():
    labels = ["Lemma F.10", "Corollary F.11", "Lemma F.2", "Theorem 4.10", "Theorem 4.9", "Lemma A.1"]
    assert sorted(labels, key=outline.label_order) == ["Theorem 4.9", "Theorem 4.10", "Lemma A.1", "Lemma F.2", "Lemma F.10", "Corollary F.11"]
