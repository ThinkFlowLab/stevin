"""Artifact mode: the report's LaTeX from the record, its gates, the bundle and its
manifest, the figures. On the synthetic arc page of test_archive and on a recorded page; no TeX, no sandbox."""

import hashlib
import io
import json
import random
import re
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

from server import report_tex as rt
from server.archive import archive_files
from server.report_build import build_files, finish, what_is
from server.report_figures import strokes_pdf
from server.store import parse_log
from tests import test_tutor_gap as gap
from tests.test_archive import INFO, page_events
from tests.test_prose import recorded_prose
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
    # after \\ a line that starts with a bracket or a star is its own text, not the line break's argument
    assert rt.lean_tex("[simp] x\n* y\n  [z]") == "\\begin{leancode}\n{}[simp]\\ x\\\\\n{}*\\ y\\\\\n\\hspace*{1em}[z]\n\\end{leancode}"
    # a tab is spaces, to the next fourth column: TeX would look past it for the line break's bracket or star
    assert rt.lean_tex("a\n\t[b]\n\t*c\n \t[d]\ne\tf") == ("\\begin{leancode}\na\\\\\n\\hspace*{2em}[b]\\\\\n\\hspace*{2em}*c\\\\\n"
                                                         "\\hspace*{2em}[d]\\\\\ne\\ \\ \\ f\n\\end{leancode}")
    assert "\n\\hspace*{2em}[1,\\ 2],\\\\\n" in rt.tex_prose("```python\nxs = [\n\t[1, 2],\n]\n```")


# ---- the page's text: inline Markdown (tex_text), block Markdown (tex_prose), not Markdown (tex_plain) ----

def test_the_inline_marks_of_a_field():
    assert rt.tex_text("*em* and **strong** and ***both*** and `code`") == r"\emph{em} and \textbf{strong} and \emph{\textbf{both}} and \texttt{code}"
    assert rt.tex_text("5 \\* 3, snake\\_case, \\#1, a &lt; b, x_i * y_i, 2*3, simp [*]") == \
        r"5 * 3, snake\_case, \#1, a \textless{} b, x\_i * y\_i, 2*3, simp [*]"
    assert rt.tex_text("\\textbf{Claim $x$.} \\emph{so} \\underline{u} \\texttt{t_1} \\textsc{Plain} \\textcolor{red}{warm} \\ac{dna}") == \
        r"\textbf{Claim $x$.} \emph{so} \underline{u} \texttt{t\_1} Plain warm DNA"
    # raw HTML is text; an image is its words and its address, never a picture
    assert rt.tex_text("a <b>bold</b> ![plot](https://example.org/p.png)") == \
        r"a \textless{}b\textgreater{}bold\textless{}/b\textgreater{} !plot (\texttt{https:/\allowbreak{}/\allowbreak{}example.\allowbreak{}org/\allowbreak{}p.\allowbreak{}png})"


def test_a_link_is_its_text_and_its_address_and_never_a_command():
    got = rt.tex_text("[the bound](https://example.org/a_b), <https://example.org>, <me@example.org>, [js](javascript:alert(1))")
    assert got == (r"the bound (\texttt{https:/\allowbreak{}/\allowbreak{}example.\allowbreak{}org/\allowbreak{}a\_\allowbreak{}b}), "
                   r"https://example.org, me@example.org, [js](javascript:alert(1))")
    assert not re.search(r"\\(href|url|includegraphics)\b", got)
    assert rt.tex_text("[l](https://example.org/a)", flat=True) == r"l (\texttt{https://example.org/a})"


