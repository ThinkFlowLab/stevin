"""What every parser shares. Each parser is sent to the sandbox as one
program: this file's text, then the parser's own, then a call of its `main` (corpus/parse.program). Standard library
only, so the fast suite imports the same functions it sends. A document is a program: nothing here runs outside the
sandbox on a document's bytes except in the tests, on fixtures committed with them.

The output is `pages.json`, the shape `corpus/index.py` reads: [{page, text, paragraphs: [{i, start, end, text, source,
label?, kind?}]}], where `source` says whose characters a paragraph is: `text`, the document's own (pypdf's extraction,
the LaTeX or HTML or DOCX source), or `reading`, a vision model's transcription of the page's image (agents/reader.py).
`meta.json` beside it holds what the document says of itself: title, authors, macros, references."""

import json
import re

MAX_PAGES = 400


def paragraphs(text, source="text"):
    """Blocks of non-empty lines, with offsets into the page's text; a block of 1 500 characters or more is split again at
    sentence-final newlines (pypdf often gives one block per page)."""
    out, i = [], 0
    for m in re.finditer(r"(?:[^\n]+\n?)+", text):
        block = m.group(0)
        if block.strip():
            out.append({"i": i, "start": m.start(), "end": m.end(), "text": block.strip(), "source": source})
            i += 1
    refined = []
    for p in out:
        if len(p["text"]) < 1500:
            refined.append(p)
            continue
        base, pos = p["start"], 0
        for chunk in re.split(r"(?<=[.?!])\s*\n(?=[A-Z(])", p["text"]):
            if chunk.strip():
                s = p["text"].find(chunk, pos)
                refined.append({"i": 0, "start": base + s, "end": base + s + len(chunk), "text": chunk.strip(), "source": source})
                pos = s + len(chunk)
    for k, p in enumerate(refined):
        p["i"] = k
    return refined


def page_of(n, text, paras=None):
    return {"page": n, "text": text, "paragraphs": paras if paras is not None else paragraphs(text)}


def write(pages, meta=None):
    """`pages.json` and `meta.json`, named so that they sort before any image a run also returns (the sandbox hands files
    back in name order and drops what is over its budget: sandbox/runner.collect_files)."""
    json.dump(pages, open("0pages.json", "w"), ensure_ascii=False)
    json.dump(meta or {}, open("0meta.json", "w"), ensure_ascii=False)
    print(json.dumps({"status": "value", "value": str(len(pages))}))
