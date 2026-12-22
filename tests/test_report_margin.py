"""The page's report follows the margin (R-137, R-139): once a row stands in a section, the report's sections are the
margin's in its order, each its connecting prose and its rows set out by code; the rows no section holds close it with
the table and how the page was worked; a research report row is set out with its headings as subsections and its sources
in the bibliography; the writer may not move a row; a page whose rows are all unplaced, and a tutor page, are reported
as before."""

import asyncio
import json
import re
from types import SimpleNamespace

from agents import report_writer as rw
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.prompts import REPORT_OUTLINE, REPORT_RESULTS_NOTE, REPORT_SECTION, REPORT_SECTIONS_JSON, REPORT_SHAPE
from server import report_tex as rt
from server.report_build import build_files
from tests.test_archive import INFO, page_events
from tests.test_chair import Bus

REPORT = """Verdict: stated

## Bottom line

On the lattice Z^d the arc is sum-free for every $n \\ge 3$ [1], and nearly so below [2–3].

### A remark

Nothing more [2].

## Sources

[1] *Sum-free sets*, B. Bedert, 2025: https://example.org/sum_free/a_1 .
[2] A survey, 2020, DOI:10.1/x: https://example.org/survey
[3] A preprint, 2024
"""


def more(placed=True, removed=False):
    """Rows and, when `placed`, two sections over the arc page: s1 (the arc and its definition) and s2 (the question and
    the research report on it), written in the other order; c2 stays unplaced. `removed`: the sections forgotten again."""
    base = {"board": "t", "page": "1", "t0": 5}
    evs = [{"type": "claim", "id": "c-two", "strokeIds": [], "prose": "Every arc shorter than $1/3$ is sum-free.", "short": "short-arcs",
            "kind": "claim", "author": "chair", **base},
           {"type": "claim", "id": "q-one", "strokeIds": [], "prose": "Which arcs are sum-free?", "short": "which-arcs",
            "kind": "question", "author": "chair", **base},
           {"type": "claim", "id": "d-arc", "strokeIds": [], "prose": "An arc is an open interval of the circle $\\mathbb{T}$.",
            "short": "arc", "kind": "definition", "author": "chair", **base},
           {"type": "request", "id": "rq-r1", "claimId": "q-one", "verb": "research", "author": "author1", **base},
           {"type": "literature", "id": "lt-r1", "claimId": "q-one", "author": "librarian", "requestId": "rq-r1", "kind": "research",
            "searched": [], "found": [], "verdict": "stated", "question": "Which arcs are sum-free?", "report": REPORT,
            "counts": {"queries": 3}, "seconds": 20.0, **base}]
    if placed:
        evs += [{"type": "section", "id": "sec-b", "author": "chair", "title": "What is asked, and what is known",
                 "body": [{"text": "The question, and what the literature says."}, {"row": "q-one"}, {"row": "rq-r1"}], **base},
                {"type": "section", "id": "sec-a", "author": "chair", "title": "The arc $(1/3, 2/3)$",
                 "body": [{"text": "We start from the arc, defined first."}, {"row": "d-arc"}, {"row": "c-arc"}], **base}]
    if removed:
        evs += [{"type": "forget", "id": f"fg-{s}", "sectionId": s, "author": "author1", **base} for s in ("sec-a", "sec-b")]
    return evs


def page(tmp_path, **kw):
    from server.store import PageStore
    st = PageStore(tmp_path, "t", "1")
    for e in page_events(tmp_path / "base"):
        st.append({k: v for k, v in e.items() if k not in ("seq", "ts")})
    for e in more(**kw):
        st.append(e)
    return rt.Page("t", "1", st.events)


def blocks(text):
    return [m.group(0) for m in rt.MACRO.finditer(text)]


def test_the_report_s_sections_are_the_margin_s_in_its_order_each_its_prose_then_its_rows(tmp_path):
    p = page(tmp_path)
    assert [p.ref_of[i] for i in ("c-arc", "c-two", "q-one", "d-arc", "rq-r1")] == ["c1", "c2", "q1", "d1", "m1"]
    # s1 was written second: the order is the margin's, each section where its first row stands
    assert rt.sections_of(p) == ("abstract", "s2", "s1", "other", "conclusion")
    assert rt.headings_of(p)["s2"] == "The arc $(1/3, 2/3)$" and rt.headings_of(p)["other"] == "Other results"
    pro = rt.default_prose(p, rt.bibliography(p, {}))
    assert list(pro) == ["abstract", "s2", "s1", "other", "conclusion"]
    assert pro["s2"].startswith("We start from the arc, defined first.") and blocks(pro["s2"]) == [r"\rowtext{d1}", r"\result{c1}"]
    assert pro["s1"].startswith("The question") and blocks(pro["s1"]) == [r"\answer{q1}", r"\research{m1}"]
    assert pro["abstract"] == rt.fixed_prose(p, rt.bibliography(p, {}))["abstract"]
    tex = build_files("t", "1", p.events, info=INFO)["files"]["report/report.tex"].decode()
    heads = re.findall(r"^\\section\{(.*?)\}(?:\\label\{[^}]*\})?$", tex.split(r"\appendix")[0], re.M)
    assert heads[:2] == [r"The arc $(1/3, 2/3)$", "What is asked, and what is known"] and heads[2] == "Other results"
    assert r"\label{sec-results}" in tex.split(r"\section{Other results}")[1].split("\n")[0]


