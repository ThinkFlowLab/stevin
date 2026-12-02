"""A paper's LaTeX source, the best form a mathematics paper comes in: a `.tex` file, or arXiv's e-print (a gzipped tar of
the source, or one gzipped `.tex`). Unpacked in memory, never onto the disk: each member is read by name, absolute paths
and `..` are refused, and there are limits on the members' count and total size (a tar bomb stops at the limit). The
main file is the one with `\\documentclass` and `\\begin{document}`; `\\input` and `\\include` are inlined to a fixed
depth. No TeX is run.

Each section becomes a page; each theorem-like environment one paragraph whose `label` is its number as the PDF prints
it ("Lemma 4.1"), computed here from the preamble's `\\newtheorem` declarations (a shared counter, a counter reset
`[section]`, `\\appendix` lettering), so an outline's labels are exact for LaTeX and need no model; `\\ref` to a label
becomes that number (`\\cref` with its kind). The paper's own macros (its preamble's and its own packages') are
expanded in the text, so what is kept is standard LaTeX, as the PDF prints it; their definitions and the
bibliography (`.bbl` or `thebibliography`) go to `meta.json`."""

try:
    from corpus.parsers.common import MAX_PAGES, page_of, write
except ImportError:
    pass

import gzip
import io
import posixpath
import re
import tarfile

MAX_MEMBERS = 3000
MAX_BYTES = 200 * 1024 * 1024            # unpacked, all members together
MAX_DEPTH = 8                            # \input inside \input …
TEXT = (".tex", ".bbl", ".ltx", ".sty")
STRUCT = [("part", None), ("chapter", None), ("section", None), ("subsection", None), ("subsubsection", None)]
DEFAULT_THEOREMS = {"proof": None}       # amsthm's proof has no number


class Refused(Exception):
    pass


