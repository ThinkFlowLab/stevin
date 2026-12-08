"""What Lean's parser reads in a text, asked of Lean once per text and kept.

Code that needs the meaning of Lean text (which declarations a file has, a theorem's header, binders, type and body,
its modifiers and universes) asks the outline (`kernel/outline.py`), never a pattern. `outlines(kernel, texts)` reads
every text not yet read in one parse-only Lean run per batch and keeps the answer by the text's sha (and its preludes'),
in memory and in `logs/outline-cache.jsonl`, so a record is read by Lean once across restarts. `cached(text)` gives a
synchronous reader what its async caller fetched; a reader that finds nothing there is a caller's bug, not a reason to
fall back on text.

When Lean cannot be asked, `Unread` is raised: there is no text fallback (the job ends on the row's warning sign).
The cache is keyed by the outline program's own hash too, so a change to what the outline reports reads every text
again."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from kernel import outline

_STORE = Path(__file__).resolve().parent.parent / "logs" / "outline-cache.jsonl"
VERSION = hashlib.sha256(outline._PROGRAM.encode()).hexdigest()[:12]
CACHE: dict[str, list[dict]] = {}
_loaded = False


class Unread(Exception):
    """Lean could not be asked what a text says (the kernel down, or the run produced no outline for it)."""


class NoOutline(Unread):
    """Lean ran and printed no outline for a text: the text's own doing, or a fault in our program's use of Lean (a run
    that ends in signal 6, shown as 11 inside the walls, is a panic aborted by LEAN_ABORT_ON_PANIC)."""


def key(text: str, preludes: list[str] | tuple[str, ...] = ()) -> str:
    h = hashlib.sha256(text.encode())
    for p in preludes:
        h.update(b"\0" + p.encode())
    return h.hexdigest()[:20]


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        for line in _STORE.read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("version") == VERSION and d.get("sha") and isinstance(d.get("outline"), list):
                CACHE.setdefault(d["sha"], d["outline"])
    except OSError:
        pass


def use_store(path: Path) -> None:
    """Keep outlines in `path` instead of `logs/outline-cache.jsonl`, starting from what it holds: a run over texts no
    page has (the public suite's Mathlib and datasets) must not grow the cache every process loads."""
    global _STORE, CACHE, _loaded
    _STORE, CACHE, _loaded = Path(path), {}, False


def _store(k: str, got: list[dict]) -> None:
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        with _STORE.open("a") as f:
            f.write(json.dumps({"sha": k, "version": VERSION, "outline": got}) + "\n")
    except OSError:
        pass


def remember(text: str, got: list[dict], preludes: list[str] | tuple[str, ...] = ()) -> None:
    """Keep an outline read elsewhere (a recorded fixture, a batch another reader ran)."""
    k = key(text, preludes)
    if k not in CACHE:
        CACHE[k] = got
        _store(k, got)


def cached(text: str, preludes: list[str] | tuple[str, ...] = ()) -> list[dict]:
    """The outline `outlines` read for `text`; `Unread` if no caller asked Lean for it first."""
    _load()
    got = CACHE.get(key(text, preludes))
    if got is None:
        raise Unread("this text was not read by Lean before it was needed")
    return got


async def _batch(kernel, chunk: list[tuple[str, list[str]]]) -> list[list[dict]]:
    """One parse-only Lean run over `chunk` [(text, preludes)]: each text's outline, in order."""
    try:
        c = await kernel.compile(outline.program([t for t, _ in chunk], {j: p for j, (_, p) in enumerate(chunk)}), [],
                                 timeout_s=600)
    except Exception as e:  # noqa: BLE001
        raise Unread(f"Lean could not read {len(chunk)} file(s): {e!r}"[:300]) from e
    if c.get("infra") == "service":
        raise Unread(f"the kernel did not read {len(chunk)} file(s) (HTTP {c.get('status')})")
    got = outline.parse(c.get("messages") or [])
    if c.get("infra") in ("output", "memory", "exit") and len(chunk) > 1 and any(j not in got for j in range(len(chunk))):
        # the run ended before every text's outline (more than the kernel keeps, or Lean out of memory on many large
        # files at once): each half read again on its own
        half = len(chunk) // 2
        return await _batch(kernel, chunk[:half]) + await _batch(kernel, chunk[half:])
    if any(j not in got for j in range(len(chunk))):
        errs = [m.get("text") for m in c.get("messages") or [] if m.get("severity") == "error"][:2]
        raise NoOutline(f"Lean printed no outline for a file{': ' + str(errs)[:200] if errs else ''}")
    return [got[j] for j in range(len(chunk))]


async def outlines(kernel, texts: list[str], preludes: dict[int, list[str]] | None = None, *,
                   batch: int = 60, log=print) -> list[list[dict]]:
    """The outline of each text, in order; every text not read before is read by Lean, `batch` texts per run."""
    _load()
    pre = preludes or {}
    keys = [key(t, pre.get(i, ())) for i, t in enumerate(texts)]
    todo: dict[str, tuple[str, list[str]]] = {}
    for i, t in enumerate(texts):
        if keys[i] not in CACHE:
            todo.setdefault(keys[i], (t, list(pre.get(i, ()))))
    items = list(todo.items())
    for run in outline.batches([t for _, (t, _) in items], {j: p for j, (_, (_, p)) in enumerate(items)}, most=batch):
        chunk = [items[j] for j in run]
        for (k, _), got in zip(chunk, await _batch(kernel, [v for _, v in chunk])):
            CACHE[k] = got
            _store(k, got)
    if items:
        log(f"outline: Lean read {len(items)} file(s)")
    return [CACHE[k] for k in keys]
