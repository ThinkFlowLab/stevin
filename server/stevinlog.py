"""The central log: one file, `logs/stevin.jsonl`, one JSON line per event from every process of the installation — the page
drivers, the workspace server, the workspace's own kernel and sandbox services — each line dated, so that a failed call can be
read from the page and not only in its driver's own log. The per-process logs stay as they are; this is the one a page
reads when a row shows the warning sign.

A line: {"ts": ms since the epoch, "at": local ISO time, "proc", "level" (info or error), "msg", and "board" and "page"
for a line of a page's driver}. Every text is redacted before it is written (tokens and keys never reach the file, and
the file reaches the tablet). Writing never raises.

Standard library only: the kernel service imports it where the workspace runs it, and a server's deployment need not carry
it (a server's errors reach the workspace as HTTP answers, and are logged here by the process that received them)."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

from server.filelock import held

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "logs" / "stevin.jsonl"
MAX_BYTES = 32 * 1024 * 1024        # then the file becomes stevin.1.jsonl (the one before is dropped) and a new one begins
MSG_CHARS = 4000                    # an error line
INFO_CHARS = 600                    # any other: the server's line for an event lists every stroke id

_me: dict = {"proc": "?", "board": None, "page": None, "path": None}

# what never goes into the file: application and admin tokens, OpenRouter keys, bearer headers
_SECRETS = [
    (re.compile(r"\bapp-[A-Za-z0-9_\-]{16,}"), "app-…"),
    (re.compile(r"\bsk-or-[A-Za-z0-9_\-]{8,}"), "sk-or-…"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"), "sk-…"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_\-.=]{8,}"), r"\1…"),
    (re.compile(r"(?i)(token[\"']?\s*[:=]?\s*[\"']?)[A-Za-z0-9_\-]{16,}"), r"\1…"),
]


def redact(text: str) -> str:
    for pat, rep in _SECRETS:
        text = pat.sub(rep, text)
    return text


def setup(proc: str, *, board: str | None = None, page: str | None = None, path: Path | None = None) -> None:
    """Name this process once, at its start: every line it writes carries the name (and its page, for a driver)."""
    _me.update(proc=proc, board=board, page=page, path=path)


def _path() -> Path:
    return Path(os.environ.get("STEVIN_LOG") or _me["path"] or PATH)


def write(msg: str, *, level: str = "info", **fields) -> None:
    """Append one line. Open, append, close: several processes write the one file, and each short append lands whole."""
    try:
        now = time.time()
        line = {"ts": int(now * 1000), "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)), "proc": _me["proc"], "level": level}
        if _me["board"] is not None:
            line.update(board=_me["board"], page=_me["page"])
        for k, v in fields.items():
            if v is not None:
                # a traceback (agents/faults.py, a workspace fault) is kept whole enough to find the line that raised
                if isinstance(v, str):
                    v = redact(v)
                    v = v[-4000:] if k == "trace" else v[:300]
                line[k] = v
        msg = redact(str(msg))
        cap = MSG_CHARS if level == "error" else INFO_CHARS
        line["msg"] = msg if len(msg) <= cap else msg[:cap - 1] + "…"
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        # one lock over rotating and writing: every process writes this file, and a rotation between another's size check and
        # its write would rotate twice, losing a generation
        with held(p.with_suffix(".lock")):
            try:
                if p.stat().st_size > MAX_BYTES:
                    os.replace(p, p.with_name(p.stem + ".1" + p.suffix))
            except FileNotFoundError:
                pass
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001  (a log that cannot be written must not take the process with it)
        pass


class Handler(logging.Handler):
    """For a service's `logging`: its own lines, warnings and errors; not the access log, which is a line per request
    (the strip asks every ten seconds) and stays in the service's own file."""

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == "aiohttp.access":
            return
        try:
            msg = record.getMessage()
            if record.exc_info:
                msg += "\n" + logging.Formatter().formatException(record.exc_info)
        except Exception:  # noqa: BLE001
            msg = str(record.msg)
        write(f"{record.name}: {msg}", level="error" if record.levelno >= logging.WARNING else "info")


def install(proc: str) -> None:
    """A service's `logging` into the central log too, beside its own file."""
    setup(proc)
    logging.getLogger().addHandler(Handler(level=logging.INFO))


# ---- reading, for the page's log view (GET /api/log) ----

