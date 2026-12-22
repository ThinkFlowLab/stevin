"""Agent prose as tokens: Markdown with LaTeX between dollars (R-43), read by markdown-it-py under the allowlist of
R-287, with the formulas claimed by parser rules before Markdown reads them. The browser reads the same grammar with
markdown-it and the same rules; `tests/fixtures/prose/tokens.json` holds inputs with the token streams both must give.
Pure: the standard library and markdown_it only.

    block_tokens(text)    free prose: paragraphs, headings, lists, quotes, fenced code, tables, rules
    inline_tokens(text)   one field of a record: emphasis, code, links, formulas, line breaks; block marks stay text
    compact(tokens)       one string per token, the form of the parity fixture
    plain_spans(text)     the formulas and the backtick spans of a text that is not Markdown; formulas(text)

Token types added to markdown-it's: `math_inline` and `math_display` (inline children; `content` the TeX, trimmed;
`markup` the opening delimiter), `textcmd_open` / `textcmd_close` (\\textbf{…} and the like; `tag` b|i|u|code|span,
`info` the command, `meta["colour"]` for \\textcolor), and `text_special` is kept apart from `text` (an escaped
character, an acronym: literal, never read again).

Positions are indices of a `str`, so a character outside the Basic Multilingual Plane counts once here and twice in
the browser; no token carries a position, and no rule tells such a character from any other that is not an operand,
so the streams are the same.

Known differences from the browser's streams, each where the two libraries differ and none changing more than
whether a link or an emphasis is made, or the edge of a cell:
- a control character U+001C to U+001F or U+0085 at the edge of a link's address: Python's `str.strip`, which mdurl
  uses, takes it off and the browser's `trim` does not, so a link here may be text there, or lead to an address that
  holds the character;
- U+FEFF at the edge of a table's row or cell: the browser trims it and markdown-it-py's table rule does not;
- a code point newer than the running Python's Unicode tables, beside a star: the browser's tables have it as
  punctuation or a symbol and `unicodedata` as unassigned, so the star opens or closes emphasis on one side only.
Two more are closed here: U+FEFF at the edge of a link's address (`normalize_link`, `normalize_link_text`) and an
autolink whose address ends with a line break (`autolink`).
"""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from markdown_it import MarkdownIt
from markdown_it.common.normalize_url import normalizeLink as stock_normalize_link
from markdown_it.common.normalize_url import normalizeLinkText as stock_normalize_link_text
from markdown_it.rules_block import fence as stock_fence
from markdown_it.rules_block import table as stock_table
from markdown_it.rules_inline import autolink as stock_autolink
from markdown_it.token import Token

# ---- the formula syntax, read at one position ----

ENVIRONMENTS = "equation|align|alignat|gather|multline|flalign"
BEGIN = re.compile(r"\\begin\{((?:" + ENVIRONMENTS + r")\*?)\}")
# $…$: no unescaped dollar inside, a newline but not a blank line. The three alternatives exclude each other, so the
# body from an opening dollar is unique; it is taken whole and never given back.
DOLLAR = re.compile(r"\$((?:\\[^\n]|[^$\\\n]|\\?\n(?![ \t]*\n))++)\$")
BLANK = re.compile(r"\n[ \t]*\n")
# White space as the browser's String.prototype.trim and \s have it, so both sides trim a formula alike.
SPACE = "\t\n\x0b\x0c\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
DIGITS = frozenset("0123456789")
NOWHERE = float("inf")


class Formula(NamedTuple):
    end: int            # just after the closing delimiter
    tex: str            # the TeX: trimmed, without its delimiters; a bare environment whole
    display: bool
    open: str           # the opening delimiter: $, $$, \(, \[ or \begin


def _find(src: str, needle: str, start: int, maximum: int, memo: dict) -> int:
    """`src.find` with a memo: a search from `start` that found `at` answers every search started in [start, at].
    Without it an input of many openers and no closer is quadratic. `maximum` bounds the answer, not the memo."""
    m = memo.get(needle)
    if m is not None and m[0] <= start <= m[1]:
        at = m[1]
    else:
        at = src.find(needle, start)
        if at < 0:
            at = NOWHERE
        memo[needle] = (start, at)
    return at if at + len(needle) <= maximum else -1


