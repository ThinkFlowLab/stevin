"""A document from the network or from a mathematician's upload is untrusted input to a parser, so it is parsed in the
sandbox (sandbox/README.md): one program per format (corpus/parsers/), run there without network, hands back
`0pages.json` and `0meta.json`, and here only JSON is read. Page images for the vision reading are rendered there too
(corpus/parsers/render.py) and come back as JPEG bytes.

`parse_pdf` is the Librarian's way (corpus/fetch.add), synchronous; `parse` and `render` are the page's papers'
(agents/driver.read_paper), through the agents' SandboxClient. Both send this installation's token for its own sandbox
(server/bearer.py): a sandbox with a token refuses a request without one."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from pathlib import Path

PARSERS = Path(__file__).resolve().parent / "parsers"
FORMATS = {"pdf": ("pdf",), "ps": ("pdf",), "html": ("html",), "docx": ("docx",), "latex": ("latex",), "djvu": ("djvu",)}
INPUT = {"pdf": "paper.pdf", "ps": "paper.ps", "html": "paper.html", "docx": "paper.docx", "latex": "paper.tar", "djvu": "paper.djvu.xml",
         "jpg": "paper.jpg", "png": "paper.png"}
IMAGES = ("jpg", "png")


def program(*modules: str) -> str:
    """common.py, then each parser's text, then its `main()`: one file the sandbox runs as `main.py`."""
    parts = [(PARSERS / "common.py").read_text()] + [(PARSERS / f"{m}.py").read_text() for m in modules]
    return "\n\n".join(parts) + "\n\nmain()\n"


def _headers() -> dict:
    from server import bearer
    from server.config import load_config
    return bearer.headers(load_config().get("sandbox", {}))


def _read(rep: dict) -> tuple[list[dict] | None, dict, str | None]:
    files = rep.get("files") or {}
    out = files.get("0pages.json")
    if rep.get("exit") != 0 or not out:
        why = (rep.get("stderr") or rep.get("error") or "").strip().splitlines()
        return None, {}, f"parsing failed in the sandbox: exit {rep.get('exit')}, killed {rep.get('killed')}: {(why[-1] if why else '')[-300:]}"
    try:
        pages = json.loads(base64.b64decode(out))
        meta = json.loads(base64.b64decode(files["0meta.json"])) if files.get("0meta.json") else {}
    except ValueError:
        return None, {}, "the parser's output is not JSON"
    ok = isinstance(pages, list) and all(isinstance(p, dict) and isinstance(p.get("text"), str) and isinstance(p.get("paragraphs"), list) for p in pages)
    return (pages, meta if isinstance(meta, dict) else {}, None) if ok else (None, {}, "the parser's output has the wrong shape")


def parse_pdf(pdf: bytes, sandbox_url: str, wall_s: float = 120, *, max_pages: int | None = None, fmt: str = "pdf") -> tuple[list[dict] | None, str | None]:
    """(pages, None) or (None, why). Refuses to parse outside the sandbox: no fallback (fail closed). `max_pages`: more
    than the parser's 400 (a scanned book); `fmt` "html" for a page a web search found (Wikisource)."""
    files = {INPUT[fmt]: base64.b64encode(pdf).decode()}
    if max_pages:
        files["limits.json"] = base64.b64encode(json.dumps({"max_pages": int(max_pages)}).encode()).decode()
    body = json.dumps({"code": program(*FORMATS[fmt]), "language": "python", "wall_s": wall_s, "files": files}).encode()
    req = urllib.request.Request(sandbox_url.rstrip("/") + "/run", body, {"Content-Type": "application/json", **_headers()})
    try:
        with urllib.request.urlopen(req, timeout=wall_s + 60) as r:
            rep = json.loads(r.read())
    except urllib.error.HTTPError as e:
        return None, f"sandbox {e.code}: {e.read()[:200].decode('utf-8', 'replace')}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return None, f"sandbox unreachable ({type(e).__name__}); a PDF from the network is parsed nowhere else"
    pages, _, why = _read(rep)
    return pages, why


async def parse(client, fmt: str, data: bytes, *, wall_s: float = 300) -> tuple[list[dict] | None, dict, str | None]:
    """(pages, meta, None) or (None, {}, why) for a document of format `fmt` (pdf, ps, html, docx, latex); an image has
    no text of its own and gives ([], {}, None)."""
    if fmt in IMAGES:
        return [], {}, None
    if fmt not in FORMATS:
        return None, {}, f"no parser for the format {fmt}"
    rep = await client.run(program(*FORMATS[fmt]), wall_s=wall_s, files={INPUT[fmt]: data})
    if rep.get("error"):
        return None, {}, rep["error"]
    return _read(rep)


async def render(client, fmt: str, data: bytes, first: int, last: int, *, dpi: int = 150, quality: int = 80,
                 budget_bytes: int = 7_000_000, wall_s: float = 300) -> tuple[dict[int, bytes], int, str | None]:
    """({page: jpeg}, pages in the document, None) for pages first..last, as many as fit the sandbox's output budget, or
    ({}, 0, why). PDF and PostScript pages, or the one image of a photograph."""
    if fmt not in ("pdf", "ps", *IMAGES):
        return {}, 0, f"no page images for the format {fmt}"
    job = json.dumps({"first": first, "last": last, "dpi": dpi, "quality": quality, "budget_bytes": budget_bytes}).encode()
    rep = await client.run(program("pdf", "render"), wall_s=wall_s, files={INPUT[fmt]: data, "job.json": job})
    if rep.get("error"):
        return {}, 0, rep["error"]
    files = rep.get("files") or {}
    if rep.get("exit") != 0 or "0info.json" not in files:
        why = (rep.get("stderr") or "").strip().splitlines()
        return {}, 0, f"rendering failed in the sandbox: exit {rep.get('exit')}, killed {rep.get('killed')}: {(why[-1] if why else '')[-300:]}"
    info = json.loads(base64.b64decode(files["0info.json"]))
    images = {n: base64.b64decode(files[f"p{n:04d}.jpg"]) for n in info.get("pages", []) if f"p{n:04d}.jpg" in files}
    return images, int(info.get("pagesTotal") or len(images)), None
