"""The page's records as the Chair's Python reads them: a read-only copy, sent as files beside the program to the
sandbox on a machine the author controls (R-63: confined, no network). The records never leave those machines
(invariant 6), so the tool is off when the only sandbox allowed is outside them.

`server.store` cannot be imported in the sandbox (it pulls in the renderer and the glyph tables), so the copy carries the
fold and the timeline already computed, beside the log itself. The files:

- `log.jsonl`: the page's log, one event a line; ink reduced to its id and box (`bbox`), the strokes of placed figures and
  typed text left out (their `source` or task stays). `output` events carry the whole outputs agents read. A Check
  answer's comparison is redacted as the record is: a gap's missing step stays out until the mathematician reveals it
  (server/tutor.redacted), so that the tutor cannot hand it over unasked.
- `fold.json`: the page as it stands now: `claims` (each with `ref`, `marks`, `record`), `thread`, `order` and the rest.
- `timeline.txt`: the history the Chair is given on every turn, uncapped.
- `central.jsonl`: this page's lines of the central log (`logs/stevin.jsonl`), the last 2 MB of them.
- `workspace.md`, `prompts.py`, `schemas.py`: how the workspace works, the agents' prompts and the kinds rules;
  `prompts.py` ends with the recognition library's mathematics profile (the Conjecturer's prompt and messages, the
  kinds' rules), which the agents' prompts and schemas import.
- `settings.json`: the page's settings; `endpoints.json`: the configured endpoints, without keys."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from server import tutor
from server.timeline import timeline

ROOT = Path(__file__).resolve().parent.parent
CENTRAL_BYTES = 2 * 2**20
MATHEMATICS = "ink/src/stevin_ink/mathematics.py"
HELP = ("Files beside your program, read-only copies of this page's records: log.jsonl (one event a line, ink reduced to id "
        "and bbox; output events hold whole tool outputs), fold.json (the page now: claims with ref, marks and record; thread; "
        "order), timeline.txt (the history, uncapped), central.jsonl (this page's lines of the central log), workspace.md, "
        "prompts.py, schemas.py (the agents' prompts and kinds rules, as text), settings.json, endpoints.json. Print what you "
        "want to read; standard Python only, no network.")
_SECRET = re.compile(r"key|secret|token|password", re.I)


def _bbox(points) -> list[float] | None:
    try:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]
    except (TypeError, IndexError, ValueError):
        return None


def reduce(ev: dict, shown: set[tuple[str, int]] | None = None) -> dict:
    """An event as the copy keeps it: ink as its id and box, a typeset object without its outline; a comparison without
    the gaps' unrevealed steps."""
    t = ev.get("type")
    if t == "check":
        return tutor.redacted(ev, shown or set())
    if t == "stroke":
        return {k: ev.get(k) for k in ("type", "id", "seq", "ts", "author", "tool", "colour")} | {"bbox": _bbox(ev.get("points") or [])}
    if t in ("text", "figure") and "strokes" in ev:
        return {k: v for k, v in ev.items() if k != "strokes"} | {"strokes": len(ev.get("strokes") or [])}
    if t == "typeset":                   # its source is what it says; the outline is its ink
        o = ev.get("outline") or {}
        return {k: v for k, v in ev.items() if k != "outline"} | {"outline": {"w": o.get("w"), "h": o.get("h"), "paths": len(o.get("paths") or [])}}
    return ev


def _no_secrets(x):
    if isinstance(x, dict):
        return {k: _no_secrets(v) for k, v in x.items() if not _SECRET.search(str(k))}
    if isinstance(x, list):
        return [_no_secrets(v) for v in x]
    return x


def _endpoints() -> dict:
    out = {}
    for name in ("endpoints.toml", "endpoints.local.toml"):
        try:
            out[name] = _no_secrets(tomllib.loads((ROOT / "config" / name).read_text()))
        except (OSError, tomllib.TOMLDecodeError):
            pass
    return out


def _central(board: str, page: str) -> bytes:
    path = ROOT / "logs" / "stevin.jsonl"
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 8 * CENTRAL_BYTES))
            raw = f.read()
    except OSError:
        return b""
    mine = [ln for ln in raw.splitlines() if f'"board": "{board}"'.encode() in ln and f'"page": "{page}"'.encode() in ln]
    out = b"\n".join(mine)
    return out[-CENTRAL_BYTES:]


def files(events: list[dict], state: dict, *, board: str, page: str) -> dict[str, bytes]:
    """The copy, as the sandbox takes it: file name -> bytes. Pure apart from reading the repository's own files."""
    settings = {e.get("key"): e.get("value") for e in events if e.get("type") == "setting"}
    read = lambda rel: (ROOT / rel).read_bytes() if (ROOT / rel).exists() else b""      # noqa: E731
    shown = tutor.revealed([e for e in events if e.get("type") == "reveal"])
    return {
        "log.jsonl": "\n".join(json.dumps(reduce(e, shown), ensure_ascii=False) for e in events).encode(),
        "fold.json": json.dumps(state, ensure_ascii=False).encode(),
        "timeline.txt": timeline(events, cap_chars=10**9).encode(),
        "central.jsonl": _central(board, page),
        "workspace.md": read("agents/workspace.md"),
        "prompts.py": read("agents/prompts.py") + b"\n\n# ---- " + MATHEMATICS.encode() + b" ----\n\n" + read(MATHEMATICS),
        "schemas.py": read("agents/schemas.py"),
        "settings.json": json.dumps(settings, ensure_ascii=False).encode(),
        "endpoints.json": json.dumps(_endpoints(), ensure_ascii=False).encode(),
    }