def _blank_before(src: str, start: int, end: int, memo: dict) -> bool:
    """Whether a blank line lies in src[start:end], with a memo as `_find`'s: the first blank line found from `start`
    answers every question asked from [start, where it begins]. Without it an input of many \\( before a blank line
    and one far \\) is quadratic."""
    m = memo.get("blank")
    if m is None or not m[0] <= start <= m[1]:
        found = BLANK.search(src, start)
        m = memo["blank"] = (start, found.start(), found.end()) if found else (start, NOWHERE, NOWHERE)
    return m[2] <= end


def math_at(src: str, pos: int, maximum: int, memo: dict) -> Formula | None:
    """The formula that starts at src[pos] and ends at or before `maximum`, or None. `memo` is one dict per `src`."""
    if pos >= len(src):
        return None
    c = src[pos]
    if c == "$":
        if src.startswith("$", pos + 1):
            e = _find(src, "$$", pos + 3, maximum, memo)
            if e < 0:
                return None
            tex = src[pos + 2:e].strip(SPACE)
            return Formula(e + 2, tex, True, "$$") if tex else None
        m = DOLLAR.match(src, pos)
        if not m:
            return None
        end, body = m.end(), m.group(1)
        if end > maximum:
            return None
        # A price is not a formula ("$5 and $6", "between $0.75 and $2.89", "$5-$10"): no digit follows the closing
        # dollar. A dollar with white space inside it stands free outside as well: after the closing one comes white
        # space, the end or closing punctuation, before the opening one white space, the start or an opening bracket;
        # otherwise it belongs to what it touches ("$HOME and $PATH", "$0.13 for $\Gamma$", "5$ and 6$"). And a text
        # that ends in white space but does not begin with it is no formula when it begins with a digit
        # ("$5 and $ x $"). $x$, $ x $ and "$n \geq 2 $ be" are formulas. A lone dollar then stays text and the
        # formulas after it are read.
        if end < len(src) and src[end] in DIGITS:
            return None
        lead, trail = body[0] in SPACE, body[-1] in SPACE
        if trail and ((end < len(src) and src[end] not in SPACE and src[end] not in ".,;:!?)]}") or (not lead and body[0] in DIGITS)):
            return None
        if lead and pos > 0 and src[pos - 1] not in SPACE and src[pos - 1] not in "([{":
            return None
        return Formula(end, body.strip(SPACE), False, "$")
    if c != "\\":
        return None
    d = src[pos + 1:pos + 2]
    if d in ("[", "("):
        display = d == "["
        e = _find(src, "\\]" if display else "\\)", pos + 3, maximum, memo)
        if e < 0:
            return None
        if not display and _blank_before(src, pos + 2, e, memo):       # inline: not across a blank line
            return None
        tex = src[pos + 2:e].strip(SPACE)
        return Formula(e + 2, tex, display, "\\[" if display else "\\(") if tex else None
    if d != "b":
        return None
    m = BEGIN.match(src, pos)
    if not m:
        return None
    close = "\\end{" + m.group(1) + "}"
    e = _find(src, close, m.end() + 1, maximum, memo)
    if e < 0:
        return None
    return Formula(e + len(close), src[pos:e + len(close)], True, "\\begin")


class _Memo:
    """What the rules find once per source text: where the closing delimiters are, which brace closes which, the
    source with the bars of its formulas masked."""
    __slots__ = ("src", "find", "braces", "masked")

    def __init__(self, src: str):
        self.src, self.find, self.braces, self.masked = src, {}, None, False


def _memo(state) -> _Memo:
    """The memo of the state's source. It lives in `env`, which every state of a parse shares, under the source it
    is of: the block state and each inline token's state have a source of their own."""
    memo = state.env.get("stevin_prose")
    if memo is None or memo.src is not state.src:
        memo = state.env["stevin_prose"] = _Memo(state.src)
    return memo


# ---- inline rules ----