def unpack(data, name="paper"):
    """{path: text} of the source's text files. A plain `.tex`, a gzipped `.tex`, or a (gzipped) tar."""
    raw = data
    if data[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
            raw = g.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise Refused(f"the source is more than {MAX_BYTES // 2**20} MB once unpacked")
    try:
        tf = tarfile.open(fileobj=io.BytesIO(raw), mode="r:")
    except tarfile.TarError:
        tf = None
    if tf is None:
        return {name + ".tex": raw.decode("utf-8", "replace")}
    files, total = {}, 0
    for k, m in enumerate(tf):
        if k >= MAX_MEMBERS:
            raise Refused(f"the archive has more than {MAX_MEMBERS} members")
        path = m.name
        if path.startswith("/") or ".." in path.replace("\\", "/").split("/") or re.match(r"^[A-Za-z]:", path):
            raise Refused(f"a member's path leaves the archive: {path[:80]}")
        if not m.isfile():
            continue                     # links, devices and directories are never followed
        total += m.size
        if total > MAX_BYTES:
            raise Refused(f"the source is more than {MAX_BYTES // 2**20} MB once unpacked")
        if path.lower().endswith(TEXT):
            files[posixpath.normpath(path)] = tf.extractfile(m).read().decode("utf-8", "replace")
    return files


def strip_comments(text):
    return re.sub(r"(?<!\\)%[^\n]*", "", text)


def main_file(files):
    cands = [p for p, t in files.items() if p.endswith((".tex", ".ltx")) and re.search(r"\\documentclass", strip_comments(t))]
    if not cands:
        cands = [p for p in files if p.endswith((".tex", ".ltx"))]
    if not cands:
        raise Refused("no .tex file in the source")
    with_doc = [p for p in cands if "\\begin{document}" in files[p]]
    return max(with_doc or cands, key=lambda p: (posixpath.basename(p) in ("main.tex", "ms.tex", "paper.tex"), len(files[p])))


def inline(files, path, depth=0):
    text = strip_comments(files.get(path, ""))
    base = posixpath.dirname(path)

    def sub(m):
        if depth >= MAX_DEPTH:
            return ""
        arg = m.group(2).strip()
        for cand in (arg, arg + ".tex"):
            for p in (posixpath.normpath(posixpath.join(base, cand)), posixpath.normpath(cand)):
                if p in files:
                    return inline(files, p, depth + 1)
        return ""
    def package(m):                      # the paper's own package (its smile.sty, arXiv:2601.08297) holds its macros
        if depth >= MAX_DEPTH:
            return m.group(0)
        own = [p for p in (posixpath.normpath(posixpath.join(base, n.strip() + ".sty")) for n in m.group(1).split(",")) if p in files]
        return m.group(0) + "".join("\n" + inline(files, p, depth + 1) + "\n" for p in own)
    text = re.sub(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}", package, text)
    return re.sub(r"\\(input|include)\s*\{([^}]*)\}", sub, text)


def braced(text, i):
    """The text of the brace group starting at text[i] == '{', and the index after it."""
    if i >= len(text) or text[i] != "{":
        return "", i
    depth, j = 0, i
    while j < len(text):
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[i + 1:j], j + 1
        j += 1
    return text[i + 1:], len(text)


def theorems(preamble):
    """{env: {"title", "counter", "within"}} from \\newtheorem{env}[shared]{Title}[within] and \\newtheorem*{env}{Title}."""
    envs = {}
    for m in re.finditer(r"\\newtheorem(\*?)\s*\{([^}]+)\}\s*(?:\[([^\]]+)\])?\s*\{([^}]+)\}\s*(?:\[([^\]]+)\])?", preamble):
        star, env, shared, title, within = m.groups()
        envs[env.strip()] = {"title": title.strip(), "counter": None if star else (shared or env).strip(),
                             "within": (within or "").strip() or None}
    for env, info in envs.items():           # a shared counter numbers as its owner does
        if info["counter"] and info["counter"] != env and info["counter"] in envs:
            info["within"] = envs[info["counter"]]["within"]
    return envs


def macros(preamble):
    out = []
    for m in re.finditer(r"\\(?:re)?newcommand\*?\s*\{?\\[A-Za-z@]+\}?|\\DeclareMathOperator\*?\s*\{\\[A-Za-z]+\}|\\def\\[A-Za-z@]+", preamble):
        line_end = preamble.find("\n", m.start())
        out.append(preamble[m.start(): line_end if line_end != -1 else None].strip())
    return out[:1500]


# Commands the parse itself reads, and TeX's own control: never replaced, whatever a paper redefines.
KEEP = {"begin", "end", "label", "ref", "cref", "Cref", "eqref", "autoref", "cite", "citet", "citep", "section", "subsection",
        "subsubsection", "paragraph", "part", "chapter", "appendix", "item", "input", "include", "newtheorem", "title", "author",
        "bibitem", "caption", "footnote", "thanks", "newcommand", "renewcommand", "providecommand", "def", "let",
        "DeclareMathOperator", "acrodef", "acro", "newacronym", "documentclass", "usepackage", "maketitle"}
TEX_INTERNALS = re.compile(r"@|\\(?:if[a-zA-Z]*|else|fi|csname|expandafter|futurelet|catcode|edef|xdef|gdef|let|def|"
                           r"newcommand|renewcommand|NewDocumentCommand|DeclareRobustCommand|ensuremath\s*\\)\b")
ROMAN_MACRO = re.compile(r"^\s*\\uppercase\s*\\expandafter\s*\{\s*\\romannumeral\s*(#\d)\s*\}\s*$")
EXPAND_GROWTH = 4                        # the expanded body may be at most this many times the source, plus a margin
_DEF = re.compile(r"\\(?:(re|provide)?newcommand\*?\s*(?:\{\s*\\([A-Za-z]+)\s*\}|\\([A-Za-z]+))\s*(?:\[\s*(\d)\s*\])?\s*(\[)?"
                  r"|DeclareMathOperator(\*?)\s*\{\s*\\([A-Za-z]+)\s*\}"
                  r"|def\s*\\([A-Za-z]+)((?:#\d)*)\s*(?=\{)"
                  r"|(acrodef|acro)\s*(?=\{)|newacronym\s*(?:\[[^\]]*\])?\s*(?=\{))")


def bracket(text, i):
    """The [optional argument] at text[i] (after spaces), and the index after it; None when there is none."""
    while i < len(text) and text[i] in " \t\n":
        i += 1
    if i >= len(text) or text[i] != "[":
        return None
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
        elif text[j] == "]" and depth == 0:
            return text[i + 1:j], j + 1
    return None


def group_at(text, i):
    """The brace group at text[i] after spaces: (content, end), or None."""
    while i < len(text) and text[i] in " \t\n":
        i += 1
    if i < len(text) and text[i] == "{":
        val, end = braced(text, i)
        if end > i:
            return val, end
    return None


def definitions(text):
    """The paper's own macros, {name: (count of arguments, default of an optional first one or None, body)}, its
    acronyms {key: (short, long)}, and the spans of the definitions (taken out of the text). A definition that does
    TeX's internal work (`@`, `\\if…`, `\\csname`, catcodes) or redefines what the parse reads is not kept."""
    defs, acr, spans = {}, {}, []
    for m in _DEF.finditer(text):
        end = m.end()
        if m.group(10) or (m.group(0).startswith("\\newacronym")):       # \acrodef{key}[short]{long}, \newacronym{key}{short}{long}
            key = group_at(text, end)
            if not key:
                continue
            short = bracket(text, key[1])
            if m.group(10):
                long_ = group_at(text, short[1] if short else key[1])
                short_t = short[0] if short else key[0]
            else:
                sh = group_at(text, key[1])
                long_ = group_at(text, sh[1]) if sh else None
                short_t = sh[0] if sh else key[0]
            if long_:
                acr[key[0].strip()] = (short_t.strip(), long_[0].strip())
                spans.append((m.start(), long_[1]))
            continue
        name = m.group(2) or m.group(3) or m.group(7) or m.group(8)
        default = None
        if m.group(5):                                    # \newcommand\X[n][default]{…}
            got = bracket(text, end - 1)
            if not got:
                continue
            default, end = got
        body = group_at(text, end)
        if not body or not name:
            continue
        spans.append((m.start(), body[1]))
        if m.group(7):
            n, val = 0, "\\operatorname" + m.group(6) + "{" + body[0] + "}"
        elif m.group(8):
            n, val = len(m.group(9)) // 2, body[0]
        else:
            n, val = int(m.group(4) or 0), body[0]
        if ROMAN_MACRO.match(val):                         # \uppercase\expandafter{\romannumeral#1}: a numeral, written out after
            val = r"\URomanNumeral{" + ROMAN_MACRO.match(val).group(1) + "}"
        if name in KEEP or TEX_INTERNALS.search(val) or (m.group(1) == "provide" and name in defs):
            continue
        defs[name] = (n, default, re.sub(r"\\xspace\b", "", val))
    return defs, acr, spans


def expand(text, defs, acr, depth=0):
    """The text with the paper's own macros replaced by what they stand for, so what is kept is standard LaTeX, as the
    PDF prints it (a paper's own macros copied into a row cannot be typeset or formalised).
    Arguments are read as TeX reads them (a brace group or one token); an acronym becomes its short form (\\acl its long
    one). A macro inside a macro is expanded in turn, to a fixed depth."""
    if depth > 12 or not (defs or acr):
        return text
    out, i, n = [], 0, len(text)
    tok = re.compile(r"\\([A-Za-z]+)|\\.", re.S)
    while True:
        m = tok.search(text, i)
        if not m:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        name, end = m.group(1), m.end()
        if name and name in defs:
            count, default, body = defs[name]
            args, j = [], end
            if count and default is not None:
                opt = bracket(text, j)
                args.append(opt[0] if opt else default)
                j = opt[1] if opt else j
            while len(args) < count:
                g = group_at(text, j)
                if g:
                    args.append(g[0])
                    j = g[1]
                    continue
                k = j
                while k < n and text[k] in " \t\n":
                    k += 1
                one = tok.match(text, k)
                if one:
                    args.append(one.group(0))
                    j = one.end()
                elif k < n:
                    args.append(text[k])
                    j = k + 1
                else:
                    break
            if len(args) < count:
                out.append(m.group(0))
                i = end
                continue
            val = ""
            for piece in re.split(r"(#\d)", body):
                if re.fullmatch(r"#\d", piece):
                    k = int(piece[1])
                    piece = args[k - 1] if 0 < k <= len(args) else ""
                    if re.search(r"\\[A-Za-z]+$", val) and piece[:1].isalpha():
                        piece = " " + piece                       # \partial#1 with S: \partial S, as TeX reads it
                val += piece
            val = expand(val, defs, acr, depth + 1)
            if re.search(r"\\[A-Za-z]+$", val) and j < n and text[j].isalpha():
                val += " "                                    # \foo x after \foo → \alpha: never \alphax
            before = next((o for o in reversed(out) if o), "")
            if val[:1].isalpha() and re.search(r"\\[A-Za-z]+$", before):
                val = " " + val                               # \partial\attn with \attn → S: \partial S, never \partialS
            out.append(val)
            i = j
        elif name in ("ac", "acs", "acl", "acp", "acf", "Ac", "Acp", "Acl", "acsp", "aclp") and acr:
            g = group_at(text, end)
            if g and g[0].strip() in acr:
                short, long_ = acr[g[0].strip()]
                plural = name.endswith("p")
                word = long_ if name.lower().startswith("acl") else short
                if name.lower().startswith("acf"):
                    word = f"{long_} ({short})"
                if name[0] == "A":
                    word = word[:1].upper() + word[1:]
                out.append(word + ("s" if plural else ""))
                i = g[1]
            else:
                out.append(m.group(0))
                i = end
        else:
            out.append(m.group(0))
            i = end
    return "".join(out)


def expanded(body, preamble):
    """The body with the paper's macros (its preamble's, its own packages', and those defined in the body) expanded, the
    definitions themselves taken out; as written when the expansion would grow past EXPAND_GROWTH times."""
    defs, acr, _ = definitions(preamble + "\n" + body)
    _, _, spans = definitions(body)
    for a, b in sorted(spans, reverse=True):
        body = body[:a] + body[b:]
    got = numerals(expand(body, defs, acr))
    return got if len(got) <= EXPAND_GROWTH * len(body) + 100_000 else body


def roman(n):
    out = ""
    for v, r in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"),
                 (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out, n = out + r, n - v
    return out


def numerals(text):
    """TeX's \\romannumeral of a written number, as the PDF prints it (KaTeX has none): \\RM{1} of a paper is "(i)"."""
    text = re.sub(r"\\URomanNumeral\{\s*(\d{1,4})\s*\}", lambda m: r"\mathrm{" + roman(int(m.group(1))).upper() + "}", text)
    return re.sub(r"\\romannumeral\s*(\d{1,4})\b", lambda m: r"\mathrm{" + roman(int(m.group(1))) + "}", text)


def lists(text):
    """enumerate, itemize and description as the PDF prints them: "(1)", "•" or an item's own label on a line of its
    own; a list is text, not mathematics (else the outline typesets `\\begin{enumerate} \\item` as a formula)."""
    stack, out, pos = [], [], 0
    for m in re.finditer(r"\\begin\s*\{(enumerate|itemize|description)\}(?:\s*\[[^\]]*\])?|\\end\s*\{(enumerate|itemize|description)\}|"
                         r"\\item\b\s*(?:\[([^\]]*)\])?\s*", text):
        out.append(text[pos:m.start()])
        pos = m.end()
        if m.group(1):
            stack.append([m.group(1), 0])
        elif m.group(2):
            if stack:
                stack.pop()
            out.append("\n")
        else:
            kind = stack[-1] if stack else ["itemize", 0]
            kind[1] += 1
            mark = m.group(3) if m.group(3) is not None else f"({kind[1]})" if kind[0] == "enumerate" else "•"
            out.append("\n" + "  " * max(len(stack) - 1, 0) + (mark + " " if mark else ""))
    return "".join(out) + text[pos:]


def clean(text):
    """Prose a reader can search: labels and layout commands dropped, lists as text, the mathematics left as written."""
    text = lists(re.sub(r"\\label\s*\{[^}]*\}", "", text))
    text = re.sub(r"\\(?:noindent|medskip|smallskip|bigskip|newpage|clearpage|centering|maketitle|par|appendix|tableofcontents)\b", "", text)
    text = re.sub(r"\\end\s*\{thebibliography\}", "", text)
    text = re.sub(r"\\(?:vspace|hspace)\*?\s*\{[^}]*\}", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", text).strip()


NOT_A_NAME = ("thanks", "footnote", "footnotemark", "textsuperscript", "inst", "affil", "affiliation", "email", "orcid", "href", "url", "texttt")
AFFILIATION = re.compile(r"@|\b(?:Universit|Institut|Department|Dept\.|Laborator|Lab\b|College|School|Cent(?:er|re)|Academy|Inc\.)", re.I)


def drop_commands(text, names):
    """The text without the named commands and their brace arguments, nested braces included."""
    out, pos = [], 0
    for m in re.finditer(r"\\(?:" + "|".join(names) + r")\b\*?\s*(?:\[[^\]]*\])?\s*", text):
        if m.start() < pos:
            continue
        out.append(text[pos:m.start()])
        _, pos = braced(text, m.end())
        pos = max(pos, m.end())
    return "".join(out) + text[pos:]


TEXT_STYLE = ("textbf", "textit", "textsc", "textsl", "textsf", "textrm", "textup", "textmd", "textnormal", "emph", "mbox",
              "text", "uppercase", "MakeUppercase")
SWITCHES = re.compile(r"\\(?:tiny|scriptsize|footnotesize|small|normalsize|large|Large|LARGE|huge|Huge|bfseries|mdseries|"
                      r"itshape|slshape|scshape|upshape|sffamily|rmfamily|ttfamily|normalfont|boldmath|em|bf|it|sc|sf|rm|tt|sl)"
                      r"(?![A-Za-z])\s*")
MATH = re.compile(r"\$\$.*?\$\$|\$[^$]*\$|\\\(.*?\\\)", re.S)
# LaTeX's accents in text (Andr\'eka, M\"{u}hlb\"ock, \c{c}) as the letters they make, and its special letters
COMBINING = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307",
             "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "r": "\u030a"}
LETTERS = {"ss": "ß", "o": "ø", "O": "Ø", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å", "l": "ł",
           "L": "Ł", "i": "ı", "j": "ȷ"}
SYMBOL_ACCENT = re.compile(r"\\(['`^\"~=.])\s*(?:\{\s*(\\[ij]|[A-Za-z])\s*\}|(\\[ij])(?![A-Za-z])|([A-Za-z]))")
LETTER_ACCENT = re.compile(r"\\([uvHckr])(?:\s*\{\s*(\\[ij]|[A-Za-z])\s*\}|\s+([A-Za-z]))")
SPECIAL = re.compile(r"\\(ss|ae|AE|oe|OE|aa|AA|o|O|l|L|i|j)(?![A-Za-z])(?:\{\})?")


def accents(text):
    """Text with LaTeX's accent commands and special letters written as the Unicode letters they make."""
    import unicodedata

    def letter(s):
        return LETTERS[s[1:]] if s.startswith("\\") else s

    def mark(m):
        base = next(g for g in m.groups()[1:] if g)
        return unicodedata.normalize("NFC", letter(base) + COMBINING[m.group(1)])
    text = LETTER_ACCENT.sub(mark, SYMBOL_ACCENT.sub(mark, text))
    return SPECIAL.sub(lambda m: LETTERS[m.group(1)], text)


def plain_text(text):
    """What a title or a name says, as text: text-style commands give their argument, font and size switches, line
    breaks, control spaces and grouping braces go; the mathematics between dollars stays as written, for the page to
    typeset."""
    def prose(s):
        for _ in range(16):                     # nested: \textbf{{\scshape …}}
            m = re.search(r"\\(?:" + "|".join(TEXT_STYLE) + r")\*?\s*(?=\{)", s)
            if not m:
                break
            inner, end = braced(s, m.end())
            s = s[:m.start()] + inner + s[end:]
        s = SWITCHES.sub("", accents(s))
        s = re.sub(r"\\\\\*?(?:\[[^\]]*\])?|\\newline\b|\\ |~", " ", s)
        return s.replace("{", "").replace("}", "")
    out, pos = [], 0
    for m in MATH.finditer(text):
        out.append(prose(text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(prose(text[pos:]))
    return "".join(out)


NAME_SEPARATOR = r"\\(?:and|AND|And|quad|qquad)\b|\\&|&|,(?![^{]*\})|;"


def author_names(val):
    """The names in an \\author: separated by \\and, \\&, commas, line breaks or spacing (\\quad), marks and
    affiliations dropped; at most 60 names of at most 200 characters, as the server keeps them. When the first line
    holds several names and the lines below it hold one entry each, those lines are the affiliation ("A \\& B \\\\ IST
    Austria"), not more names."""
    val = accents(drop_commands(val, NOT_A_NAME))                 # before the marks go: \^o is a letter, not a mark
    val = re.sub(r"\$[^$]*\$|\^\{[^}]*\}|\^\S", "", val)
    lines = re.split(r"\\\\\*?(?:\[[^\]]*\])?", val)
    if len(lines) > 1 and re.search(NAME_SEPARATOR, lines[0]) and not any(re.search(NAME_SEPARATOR, x) for x in lines[1:]):
        val = lines[0]
    val = re.sub(r"(?<!\\)\\ ", " ", SWITCHES.sub("", val))       # a control space, not a line break's backslash
    names = []
    for part in re.split(NAME_SEPARATOR + r"|\\newline\b|\\\\|\n", val):
        name = " ".join(clean(part).replace("~", " ").replace("{", "").replace("}", "").split()).strip(" *")
        if re.search(r"[^\W\d_]", name) and len(name) <= 200 and not AFFILIATION.search(name):
            names.append(name)
    return names[:60]


def number(counters, within_of, counter):
    within = within_of.get(counter)
    n = counters.get(counter, 0)
    if within and counters.get(within):
        return f"{section_label(counters, within)}.{n}"
    return str(n)


def section_label(counters, level):
    if level == "section" and counters.get("@appendix"):
        return chr(ord("A") + counters["section"] - 1) if counters.get("section") else "A"
    if level == "subsection":
        return f"{section_label(counters, 'section')}.{counters.get('subsection', 0)}"
    return str(counters.get(level, 0))


def parse(files):
    main = main_file(files)
    text = inline(files, main)
    pre, _, body = text.partition("\\begin{document}")
    body = body.split("\\end{document}")[0] if body else text
    pre = pre if body is not text else ""
    defs, acr, _ = definitions(pre + "\n" + body)
    body = expanded(body, pre)
    envs = {**DEFAULT_THEOREMS, **theorems(pre)}
    within_of = {i["counter"]: i["within"] for i in envs.values() if i and i["counter"]}
    meta = {"title": None, "authors": [], "macros": macros(pre), "references": []}
    for field, key in (("title", "title"), ("author", "authors")):
        m = re.search(r"\\" + field + r"\s*(?:\[[^\]]*\])?\s*(?=\{)", text)
        if m:
            val, _ = braced(text, m.end())
            val = expand(val, defs, acr)
            meta[key] = " ".join(clean(plain_text(drop_commands(val, NOT_A_NAME))).split()) if key == "title" else author_names(val)

    # one pass for the numbers and labels, so a \ref anywhere reads as the number
    counters, labels, items = {}, {}, []
    token = re.compile(r"\\(part|chapter|section|subsection|subsubsection)(\*?)\s*(?:\[[^\]]*\])?\s*(?=\{)|\\appendix\b|"
                       r"\\begin\s*\{([^}]+)\}|\\end\s*\{([^}]+)\}|\\label\s*\{([^}]+)\}|\\bibitem\b")
    pos, open_env = 0, []
    for m in token.finditer(body):
        level, star, beg, end, lab = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if m.group(0).startswith("\\appendix"):
            counters["@appendix"] = 1
            counters["section"] = 0
        elif level:
            title, after = braced(body, m.end())
            if not star:
                counters[level] = counters.get(level, 0) + 1
                for lower, _ in STRUCT[[s for s, _ in STRUCT].index(level) + 1:]:
                    counters[lower] = 0
                for c, w in within_of.items():
                    if w in [s for s, _ in STRUCT[[s for s, _ in STRUCT].index(level):]]:
                        counters[c] = 0
                lbl = section_label(counters, level) if level in ("section", "subsection") else str(counters[level])
                items.append(("heading", m.start(), after, {"level": level, "title": title, "label": lbl}))
                open_env.append(("@heading", lbl))
            else:
                items.append(("heading", m.start(), after, {"level": level, "title": title, "label": None}))
        elif beg is not None:
            env = beg.strip()
            info = envs.get(env) if env in envs else None
            if env in envs:
                if info and info["counter"]:
                    counters[info["counter"]] = counters.get(info["counter"], 0) + 1
                    lbl = f"{info['title']} {number(counters, within_of, info['counter'])}"
                elif info:
                    lbl = info["title"]
                else:
                    lbl = "Proof"
                note = ""
                if body[m.end():m.end() + 1] == "[":
                    close = body.find("]", m.end())
                    note = body[m.end() + 1:close] if close != -1 else ""
                items.append(("env", m.start(), m.end(), {"env": env, "label": lbl, "note": note}))
                open_env.append((env, lbl))
        elif end is not None:
            if end.strip() in envs:
                items.append(("endenv", m.start(), m.end(), {"env": end.strip()}))
                while open_env and open_env[-1][0] != end.strip():
                    open_env.pop()
                if open_env:
                    open_env.pop()
        elif lab is not None:
            cur = next((l for e, l in reversed(open_env) if e != "proof"), None)
            if cur:
                labels[lab.strip()] = cur

    def refs(t):
        # \cref, \Cref and \autoref print the kind with the number ("Lemma F.10"), \ref and \eqref the number alone
        t = re.sub(r"\\(c|C|auto|eq)?ref\s*\{([^}]+)\}", lambda m: ", ".join(
            (lambda full: full if m.group(1) in ("c", "C", "auto") else full.split(" ")[-1])(labels.get(x.strip(), "??"))
            for x in m.group(2).split(",")), t)
        return t

    # the pages: one per numbered (or starred) section; the text before the first is the first page
    pages, cur, cur_paras = [], [], []

    def flush():
        if cur or cur_paras:
            pages.append((cur[:], cur_paras[:]))
        cur.clear()
        cur_paras.clear()

    k, i = 0, 0
    while k < len(items):
        kind, start, after, d = items[k]
        prose = refs(clean(body[i:start]))
        if prose:
            cur_paras.extend({"text": p.strip()} for p in re.split(r"\n\s*\n", prose) if p.strip())
        if kind == "heading":
            if d["level"] in ("part", "chapter", "section"):
                flush()
            head = (f"{d['label']} " if d["label"] else "") + " ".join(clean(d["title"]).split())
            cur_paras.append({"text": head, "kind": "heading", **({"label": f"Section {d['label']}"} if d["label"] and d["level"] == "section" else {})})
            i = after
        elif kind == "env" and d["env"] == "proof":
            # a proof is not one paragraph: results are often stated inside one (Bedert 2502.08624 states Lemma 7.4 to 7.14
            # inside the proof of Theorem 7.3), and each must stand on its own; the proof's text runs to the next item
            nxt = items[k + 1][1] if k + 1 < len(items) else len(body)
            text = refs(clean(body[after:nxt]))
            cur_paras.append({"text": f"Proof. {text}".strip(), "kind": "proof"})
            i = nxt
            k += 1
            continue
        elif kind == "endenv":
            nxt = items[k + 1][1] if k + 1 < len(items) else len(body)
            rest = refs(clean(body[after:nxt]))        # what a proof says after a result stated inside it
            if rest:
                cur_paras.extend({"text": p.strip(), "kind": "proof"} for p in re.split(r"\n\s*\n", rest) if p.strip())
            i = nxt
            k += 1
            continue
        elif kind == "env":
            depth, j = 1, k + 1
            while j < len(items) and depth:
                if items[j][0] == "env" and items[j][3]["env"] == d["env"]:
                    depth += 1
                elif items[j][0] == "endenv" and items[j][3]["env"] == d["env"]:
                    depth -= 1
                j += 1
            close = items[j - 1] if depth == 0 else None
            inner_end = close[1] if close else len(body)
            inner = body[after:inner_end]
            if d["note"]:
                inner = inner[inner.find("]") + 1:]
            text = refs(clean(re.sub(r"\\begin\s*\{[^}]+\}|\\end\s*\{[^}]+\}", lambda m: m.group(0) if not any(
                m.group(0).endswith("{" + e + "}") for e in envs) else "", inner)))
            head = d["label"] + (f" ({' '.join(clean(d['note']).split())})" if d["note"] else "") + "."
            para = {"text": f"{head} {text}".strip(), "kind": "proof" if d["env"] == "proof" else "result"}
            if d["env"] != "proof":
                para["label"] = d["label"]
            cur_paras.append(para)
            # environments nested inside are inside this paragraph already
            k = j
            i = close[2] if close else len(body)
            continue
        else:
            i = after
        k += 1
    tail = refs(clean(body[i:]))
    bib_at = tail.find("\\begin{thebibliography}")
    if bib_at != -1:
        meta["references"] += [clean(b) for b in re.split(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{[^}]*\}", tail[bib_at:])[1:]][:500]
        tail = tail[:bib_at]
    if tail:
        cur_paras.extend({"text": p.strip()} for p in re.split(r"\n\s*\n", tail) if p.strip())
    flush()
    for p, t in files.items():
        if p.endswith(".bbl"):
            meta["references"] += [clean(b) for b in re.split(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{[^}]*\}", t)[1:]][:500]
    out = []
    for n, (_, paras) in enumerate(pages[:MAX_PAGES], 1):
        text, built = "", []
        for k2, p in enumerate(paras):
            start = len(text) + (2 if text else 0)
            text = (text + "\n\n" if text else "") + p["text"]
            built.append({"i": k2, "start": start, "end": len(text), "source": "text", **p})
        out.append(page_of(n, text, built))
    if meta["references"]:
        refs_text = "\n\n".join(meta["references"])
        out.append(page_of(len(out) + 1, refs_text, [{**p, "kind": "reference"} for p in paragraphs_of_refs(meta["references"])]))
    meta["labels"] = labels
    return out, meta


def paragraphs_of_refs(refs):
    out, pos = [], 0
    for i, r in enumerate(refs):
        out.append({"i": i, "start": pos, "end": pos + len(r), "text": r, "source": "text"})
        pos += len(r) + 2
    return out


def main():
    import os
    name = next(f for f in ("paper.tar", "paper.tar.gz", "paper.gz", "paper.tex") if os.path.exists(f))
    try:
        files = unpack(open(name, "rb").read())
        pages, meta = parse(files)
    except Refused as e:
        raise SystemExit(f"refused: {e}")
    write(pages, meta)
