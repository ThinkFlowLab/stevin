"""Artifact mode: the report's LaTeX from the record, its gates, the bundle and its
manifest, the figures. On the synthetic arc page of test_archive and on a recorded page; no TeX, no sandbox."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

from server import report_tex as rt
from server.archive import archive_files
from server.report_build import build_files, finish, what_is
from server.report_figures import strokes_pdf
from server.store import parse_log
from tests.test_archive import INFO, page_events
from conftest import as_driver

ROOT = Path(__file__).resolve().parent.parent


def test_text_from_the_page_is_escaped_and_its_mathematics_kept():
    assert rt.tex_text("50% of #1 & a_b") == r"50\% of \#1 \& a\_b"
    assert rt.tex_text("for $x \\in ℝ$, `Nat.succ` **is** fine") == r"for $x \in ℝ$, \texttt{Nat.succ} \textbf{is} fine"
    assert rt.tex_text("$$\\int_0^1 f$$") == r"\[\int_0^1 f\]"
    # a formula that reads a file, or would not compile, is set as text
    assert rt.tex_text("$\\input{/etc/passwd}$").startswith(r"\texttt{")
    assert rt.tex_text("$x^^5cinput$").startswith(r"\texttt{")
    assert rt.tex_text("${x$").startswith(r"\texttt{")
    assert "[U+16A0]" in rt.tex_text("ᚠ")                            # a character no font here has
    assert rt.esc("é—ℝ") == "é—ℝ"                                     # utf8 and the style's declarations know these


def test_clip_never_cuts_a_formula():
    s = "The integral is $\\int_0^1 6x^3\\,dx = 3/2$ indeed."
    assert rt.clip(s, 30) == "The integral is…"
    assert rt.clip(s, 200) == s


def test_lean_keeps_indentation_and_unicode():
    t = rt.lean_tex("theorem t : ∀ x : ℕ, x ≤ x := by\n  intro x\n  exact le_refl _")
    assert r"\hspace*{1em}intro\ x" in t and "∀" in t and r"le\_refl\ \_" in t


def _page(tmp_path, **kw):
    return rt.Page("t", "1", page_events(tmp_path, **kw))


def test_the_gates_refuse_what_could_say_more_than_the_record(tmp_path):
    p = _page(tmp_path)
    bib = rt.bibliography(p, {})
    ok = r"We show \result{c1}, cf.\ \row{c1} and \cite{mathlib}; see Section~\ref{sec-results}."
    assert rt.check_prose(ok, p, bib) == []
    bad = {r"\result{c9}": "no row c9", r"\cite{bedert2025}": "not in the bibliography", r"\fig{c1}": "not a diagram",
           r"\begin{theorem}x\end{theorem}": "never by hand", r"\input{/etc/passwd}": r"\input",
           r"\immediate\write18{rm -rf ~}": r"\write", r"c1 is \textsf{proved}": "a mark is typeset only",
           r"\def\row{x}": r"\def", r"\end{document}": r"\end", "^^5c": "^^", r"{": "unbalanced", r"\stevinmark{proved}": "stevinmark"}
    for text, why in bad.items():
        got = rt.check_prose(text, p, bib)
        assert any(why in g for g in got), (text, got)


def test_marks_in_the_report_are_the_folds(tmp_path):
    proved = build_files("t", "1", page_events(tmp_path), info=INFO)
    tex = proved["files"]["report/report.tex"].decode()
    assert r"\begin{stevinresult}{Claim c1}{\stevinmark{proved} + \stevinmark{known}}" in tex
    assert r"\begin{proofsketch}" in tex and "Two cases on the floor" in tex
    assert r"Appendix~\ref{lean-c1}" in tex and r"\label{lean-c1}" in tex
    refused = build_files("t", "1", page_events(tmp_path / "b", accepted=False), info=INFO)
    tex = refused["files"]["report/report.tex"].decode()
    assert r"{Claim c1}{\stevinmark{known}}" in tex and r"\begin{proofsketch}" not in tex


def test_prose_that_fails_a_gate_is_refused_whole(tmp_path):
    prose = {"introduction": r"\result{c1} \cite{nobody}"}
    try:
        build_files("t", "1", page_events(tmp_path), info=INFO, prose=prose)
    except ValueError as e:
        assert "introduction" in str(e) and "nobody" in str(e)
    else:
        raise AssertionError("refused prose went through")


def test_the_bundle_carries_the_archives_lean_and_a_manifest_recheck_reads(tmp_path):
    events = page_events(tmp_path)
    built = build_files("t", "1", events, info=INFO)
    files = finish(built, b"%PDF-1.4 fake", compile_note={"pages": 3})
    archive = archive_files("t", "1", events, INFO, {})
    for path, data in archive.items():
        if path.startswith("lean/"):
            assert files[path] == data, path
    manifest = json.loads(files["manifest.json"])
    assert set(manifest["files"]) == set(files) - {"manifest.json"}
    for path, meta in manifest["files"].items():
        assert hashlib.sha256(files[path]).hexdigest() == meta["sha256"], path
    assert manifest["certificates"][0]["solutionFile"] == "lean/Solutions/Arc.lean" and manifest["kind"] == "report"
    for name in ("report.pdf", "report/report.tex", "report/refs.bib", "report/stevin.sty", "report/build.sh", "README.md"):
        assert name in files, name
    bib = files["report/refs.bib"].decode()
    keys = {line.split("{", 1)[1].rstrip(",") for line in bib.splitlines() if line.startswith("@")}
    assert keys == {"cite-2502-08624", "lean4", "mathlib", "comparator"}           # the verified citation and the tools, nothing else
    assert "985d97018f12" in bib and "v4.33.0-rc2" in files["README.md"].decode()


def test_a_recorded_page_with_a_proof_figures_and_experiments():
    """The recorded sum-free page, with a proof, figures and experiments."""
    events = parse_log((ROOT / "tests" / "fixtures" / "ink" / "sum-free-1.jsonl").read_text())
    built = build_files("sum-free", "1", events)
    tex = built["files"]["report/report.tex"].decode()
    assert tex.startswith(r"\documentclass") and tex.rstrip().endswith(r"\end{document}")
    for sec in rt.HEADINGS.values():
        assert rf"\section{{{sec}}}" in tex


def test_experiment_programs_are_bundled_byte_exact(tmp_path):
    events = page_events(tmp_path) + [
        {"type": "evidence", "id": "ev-1", "claimId": "c-arc", "purpose": "refute", "status": "no counterexample", "text": "none up to 10^4",
         "code": "print('{\"ok\": true}')\n", "stdout": "{\"ok\": true}\n", "language": "python", "sandbox": {"wallS": 0.4}, "seq": 990},
        {"type": "evidence", "id": "ev-2", "claimId": "c-arc", "purpose": "test", "status": "inconclusive", "text": "gp",
         "code": "print(1)", "stdout": "1", "language": "gp", "seq": 991}]
    built = build_files("t", "1", events, info=INFO)
    f = built["files"]
    assert f["experiments/c1/1-refute-no-counterexample.py"] == b"print('{\"ok\": true}')\n"
    assert f["experiments/c1/1-refute-no-counterexample.out.txt"] == b"{\"ok\": true}\n"
    assert "experiments/c1/2-test-inconclusive.gp" in f and "experiments/run.py" in f and b"sympy" in f["experiments/requirements.txt"]
    tex = f["report/report.tex"].decode()
    assert r"\caption{Experiments on \textsf{c1}" in tex
    assert what_is("experiments/c1/2-test-inconclusive.gp") == "a program the Experimenter ran on c1"


def test_a_figure_is_its_ink_as_a_vector_pdf():
    pdf = strokes_pdf([{"colour": "blue", "points": [[10, 10], [110, 60]]}, {"colour": "nope", "weight": 2, "points": [[5, 5]]}])
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF") and b"0.122 0.373 0.659 RG" in pdf
    assert strokes_pdf([]) is None


async def test_report_route_without_a_sandbox(aiohttp_client, tmp_path, monkeypatch):
    import server.app as sa
    from server.app import make_app

    async def info(url):
        return INFO
    monkeypatch.setattr(sa, "kernel_info", info)
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    client = await aiohttp_client(app)
    assert (await client.get("/api/pages/t/1/report.zip")).status == 404
    page_events(tmp_path)
    app["pages"].stores.clear()
    r = await client.get("/api/pages/t/1/report.zip")
    assert r.status == 200 and 'filename="t-1-report-' in r.headers["Content-Disposition"]
    assert "X-Report-Pages" not in r.headers and "sandbox" in r.headers["X-Report-Why"]      # what the button says on the strip
    with zipfile.ZipFile(io.BytesIO(await r.read())) as z:
        names = {n.split("/", 1)[1] for n in z.namelist()}
        manifest = json.loads(z.read("t-1-report/manifest.json"))
    assert "report/report.tex" in names and "report.pdf" not in names and "lean/Solutions/Arc.lean" in names
    assert "sandbox" in manifest["compile"]["why"]


# ---- camera-ready figures ----

def test_the_timeline_is_drawn_from_the_record_with_long_pauses_cut_out():
    from server.report_figures import segments, timeline_items, timeline_pdf
    t = 1_791_820_000_000
    events = [{"type": "stroke", "id": "s1", "ts": t, "points": [[1, 1]]},
              {"type": "say", "id": "y1", "ts": t + 60_000, "text": "hi"},
              {"type": "told", "id": "t1", "agent": "Chair", "lane": "chair", "ts": t + 70_000, "seconds": 8.0, "status": "replied"},
              {"type": "told", "id": "t2", "agent": "Formaliser", "lane": "formal", "ts": t + 3 * 3_600_000, "seconds": 600.0, "status": "failed: x"},
              {"type": "request", "id": "q1", "author": "chair", "ts": t + 61_000},            # the Chair's tap is not the mathematician's
              {"type": "figure", "id": "f1", "ts": t + 5}]
    items = timeline_items(events)
    assert [(i["lane"], i["what"]) for i in items] == [("Mathematician", "ink"), ("Mathematician", "say"), ("Chair", "chair"), ("Formaliser", "fail")]
    assert len(segments(items)) == 2                                   # three hours apart: the pause is cut out
    pdf = timeline_pdf(events)
    assert pdf.startswith(b"%PDF") and b"/Helvetica" in pdf and b"(Formaliser) Tj" in pdf
    assert timeline_pdf([{"type": "view", "ts": t}]) is None


def test_a_plot_drawn_again_is_kept_only_when_it_makes_the_same_ink():
    from server.figures import cut
    from server.report_build import same_ink
    fig = {"width": 100.0, "height": 50.0, "polylines": [{"colour": "blue", "points": [[0, 0], [100, 50]]},
                                                         {"colour": "red", "dash": True, "points": [[0, 50], [100, 0]]}]}
    at = {"x": 40.0, "y": 300.0, "scale": 1.2346}
    placed = {"width": 100.0, "height": 50.0, "at": at, "strokes": cut(fig, at["x"], at["y"], 1.23456)}   # the record's scale is rounded
    assert same_ink(fig, placed)
    moved = {**fig, "polylines": [fig["polylines"][0], {"colour": "red", "dash": True, "points": [[0, 40], [100, 0]]}]}
    assert not same_ink(moved, placed)
    assert not same_ink({**fig, "polylines": [{**fig["polylines"][0], "colour": "green"}, fig["polylines"][1]]}, placed)
    assert not same_ink(None, placed) and not same_ink({**fig, "width": 120.0}, placed)


def test_the_mathematicians_hand_and_the_timeline_go_into_the_report(tmp_path):
    events = page_events(tmp_path)
    built = build_files("t", "1", events, info=INFO, prose={"results": r"\ink{c1} \resultstable \howworked"})
    f, tex = built["files"], built["files"]["report/report.tex"].decode()
    assert f["report/ink-c1.pdf"].startswith(b"%PDF") and r"{ink-c1.pdf}" in tex and "in the mathematician's hand" in tex
    assert f["report/timeline.pdf"].startswith(b"%PDF") and r"\label{fig-timeline}" in tex
    assert what_is("report/plot-f2.pdf") == "the plot of row f2, drawn again by its program"
    p = rt.Page("t", "1", events)
    bib = rt.bibliography(p, {})
    assert rt.check_prose(r"\ink{c1}", p, bib) == []
    p.by_ref["c1"] = {**p.by_ref["c1"], "strokeIds": []}
    assert any("no handwriting" in w for w in rt.check_prose(r"\ink{c1}", p, bib))


# ---- the routes of a written report ----

async def test_report_routes_ask_stop_go_draft_and_keep(aiohttp_client, tmp_path, monkeypatch):
    import server.app as sa
    from server.app import make_app

    async def info(url):
        return INFO
    monkeypatch.setattr(sa, "kernel_info", info)
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    client = await aiohttp_client(app)
    page_events(tmp_path)
    app["pages"].stores.clear()
    monkeypatch.setattr(sa, "ensure_driver", lambda *a, **k: _none())
    r = await client.post("/api/pages/t/1/reports", json={"action": "write"})
    assert r.status == 201
    rid = (await r.json())["id"]
    assert (await client.post("/api/pages/t/1/reports", json={"action": "write"})).status == 409       # one at a time
    assert (await client.post("/api/pages/t/1/reports", json={"action": "go"})).status == 404          # nothing is asking
    agents = as_driver(client)
    assert (await client.post("/api/pages/t/1/reports", json={"action": "write"}, headers=agents)).status == 403
    # the writer's draft: the gates first, then the compile (none here: no sandbox)
    got = await (await client.post(f"/api/pages/t/1/reports/{rid}/try", json={"prose": {"results": r"\result{c9}"}}, headers=agents)).json()
    assert any("no row c9" in g for g in got["gates"])
    got = await (await client.post(f"/api/pages/t/1/reports/{rid}/try", json={"prose": {"results": r"\result{c1}"}}, headers=agents)).json()
    assert got["gates"] == [] and "sandbox" in got["why"]
    assert (await client.post(f"/api/pages/t/1/reports/{rid}/try", json={"prose": {}})).status == 403    # a browser may not
    # the final build, kept beside the page's log and served
    r = await client.put(f"/api/pages/t/1/reports/{rid}", json={"prose": {"introduction": r"We look at \row{c1}."}, "title": "Arcs",
                                                                 "notes": {"conclusion": ["The Critic, an open objection: x"]}}, headers=agents)
    assert r.status == 200 and (await r.json())["bytes"] > 0
    r = await client.get(f"/api/pages/t/1/reports/{rid}/bundle.zip")
    assert r.status == 200
    with zipfile.ZipFile(io.BytesIO(await r.read())) as z:
        tex = z.read("t-1-report/report/report.tex").decode()
    assert r"\title{Arcs}" in tex and "We look at" in tex and "The Critic, an open objection: x" in tex
    assert r"\begin{stevinresult}{Claim c1}" in tex                     # left out by the writer, put in by code
    assert (await client.get(f"/api/pages/t/1/reports/{rid}/report.pdf")).status == 404             # no TeX here: no PDF
    # a second tap stops it; the fold says so
    assert (await client.post("/api/pages/t/1/reports", json={"action": "stop"})).status == 200
    reps = (await (await client.get("/api/pages/t/1/reports")).json())["reports"]
    assert reps[-1]["id"] == rid and reps[-1]["stopAsked"]


async def _none():
    return None


def test_a_fact_is_typeset_once_and_named_again_as_a_pointer(tmp_path):
    events = page_events(tmp_path)
    prose = {"introduction": r"We show \result{c1}.", "results": r"\resultstable \result{c1} \howworked", "conclusion": r"So \result{c1}."}
    tex = build_files("t", "1", events, info=INFO, prose=prose)["files"]["report/report.tex"].decode()
    assert tex.count(r"\begin{stevinresult}{Claim c1}") == 1 and tex.count(r"\pageref{res-c1}") == 2
    assert tex.count(r"\label{tab-jobs}") == 1
    p = rt.Page("t", "1", events)
    bib = rt.bibliography(p, {})
    assert any("only in the results" in w for w in rt.check_prose(r"\howworked", p, bib, "discussion"))
    assert any("names rows with" in w for w in rt.check_prose(r"\result{c1}", p, bib, "abstract"))
    assert rt.check_prose(r"\row{c1} \cite{mathlib}", p, bib, "abstract") == []


def test_the_report_does_not_name_the_machine_that_ran_the_kernel(tmp_path):
    events = page_events(tmp_path)
    for e in events:
        if e.get("type") == "certificate":
            e["machine"] = "the-worker"
    p = rt.Page("t", "1", events)
    assert "the-worker" not in p.by_ref["c1"]["smallPrint"]          # the fold names the toolchain, never the machine
    tex = build_files("t", "1", events, info=INFO)["files"]["report/report.tex"].decode()
    assert "the-worker" not in tex


def test_the_critic_and_the_writer_read_a_citation_by_its_title(tmp_path):
    # a citation shown as "[comparator: ?]" draws the Critic's objection that nothing in the record says so
    p = rt.Page("t", "1", page_events(tmp_path))
    bib = rt.bibliography(p, {})
    said = rt.plain(r"checked by comparator \cite{comparator}", p, bib)
    assert "checking a proof against a frozen statement" in said and ": ?]" not in said
    assert "certificate check (comparator" in rt.fact_of(p, "c1")


def test_an_open_objection_is_a_footnote_on_the_sentence_it_quotes(tmp_path):
    events = page_events(tmp_path)
    prose = {"related": r"We cite \cite{mathlib}. The conjecture that every arc reaches $1$ is open; so we stop. Nothing else.",
             "discussion": r"A sentence nobody quoted."}
    objs = [{"section": "related", "quote": "the conjecture that every arc reaches 1 is open", "text": "No row says so."},
            {"section": "discussion", "quote": "a sentence that is not there at all, about something else", "text": "Elsewhere."}]
    tex = build_files("t", "1", events, info=INFO, prose=prose, objections=objs)["files"]["report/report.tex"].decode()
    assert r"is open; so we stop.\footnote{The Critic objects: No row says so.} Nothing else." in tex
    assert "The Critic, an open objection: “a sentence that is not there" in tex      # not found: under its section


async def test_a_report_without_tex_is_refused_before_anything_is_spent(aiohttp_client, tmp_path, monkeypatch):
    # the sandbox says it has no pdflatex: the Report button and the Chair are refused before a model is asked (R-137);
    # asked for knowingly, the sources come without the PDF
    import server.app as sa
    from server.app import make_app

    async def info(url):
        return {**INFO, "tex": False}
    monkeypatch.setattr(sa, "kernel_info", info)
    monkeypatch.setattr(sa, "report_sandbox", lambda app: object())
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    client = await aiohttp_client(app)
    page_events(tmp_path)
    app["pages"].stores.clear()
    monkeypatch.setattr(sa, "ensure_driver", lambda *a, **k: _none())
    r = await client.post("/api/pages/t/1/reports", json={"action": "write"})
    d = await r.json()
    assert r.status == 409 and d["noTex"] is True and "./stevinctl setup tex" in d["error"]
    assert not app["pages"].store("t", "1").state()["reports"]                       # nothing was asked for
    r = await client.post("/api/pages/t/1/reports", json={"action": "write", "sources": True})
    assert r.status == 201
    assert app["pages"].store("t", "1").state()["reports"][-1]["status"] == "requested"
    assert (await sa.tex_missing(app)) == sa.NO_TEX