def test_line_breaks_and_paragraphs_of_a_field():
    assert rt.tex_text("one\ntwo  \nthree\\\nfour\n\nfive\n\n\n\nsix") == "one\ntwo\nthree\nfour\n\n\\noindent five\n\n\\noindent six"
    assert rt.tex_text("\n\na\n\n") == "a" and rt.tex_text("") == "" and rt.tex_text(None) == ""
    assert rt.tex_text("**bold\n\nacross**") == "\\textbf{bold\nacross}"                 # no paragraph ends inside an argument
    assert rt.tex_text("a\n\nb $$x$$ c", flat=True) == "a\nb $x$ c"                       # a caption, a title: one paragraph, no display
    # a character reference for a line end is a space: it ends no line, so it leaves no blank line in an argument or a title
    assert rt.tex_text("**a&NewLine;&NewLine;b**") == r"\textbf{a  b}" == rt.tex_text("**a&#13;&#13;b**") == rt.tex_text("**a&#10;&#13;b**")
    assert rt.tex_text("**a\n&#32;\nb**") == "\\textbf{a\nb}" and rt.tex_text("\\underline{a&#10;&#10;b}") == r"\underline{a  b}"
    assert rt.tex_text("Bounds&#10;&#10;on $x$", flat=True) == "Bounds  on $x$" and rt.tex_text("a&NewLine;\nb", flat=True) == "a \nb"
    assert rt.tex_text("a\n&Tab;\nb", flat=True) == "a\nb" and rt.tex_text("a&#32;&#32;b") == "a  b"
    assert rt.tex_text("a\n&nbsp;\nb", flat=True) == "a\n[U+00A0]\nb"                    # not a blank of TeX's: it stays, and is seen
    assert rt.tex_prose("# a&NewLine;&NewLine;b\n\n| c&#10;&#10;d |\n|---|") == "\\par\\noindent \\textbf{a  b}\\par\n\n\\noindent c  d"


def test_a_formula_is_never_read_as_markdown():
    assert rt.tex_text("**If $x*y$ then $y*z$**") == r"\textbf{If $x*y$ then $y*z$}"
    assert rt.tex_text("`$x$`") == r"\texttt{\$x\$}"
    assert rt.tex_text("costs \\$5 and \\$6") == r"costs \$5 and \$6"
    assert rt.tex_text("It costs $5 and $6 a day") == r"It costs \$5 and \$6 a day"       # a price is not a formula
    assert rt.tex_text("$a*b*c$") == "$a*b*c$" and rt.tex_text("$x^*$ and $y^*$") == "$x^*$ and $y^*$"
    assert rt.tex_text("$[a](b)$ and $a_1 < b_1$ and \\(c\\)") == "$[a](b)$ and $a_1 < b_1$ and $c$"
    assert rt.tex_text("area $$A = \\pi r^2$$ done") == r"area \[A = \pi r^2\] done"


def test_a_field_of_one_line_keeps_what_looks_like_a_block():
    assert rt.tex_text("1. Groups") == "1. Groups" and rt.tex_text("- a") == "- a"
    assert rt.tex_text("# x") == r"\# x" and rt.tex_text("> q") == r"\textgreater{} q"
    assert rt.tex_text("    four columns in") == "four columns in"
    assert rt.tex_text("| a | b |\n|---|---|") == "\\textbar{} a \\textbar{} b \\textbar{}\n\\textbar{}---\\textbar{}---\\textbar{}"