def _mine(line: dict, board: str | None, page: str | None) -> bool:
    """A page sees its own driver's lines and the lines of every process that serves all pages; not another page's."""
    return line.get("page") is None or (line.get("board") == board and str(line.get("page")) == str(page))


def _parse(raw: bytes) -> dict | None:
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) and isinstance(d.get("ts"), int) else None
    except ValueError:
        return None


def _lines(data: bytes, base: int):
    """(offset, line) for every whole line in `data`, which starts at file offset `base`."""
    pos = 0
    while pos < len(data):
        end = data.find(b"\n", pos)
        if end < 0:
            return
        d = _parse(data[pos:end])
        if d is not None:
            yield base + pos, d
        pos = end + 1


def _first_at(f, size: int, ts: int) -> int:
    """The offset of the first line at or after `ts`, by bisection on the byte offset: the processes write in time order
    to within a second, which is all the view needs."""
    lo, hi = 0, size
    while hi - lo > 4096:
        mid = (lo + hi) // 2
        f.seek(mid)
        f.readline()                        # the rest of the line cut in the middle
        pos = f.tell()
        raw = f.readline()
        d = _parse(raw) if raw else None
        if d is None or d["ts"] >= ts:
            hi = mid
        else:
            lo = pos
    f.seek(lo)
    if lo:
        f.readline()
    while True:
        pos = f.tell()
        raw = f.readline()
        if not raw:
            return pos
        d = _parse(raw)
        if d is not None and d["ts"] >= ts:
            return pos


def _row(off: int, d: dict) -> dict:
    return {"o": off, **{k: d[k] for k in ("ts", "at", "proc", "level", "msg", "board", "page") if k in d}}


def _back(f, start: int, n: int, board, page) -> list[dict]:
    """Up to `n` of the page's lines ending before offset `start`, oldest first."""
    out: list[dict] = []
    end, chunk = start, 256 * 1024
    while end > 0 and len(out) < n:
        lo = max(0, end - chunk)
        f.seek(lo)
        data = f.read(end - lo)
        if lo:                                  # a line cut at the chunk's start is read with the next chunk
            cut = data.find(b"\n") + 1
            if cut <= 0:
                chunk *= 2
                continue
            data, lo = data[cut:], lo + cut
        got = [_row(o, d) for o, d in _lines(data, lo) if _mine(d, board, page)]
        out = got + out
        end = lo
    return out[-n:]


def _forward(f, start: int, n: int, board, page) -> list[dict]:
    f.seek(start)
    out: list[dict] = []
    while len(out) < n:
        pos = f.tell()
        raw = f.readline()
        if not raw or not raw.endswith(b"\n"):
            break
        d = _parse(raw)
        if d is not None and _mine(d, board, page):
            out.append(_row(pos, d))
    return out


def around(board: str, page: str, *, at: int | None = None, before: int | None = None, after: int | None = None,
           n: int = 200, path: Path | None = None) -> dict:
    """The page's part of the central log, three ways: `at` (ms) — n lines up to and including that moment and a quarter
    as many after it, with `focus` the offset of the last error line at or before `at` (else the last line before it);
    `before` (an offset) — the n lines above it; `after` (an offset) — the n lines below it. `more_up` and `more_down`
    say whether the view can load more."""
    p = Path(path or _path())
    if not p.exists():
        return {"lines": [], "focus": None, "more_up": False, "more_down": False, "file": str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p)}
    size = p.stat().st_size
    with open(p, "rb") as f:
        focus = None
        if before is not None:
            lines = _back(f, min(int(before), size), n, board, page)
        elif after is not None:
            f.seek(min(int(after), size))
            f.readline()                        # the line at `after` itself is already on the page
            lines = _forward(f, f.tell(), n, board, page)
        else:
            cut = _first_at(f, size, int(at if at is not None else time.time() * 1000) + 1)
            up = _back(f, cut, n, board, page)
            lines = up + _forward(f, cut, max(20, n // 4), board, page)
            errs = [l for l in up if l.get("level") == "error"]
            focus = (errs[-1] if errs else up[-1] if up else lines[0] if lines else {}).get("o")
    first = lines[0]["o"] if lines else None
    last = lines[-1]["o"] if lines else None
    return {"lines": lines, "focus": focus,
            "more_up": bool(lines) and first > 0,
            "more_down": bool(lines) and last is not None and last + 1 < size,
            "file": str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)}