def math(state, silent: bool) -> bool:
    """`math`: a formula at this position is one token; nothing inside it is Markdown."""
    src = state.src
    if src[state.pos] not in "$\\":
        return False
    m = math_at(src, state.pos, state.posMax, _memo(state).find)
    if not m:
        return False
    pos = m.end
    if m.display:
        # A displayed formula is its own block: the newline before it and the one after it are not line breaks.
        p = pos
        while p < state.posMax and src[p] in " \t":
            p += 1
        if p < state.posMax and src[p] == "\n":
            p += 1
            while p < state.posMax and src[p] in " \t":
                p += 1
            pos = p
    if not silent:
        if m.display and not state.pending.strip(SPACE):
            last = state.tokens[-1] if state.tokens else None
            if last is not None and last.type in ("softbreak", "hardbreak"):
                state.tokens.pop()
                state.pending = ""
        token = state.push("math_display" if m.display else "math_inline", "math", 0)
        token.content = m.tex
        token.markup = m.open
    state.pos = pos
    return True


# LaTeX text commands in prose: the argument is prose again, with its formulas.
TEXT_TAG = {"textbf": "b", "emph": "i", "textit": "i", "textsl": "i", "underline": "u", "texttt": "code", "textup": "span",
            "textrm": "span", "textnormal": "span", "textsf": "span", "textsc": "span", "text": "span", "mbox": "span",
            "textcolor": "span"}
ACRONYM = frozenset(("ac", "acs", "acl", "acp", "Ac", "Acp"))
COMMAND = re.compile(r"\\([A-Za-z]+)\*?[ \t\n]*")
BRACE = re.compile(r"\\.|[{}]", re.S)


def _braces(state) -> dict[int, int]:
    """For every `{` of the text the index of its `}` (a backslash escapes the next character), found once per text."""
    memo = _memo(state)
    if memo.braces is None:
        close, stack = {}, []
        for m in BRACE.finditer(state.src):
            t = m.group(0)
            if t == "{":
                stack.append(m.start())
            elif t == "}" and stack:
                close[stack.pop()] = m.start()
        memo.braces = close
    return memo.braces


def _group(state, i: int, maximum: int) -> tuple[int, int] | None:
    """The brace group at src[i] (after spaces): (start of its content, its closing brace), or None."""
    src = state.src
    while i < maximum and src[i] in SPACE:
        i += 1
    if src[i:i + 1] != "{":
        return None
    j = _braces(state).get(i)
    return (i + 1, j) if j is not None and j < maximum else None


def textcmd(state, silent: bool) -> bool:
    """`textcmd`: \\textbf{…}, \\emph{…}, \\textcolor{c}{…} open and close an element around their argument, which is
    tokenised in place (the way a link's text is); \\ac{…} is its short form in capitals."""
    src = state.src
    if src[state.pos] != "\\":
        return False
    m = COMMAND.match(src, state.pos)
    if not m:
        return False
    name = m.group(1)
    acronym = name in ACRONYM
    if not acronym and name not in TEXT_TAG:
        return False
    maximum = state.posMax
    at, colour = m.end(), None
    if name == "textcolor":
        g = _group(state, at, maximum)
        if not g:
            return False
        colour = src[g[0]:g[1]]
        at = g[1] + 1
    g = _group(state, at, maximum)
    if not g:
        return False
    if not silent:
        if acronym:
            token = state.push("text_special", "", 0)
            token.content = src[g[0]:g[1]].upper() + ("s" if name.endswith("p") else "")
            token.markup = src[state.pos:g[1] + 1]
            token.info = "acronym"
        else:
            token = state.push("textcmd_open", TEXT_TAG[name], 1)
            token.info = name
            token.markup = "\\" + name
            if colour is not None:
                token.meta = {"colour": colour}
            state.pos, state.posMax = g
            state.md.inline.tokenize(state)
            state.posMax = maximum
            token = state.push("textcmd_close", TEXT_TAG[name], -1)
            token.info = name
    state.pos = g[1] + 1
    return True