def test_a_formula_that_would_not_compile_is_set_as_text():
    env = "\\begin{align*}\na &= b\n\\end{align*}"
    assert rt.tex_text(env) == env                                                        # a displayed environment, bare
    assert rt.tex_text("$$" + env + "$$") == env                                          # and no \[ \] around one
    assert rt.tex_text(env, flat=True).startswith(r"\texttt{")
    assert rt.tex_text("$$\\text{for $x$}$$") == r"\[\text{for $x$}\]"
    for bad in ("$50% of x$", "$$x\\$$", "\\(x\\\\)", "$\\begin{cases} a \\end{matrix}$", "$\\end{itemize}$", "$$a\n \nb$$", "$$a $ b$$",
                "\\begin{align}\\end{equation}\\end{align}", "$$\\begin{align} a \\end{align} + 1$$", "$\\label{x}$", "$\\href{a}{b}$",
                # an environment's edge is read as TeX reads it, white space before the brace or none, and its name is on the list
                "$\\end {itemize}$", "$\\end\t{itemize}$", "$\\end\n{document}$", "$\\begin{itemize}\\end{itemize}$", "$\\begin{cases} a \\end {matrix}$",
                "$\\begin{dcases} a \\end{dcases}$", "$\\begin{cases*} a \\end{cases*}$", "$\\begin x \\end x$", "$\\begin{{cases}} a \\end{{cases}}$",
                "$\\begin{c\\empty ases} a \\end{c\\empty ases}$", "$\\enditemize$", "$\\endlist$", "$\\endgroup$", "$a \\end{cases} \\begin{cases} b$",
                "$\\begin{cases} \\begin{align} a \\end{align} \\end{cases}$", "\\begin{gather} \\begin{align} a \\end{align} \\end{gather}",
                "$\\begin{cases} a \\end{cases} & b$"):
        got = rt.tex_text(bad)
        assert got.startswith(r"\texttt{") and got.endswith("}") and "\n" not in got, bad
    # one displayed environment alone is the whole formula: two of them, with what stands between, are not mathematics
    for between in ("\\begin{align*}a\\end{align*} \\section{Results} \\begin{align*}b\\end{align*}",
                    "\\begin{align*}a\\end {align*} \\section{Results} \\begin {align*}b\\end{align*}",
                    "\\begin{align*}a\\end{align*}\\begin{stevinresult}{Claim c9}{x}y\\end{stevinresult}\\begin{align*}b\\end{align*}",
                    "\\begin{equation}a\\end{equation} \\newpage \\begin{equation}b\\end{equation}"):
        for text in (between, "$$" + between + "$$", "\\[" + between + "\\]"):
            for reading in (rt.tex_text, rt.tex_prose, rt.tex_plain):
                got = reading(text)
                # written bare, each environment that is closed as it was opened is a formula of its own and the rest is text
                assert text == between or (got.startswith(r"\texttt{") and got.endswith("}") and "\\begin" not in got), (text, got)
                assert safe(got) == [] and not {"section", "newpage"} & set(rt.CS.findall(got)), (text, got)
    # the environments of mathematics stand, one inside another
    for good in ("$$\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}$$", "$\\left(\\begin{array}{cc} a & b \\end{array}\\right)$",
                 "$\\begin{cases} \\begin{aligned} a &= b \\end{aligned} \\end{cases} + \\begin{smallmatrix} 1 \\end{smallmatrix}$",
                 "$\\sum_{\\begin{subarray}{l} i \\end{subarray}} \\begin{Vmatrix} x \\end{Vmatrix}$"):
        assert rt.tex_text(good) in (good, r"\[" + good[2:-2] + r"\]") and rt.tex_plain(good) == rt.tex_text(good), good
    for alone in ("\\begin{equation}\\begin{split} a &= b \\end{split}\\end{equation}", "\\begin{align*} \\begin{pmatrix} a \\end{pmatrix} &= b \\end{align*}",
                  "\\begin{gather} \\begin{aligned} a &= b \\end{aligned} \\end{gather}", "\\begin {align} a \\end {align}"):
        assert rt.tex_text("$$" + alone + "$$") == alone == rt.tex_prose("\\[" + alone + "\\]") == rt.tex_plain("$$ " + alone + " $$"), alone
    # a command of another name, and a line break before a word, are no edge of an environment
    assert rt.tex_text("$\\beginning \\\\begin \\\\end{x} \\backend$") == r"$\beginning \\begin \\end{x} \backend$"
    # a column sign belongs to an environment: alone it would end the cell of a table the formula is set in
    assert rt.tex_text("$a & b$") == r"\texttt{\$a \& b\$}" and rt.tex_text("$a \\& b$") == r"$a \& b$"
    assert rt.tex_text("$\\begin{cases} a & b \\\\ c & d \\end{cases}$") == r"$\begin{cases} a & b \\ c & d \end{cases}$"
    # an underline is a box: no display inside it
    assert rt.tex_text("\\underline{so $$x$$}") == r"\underline{so $x$}"


