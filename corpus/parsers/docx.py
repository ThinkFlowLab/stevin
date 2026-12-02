"""A Word file's text by the standard library: the DOCX is a zip, `word/document.xml` its body. Paragraphs in order, a
heading (style Heading 1 or 2, or Title) starts a page, and Office Math (OMML) becomes LaTeX for what mathematics mostly
uses: fractions, sub- and superscripts, radicals, sums and integrals, delimiters, accents; anything else keeps its
characters in order. No python-docx: the fast suite reads the same code the sandbox runs."""

try:
    from corpus.parsers.common import MAX_PAGES, page_of, write
except ImportError:
    pass

import re
import zipfile
import xml.etree.ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
DC = "{http://purl.org/dc/elements/1.1/}"
MAX_XML = 64 * 1024 * 1024               # a document.xml past this is refused (a zip bomb inflates here)
NARY = {"∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∬": r"\iint", "∭": r"\iiint", "∮": r"\oint", "⋃": r"\bigcup", "⋂": r"\bigcap"}
ACCENT = {"̂": r"\hat", "̃": r"\tilde", "̄": r"\bar", "⃗": r"\vec", "̇": r"\dot"}


def child(el, name):
    return el.find(M + name) if el is not None else None


def val(el, name, default=None):
    c = child(el, name)
    return c.get(M + "val", default) if c is not None else default


def omml(el):
    """One OMML element as LaTeX."""
    if el is None:
        return ""
    tag = el.tag.replace(M, "")
    kids = lambda e: "".join(omml(c) for c in e) if e is not None else ""
    if tag == "t":
        return el.text or ""
    if tag == "r":
        return "".join(omml(c) for c in el if c.tag == M + "t")
    if tag == "f":
        return r"\frac{" + kids(child(el, "num")) + "}{" + kids(child(el, "den")) + "}"
    if tag == "sSup":
        return "{" + kids(child(el, "e")) + "}^{" + kids(child(el, "sup")) + "}"
    if tag == "sSub":
        return "{" + kids(child(el, "e")) + "}_{" + kids(child(el, "sub")) + "}"
    if tag == "sSubSup":
        return "{" + kids(child(el, "e")) + "}_{" + kids(child(el, "sub")) + "}^{" + kids(child(el, "sup")) + "}"
    if tag == "rad":
        deg = kids(child(el, "deg"))
        return r"\sqrt" + (f"[{deg}]" if deg else "") + "{" + kids(child(el, "e")) + "}"
    if tag == "nary":
        op = NARY.get(val(child(el, "naryPr"), "chr", "∫"), val(child(el, "naryPr"), "chr", "∫"))
        sub, sup = kids(child(el, "sub")), kids(child(el, "sup"))
        return op + (f"_{{{sub}}}" if sub else "") + (f"^{{{sup}}}" if sup else "") + " " + kids(child(el, "e"))
    if tag == "d":
        pr = child(el, "dPr")
        beg, end = val(pr, "begChr", "("), val(pr, "endChr", ")")
        inner = ", ".join(kids(e) for e in el.findall(M + "e"))
        esc = lambda c: "\\" + c if c in "{}" else (c or ".")
        return r"\left" + esc(beg) + inner + r"\right" + esc(end)
    if tag == "acc":
        a = val(child(el, "accPr"), "chr", "̂")
        return ACCENT.get(a, r"\hat") + "{" + kids(child(el, "e")) + "}"
    if tag == "bar":
        return r"\overline{" + kids(child(el, "e")) + "}"
    if tag == "func":
        return kids(child(el, "fName")) + " " + kids(child(el, "e"))
    if tag == "limLow":
        return "{" + kids(child(el, "e")) + "}_{" + kids(child(el, "lim")) + "}"
    if tag == "limUpp":
        return "{" + kids(child(el, "e")) + "}^{" + kids(child(el, "lim")) + "}"
    if tag.endswith("Pr") or tag == "ctrlPr":
        return ""
    return kids(el)


def para_parts(p):
    """A paragraph's text in document order: runs as written, each formula once as LaTeX (a formula's own runs are
    inside the m: namespace and are not read as text)."""
    out = []

    def walk(el):
        if el.tag == M + "oMathPara":
            out.append(" $$" + " ".join(omml(m) for m in el.findall(M + "oMath")) + "$$ ")
            return
        if el.tag == M + "oMath":
            out.append(" $" + omml(el) + "$ ")
            return
        if el.tag == W + "t":
            out.append(el.text or "")
        elif el.tag == W + "tab":
            out.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            out.append("\n")
        for c in el:
            walk(c)
    walk(p)
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()


def heading(p):
    st = p.find(f"{W}pPr/{W}pStyle")
    s = (st.get(W + "val") or "") if st is not None else ""
    return s.lower().replace(" ", "") in ("heading1", "heading2", "title")


def read(path="paper.docx"):
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > MAX_XML:
            raise SystemExit(f"word/document.xml is {info.file_size} bytes once unpacked; at most {MAX_XML}")
        body = ET.fromstring(z.read(info)).find(W + "body")
        meta = {"title": None, "authors": []}
        if "docProps/core.xml" in z.namelist() and z.getinfo("docProps/core.xml").file_size < 1_000_000:
            core = ET.fromstring(z.read("docProps/core.xml"))
            t, c = core.find(DC + "title"), core.find(DC + "creator")
            meta = {"title": (t.text or None) if t is not None else None, "authors": [c.text] if c is not None and c.text else []}
    pages, cur = [], []
    for p in body.iter(W + "p"):
        text = para_parts(p)
        if heading(p) and any(x.strip() for x in cur):
            pages.append("\n\n".join(cur))
            cur = []
        if text:
            cur.append(text)
    if cur:
        pages.append("\n\n".join(cur))
    return pages, meta


def main():
    texts, meta = read()
    write([page_of(n, t) for n, t in enumerate(texts[:MAX_PAGES], 1)], meta)