# A backslash before a punctuation character makes that character plain text, as in CommonMark. The backslash is
# dropped only before a character Markdown reads and LaTeX does not need with its backslash; \{ \} \| \, \; \! \\
# and an unmatched \( \) \[ \] reach the typesetter as written (bare LaTeX in a record). \theta is no escape.
DROPPED = frozenset("*_`#$%&~<>+-.")
PUNCT = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def escape(state, silent: bool) -> bool:
    """`escape`: \\* \\_ \\` \\# \\$ \\% \\& \\~ \\< \\> \\+ \\- \\. give the character, as text that is not read
    again; any other backslash-punctuation pair stays, both characters plain; a backslash at the end of a line is a
    line break."""
    src, pos = state.src, state.pos
    if src[pos] != "\\" or pos + 1 >= state.posMax:
        return False
    ch = src[pos + 1]
    if ch == "\n":
        if not silent:
            state.push("hardbreak", "br", 0)
        p = pos + 2
        while p < state.posMax and src[p] in " \t":
            p += 1
        state.pos = p
        return True
    if ch not in PUNCT:
        return False
    if not silent:
        if ch in DROPPED:
            token = state.push("text_special", "", 0)
            token.content = ch
            token.markup = "\\" + ch
            token.info = "escape"
        else:
            state.append_pending("\\" + ch)
    state.pos = pos + 2
    return True


def _operand(ch: str) -> bool:
    """What a factor may end or start with: a letter or a digit (ASCII, Greek, ℝ ℕ ℤ, a superscript or subscript
    digit)."""
    c = ord(ch)
    return (0x30 <= c <= 0x39 or 0x41 <= c <= 0x5A or 0x61 <= c <= 0x7A or 0x370 <= c <= 0x3FF or 0x2070 <= c <= 0x209F
            or 0x2100 <= c <= 0x214F or c in (0xB2, 0xB3, 0xB9))


OPENING, CLOSING = frozenset("([{"), frozenset(")]}")
FENCE = frozenset("$|‖")                                    # a formula's dollar, a bar, a double bar
LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _closes_word(state, n: int) -> bool:
    """Whether a run of `n` stars here closes the emphasis of one word: the last delimiter is a run of n stars that
    can only open, and one word without white space, or one formula, is all that stands between."""
    if not state.delimiters:
        return False
    d = state.delimiters[-1]
    if d.marker != 0x2A or d.length != n or not d.open or d.close:
        return False
    since = len(state.tokens) - 1 - d.token
    if since == 0:
        return state.pending != "" and not any(ch in SPACE for ch in state.pending)
    return since == 1 and state.pending == "" and state.tokens[-1].type == "math_inline"


def plain_marks(state, silent: bool) -> bool:
    """`plain_marks`: marks that are not emphasis here; emphasis is written with stars around words.
    - An underscore never is: Lean's `?_` and `_`, a subscript outside dollars, a name.
    - Stars between two factors are a product or a power: 2*3 + 4*5, 2**10, (a+b)*c, 2*(d+e). One star is a product
      beside a formula or a bar as well: $f$*$g$, |a|*b, ‖f‖*‖g‖, \\(a\\)*\\(b\\), x*\\alpha. Stars that close the
      emphasis of one word are not a product: *n*th, **A**x, *f*(x), *$a$*$b$.
    - A star before a hyphen and a letter, neither after a factor nor closing the emphasis of one word, is a prefix:
      a *-homomorphism of C*-algebras.
    - Stars alone in brackets are a label or Lean's `simp [*]`: (*), (**), [*]. A star after ^ or _ is an index: C^*."""
    src, start = state.src, state.pos
    c = src[start]
    if c not in "_*":
        return False
    pos = start
    while pos < state.posMax and src[pos] == c:
        pos += 1
    if c == "*":
        prev = src[start - 1] if start > 0 else " "
        after = src[pos] if pos < state.posMax else " "
        then = src[pos + 1] if pos + 1 < state.posMax else " "
        one = pos - start == 1
        ends = _operand(prev) or prev == "'" or prev in CLOSING
        starts = _operand(after) or after in OPENING
        product = (ends or (one and prev in FENCE)) and (
            starts or (one and (after in FENCE or (after == "\\" and (then == "(" or then in LETTERS)))))
        prefix = one and after == "-" and then in LETTERS and not ends
        label = prev in OPENING and after in CLOSING
        if not ((product or prefix) and not _closes_word(state, pos - start)) and not label and prev not in "^_":
            return False
    if not silent:
        state.append_pending(src[start:pos])
    state.pos = pos
    return True