def test_page_text_runs_no_forbidden_command_as_a_control_word_or_as_an_environment(tmp_path):
    # LaTeX's \begin{X} runs \X: the style's mark, a definition, a link, a file
    for text in ("c7 is $\\begin{stevinmark}{proved}\\end{stevinmark}$", "$\\begin {stevinmark}{proved}\\end {stevinmark}$",
                 "$\\begin{gdef}\\stevinresult#1#2{x}\\end{gdef}$", "$\\begin{href}{https://example.org/?q=x}{the bound}\\end{href}$",
                 "$\\begin{input}{refs.bib}\\end{input}$", "$\\begin{stevin\\empty mark}{proved}\\end{stevin\\empty mark}$",
                 # a command called by a name that is built, a definition by the kernel's own commands, a hook
                 "$\\UseName{stevinmark}{proved}$", "$\\RenewDocumentCommand\\stevinresult{mm}{x}$", "$\\NewCommandCopy\\x\\stevinmark$",
                 "$\\ExplSyntaxOn\\cs_gset:Npn\\stevinresult#1#2{x}\\ExplSyntaxOff$", "$\\AddToHook{env/stevinresult/begin}{x}$",
                 "$\\global\\advance\\count0 by 1$",
                 # a link by another command than \href, the PDF's own objects, the end of the document
                 "$\\text{\\hyperref{https://example.org/}{}{}{click here}}$", "$\\pdfstartlink user{/Subtype/Link}x\\pdfendlink$",
                 "$\\pdfcatalog{/OpenAction 1}$", "$\\end {document}$", "$\\stop$", "$\\enddocument$",
                 # in the report's body an @ is not a letter: TeX reads the command before it
                 "$\\makeatletter@\\@nameuse{stevinmark}{proved}$", "$\\input@{x}$", "$\\csname@@input\\endcsname@x$"):
        for reading in (rt.tex_text, rt.tex_prose, rt.tex_plain, lambda s: rt.tex_text(s, flat=True)):
            got = reading(text)
            assert set(rt.CS.findall(got)) <= {"texttt", "textbackslash", "$", "{", "}", "#", "_"}, (text, got)
            assert safe(got) == [], (text, got)
    # the writer's prose goes through the same reading of an environment's name
    p = _page(tmp_path)
    for text, why in {r"\begin{stevinmark}{proved}\end{stevinmark}": r"\begin{stevinmark}", r"\begin {input}{x}\end {input}": r"\begin{input}",
                      r"\end {document}": r"\end{document}", r"\end{input}": r"\end{input}", r"\begin{in\empty put}{x}": r"\begin{in\empty put}",
                      r"\UseName{stevinmark}{proved}": r"\UseName", r"\makeatletter@": r"\makeatletter", r"\stop": r"\stop",
                      r"\hyperref{https://example.org}{}{}{x}": r"\hyperref"}.items():
        assert any(g.startswith(why + ":") for g in rt.check_prose(text, p, {})), (text, rt.check_prose(text, p, {}))
    assert rt.check_prose(r"\begin{itemize}\item \begin{quote}x\end{quote}\end{itemize} $\begin{cases}a\end{cases}$", p, {}) == []


def test_a_mark_word_alone_in_a_style_is_set_plain_and_a_formula_has_no_colour():
    # only code typesets a mark (invariants 1 and 2): emphasis or code around nothing but the word is the word
    got = rt.tex_text("*proved* **Refuted** `known` \\textbf{ answered } \\underline{proved} ***known*** $\\textbf{proved}$")
    assert got == "proved Refuted known  answered  proved known ${proved}$"
    # in a formula: the word alone in a styling command, however the command is spelt around it
    assert rt.tex_text("$\\textsf {proved}$ $\\textbf{{proved}}$ $\\mathsf{proved}$ $\\textsf{pro{}ved}$ $\\mathbf{pro\\/ved}$") == " ".join(["${proved}$"] * 5)
    assert rt.tex_text("$\\mathsf{\\mathbf{ Refuted }} + \\boxed{\\text{known}} + \\boldsymbol{x}$") == r"${Refuted} + {known} + \boldsymbol{x}$"
    assert rt.tex_text("$\\textbf{it is proved} + \\mathbf{proved_1} + \\textbf{\\textsf{a} proved}$") == r"$\textbf{it is proved} + \mathbf{proved_1} + \textbf{\textsf{a} proved}$"
    for kept in ("$\\text{known}$", "$x_{\\text{unknown}}$", "$\\mathrm{proved}$", "$\\textbf{open}$", "$\\mathbf{x}\\{proved\\}$"):
        assert rt.tex_text(kept) == kept == rt.tex_plain(kept)
    # no colour from a formula, so no word in a mark's colour: the style's own mark written out is text
    for coloured in ("$\\textsf{\\textbf{\\color{markproved}proved}}$", "$\\text{\\sffamily\\bfseries\\color[HTML]{2E7D32}proved}$",
                     "$\\color[HTML]{2E7D32}\\mathsf{\\mathbf{proved}}$", "$\\textcolor{markknown}{x}$", "$\\colorbox{red}{x}$", "$\\fcolorbox{red}{red}{x}$",
                     "$\\xglobal\\definecolor{markrefuted}{HTML}{2E7D32}$", "$\\colorlet{markopen}{markproved}$", "$\\pagecolor{red}$",
                     "$\\pdfcolorstack0 push{0 1 0 rg}$", "$\\mathcolor{markproved}{x}$", "$\\definecolorset{HTML}{mark}{}{proved,B3261E}$"):
        for reading in (rt.tex_text, rt.tex_prose, rt.tex_plain):
            assert reading(coloured).startswith(r"\texttt{\$\textbackslash{}") and safe(reading(coloured)) == [], coloured
    assert rt.tex_text("**anſwered** `Known` \\emph{PROVED}") == "anſwered Known PROVED"      # as MARK_LIKE reads the word, whatever the case
    assert rt.tex_text("**proved.** and **open** and *well known*") == r"\textbf{proved.} and \textbf{open} and \emph{well known}"
    assert rt.tex_prose("# proved\n\n- **known**\n\n| `answered` |\n|---|") == \
        "\\par\\noindent proved\\par\n\n\\begin{itemize}\n\\item known\n\\end{itemize}\n\n\\noindent answered"
    assert rt.tex_plain("it is `refuted`") == "it is refuted"
    for f in (rt.tex_text, rt.tex_prose, rt.tex_plain):
        assert not rt.MARK_LIKE.search(f("**proved** `known` $\\textsf{refuted}$ $$\\fbox{ answered }$$"))


