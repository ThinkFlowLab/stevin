"""The parsers of a page's papers (corpus/parsers/), on committed fixtures, through the same functions the
sandbox runs; PDF, PostScript and the photograph go through the real sandbox in tests/test_parsers_slow.py."""

import gzip
import io
import tarfile
from pathlib import Path

import pytest

from corpus.parse import program
from corpus.parsers import docx, html, latex
from corpus.parsers.common import paragraphs

FIX = Path(__file__).parent / "fixtures" / "papers"


def labels(pages):
    return [p.get("label") for pg in pages for p in pg["paragraphs"] if p.get("label")]


def tar(files: dict[str, bytes], *, gz=True) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if gz else "w") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def src_files():
    d = FIX / "sumfree-src"
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*.tex")}


def test_every_program_is_one_file_with_its_main_called():
    for mods in (("pdf",), ("html",), ("docx",), ("latex",), ("pdf", "render")):
        code = program(*mods)
        compile(code, "main.py", "exec")
        assert code.rstrip().endswith("main()") and "def paragraphs" in code


def test_paragraphs_carry_their_source():
    ps = paragraphs("one line\nand more\n\nsecond block", source="reading")
    assert [p["text"] for p in ps] == ["one line\nand more", "second block"] and {p["source"] for p in ps} == {"reading"}


def test_latex_numbers_results_as_the_pdf_prints_them():
    pages, meta = latex.parse(latex.unpack(tar(src_files())))
    assert labels(pages) == ["Section 1", "Definition 1.1", "Conjecture", "Section 2", "Lemma 2.1", "Theorem 2.2",
                             "Section A", "Corollary A.1"]
    texts = [p["text"] for pg in pages for p in pg["paragraphs"]]
    assert any(t.startswith("Lemma 2.1 (Erd") for t in texts)
    assert any("see Definition~1.1" in t for t in texts), "a \\ref becomes the number"
    assert any("By Lemma~2.1" in t for t in texts)
    assert not any("a comment that must not appear" in t or "\\appendix" in t for t in texts)
    assert meta["title"] == "Sum-free sets in abelian groups" and meta["authors"] == ["A. Author", "B. Writer"]
    assert "\\newcommand{\\N}{\\mathbb{N}}" in meta["macros"] and len(meta["references"]) == 2
    assert "arXiv:2502.08624" in pages[-1]["text"] and pages[-1]["paragraphs"][0]["kind"] == "reference"
    assert all(p["source"] == "text" for pg in pages for p in pg["paragraphs"])
    for pg in pages:                             # offsets index the page's text, as verify_passage expects
        for p in pg["paragraphs"]:
            assert pg["text"][p["start"]:p["end"]] == p["text"]


def test_a_plain_tex_and_a_gzipped_tex_read_the_same():
    plain = latex.unpack((FIX / "sumfree.tex").read_bytes())
    gz = latex.unpack(gzip.compress((FIX / "sumfree.tex").read_bytes()))
    assert list(plain.values()) == list(gz.values())
    pages, _ = latex.parse(plain)
    assert "Lemma 2.1" in labels(pages), "the \\input that is missing leaves the rest readable"


def test_a_tarball_whose_member_leaves_the_archive_is_refused():
    for bad in ("../evil.tex", "/etc/evil.tex", "a/../../evil.tex"):
        with pytest.raises(latex.Refused, match="leaves the archive"):
            latex.unpack(tar({"ms.tex": b"\\documentclass{article}", bad: b"x"}))


def test_a_tar_bomb_stops_at_the_limit(monkeypatch):
    monkeypatch.setattr(latex, "MAX_BYTES", 1000)
    with pytest.raises(latex.Refused, match="once unpacked"):
        latex.unpack(tar({"ms.tex": b"\\documentclass{article}", "big.tex": b"x" * 2000}))
    with pytest.raises(latex.Refused, match="once unpacked"):
        latex.unpack(gzip.compress(b"x" * 5000))
    monkeypatch.setattr(latex, "MAX_BYTES", 10**6)
    monkeypatch.setattr(latex, "MAX_MEMBERS", 3)
    with pytest.raises(latex.Refused, match="members"):
        latex.unpack(tar({f"f{i}.tex": b"x" for i in range(5)}))


def test_links_in_a_tarball_are_never_followed():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("ms.tex")
        data = b"\\documentclass{article}\\begin{document}\\input{secret}\\end{document}"
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("secret.tex")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    files = latex.unpack(buf.getvalue())
    assert "secret.tex" not in files