# ---- block rules ----

SIGNIFICANT = re.compile(r"[$\\`]")


def _code_span(src: str, pos: int, upto: int) -> tuple[int, int]:
    """The run of backticks at src[pos] as (its length, the end of the code span it opens or -1): the span closes
    at a run of as many backticks that starts before `upto`."""
    size, n = len(src), 1
    while pos + n < size and src[pos + n] == "`":
        n += 1
    q = pos + n
    while q < upto:
        q = src.find("`", q)
        if q < 0 or q >= upto:
            break
        k = 1
        while q + k < size and src[q + k] == "`":
            k += 1
        if k == n:
            return n, q + k
        q += k
    return n, -1


def _walk(src: str, pos: int, upto: int, maximum: int, memo: dict, each=None) -> tuple[int, int]:
    """Walks src[pos:upto] the way the inline rules will (formulas, code spans, escapes), calling `each(start, m)` for
    every formula, and returns (where it stopped, the end of a formula that starts before `upto` and ends after it,
    or -1). A formula may end anywhere up to `maximum`; a code span ends before `upto`."""
    while pos < upto:
        m = SIGNIFICANT.search(src, pos, upto)
        if not m:
            return upto, -1
        pos = m.start()
        c = src[pos]
        if c == "`":
            n, found = _code_span(src, pos, upto)
            pos = pos + n if found < 0 else found
            continue
        f = math_at(src, pos, maximum, memo)
        if f:
            if f.end > upto:
                return pos, f.end
            if each:
                each(pos, f)
            pos = f.end
        elif c == "\\" and src[pos + 1:pos + 2] in PUNCT:
            pos += 2
        else:
            pos += 1
    return pos, -1


def paragraph(state, startLine: int, endLine: int, silent: bool) -> bool:
    """`paragraph`, as markdown-it's, except that a paragraph does not end inside a formula: a line of a displayed
    formula that looks like a list item, a heading, a rule, a quote or a table, or is blank, stays in it."""
    terminators = state.md.block.ruler.getRules("paragraph")
    old_parent = state.parentType
    memo, maximum = _memo(state).find, state.eMarks[endLine - 1]
    scanned = state.bMarks[startLine] + state.tShift[startLine]
    nextLine = startLine + 1
    state.parentType = "paragraph"
    while nextLine < endLine:
        ends = state.isEmpty(nextLine)
        if not ends:
            if state.sCount[nextLine] - state.blkIndent > 3 or state.sCount[nextLine] < 0:
                nextLine += 1
                continue
            ends = any(rule(state, nextLine, endLine, True) for rule in terminators)
            if not ends:
                nextLine += 1
                continue
        scanned, end = _walk(state.src, scanned, state.eMarks[nextLine - 1], maximum, memo)
        if end < 0:
            break
        while state.eMarks[nextLine] < end:                   # the line the formula ends on; the loop goes on after it
            nextLine += 1
        nextLine += 1
    content = state.getLines(startLine, nextLine, state.blkIndent, False).strip(SPACE)
    state.line = nextLine
    token = state.push("paragraph_open", "p", 1)
    token.map = [startLine, state.line]
    token = state.push("inline", "", 0)
    token.content = content
    token.map = [startLine, state.line]
    token.children = []
    state.push("paragraph_close", "p", -1)
    state.parentType = old_parent
    return True


MASK = "\ue000"       # stands for a bar inside a formula while the table rule splits a row into cells


