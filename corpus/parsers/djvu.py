"""The Internet Archive's OCR of a scanned book, `<item>_djvu.xml`: one OBJECT per leaf of the scan, its
words in PARAGRAPH and LINE elements. Each leaf becomes a page, each OCR paragraph a paragraph, its lines joined by
newlines, so that a passage is quoted from the OCR's own characters. Older items have no OCR'd PDF (Plateau 1873,
volume 1: an image-only PDF of 472 pages with 7 347 characters), and every item has this. Read as a stream, element by
element; a document type declaring entities is refused (an XML bomb is a program too)."""

try:
    from corpus.parsers.common import MAX_PAGES, page_of, write
except ImportError:                      # in the sandbox, common.py's text comes first in the same program
    pass

import json
import os


def leaves(path, limit):
    import xml.etree.ElementTree as ET
    with open(path, "rb") as f:
        head = f.read(4096)
    if b"<!ENTITY" in head:
        raise SystemExit("the OCR file declares entities: refused")
    pages, paras, para, line = [], [], [], []
    for event, el in ET.iterparse(path, events=("start", "end")):
        tag = el.tag
        if event == "start":
            if tag == "PARAGRAPH":
                para = []
            elif tag == "LINE":
                line = []
            continue
        if tag == "WORD":
            if el.text and el.text.strip():
                line.append(el.text.strip())
        elif tag == "LINE":
            if line:
                para.append(" ".join(line))
        elif tag == "PARAGRAPH":
            if para:
                paras.append("\n".join(para))
        elif tag == "OBJECT":
            pages.append(paras)
            paras = []
            el.clear()
            if len(pages) >= limit:
                break
    return pages


def main():
    limit = MAX_PAGES
    if os.path.exists("limits.json"):
        with open("limits.json") as f:
            limit = max(1, min(int(json.load(f).get("max_pages", MAX_PAGES)), 2000))
    out = []
    for n, paras in enumerate(leaves("paper.djvu.xml", limit), 1):
        text, items = "", []
        for k, p in enumerate(paras):
            start = len(text)
            text += p + "\n\n"
            items.append({"i": k, "start": start, "end": start + len(p), "text": p, "source": "text"})
        out.append(page_of(n, text, items))
    write(out, {"pagesTotal": len(out)})
