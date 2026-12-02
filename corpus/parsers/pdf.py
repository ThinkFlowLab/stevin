"""A PDF's text layer by pypdf, page by page; a PostScript file is turned into a PDF first by Ghostscript, in the same run
and inside the same walls (`-dSAFER`, no network: sandbox/README.md). pypdf loses most formulas; the vision reading of
each page (agents/reader.py) is what makes the mathematics readable, and this text is kept beside it so a quote can be
checked against the document's own characters."""

try:
    from corpus.parsers.common import MAX_PAGES, page_of, write
except ImportError:                      # in the sandbox, common.py's text comes first in the same program
    pass

import json
import os
import subprocess

GS = ["gs", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-sDEVICE=pdfwrite"]


def ps_to_pdf(src="paper.ps", out="paper.pdf"):
    r = subprocess.run(GS + [f"-sOutputFile={out}", src], capture_output=True, timeout=240)
    if r.returncode != 0 or not os.path.exists(out):
        raise SystemExit("Ghostscript could not read the PostScript file: " + (r.stderr or r.stdout).decode("utf-8", "replace")[-300:])


def main():
    from pypdf import PdfReader
    made = os.path.exists("paper.ps")
    if made:
        ps_to_pdf()
    reader = PdfReader("paper.pdf")
    pages = []
    limit = MAX_PAGES
    if os.path.exists("limits.json"):   # a scanned book out of copyright: up to 2 000 pages, its OCR text only
        with open("limits.json") as f:
            limit = max(1, min(int(json.load(f).get("max_pages", MAX_PAGES)), 2000))
    for n, page in enumerate(reader.pages[:limit], 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        pages.append(page_of(n, text))
    info = {}
    try:
        md = reader.metadata or {}
        info = {k: str(md.get(f"/{k.capitalize()}")) for k in ("title", "author") if md.get(f"/{k.capitalize()}")}
    except Exception:
        pass
    total = len(reader.pages)
    if made:
        os.remove("paper.pdf")           # made here from the PostScript: not handed back
    write(pages, {"title": info.get("title"), "authors": [info["author"]] if info.get("author") else [], "pagesTotal": total})
