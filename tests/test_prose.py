"""server/prose.py: agent prose as tokens, Markdown with LaTeX between dollars (R-43) under the allowlist of R-287.

The parity fixture tests/fixtures/prose/tokens.json holds the token streams the browser's parser (client/prose.js) and
this one must both produce. The rest is this port's own: the formula grammar, the list of rules, what markdown-it-py
reads differently from the browser's markdown-it, and that no text, however hostile, raises or takes long."""

import functools
import gzip
import importlib.util
import json
import re
import time
import unicodedata
from pathlib import Path

import pytest

from server import prose

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "prose" / "tokens.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else []


def stream(text: str, mode: str = "block") -> list[str]:
    return prose.compact(prose.block_tokens(text) if mode == "block" else prose.inline_tokens(text))


@functools.cache
def recorded_prose() -> tuple[str, ...]:
    """What the agents wrote on the recorded pages of tests/fixtures: the Chair's turns, read-backs, breakdowns, the
    steps and the short answers of a reply, the rows' prose; and what the mathematician said. Read once a process."""
    texts: dict[str, None] = {}

    def keep(value) -> None:
        if isinstance(value, str) and value.strip():
            texts.setdefault(value)
    for folder in ("pages", "ink"):
        for path in sorted((ROOT / "tests" / "fixtures" / folder).glob("*.jsonl*")):
            with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8") as lines:
                for line in lines:
                    if not line.strip():
                        continue
                    e = json.loads(line)
                    kind = e.get("type")
                    if kind in ("chair", "say", "breakdown", "question"):
                        keep(e.get("text"))
                    if kind in ("statement", "subgoal"):
                        keep(e.get("readback"))
                    if kind == "claim":
                        keep(e.get("prose"))
                    if kind == "reply":
                        keep(e.get("short"))
                        for part in ("steps", "objections", "suggestions", "further"):
                            for item in e.get(part) or []:
                                keep(item.get("text") if isinstance(item, dict) else None)
    return tuple(texts)


# ---- parity with the browser ----