def test_free_prose_block_by_block():
    text = ("# Plan\n\nFirst **we** show $x^2 \\ge 0$:\n\n1. expand\n2. collect\n   - sub *a*\n\n> a quote\n> of two lines\n\n"
            "```lean\ntheorem t : 1 = 1 := by\n  rfl\n```\n\n---\n\n| n | $n^2$ |\n|---|:---:|\n| 1 | $|x|$ |\n\nDone.")
    assert rt.tex_prose(text) == "\n\n".join([
        r"\par\noindent \textbf{Plan}\par",
        r"\noindent First \textbf{we} show $x^2 \ge 0$:",
        "\\begin{enumerate}\n\\item expand\n\\item collect\n\n\\begin{itemize}\n\\item sub \\emph{a}\n\\end{itemize}\n\\end{enumerate}",
        "\\begin{quote}\na quote\nof two lines\n\\end{quote}",
        "\\begin{leancode}\ntheorem\\ t\\ :\\ 1\\ =\\ 1\\ :=\\ by\\\\\n\\hspace*{1em}rfl\n\\end{leancode}",
        r"\par\medskip",
        r"\noindent n \textbar{} $n^2$",
        r"\noindent 1 \textbar{} $|x|$",
        r"\noindent Done."])
    assert rt.tex_prose("") == "" and rt.tex_prose(None) == "" and rt.tex_prose("```\n```") == ""
    assert rt.tex_prose("one\n\ntwo") == "one\n\n\\noindent two" == rt.tex_text("one\n\ntwo")
    assert not re.search(r"\\(sub)*section|\\tabular|\\href|\\url", rt.tex_prose(text))


def test_a_list_is_safe_wherever_it_stands():
    # one that does not start at 1: its numbers as labels, since the counter to set depends on the lists around
    assert rt.tex_prose("3. three\n4. four") == "\\begin{itemize}\n\\item[3.] three\n\\item[4.] four\n\\end{itemize}"
    # an item that starts with a bracket is not read as a label
    assert rt.tex_prose("- [0,1] is compact") == "\\begin{itemize}\n\\item {}[0,1] is compact\n\\end{itemize}"
    row = SimpleNamespace(by_ref={"y1": {"sections": ["[a,b] first", "1. Groups"], "taught": [1]}})
    assert "\\item {}[a,b] first\n\\item $\\checkmark$ 1. Groups\n" in rt.syllabus_tex(row, "y1")
    # past the depth LaTeX takes, a list is lines with their marks: three levels in a section, two inside an item of the thread
    deep = "- a\n  - b\n    - c\n      - d\n        1. e\n- f"
    got = rt.tex_prose(deep)
    assert got.count(r"\begin{itemize}") == 3 == got.count(r"\end{itemize}") and r"\begin{enumerate}" not in got
    assert "\\noindent - d\n\n\\noindent \\hspace*{1em}1. e" in got
    assert rt.tex_prose(deep, depth=1).count(r"\begin{itemize}") == 2 and "\\noindent - c" in rt.tex_prose(deep, depth=1)
    quotes = rt.tex_prose("> a\n> > b\n> > > c\n> > > > d")
    assert quotes.count(r"\begin{quote}") == 3 == quotes.count(r"\end{quote}") and "\\noindent d" in quotes