def test_a_row_no_section_holds_closes_the_report_with_the_table_and_how_the_page_was_worked(tmp_path):
    p = page(tmp_path)
    assert rt.unplaced(p) == ["c2"]
    other = rt.default_prose(p, rt.bibliography(p, {}))["other"]
    assert other.split("\n\n") == [r"\resultstable", r"\result{c2}", r"\howworked"]


def test_every_row_is_set_out_once_and_in_its_own_section_whatever_the_writer_left_out(tmp_path):
    p = page(tmp_path)
    bib = rt.bibliography(p, {})
    out = rt.complete({"s2": r"We define the arc, \rowtext{d1}, and cite \cite{mathlib}.", "other": "The rest."}, p, bib)
    assert blocks(out["s2"]) == [r"\rowtext{d1}", r"\result{c1}"]                        # c1 added at the section's end
    assert out["other"].split("\n\n") == [r"\resultstable", "The rest.", r"\result{c2}", r"\howworked"]
    every = [b for text in out.values() for b in blocks(text) if not b.startswith((r"\row{", r"\resultstable"))]
    mains = [b for b in every if not b.startswith(r"\experiment")]
    assert sorted(mains) == sorted([r"\rowtext{d1}", r"\result{c1}", r"\answer{q1}", r"\research{m1}", r"\result{c2}"])
    assert set(out) == set(rt.sections_of(p))                    # no section added, none dropped
    assert "introduction" not in rt.complete({"introduction": "An introduction of its own."}, p, bib)


def test_the_writer_may_not_set_out_a_row_another_section_holds(tmp_path):
    p = page(tmp_path)
    bib = rt.bibliography(p, {})
    assert rt.check_prose(r"We prove \result{c1}, and \row{q1} asks the rest.", p, bib, "s2") == []
    why = rt.check_prose(r"We prove \result{c1} and answer \answer{q1}.", p, bib, "s2")
    assert len(why) == 1 and "q1 stands in the margin's section s1" in why[0] and r"\row{q1}" in why[0]
    assert any("c2 stands in the closing section" in w for w in rt.check_prose(r"\result{c2}", p, bib, "s1"))
    assert any("c1 stands in the margin's section s2" in w for w in rt.check_prose(r"\result{c1}", p, bib, "other"))
    assert rt.check_prose(r"\result{c2}", p, bib, "other") == []
    assert any("not a research report" in w for w in rt.check_prose(r"\research{q1}", p, bib, "s1"))


def test_a_research_report_row_has_its_headings_as_subsections_and_its_sources_in_the_bibliography(tmp_path):
    p = page(tmp_path)
    bib = rt.bibliography(p, {})
    assert bib["research-m1-1"]["fields"] == {"title": "Sum-free sets, B. Bedert, 2025", "howpublished": "https://example.org/sum_free/a_1"}
    assert bib["research-m1-2"]["fields"]["howpublished"] == "https://example.org/survey"
    assert bib["research-m1-3"]["fields"] == {"title": "A preprint, 2024", "howpublished": None}
    tex = rt.research_tex(p, "m1")
    assert r"\label{rep-m1}" in tex and "stated in a work" in tex and r"\textsf{q1}" in tex
    assert r"\subsection{Bottom line}" in tex and r"\subsubsection{A remark}" in tex and "Sources" not in tex
    assert r"\cite{research-m1-1}" in tex and r"\cite{research-m1-2,research-m1-3}" in tex and "Verdict" not in tex
    assert r"Its sources: \cite{research-m1-1,research-m1-2,research-m1-3}" in tex
    assert rt.mark_tex(p, "m1") == r"\textit{no mark}" and "[no mark] report" in rt.fact_of(p, "m1")


def test_with_every_row_unplaced_the_report_is_built_as_before(tmp_path):
    flat, gone = page(tmp_path / "a", placed=False), page(tmp_path / "b", removed=True)
    for p in (flat, gone):
        bib = rt.bibliography(p, {})
        assert rt.sections_of(p) == rt.SECTIONS and rt.headings_of(p) == rt.HEADINGS and rt.facts_section(p) == "results"
        assert rt.default_prose(p, bib) == rt.fixed_prose(p, bib) and not any(k.startswith("research-") for k in bib)
    # the same report for a page that never had a section and one whose sections were removed, but for the event it
    # stood at
    strip = lambda t: re.sub(r"at (?:event )?\d+", "", t)
    assert strip(json.dumps(rt.default_prose(flat, rt.bibliography(flat, {})))) == strip(json.dumps(rt.default_prose(gone, rt.bibliography(gone, {}))))
    a = build_files("t", "1", flat.events, info=INFO)["files"]["report/report.tex"].decode()
    b = build_files("t", "1", gone.events, info=INFO)["files"]["report/report.tex"].decode()
    assert strip(a) == strip(b)