def test_the_parity_fixture_is_there_with_both_readings():
    assert FIXTURE.exists(), "tests/fixtures/prose/tokens.json is written by tests/test_prose_browser.py --write"
    assert {c["mode"] for c in CASES} == {"block", "inline"} and len(CASES) > 100
    assert len({c["name"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_servers_parser_gives_the_fixtures_stream(case):
    assert stream(case["text"], case["mode"]) == case["tokens"]


def test_the_compact_form_says_what_a_renderer_reads():
    text = "## T\n\n3. a\n\n| x | y |\n|:--|--:|\n| 1 | 2 |\n\n```lean\nrfl\n```\n\n[l](https://example.org) \\textbf{b} `c` $d$ \\$"
    assert stream(text) == [
        "heading_open h2", 'text "T"', "heading_close",
        "ordered_list_open start=3", "list_item_open", "paragraph_open hidden", 'text "a"', "paragraph_close", "list_item_close", "ordered_list_close",
        "table_open", "thead_open", "tr_open", "th_open left", 'text "x"', "th_close", "th_open right", 'text "y"', "th_close", "tr_close",
        "thead_close", "tbody_open", "tr_open", "td_open left", 'text "1"', "td_close", "td_open right", 'text "2"', "td_close", "tr_close",
        "tbody_close", "table_close",
        'fence:lean "rfl\\n"',
        "paragraph_open", "link_open https://example.org", 'text "l"', "link_close", 'text " "', "textcmd_open textbf", 'text "b"',
        "textcmd_close", 'text " "', 'code_inline "c"', 'text " "', 'math_inline "d"', 'text " "', 'text_special "$"', "paragraph_close"]


def test_the_backslash_is_dropped_before_the_same_marks_in_both_parsers():
    marks = "*_`#$%&~<>+-."
    assert prose.DROPPED == frozenset(marks)
    browser = re.search(r"const DROPPED = new Set\('([^']*)'\);", (ROOT / "client" / "prose.js").read_text(encoding="utf-8"))
    assert browser and browser.group(1) == marks
    for ch in sorted(prose.PUNCT):
        kept = stream("\\" + ch + " a", "inline")[0]
        assert kept == (f"text_special {json.dumps(ch)}" if ch in marks else "text " + json.dumps("\\" + ch + " a")), ch


def test_where_the_two_libraries_differ():
    # server/prose.py's docstring names these; the browser's reading stands beside each
    assert stream("[l](<\x1fhttps://example.org>)", "inline") == ["link_open https://example.org", 'text "l"', "link_close"]   # there: text
    assert stream("[l](<https://example.org\x85>)", "inline")[0] == "link_open https://example.org"      # there: a link to example.xn--org-xa
    assert stream("| a\ufeff | b |\n|---|---|")[4] == 'text "a\ufeff"'                                    # there: text "a"
    if unicodedata.category("\u20c1") == "Cn":         # not in this Python's tables; a currency sign in the browser's
        assert stream("a*\u20c1b*\u20c1c*", "inline")[:2] == ['text "a"', "em_open"]                       # there: one text
    # and these are read as the browser reads them
    assert stream("<https://example.org/\n>", "inline") == ['text "<"', "link_open https://example.org/", 'text "https://example.org/"',
                                                         "link_close", "softbreak", 'text ">"']     # no autolink; a bare address
    assert stream("[l](<\ufeffhttps://example.org\ufeff>)", "inline")[0] == "link_open https://example.org"


# ---- the allowlist ----

def test_the_rule_caches_are_built_when_the_module_is_imported():
    # a first parse inside a worker thread would let another thread read a cache half filled (markdown-it-py's Ruler)
    spec = importlib.util.spec_from_file_location("prose_just_imported", ROOT / "server" / "prose.py")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    md = fresh.MD
    assert all(ruler.__cache__ is not None for ruler in (md.core.ruler, md.block.ruler, md.inline.ruler, md.inline.ruler2))


def test_only_the_listed_rules_run():
    assert prose.MD.get_active_rules() == {
        "core": ["normalize", "block", "inline"],
        "block": ["table", "code", "fence", "blockquote", "hr", "list", "heading", "paragraph"],
        "inline": ["text", "newline", "math", "textcmd", "escape", "backticks", "plain_marks", "emphasis", "link", "autolink", "bare_link", "entity"],
        "inline2": ["balance_pairs", "emphasis", "fragments_join"]}
    o = prose.MD.options
    assert (o["html"], o["linkify"], o["typographer"], o["maxNesting"]) == (False, False, False, 100)


def types(text: str, mode: str = "block") -> set[str]:
    found: set[str] = set()

    def walk(tokens):
        for t in tokens:
            found.add(t.type)
            walk(t.children or [])
    walk(prose.block_tokens(text) if mode == "block" else prose.inline_tokens(text))
    return found


def test_what_is_off_is_text():
    off = ("<b>bold</b> <script>alert(1)</script>\n\n<div onclick=\"x\">\ny\n</div>\n\n![a plot](https://example.org/p.png)\n\n"
           "    four columns in\n\nTitle\n---\n\nf(x)\n=\n\n[0,1]: compact\n\na ~~b~~ c\n\n~~~\nnot code\n~~~\n")
    assert types(off) == {"paragraph_open", "paragraph_close", "inline", "text", "softbreak", "hr", "link_open", "link_close"}
    assert 'text "<b>bold</b> <script>alert(1)</script>"' in stream(off) and 'text "[0,1]: compact"' in stream(off)
    assert "link_open https://example.org/p.png" in stream(off)             # an image is a link to it, never an image


def test_a_link_is_http_https_or_mailto():
    for ok in ("https://example.org", "http://example.org/a_b", "HTTPS://EXAMPLE.ORG", "mailto:a@example.org"):
        assert prose.validate_link(ok) and "link_open" in types(f"[x]({ok})"), ok
    for no in ("javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "file:///x", "//example.org", "/etc/passwd", "#x", "ftp://x"):
        assert not prose.validate_link(no) and "link_open" not in types(f"[x]({no})"), no
    assert stream("<https://example.org/a_b> <javascript:alert(1)>", "inline")[0] == "link_open https://example.org/a_b"


# ---- the formula grammar ----

def at(text: str, pos: int = 0):
    return prose.math_at(text, pos, len(text), {})


def test_a_formula_is_read_at_one_position():
    assert at("$x_1$ y") == (5, "x_1", False, "$")
    assert at("$$\nx = 1\n$$") == (11, "x = 1", True, "$$")
    assert at("\\(p \\ge 5\\)") == (11, "p \\ge 5", False, "\\(")
    assert at("\\[\na\n\nb\n\\]") == (10, "a\n\nb", True, "\\[")          # a displayed one may hold a blank line
    env = "\\begin{align*}\na &= b\n\\end{align*}"
    assert at(env + " so") == (len(env), env, True, "\\begin")
    assert at("a $x$", 2).tex == "x" and at("a $x$", 0) is None
    assert at("$ x + y $").tex == "x + y" and at("$a +\nb$").tex == "a +\nb"


def test_what_is_not_a_formula():
    for text in ("$5 and $6 a day", "$0.75 and $2.89", "$5-$10", "$x$2", "$ here", "$a +\n\nb$", "$", "$$", "$$ $$", "$$ never closed",
                 "\\(a\n\nb\\)", "\\(\\)", "\\[ never closed", "\\begin{cases} a \\end{cases}", "\\begin{align} a \\end{align*}", "\\theta"):
        assert at(text) is None, text
    assert at("$\\text{cost} = \\$5$").tex == "\\text{cost} = \\$5"             # an escaped dollar does not close
    assert stream("costs \\$5 and \\$6", "inline") == ['text "costs "', 'text_special "$"', 'text "5 and "', 'text_special "$"', 'text "6"']


def test_nothing_inside_a_formula_is_markdown():
    assert stream("**If $x*y$ then $y*z$**", "inline") == ["strong_open", 'text "If "', 'math_inline "x*y"', 'text " then "',
                                                          'math_inline "y*z"', "strong_close"]
    assert stream("$a*b*c$ and $x^*$ and $y^*$ and $[a](b)$ and $a`b`c$ and $a<b>c$", "inline") == [
        'math_inline "a*b*c"', 'text " and "', 'math_inline "x^*"', 'text " and "', 'math_inline "y^*"', 'text " and "',
        'math_inline "[a](b)"', 'text " and "', 'math_inline "a`b`c"', 'text " and "', 'math_inline "a<b>c"']
    assert stream("`$x$` and $`x`$", "inline") == ['code_inline "$x$"', 'text " and "', 'math_inline "`x`"']


def test_a_paragraph_does_not_end_inside_a_formula():
    assert stream("We get $$\na\n+ b\n- c\n> 0\n# d\n1. e\n\nf\n$$ so") == [
        "paragraph_open", 'text "We get "', 'math_display "a\\n+ b\\n- c\\n> 0\\n# d\\n1. e\\n\\nf"', 'text " so"', "paragraph_close"]
    assert stream("a $$ never closed\n- b")[:3] == ["paragraph_open", 'text "a $$ never closed"', "paragraph_close"]


def test_a_bar_inside_a_formula_does_not_end_a_cell():
    cells = [t for t in stream("| f | v |\n|---|---|\n| $|x|$ | $\\|v\\|$ |\n| `a\\|b` | c \\| d |") if t.startswith(("math", "code", "text"))]
    assert cells == ['text "f"', 'text "v"', 'math_inline "|x|"', 'math_inline "\\\\|v\\\\|"', 'code_inline "a|b"', 'text "c | d"']


def test_a_closer_is_searched_once_for_the_openers_before_it():
    # many openers and no closer, or one far away: one search answers for every position up to where it ended
    src, memo = "\\[ a " * 50 + "\\]" + " \\[ b" * 50, {}
    close = src.index("\\]")
    assert prose._find(src, "\\]", 2, len(src), memo) == close and memo["\\]"] == (2, close)
    assert prose._find(src, "\\]", 40, len(src), memo) == close and memo["\\]"] == (2, close)          # answered, not searched
    assert prose._find(src, "\\]", 40, close, memo) == -1 and memo["\\]"] == (2, close)                # the bound is the caller's
    assert prose._find(src, "\\]", close + 2, len(src), memo) == -1 and memo["\\]"] == (close + 2, prose.NOWHERE)
    assert prose._find(src, "\\]", close + 90, len(src), memo) == -1 and memo["\\]"] == (close + 2, prose.NOWHERE)
    assert at(src).tex == ("a " + "\\[ a " * 49).strip() and at(src, close + 3) is None


class Counted:
    """A compiled pattern that counts its searches."""

    def __init__(self, pattern):
        self.pattern, self.searches = pattern, 0

    def search(self, *args):
        self.searches += 1
        return self.pattern.search(*args)


def test_a_blank_line_is_searched_once_for_the_openers_before_it(monkeypatch):
    # many \( before a blank line and one \) after it: every opener finds the closer, and the blank line refuses each
    src, memo = "\\(a " * 50 + "\n \t\n\\) and \\(b\\)", {}
    blank = src.index("\n")
    assert prose._blank_before(src, 2, len(src), memo) and memo["blank"] == (2, blank, blank + 4)
    assert prose._blank_before(src, 42, len(src), memo) and memo["blank"] == (2, blank, blank + 4)        # answered, not searched
    assert not prose._blank_before(src, 42, blank + 3, memo) and memo["blank"] == (2, blank, blank + 4)   # the bound is the caller's
    assert not prose._blank_before(src, blank + 1, len(src), memo) and memo["blank"] == (blank + 1, prose.NOWHERE, prose.NOWHERE)
    assert at(src) is None and at(src, src.rindex("\\(")).tex == "b"
    counted = Counted(prose.BLANK)
    monkeypatch.setattr(prose, "BLANK", counted)
    text = "\\(a\n" * 500 + "\n\\) and \\(b\\)"
    for parse in (prose.block_tokens, prose.inline_tokens, prose.plain_spans):
        counted.searches = 0
        parse(text)
        assert counted.searches <= 4, (parse.__name__, counted.searches)                                  # 500 and more when each opener searches
    assert stream(text, "inline")[-1] == 'math_inline "b"'


def test_the_memo_of_one_text_does_not_answer_for_another():
    # each paragraph is searched on its own: where the first one's closing bracket stands says nothing about the second
    assert stream("\\[ aaaaaaaa \\]\n\nxxxxx \\[ bbbbbbbbbbbb")[-3:] == ["paragraph_open", 'text "xxxxx \\\\[ bbbbbbbbbbbb"', "paragraph_close"]
    assert stream("\\textbf{a} {\n\n\\textbf{b}")[-4:-1] == ["textcmd_open textbf", 'text "b"', "textcmd_close"]


def test_the_spans_of_a_text_that_is_not_markdown():
    text = "I *think* `a_b` and $x*y$ cost \\$5, `$z$`, `open\nand` $$q$$"
    spans = [(text[a:b], f.tex if f else None) for a, b, f in prose.plain_spans(text)]
    assert spans == [("`a_b`", None), ("$x*y$", "x*y"), ("`$z$`", None), ("$$q$$", "q")]       # a backtick span is of one line
    assert prose.formulas("costs $5 and $6, then $x$") == [(22, 25)]


# ---- what this port does that the browser's library does by itself ----

def test_four_columns_of_indent_start_no_block():
    # markdown-it refuses a block on such a line whether or not it reads indented code; markdown-it-py only when it does
    for text in ("    # h", "    - item", "    > quote", "    ---", "    ```\n    x\n    ```", "    | a |\n    |---|\n    | 1 |"):
        assert not types(text) & {"heading_open", "bullet_list_open", "blockquote_open", "hr", "fence", "table_open"}, text
        assert stream(text)[0] == "paragraph_open" and stream(text)[-1] == "paragraph_close", text
    assert "fence" not in types("a\n\n    code?\n") and "code_block" not in types("a\n\n    code?\n")


def test_a_heading_keeps_the_spaces_that_are_not_ascii():
    assert stream("# \u3000a\u00a0") == ["heading_open h1", 'text "\u3000a\u00a0"', "heading_close"]
    assert stream("## a ##  ") == ["heading_open h2", 'text "a"', "heading_close"]
    assert stream("####### a")[0] == "paragraph_open" and stream("#a")[0] == "paragraph_open"


def test_a_character_outside_the_basic_plane_is_one_character_and_no_operand():
    # the browser counts such a character twice and reads neither half as a letter or a digit; here it is one, and none
    assert stream("ℝ*ℕ and α*β and 2*3", "inline") == ['text "ℝ*ℕ and α*β and 2*3"']
    assert stream("𝕜*𝕜*𝕜", "inline") == ['text "𝕜"', "em_open", 'text "𝕜"', "em_close", 'text "𝕜"']
    assert stream("$𝕜$ \\textbf{𝕜} `𝕜` \\ac{𝕜x}", "inline") == ['math_inline "𝕜"', 'text " "', "textcmd_open textbf", 'text "𝕜"', "textcmd_close",
                                                                'text " "', 'code_inline "𝕜"', 'text " "', 'text_special "𝕜X"']
    assert stream("| 𝕜 $|𝕜|$ | b |\n|---|---|\n| 1 | 2 |")[4:7] == ['text "𝕜 "', 'math_inline "|𝕜|"', "th_close"]


# ---- no text raises or takes long ----

HOSTILE = ["$", "$a ", "$$", "$$ a ", "\\[ a ", "\\( a ", "\\begin{align} ", "\\begin{align}\n", "\\textbf{", "\\textbf{a} ", "\\textcolor{", "\\ac{",
           "`", "` `` ", "``` ", "$$\n\n", "| a | $|x|$ |\n", "|", "*a ", "**", "_", "\\$", "$\\$", "- ", "> ", "\\{", "{", "a*b",
           "$a\n- b\n", "\\[\n- a\n", "\\\n", "$1 ", "$ a $ ", "\r\n", "\x00", "*a*b ", "$x$*", "<", "<https://example.org/a\n> "]


# Seconds of this process: each reading takes under half a second on a laptop. The size is enough to tell a reading
# that works again from every position; the two memos that prevent the known ones are counted, not timed, above.
LONG = 10
REPEATS = 8000


@pytest.mark.parametrize("unit", HOSTILE, ids=[repr(u) for u in HOSTILE])
def test_a_hostile_text_is_read_in_bounded_time(unit):
    text = unit * REPEATS
    for parse in (prose.block_tokens, prose.inline_tokens, prose.plain_spans):
        started = time.process_time()
        parse(text)
        assert time.process_time() - started < LONG, (unit, parse.__name__)


def test_deep_nesting_is_cut_off_and_never_recursion():
    deep = {"lists": "".join("  " * i + "- a\n" for i in range(300)), "quotes": "> " * 20000 + "x", "bullets": "- " * 20000 + "x",
            "text commands": "\\textbf{" * 20000 + "x" + "}" * 20000, "braces in a formula": "$" + "{" * 20000 + "}" * 20000 + "$",
            "text commands in links": "[\\textbf{" * 3000 + "x" + "}](https://example.org)" * 3000,
            "one long formula": "$" + "x+" * 100000 + "y$", "one long display": "$$" + "x+\n" * 50000 + "$$"}
    for name, text in deep.items():
        for parse in (prose.block_tokens, prose.inline_tokens):
            started = time.process_time()
            parse(text)
            assert time.process_time() - started < LONG, name
    assert sum(t == "blockquote_open" for t in stream("> " * 20000 + "x")) == 100                # maxNesting


def balanced(tokens) -> bool:
    depth = 0
    for t in tokens:
        depth += t.nesting
        if depth < 0 or (t.children is not None and not balanced(t.children)):
            return False
    return depth == 0


def test_the_recorded_pages_prose_is_read_whole():
    texts = recorded_prose()
    assert len(texts) > 300
    for text in texts:
        blocks, inline = prose.block_tokens(text), prose.inline_tokens(text)
        assert balanced(blocks) and balanced(inline), text[:80]
        kinds = types(text) | types(text, "inline")
        assert not kinds & {"image", "html_inline", "html_block", "code_block", "s_open", "lheading"}, text[:80]
        for start, end, formula in prose.plain_spans(text):
            assert 0 <= start < end <= len(text) and (formula is None or formula.tex)


def test_a_bare_address_is_a_link_without_the_sentence_s_end():
    """R-287: a bare http or https address is a link, as an autolink is; what ends the sentence after it is not its."""
    assert stream("[1] *A*, 2017: https://plato.stanford.edu/entries/cellular-automata/ .", "inline")[5:8] == [
        "link_open https://plato.stanford.edu/entries/cellular-automata/", 'text "https://plato.stanford.edu/entries/cellular-automata/"', "link_close"]
    assert [t for t in stream("(https://example.org/a_(b)), https://example.org/x_y_.", "inline") if t.startswith("link_open")] == [
        "link_open https://example.org/a_(b)", "link_open https://example.org/x_y"]
    for no in ("nohttps://x", "https://", "ftp://example.org", "javascript://x", "`https://example.org`"):
        assert "link_open" not in " ".join(stream(no, "inline")), no