def test_html_keeps_the_tex_of_its_formulas_and_drops_the_rest():
    texts, title = html.text_pages((FIX / "page.html").read_text())
    assert title == "Sum-free sets · lecture notes"
    whole = "\n".join(texts)
    assert "Lemma 3.1. Every set of $n$ nonzero integers has a sum-free subset of size more than $n/3$." in " ".join(whole.split())
    assert "$$\\frac{1}{3} + o(1)$$" in whole and "$x^2 + y^2 = z^2$ has solutions" in " ".join(whole.split())
    for gone in ("drop me", "Home", "x2+y2=z2", "© 2026", "font: 16px"):
        assert gone not in whole
    assert len(texts) == 2, "one page per top-level heading"


def test_docx_reads_office_math_as_latex(tmp_path, monkeypatch):
    texts, meta = docx.read(FIX / "notes.docx")
    assert meta == {"title": "Notes on sums", "authors": ["A. Colleague"]}
    assert "Lemma 1.2. The sum of the first n integers is $\\frac{n(n+1)}{2}$ and the sum of squares is at most ${n}^{3}$ ." in " ".join(texts[0].split())
    assert "$$\\sqrt{2}∉ℚ$$" in texts[1].replace(" ", "")
    assert len(texts) == 2 and texts[1].startswith("Square roots")


def test_a_result_stated_inside_a_proof_stands_on_its_own():
    """Bedert 2502.08624 states Lemma 7.4 to 7.14 inside the proof of Theorem 7.3; the LaTeX parser
    keeps every one of them as a result."""
    src = (b"\\documentclass{article}\\newtheorem{theorem}{Theorem}[section]\\newtheorem{lemma}[theorem]{Lemma}"
           b"\\begin{document}\\section{A}\\begin{theorem}Big.\\end{theorem}\\begin{proof}First we need\\begin{lemma}Small.\\end{lemma}"
           b"\\begin{proof}Easy.\\end{proof}and then we are done.\\end{proof}\\begin{lemma}After.\\end{lemma}\\end{document}")
    pages, _ = latex.parse(latex.unpack(src))
    paras = [(p.get("label"), p.get("kind"), p["text"]) for pg in pages for p in pg["paragraphs"]]
    assert [l for l, *_ in paras if l and not l.startswith("Section")] == ["Theorem 1.1", "Lemma 1.2", "Lemma 1.3"]
    assert ("Lemma 1.2", "result", "Lemma 1.2. Small.") in paras
    assert any(k == "proof" and "and then we are done" in t for _, k, t in paras)


def test_authors_spaced_by_quad_with_marks_are_names():
    # arXiv:2601.08297 (Demystifying-slash-pattern): one \author of eight names spaced by \quad
    src = (r"\documentclass{article}\title{Slash}\author{Yuan Cheng\textsuperscript{1,$\ast$}\quad Fengzhuo Zhang"
           r"\textsuperscript{1,$\ast$,$\dagger$} \\\quad Chao Du\thanks{Sea {AI} Lab}\and A.~Writer$^{2}$, B. Author"
           "\n% National University of Singapore\n}\\begin{document}\\maketitle Text.\\end{document}").encode()
    _, meta = latex.parse(latex.unpack(tar({"main.tex": src})))
    assert meta["authors"] == ["Yuan Cheng", "Fengzhuo Zhang", "Chao Du", "A. Writer", "B. Author"]
    assert meta["title"] == "Slash"


def test_a_title_in_font_commands_and_names_joined_by_an_ampersand():
    # arXiv:2103.11389: the title inside bold, small capitals and a size, two names joined by an escaped ampersand,
    # the affiliation on a line of its own
    src = (r"\documentclass{article}\title{\textbf{{\scshape \large Formal verification of Zagier's one-sentence proof}}}"
           r"\author{Guillaume Dubach\footnote{g@example.org} \ \& Fabian Mühlböck\footnote{f@example.org} \\ IST Austria}"
           r"\begin{document}\maketitle Text.\end{document}").encode()
    _, meta = latex.parse(latex.unpack(tar({"main.tex": src})))
    assert meta["title"] == "Formal verification of Zagier's one-sentence proof"
    assert meta["authors"] == ["Guillaume Dubach", "Fabian Mühlböck"]


def test_a_titles_mathematics_stays_and_names_on_several_lines_stay_names():
    src = (r"\documentclass{article}\title{On \emph{sum-free} sets in $\mathbb{Z}/p\mathbb{Z}$\\ \Large and {\bf beyond}}"
           r"\author{A. Author \and B. Writer \\ C. Third, D. Fourth}\begin{document}\maketitle Text.\end{document}").encode()
    _, meta = latex.parse(latex.unpack(tar({"main.tex": src})))
    assert meta["title"] == r"On sum-free sets in $\mathbb{Z}/p\mathbb{Z}$ and beyond"
    assert meta["authors"] == ["A. Author", "B. Writer", "C. Third", "D. Fourth"]