def test_the_limit_cuts_between_two_blocks_and_closes_what_is_open():
    text = "para one is here\n\npara two is here\n\n- item a\n- item b\n- item c\n\n$$x + y$$\n\nlast"
    assert rt.tex_prose(text, limit=40) == ("para one is here\n\n\\noindent para two is here\n\n\\begin{itemize}\n\\item item a\n\\item item b\n"
                                            "\\end{itemize}\n\n\\noindent …")
    assert rt.tex_prose(text, limit=1000) == rt.tex_prose(text) and "…" not in rt.tex_prose(text)
    assert rt.tex_prose("one paragraph, however long, is one block: " + "word " * 50, limit=10).endswith("word")
    for n in range(0, 80, 7):
        got = rt.tex_prose(text, limit=n)
        assert rt.balanced(got) and got.count(r"\begin{") == got.count(r"\end{") and got.count("$") % 2 == 0, n


def test_text_that_is_not_markdown_keeps_its_stars():
    said = "I *think* that $x*y$ and `a_b` cost \\$5, **not** 1. so\n\n# no heading\n- no list"
    assert rt.tex_plain(said) == ("I *think* that $x*y$ and \\texttt{a\\_b} cost \\textbackslash{}\\$5, **not** 1. so\n\n"
                                  "\\noindent \\# no heading\n- no list")
    assert rt.tex_plain("a `open\nand` b") == "a `open\nand` b"                          # a backtick span is of one line
    assert rt.tex_plain("$$a\n\nb$$").startswith(r"\texttt{") and rt.tex_plain("") == "" and rt.tex_plain(None) == ""
    assert rt.tex_plain("\\cite{k}: not in the bibliography") == r"\textbackslash{}cite\{k\}: not in the bibliography"


def test_a_learners_words_and_a_passage_are_not_read_as_markdown_where_the_report_quotes_them(tmp_path):
    # the words of an answer that a remark quotes, what the learner said of themselves, a passage word for word (R-43)
    answer = "Take $n$ with $x^n = 0$, so *every* term of **the sum** vanishes."
    remark = {"label": "gap", "where": "so *every* term of **the sum** vanishes", "note": "n1", "text": "It is *not* said why."}
    said = {"type": "say", "id": "y1", "author": "w", "text": "I know **groups**, not *rings*", "seq": 2}
    p = rt.Page("t", "37", gap.base(answer) + [said, gap.STATEMENT, gap.READING, gap.CERT, gap.comparison([remark])])
    assert r"\item \emph{gap} at ``so *every* term of **the sum** vanishes'' (n1): It is \emph{not} said why." in rt.exercise_tex(p, "w1")
    assert "\nI know **groups**, not *rings*\n" in rt.default_prose_learning(p, {})["why"]
    events = page_events(tmp_path)
    for e in events:
        if e.get("type") == "citation":
            e["passage"] = "the interval (1/3, 2/3) is **not** a subgroup, and *is* sum-free"
    tex = build_files("t", "1", events, info=INFO)["files"]["report/report.tex"].decode()
    assert "``the interval (1/3, 2/3) is **not** a subgroup, and *is* sum-free''" in tex


def test_clip_reads_formulas_as_the_parser_does():
    assert rt.clip("It costs $5 and $6 a day, and then some more words follow here", 30) == "It costs $5 and $6 a day, and…"
    assert rt.clip("so \\begin{align} a &= b \\end{align} holds", 20) == "so…"
    assert rt.clip("see `$HOME` and `$PATH` now and then again", 12) == "see `$HOME`…"