def test_a_tutor_page_keeps_its_learning_report():
    p = SimpleNamespace(state={"page": {"kind": "tutor"}, "sections": [{"ref": "s1", "title": "x", "body": [{"row": "k"}], "rows": ["k"]}]},
                        rows=[{"ref": "c1", "id": "k"}], ref_of={"k": "c1"})
    assert rt.sections_of(p) == rt.LEARNING_SECTIONS and rt.headings_of(p) == rt.LEARNING_HEADINGS and rt.facts_section(p) == "exercises"


class Seen(FakeLLM):
    """The canned model, keeping every call's messages."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.seen = []

    async def chat(self, messages, **kw):
        self.seen.append((kw.get("tag"), [dict(m) for m in messages]))
        return await super().chat(messages, **kw)


class Srv:
    """The server's try and final build from the pure parts, the gates applied section by section as the server does."""

    def __init__(self, p):
        self.p, self.drafts, self.finals = p, [], []

    async def draft(self, prose, title):
        self.drafts.append(dict(prose))
        bib = rt.bibliography(self.p, {})
        gates = [f"{k}: {w}" for k, v in prose.items() for w in rt.check_prose(v, self.p, bib, k)]
        return {"gates": gates} if gates else {"gates": [], "errors": [], "pdf": True, "pages": 5}

    async def final(self, prose, title, notes, objections=None):
        self.finals.append({"prose": prose, "notes": notes})
        return {"pages": 7, "pdf": True, "bytes": 1}


def writer_run(tmp_path, placed):
    p = page(tmp_path, placed=placed)
    rid = "rp-1-ab12"
    bus = Bus([*p.events, {"type": "report", "id": rid, "reportId": rid, "status": "requested", "author": "w", "board": "t", "page": "1",
                           "t0": 1, "seq": 990, "ts": 9990}])
    bus.board, bus.http = "t", "http://x"
    keys = rt.sections_of(p)
    outline = json.dumps({"title": "Arcs", "story": "The arc, then the question.", "sections": {k: f"plan of {k}" for k in keys}})
    script = [{"tag": "report.outline", "match": "", "reply": outline},
              # s2 first sets out q1, which s1 holds: refused, then written with its own rows only
              {"tag": "report.section.s2", "match": "", "once": True, "reply": "```latex\nWe answer \\answer{q1}.\n```"},
              {"tag": "report.section.s2", "match": "", "reply": "```latex\nWe start from the arc: \\result{c1}; \\row{q1} is next.\n```"},
              {"tag": "report.critic", "match": "", "reply": json.dumps({"verdict": "agrees", "objections": []})},
              *[{"tag": f"report.section.{k}", "match": "", "reply": "```latex\nText of the section.\n```"} for k in keys if k != "s2"]]
    llm = Seen(script, Ledger())
    srv = Srv(rt.Page("t", "1", bus.log))
    out = asyncio.run(rw.write({"bus": bus, "log": lambda *a: None}, {"id": rid}, llm_for=lambda role: llm, server=srv,
                               budget={"page_calls": 0, "section_turns": 2}))
    return out, llm, srv


def test_the_writer_writes_the_margin_s_sections_and_may_not_change_them(tmp_path):
    out, llm, srv = writer_run(tmp_path, True)
    assert out["status"] == "done"
    seen = lambda tag: next(m for t, m in llm.seen if t == tag)
    system, mat = seen("report.outline")[0]["content"], seen("report.outline")[1]["content"]
    assert "you may not add, drop, merge or reorder sections" in " ".join(system.split()) and '"s2": "<what the section' in system
    assert "[s2] The arc $(1/3, 2/3)$" in mat and "  prose: We start from the arc, defined first." in mat and "[other] Other results: c2" in mat
    assert [c["tag"] for c in llm.calls if c["tag"].startswith("report.section.")][:3] == ["report.section.abstract", "report.section.s2", "report.section.s2"]
    s2 = seen("report.section.s2")
    assert "This report follows the page's margin" in s2[0]["content"] and r"\research{m1}" in s2[0]["content"]
    assert "whose rows are, in order: d1, c1." in s2[1]["content"]
    assert "q1 stands in the margin's section s1" in next(m for t, m in llm.seen[::-1] if t == "report.section.s2")[-1]["content"]
    assert "abstract | s2 | s1 | other | conclusion" in seen("report.critic")[0]["content"]
    final = srv.finals[-1]["prose"]
    assert set(final) == set(rt.sections_of(srv.p)) and final["s2"].startswith("We start from the arc")


def test_the_writer_of_a_page_with_no_section_is_told_what_it_was_told_before(tmp_path):
    out, llm, _ = writer_run(tmp_path, False)
    system, mat = next(m for t, m in llm.seen if t == "report.outline")[:2]
    assert system["content"].startswith(REPORT_OUTLINE.replace("{shape}", REPORT_SHAPE).replace("{sections}", REPORT_SECTIONS_JSON).split("{interview}")[0])
    assert "The page's margin" not in mat["content"]
    section = next(m for t, m in llm.seen if t.startswith("report.section."))
    assert REPORT_RESULTS_NOTE in section[0]["content"] and "{sections_note}" in REPORT_SECTION