def test_latex_accents_in_names_and_titles_are_letters():
    # names as arXiv's sources write them: a control space after an initial, accents as commands
    src = (r"\documentclass{article}\title{Fonctions \`a la Poincar\'e, \c{c}a et \o}"
           r"\author{H.\ Andr\'eka \and Fabian M\"{u}hlb\"ock \and P. Erd\H{o}s \and J.~Ne\v set\v ril \and B. Sch\^one}"
           r"\begin{document}\maketitle Text.\end{document}").encode()
    _, meta = latex.parse(latex.unpack(tar({"main.tex": src})))
    assert meta["title"] == "Fonctions à la Poincaré, ça et ø"
    assert meta["authors"] == ["H. Andréka", "Fabian Mühlböck", "P. Erdős", "J. Nešetřil", "B. Schône"]


def test_cref_names_the_kind_lists_are_text_and_the_papers_own_package_is_read():
    # arXiv:2601.08297: "Under the same conditions of F.10", an enumerate typeset as a formula, \cD unknown
    src = (r"\documentclass{article}\usepackage{amsmath}\usepackage{mine}\newtheorem{lemma}{Lemma}"
           r"\newtheorem{corollary}[lemma]{Corollary}\begin{document}"
           r"\begin{lemma}\label{lem:a} Let $\cD$ be given.\end{lemma}"
           r"\begin{corollary} By \Cref{lem:a} and \ref{lem:a}: \begin{enumerate}[leftmargin=*]\item $x$ \item $y$\end{enumerate}"
           r"\begin{itemize}\item[(a)] one\end{itemize}\end{corollary}\end{document}").encode()
    _, meta = latex.parse(latex.unpack(tar({"main.tex": src, "mine.sty": rb"\newcommand{\cD}{\mathcal{D}}"})))
    pages, _ = latex.parse(latex.unpack(tar({"main.tex": src, "mine.sty": rb"\newcommand{\cD}{\mathcal{D}}"})))
    texts = [p["text"] for pg in pages for p in pg["paragraphs"]]
    cor = next(t for t in texts if t.startswith("Corollary 2"))
    assert "By Lemma 1 and 1:" in cor
    assert "\n(1) $x$" in cor and "\n(2) $y$" in cor and "\n(a) one" in cor and "\\item" not in cor and "enumerate" not in cor
    assert "\\newcommand{\\cD}{\\mathcal{D}}" in meta["macros"]


def test_a_papers_macros_are_expanded_when_it_is_read():
    # arXiv:2601.08297: \xbq, \pit, \esb copied into rows that neither KaTeX nor a model could read
    sty = rb"\newcommand{\cD}{\mathcal{D}}\newcommand{\vb}{\mathbf{v}}"
    src = (r"""\documentclass{article}\usepackage{mine}\usepackage{acronym}
\newcommand{\xb}{\mathbf{x}}
\newcommand\xbq{\xb_{\mathrm{q}}}
\newcommand{\attn}{S}
\newcommand{\pr}[2][\mathbb{P}]{#1\left[#2\right]}
\DeclareMathOperator*{\argmax}{arg\,max}
\def\nrm#1{\|#1\|}
\newcommand{\RM}[1]{\left(\romannumeral#1\right)}
\newcommand{\URM}[1]{\uppercase\expandafter{\romannumeral#1}}
\makeatletter\newcommand{\odd}{\@ifnextchar[\a\b}\makeatother
\acrodef{rope}[RoPE]{Rotary Position Embedding}
\newtheorem{lemma}{Lemma}
\begin{document}
\begin{lemma}\label{l} Let $\cD$ be given, $\xbq=\vb_k$, $\pr{A}$ and $\pr[Q]{B}$, $\argmax_x \nrm{x}$,
$\frac{\partial\attn}{\partial x}$, $\RM{2}$ and \URM{4}; \ac{rope} and \acl{rope}; \odd stays.\end{lemma}
\end{document}""").encode()
    pages, meta = latex.parse(latex.unpack(tar({"main.tex": src, "mine.sty": sty})))
    lemma = next(p["text"] for pg in pages for p in pg["paragraphs"] if p.get("label") == "Lemma 1")
    for want in (r"$\mathcal{D}$", r"$\mathbf{x}_{\mathrm{q}}=\mathbf{v}_k$", r"$\mathbb{P}\left[A\right]$", r"$Q\left[B\right]$",
                 r"\operatorname*{arg\,max}_x \|x\|", r"\partial S}{\partial x}", r"\left(\mathrm{ii}\right)", r"\mathrm{IV}",
                 "RoPE and Rotary Position Embedding", r"\odd stays"):
        assert want in lemma, (want, lemma)
    assert "\\newcommand" not in lemma and "\\acrodef" not in "".join(p["text"] for pg in pages for p in pg["paragraphs"])