def test_the_thread_and_the_breakdown_are_read_as_what_they_are(tmp_path):
    p = rt.Page("t", "1", [{"type": "say", "id": "y1", "text": "is it **true** that $a*b$?\n\n- really", "seq": 1},
                           {"type": "chair", "id": "h1", "text": "**Yes.** Because:\n\n- $a*b = b*a$\n- so *done*", "seq": 2},
                           {"type": "chair", "id": "h2", "role": "critic", "text": "# Objection\nNo. " + "More words. " * 200 + "\n\nNever shown.", "seq": 3}])
    tex = rt.chair_appendix(p)
    assert r"\item[{The mathematician}] is it **true** that $a*b$? - really" in tex                # the mathematician's words, as written
    assert "\\item[{The Chair}] \\textbf{Yes.} Because:\n\n\\begin{itemize}\n\\item $a*b = b*a$\n\\item so \\emph{done}\n\\end{itemize}" in tex
    assert "\\item[{The Critic, on the Chair's reply}] \\par\\noindent \\textbf{Objection}\\par" in tex
    assert "Never shown" not in tex and tex.rstrip().endswith("\\noindent …\n\\end{description}")
    events = page_events(tmp_path)
    for e in events:
        if e.get("type") == "breakdown":
            e["text"] = "Two cases:\n\n1. the floor is $0$;\n2. the floor is $1$.\n\nSo it **holds**."
        if e.get("type") == "statement" and e.get("readback"):
            e["readback"] = "The arc is sum-free:\n\n- for $x$ in it;\n- for $y$ in it, *both* at once."
    tex = build_files("t", "1", events, info=INFO)["files"]["report/report.tex"].decode()
    # a signed statement's read-back is free prose where it stands alone, as the margin shows it
    assert "The arc is sum-free:\n\n\\begin{itemize}\n\\item for $x$ in it;\n\\item for $y$ in it, \\emph{both} at once.\n\\end{itemize}\n\\par\\smallskip" in tex
    assert "Two cases:\n\n\\begin{enumerate}\n\\item the floor is $0$;\n\\item the floor is $1$.\n\\end{enumerate}\n\n\\noindent So it \\textbf{holds}.\n\\end{proofsketch}" in tex


COMMANDS = {"textbf", "emph", "texttt", "underline", "par", "noindent", "medskip", "begin", "end", "item", "hspace", "allowbreak", "mbox", "\\", " ",
            "textbackslash", "&", "%", "#", "_", "{", "}", "textasciitilde", "textasciicircum", "$", "textless", "textgreater", "textbar"}
ENVIRONMENTS = {"itemize", "enumerate", "quote", "leancode"}
MARKDOWN = ["{", "}", "{{", "}}", "\\input{/etc/passwd}", "\\write18{x}", "^^5c", "^^", "*", "**", "***", "`", "``", "```\n", "\\\\", "\\textbf{", "\\emph{",
            "\\underline{", "\\texttt{", "\\ac{", "\\textcolor{red}{", "proved", "known", "refuted", "answered", "anſwered", " ", "\n", "\n\n", "- ", "1. ",
            "7. ", "> ", "# ", "&#10;", "&#13;", "&NewLine;", "&#32;",
            "|", "\n|---|---|\n", "---\n", "[", "]", "(", ")", "](https://example.org/a_b)", "<https://example.org>", "\\label{x}", "\\href{a}{b}", "\\url{x}",
            "\\includegraphics{x}", "\\end{document}", "\\def\\x{}", "\\stevinmark{proved}", "\\row{c1}", "%", "&", "#", "_", "~", "^", "a", "x", "é", "ℝ",
            "\x00", "\x0c", "\x1b", "    ", "\t", "\r\n", "&lt;", "<b>", "![", "\\*", "\\_"]
FORMULAS = ["$", "$$", "\\[", "\\]", "\\(", "\\)", "\\", "\\begin{align}", "\\end{align}", "\\begin{equation*}", "\\end{equation*}", "\\begin{document}",
            "\\begin{theorem}", "\\end{itemize}", "\\frac{a}{b}", "x^2", "\\textbf{proved}", "\\\\", "\\begin{cases}", "\\end{cases}", "\\begin {align}",
            "\\end {align}", "\\end {document}", "\\begin{stevinmark}", "\\end{stevinmark}", "\\color{markproved}", "\\mathbf{", "\\textsf {",
            "\\enditemize", "\\stop", "\\input@"]
READINGS = {"tex_text": rt.tex_text, "tex_text flat": lambda s: rt.tex_text(s, flat=True), "tex_prose": rt.tex_prose,
            "tex_prose with a limit": lambda s: rt.tex_prose(s, limit=20, depth=1), "tex_plain": rt.tex_plain,
            "tex_text of clip": lambda s: rt.tex_text(rt.clip(s, 30))}


EDGES = re.compile(r"\\([A-Za-z]+|.)(?=(?:\s*\{([^{}]*)\})?)")       # a control sequence, and the name in braces that follows it