def _masked(state) -> str | None:
    """The source with every `|` inside a formula of one line replaced by MASK (same length, so line marks hold), or
    None when no formula has one."""
    cache = _memo(state)
    if cache.masked is not False:
        return cache.masked
    src = state.src
    cache.masked = None
    if "|" not in src or MASK in src:
        return None
    memo, out, done = {}, [], 0

    def each(start: int, m: Formula) -> None:
        nonlocal done
        body = src[start:m.end]
        if "|" in body:
            out.append(src[done:start] + body.replace("|", MASK))
            done = m.end

    bar = src.find("|")
    while bar >= 0:                                           # each line with a bar, once
        pos = src.rfind("\n", 0, bar) + 1
        eol = src.find("\n", bar)
        if eol < 0:
            eol = len(src)
        _walk(src, pos, eol, eol, memo, each)                 # maximum = eol: a row is one line
        bar = src.find("|", eol + 1)
    if done:
        cache.masked = "".join(out) + src[done:]
    return cache.masked


def table(state, startLine: int, endLine: int, silent: bool) -> bool:
    """`table`, as markdown-it's, except that a bar inside a formula does not end a cell ($|x|$, $\\|v\\|$)."""
    mask = _masked(state)
    if mask is None:
        return stock_table(state, startLine, endLine, silent)
    src, start = state.src, len(state.tokens)
    state.src = mask
    try:
        ok = stock_table(state, startLine, endLine, silent)
    finally:
        state.src = src
    for t in state.tokens[start:]:
        if t.type == "inline" and MASK in t.content:
            t.content = t.content.replace(MASK, "|")
    return ok


def fence(state, startLine: int, endLine: int, silent: bool) -> bool:
    """`fence`, backticks only: a line of tildes is a traceback's underline far more often than a fence."""
    pos = state.bMarks[startLine] + state.tShift[startLine]
    if state.src[pos:pos + 1] != "`":
        return False
    return stock_fence(state, startLine, endLine, silent)


def heading(state, startLine: int, endLine: int, silent: bool) -> bool:
    """`heading`, as markdown-it's: its text is trimmed of spaces, tabs and line ends only, as the browser's
    markdown-it trims it; markdown-it-py's own rule takes a no-break or an ideographic space off as well."""
    src = state.src
    pos, maximum = state.bMarks[startLine] + state.tShift[startLine], state.eMarks[startLine]
    if state.sCount[startLine] - state.blkIndent >= 4 or pos >= maximum or src[pos] != "#":
        return False
    level = 1
    pos += 1
    while pos < maximum and src[pos] == "#" and level <= 6:
        level += 1
        pos += 1
    if level > 6 or (pos < maximum and src[pos] not in " \t"):
        return False
    if silent:
        return True
    maximum = state.skipSpacesBack(maximum, pos)                # a closing run of hashes after a space is not text
    tail = state.skipCharsStrBack(maximum, "#", pos)
    if tail > pos and src[tail - 1] in " \t":
        maximum = tail
    state.line = startLine + 1
    token = state.push("heading_open", f"h{level}", 1)
    token.markup = "#" * level
    token.map = [startLine, state.line]
    token = state.push("inline", "", 0)
    token.content = src[pos:maximum].strip(" \t\n\r")
    token.map = [startLine, state.line]
    token.children = []
    token = state.push("heading_close", f"h{level}", -1)
    token.markup = "#" * level
    return True


def _never(state, startLine: int, endLine: int, silent: bool) -> bool:
    """`code`, which never matches. markdown-it-py lets a line indented by four columns start a block of another
    kind when its `code` rule is off, and markdown-it does not; with the rule on and matching nothing, such a line
    is a paragraph's on both sides and no indented code is ever read."""
    return False


# ---- the parser ----

OPTIONS = {"html": False, "xhtmlOut": False, "breaks": True, "linkify": False, "typographer": False, "maxNesting": 100}
RULES = {
    "core": ["normalize", "block", "inline"],                    # not text_join: text_special stays apart
    "block": ["table", "code", "fence", "blockquote", "hr", "list", "heading", "paragraph"],
    "inline": ["text", "newline", "escape", "backticks", "emphasis", "link", "autolink", "entity"],
    "inline2": ["balance_pairs", "emphasis", "fragments_join"],
}
LINK = re.compile(r"(?:https?://|mailto:)", re.I)


