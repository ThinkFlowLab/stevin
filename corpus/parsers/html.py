"""An HTML page's text by the standard library's parser: scripts, styles and navigation dropped, the TeX source of its
formulas kept as `$…$` (MathJax's `<script type="math/tex">`, KaTeX's and MathML's `<annotation
encoding="application/x-tex">`; the rendered copy beside it skipped), one page per top-level heading."""

try:
    from corpus.parsers.common import MAX_PAGES, page_of, write
except ImportError:
    pass

import re
from html.parser import HTMLParser

BLOCK = {"p", "div", "li", "br", "tr", "section", "article", "blockquote", "pre", "dd", "dt", "table", "ul", "ol", "figure",
         "figcaption", "h3", "h4", "h5", "h6"}
SKIP = {"style", "nav", "header", "footer", "noscript", "svg", "button", "form", "select", "template", "script"}
PAGE = {"h1", "h2"}
VOID = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "wbr", "source", "embed", "param", "track"}


class Reader(HTMLParser):
    """Each open element remembers what it switched on (`skip`, `math`, `tex`), and its end switches that off again, so an
    unclosed `<p>` cannot leave the rest of the page dropped."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pages = [[]]
        self.open = []                   # [(tag, effect)] with effect one of None, "skip", "math", "tex-inline", "tex-display", "tex"
        self.title, self.in_title = "", False

    def effect(self, tag, a):
        cls = a.get("class") or ""
        if tag == "script":
            t = (a.get("type") or "").lower()
            if t.startswith("math/tex"):
                return "tex-display" if "mode=display" in t else "tex-inline"
            return "skip"
        if tag in SKIP:
            return "skip"
        if tag == "annotation" and "tex" in (a.get("encoding") or "").lower():
            return "tex"
        if tag == "math" or "katex-html" in cls or "MathJax_Preview" in cls or "MJX_Assistive_MathML" in cls:
            return "math"
        return None

    def active(self, kind):
        return any(e == kind for _, e in self.open)

    def in_tex(self):
        return any(e and e.startswith("tex") for _, e in self.open)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.in_title = True
        e = self.effect(tag, a)
        if e and e.startswith("tex"):
            self.pages[-1].append("$$" if e == "tex-display" else "$")
        if tag in PAGE and not self.active("skip") and any(x.strip() for x in self.pages[-1]):
            self.pages.append([])
        if tag in BLOCK or tag in PAGE:
            self.pages[-1].append("\n\n")
        if tag not in VOID:
            self.open.append((tag, e))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if not any(t == tag for t, _ in self.open):
            return
        while self.open:
            t, e = self.open.pop()
            if e and e.startswith("tex"):
                self.pages[-1].append("$$" if e == "tex-display" else "$")
            if t == tag:
                break
        if tag in BLOCK or tag in PAGE:
            self.pages[-1].append("\n\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
            return
        if self.in_tex():
            self.pages[-1].append(data.strip())
        elif not self.active("skip") and not self.active("math"):
            self.pages[-1].append(re.sub(r"[ \t\r\f\v]+", " ", data))


def text_pages(source):
    r = Reader()
    r.feed(source)
    r.close()
    out = []
    for pieces in r.pages:
        text = re.sub(r"\n[ \t]*(\n[ \t]*)+", "\n\n", "".join(pieces))
        text = re.sub(r"[ \t]+\n", "\n", text).strip()
        if text:
            out.append(text)
    return out, " ".join(r.title.split())


def main():
    raw = open("paper.html", "rb").read()
    m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:4096])
    try:
        source = raw.decode(m.group(1).decode() if m else "utf-8", "replace")
    except LookupError:
        source = raw.decode("utf-8", "replace")
    texts, title = text_pages(source)
    write([page_of(n, t) for n, t in enumerate(texts[:MAX_PAGES], 1)], {"title": title or None, "authors": []})