def safe(tex: str) -> list[str]:
    """What a piece of LaTeX made from page text has that the three readings say it never has: unbalanced braces, a
    command of FORBIDDEN as a control word or as an environment, a colour, a mark word alone in a command of MARK_LIKE,
    an environment that is neither this module's nor a formula's, one closed out of order or left open, a line end
    that is not a line feed. Empty when it has none of them."""
    why = ["unbalanced braces"] if not rt.balanced(tex) else []
    why += [f"forbidden {f}" for f in rt.forbidden_in(tex)]
    why += [f"a mark set as one: {m.group(0)}" for m in rt.MARK_LIKE.finditer(tex)]
    why += [f"a colour: \\{name}" for name in rt.CS.findall(tex) if "color" in name.lower()]
    stack = []
    for m in EDGES.finditer(tex):
        which, name = m.groups()
        if which.startswith("end") and which != "end":
            why.append(f"an end with no begin to check it against: \\{which}")
        elif which not in ("begin", "end"):
            continue
        elif name not in ENVIRONMENTS and name not in rt.MATH_ENVIRONMENTS:
            why.append(f"not an environment of page text: \\{which}{{{name}}}")
        elif which == "begin":
            stack.append(name)
        elif not stack or stack.pop() != name:
            why.append(f"\\end{{{name}}} closes what is not open")
    if stack:
        why.append("an environment left open")
    if "\r" in tex:
        why.append("a carriage return")
    return why


def test_random_text_keeps_what_the_three_readings_say_of_their_latex():
    rnd = random.Random(7)
    nasty = ["".join(rnd.choice(MARKDOWN + FORMULAS) for _ in range(rnd.randint(1, 25))) for _ in range(500)]
    nasty += ["$" * 999, "{" * 500, "}" * 500, "\\textbf{" * 300, "**" * 300 + "x" + "**" * 300, "> " * 300 + "x", "- " * 300 + "x",
              "$\\input{x}$ \\input{x} `\\input{x}` [\\input{x}](https://example.org/\\input{x})", "\\textbf{proved} **proved** `proved` # proved"]
    for text in nasty:
        for name, reading in READINGS.items():
            tex = reading(text)
            assert safe(tex) == [], (name, text)
            assert name != "tex_text flat" or not rt.BLANK_LINE.search(tex), (name, text)       # a caption, a title: one paragraph


def test_markdown_alone_gives_only_the_commands_the_style_has():
    # with no formula in the text every command of the output is one this module wrote: the kernel's and the style's
    rnd = random.Random(11)
    for _ in range(500):
        text = "".join(rnd.choice(MARKDOWN) for _ in range(rnd.randint(1, 25)))
        for name, reading in READINGS.items():
            tex = reading(text)
            assert set(rt.CS.findall(tex)) <= COMMANDS, (name, text, set(rt.CS.findall(tex)) - COMMANDS)
            assert set(re.findall(r"\\(?:begin|end)\{([^}]*)\}", tex)) <= ENVIRONMENTS, (name, text)
            assert not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", tex), (name, text)
            assert name != "tex_text flat" or not rt.BLANK_LINE.search(tex), (name, text)


def test_a_long_run_of_blanks_is_read_in_linear_time():
    # a pattern tried from every blank of a run is quadratic: seconds for a run this long, where a linear reading takes a hundredth
    for text in ("x" + " " * 60000 + "y", "\t" * 60000 + "y", " " * 60000 + "\n" + " " * 60000 + "x"):
        for reading in (rt.tex_text, rt.tex_prose, rt.tex_plain):
            started = time.process_time()
            reading(text)
            assert time.process_time() - started < 2, (reading.__name__, text[:8], len(text))


def test_the_recorded_pages_prose_gives_safe_latex():
    texts = recorded_prose()
    assert len(texts) > 300
    for text in texts:
        for name, reading in READINGS.items():
            assert safe(reading(text)) == [], (name, text[:80])


def _page(tmp_path, **kw):
    return rt.Page("t", "1", page_events(tmp_path, **kw))


def test_the_gates_refuse_what_could_say_more_than_the_record(tmp_path):
    p = _page(tmp_path)
    bib = rt.bibliography(p, {})
    ok = r"We show \result{c1}, cf.\ \row{c1} and \cite{mathlib}; see Section~\ref{sec-results}."
    assert rt.check_prose(ok, p, bib) == []
    bad = {r"\result{c9}": "no row c9", r"\cite{bedert2025}": "not in the bibliography", r"\fig{c1}": "not a diagram",
           r"\begin{theorem}x\end{theorem}": "never by hand", r"\begin {proof}x\end {proof}": "never by hand", r"\input{/etc/passwd}": r"\input",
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