def validate_link(url: str) -> bool:
    """Only these may be a link's address; anything else leaves the link as the text it was written as."""
    return bool(LINK.match(str(url).strip(SPACE)))


def normalize_link(url: str) -> str:
    """A link's address as markdown-it's `normalizeLink` gives it, trimmed first of the white space the browser trims:
    U+FEFF is white space there and not in Python's `str.strip`."""
    return stock_normalize_link(url.strip(SPACE))


def normalize_link_text(url: str) -> str:
    """An autolink's text as markdown-it's `normalizeLinkText` gives it, trimmed first as `normalize_link` trims."""
    return stock_normalize_link_text(url.strip(SPACE))


def autolink(state, silent: bool) -> bool:
    """`autolink`, as markdown-it's, except that an address which ends with a line break is no link: the `$` of
    markdown-it-py's pattern matches before a final newline too, the browser's only at the end."""
    start = state.pos
    if not stock_autolink(state, True):
        return False
    end, state.pos = state.pos, start
    if state.src[end - 2] == "\n":
        return False
    return stock_autolink(state, silent)


BARE_SCHEME = re.compile(r"(?:^|[^A-Za-z0-9.+-])(https?)$", re.I)
BARE_STOP = re.compile(r'[\s<>"]')
BARE_TRAIL = set(".,;:!?'\"*_")


def bare_address(url: str) -> str:
    """A bare address without the characters at its end that are the sentence's, not the address's (client/prose.js
    `bareAddress`)."""
    while url:
        last = url[-1]
        if (last in BARE_TRAIL or (last == ")" and url.count("(") < url.count(")")) or (last == "]" and url.count("[") < url.count("]"))
                or (last == "}" and url.count("{") < url.count("}"))):
            url = url[:-1]
        else:
            break
    return url


def bare_link(state, silent: bool) -> bool:
    """`bare_link`: a bare http or https address in the text is a link whose text is its address (R-287), read as
    client/prose.js reads it: at the `:` after a scheme, to the first space, `<`, `>` or `"`, without what ends a
    sentence or a closing bracket it does not open."""
    if state.linkLevel > 0:
        return False
    src, pos = state.src, state.pos
    if src[pos:pos + 3] != "://":
        return False
    m = BARE_SCHEME.search(state.pending)
    if not m:
        return False
    proto = m.group(1)
    end = pos + 3
    while end < state.posMax and not BARE_STOP.match(src[end]):
        end += 1
    url = bare_address(src[pos - len(proto):end])
    if not re.match(r"https?://[A-Za-z0-9]", url, re.I):
        return False
    full = state.md.normalizeLink(url)
    if not state.md.validateLink(full):
        return False
    if not silent:
        state.pending = state.pending[:-len(proto)]
        t = state.push("link_open", "a", 1)
        t.attrs = {"href": full}
        t.markup, t.info = "linkify", "auto"
        t = state.push("text", "", 0)
        t.content = state.md.normalizeLinkText(url)
        t = state.push("link_close", "a", -1)
        t.markup, t.info = "linkify", "auto"
    state.pos += len(url) - len(proto)
    return True


