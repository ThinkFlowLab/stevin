"""The vision reading of a paper's pages (doc/spec/5-agents/papers.md): each page's image, rendered
in the sandbox (corpus/parse.render), is transcribed into Markdown with LaTeX by a model that reads images, the role
`reader` (config/endpoints.toml; the page's model setting does not apply to it). pypdf loses most formulas; this reading
is what the agents read, and pypdf's text is kept beside it so a quote can be checked against the document's own
characters. Pages are read at once, `[papers] pages_at_once` in flight, and each is handed back as it is read, so the
paper is usable page by page (invariant 8). A transcription is a record of what a model read, never a mark."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator

from agents.prompts import READER

NO_READER = ("no vision reader: the models consent is off and no reader runs on a machine you control, so the pages' "
             "formulas stay as the PDF's text layer has them")
TEXT_ONLY_READER = ("no vision reader: this installation's model reads text only, so the pages' formulas stay as the PDF's "
                    "text layer has them (a paper's LaTeX source, by its arXiv id, keeps them)")
_FENCE = re.compile(r"^```[a-zA-Z]*\n|\n?```\s*$")
_DISPLAY = re.compile(r"\\\[(.*?)\\\]", re.S)
_INLINE = re.compile(r"\\\((.*?)\\\)", re.S)


def dollars(text: str) -> str:
    """LaTeX's \\( \\) and \\[ \\] as the dollars the page and the passage check use: models write either, whatever they are
    asked (DeepSeek V4.1 Flash writes \\( n \\geq 1 \\) when asked for $…$)."""
    return _INLINE.sub(lambda m: "$" + m.group(1).strip() + "$", _DISPLAY.sub(lambda m: "$$" + m.group(1).strip() + "$$", text))


def mime_of(data: bytes) -> str:
    return "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


async def read_page(llm, n: int, image: bytes, *, title: str = "", total: int = 0) -> tuple[str | None, str | None]:
    """(transcription, None) or (None, why)."""
    where = f"page {n}" + (f" of {total}" if total else "") + (f" of “{title}”" if title else "")
    r = await llm.chat([{"role": "system", "content": READER}, {"role": "user", "content": f"Transcribe {where}."}],
                       image_png=image, image_mime=mime_of(image), reasoning={"enabled": False}, temperature=0.0, tag="reader", cache=False)
    text = r.get("content")
    if text is None:
        return None, f"the reader did not answer: {r.get('error')}"
    text = dollars(_FENCE.sub("", text.strip()).strip())
    return (text, None) if text else (None, "the reader's transcription was empty")


async def read_pages(llm, images: dict[int, bytes], *, at_once: int = 4, title: str = "", total: int = 0
                     ) -> AsyncIterator[tuple[int, str | None, str | None]]:
    """(page, transcription, why) for every page, as each is read; a page that fails is handed back with its reason and
    the others go on."""
    gate = asyncio.Semaphore(max(1, at_once))

    async def one(n: int, img: bytes):
        async with gate:
            text, why = await read_page(llm, n, img, title=title, total=total)
            return n, text, why
    tasks = [asyncio.create_task(one(n, img)) for n, img in sorted(images.items())]
    try:
        for done in asyncio.as_completed(tasks):
            yield await done
    finally:
        for t in tasks:
            t.cancel()