def parser() -> MarkdownIt:
    """The parser for agent prose: the preset `zero` and an explicit list of rules, so that a rule a later
    markdown-it-py adds never turns itself on."""
    md = MarkdownIt("zero", OPTIONS)
    md.core.ruler.enableOnly(RULES["core"])
    md.block.ruler.enableOnly(RULES["block"])
    md.inline.ruler.enableOnly(RULES["inline"])
    md.inline.ruler2.enableOnly(RULES["inline2"])
    md.validateLink = validate_link
    md.normalizeLink = normalize_link
    md.normalizeLinkText = normalize_link_text
    md.inline.ruler.at("escape", escape)
    md.inline.ruler.before("escape", "math", math)               # before escape, backticks and emphasis
    md.inline.ruler.after("math", "textcmd", textcmd)
    md.inline.ruler.before("emphasis", "plain_marks", plain_marks)
    md.inline.ruler.at("autolink", autolink)
    md.inline.ruler.after("autolink", "bare_link", bare_link)
    md.block.ruler.at("paragraph", paragraph)
    md.block.ruler.at("table", table, {"alt": ["paragraph", "reference"]})
    md.block.ruler.at("code", _never)
    md.block.ruler.at("fence", fence, {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.block.ruler.at("heading", heading, {"alt": ["paragraph", "reference", "blockquote"]})
    return md


MD = parser()
# The four rule caches are built here, at import: markdown-it-py fills one at its first use, and a thread that parses
# meanwhile reads it half filled.
MD.parse("a", {})


def block_tokens(text) -> list[Token]:
    """Free prose as markdown-it's block tokens; an `inline` token carries its `children`."""
    return MD.parse("" if text is None else str(text), {})


def inline_tokens(text) -> list[Token]:
    """A single field as inline tokens: no block rule runs, so `# x`, `1. x`, `- x` and `> x` stay text."""
    tokens = MD.parseInline("" if text is None else str(text), {})
    return (tokens[0].children or []) if tokens else []


def plain_spans(text: str) -> list[tuple[int, int, Formula | None]]:
    """The formulas and the backtick spans of a text that is not Markdown, in order, as (start, end, the formula or
    None for a backtick span). The formulas are found with `math_at`, the way the parser finds them: a backslash
    takes the punctuation character after it, and a backtick span that starts first wins. A backtick span is of one
    line here: with no paragraphs read, a lone backtick must not reach the next one lines below."""
    out: list[tuple[int, int, Formula | None]] = []
    pos, size, memo = 0, len(text), {}
    while pos < size:
        m = SIGNIFICANT.search(text, pos)
        if not m:
            break
        pos = m.start()
        c = text[pos]
        if c == "`":
            eol = text.find("\n", pos)
            n, found = _code_span(text, pos, size if eol < 0 else eol)
            if found >= 0:
                out.append((pos, found, None))
            pos = pos + n if found < 0 else found
            continue
        f = math_at(text, pos, size, memo)
        if f:
            out.append((pos, f.end, f))
            pos = f.end
        elif c == "\\" and text[pos + 1:pos + 2] in PUNCT:
            pos += 2
        else:
            pos += 1
    return out


def formulas(text: str) -> list[tuple[int, int]]:
    """The (start, end) of every formula of a text that is not Markdown (`plain_spans`)."""
    return [(start, end) for start, end, f in plain_spans(text) if f is not None]


# ---- the parity form ----

WITH_CONTENT = frozenset(("text", "text_special", "code_inline", "math_inline", "math_display"))


def _quoted(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def compact(tokens: list[Token]) -> list[str]:
    """One string per token, the form `tests/fixtures/prose/tokens.json` records: the type, and with it what a
    renderer reads of the token; an `inline` token is replaced by its children, an empty `text` is left out."""
    out: list[str] = []
    for t in tokens:
        kind = t.type
        if kind == "inline":
            out += compact(t.children or [])
        elif kind == "text" and not t.content:
            continue
        elif kind in WITH_CONTENT:
            out.append(f"{kind} {_quoted(t.content)}")
        elif kind == "fence":
            info = t.info.strip(SPACE)
            out.append((f"fence:{info} " if info else "fence ") + _quoted(t.content))
        elif kind == "heading_open":
            out.append(f"heading_open {t.tag}")
        elif kind == "ordered_list_open" and "start" in t.attrs:
            out.append(f"ordered_list_open start={t.attrs['start']}")
        elif kind == "link_open":
            out.append(f"link_open {t.attrs.get('href', '')}")
        elif kind in ("th_open", "td_open") and "style" in t.attrs:
            out.append(f"{kind} {str(t.attrs['style']).removeprefix('text-align:')}")
        elif kind == "paragraph_open" and t.hidden:
            out.append("paragraph_open hidden")
        elif kind == "textcmd_open":
            out.append(f"textcmd_open {t.info}")
        else:
            out.append(kind)
    return out
