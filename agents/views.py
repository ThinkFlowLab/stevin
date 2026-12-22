"""What a model reads of one output (R-111): one cut, one limit per kind of input
(`config/budgets.toml [view]`), and a cut that always says what it left out and how to read it.

This module replaces cuts scattered through the agents, some in disagreement, where a marker behind an earlier cut
never reached the model, which then could not be certain of what it was not shown. The whole output is kept in the
page's log as an `output` event (`output_event`), and the model reads its view: the whole when it fits, else a cut by
the shape of the text, ending with the characters left out and the handle that `more` and `grep` read.

Pure: no I/O but the one read of the limits."""

from __future__ import annotations

import hashlib
import re
import tomllib
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {"row": 8000, "search": 4000, "program": 4000, "compiler": 4000, "python": 4000, "proof": 12000, "other": 4000, "route": 8000,
            "timeline": 40000, "paper": 8000,
            "outcome": 32000}
OUTPUT_MAX = 16 * 2**20          # one output kept in the log at most; beyond it the kept copy is cut too, and says so


def limits() -> dict[str, int]:
    try:
        got = tomllib.loads((ROOT / "config" / "budgets.toml").read_text()).get("view") or {}
    except (OSError, tomllib.TOMLDecodeError):
        got = {}
    return {**DEFAULTS, **{k: int(v) for k, v in got.items() if isinstance(v, (int, float))}}


LIMITS = limits()


def limit(kind: str) -> int:
    return LIMITS.get(kind) or LIMITS["other"]


@dataclass
class Section:
    """A named part of a structured output (a row's record): `keep` parts are never left out; the others go first by
    `rank`, lowest first, and among equal ranks the later first."""
    name: str
    text: str
    keep: bool = False
    rank: int = 0


@dataclass
class Out:
    """A tool's reply: the whole text, and its sections when it has some (a row's record), and its kind. `image`: a
    picture that goes to the model with the text (`paper.look`), as a JPEG or PNG of `image_mime`."""
    text: str
    kind: str = "other"
    sections: list[Section] = field(default_factory=list)
    image: bytes | None = None
    image_mime: str = "image/jpeg"


def handle_of(text: str) -> str:
    """The handle of a kept output: its hash, so that the same output read twice is kept once and the handle is known
    before the server's ack."""
    return "out-" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]


def output_event(text: str, kind: str, claim_id: str = "", *, tool: str = "", args: str = "") -> dict:
    """The `output` event that keeps an output whole in the page's log (and so in the archive, R-20)."""
    whole = text if len(text) <= OUTPUT_MAX else text[:OUTPUT_MAX] + f"\n… [kept cut at {OUTPUT_MAX} of {len(text)} characters]"
    return {"type": "output", "id": handle_of(text), "kind": kind, "claimId": claim_id or "", "text": whole, "chars": len(text),
            **({"tool": tool[:80]} if tool else {}), **({"args": args[:300]} if args else {})}


def _n(x: int) -> str:
    return f"{x:,}".replace(",", " ")


# The tools the model call now being made can read past a cut with (R-111): set by agents/tools.run_with_tools around
# each call; empty for a call made without tools.
READERS: ContextVar[frozenset] = ContextVar("stevin_readers", default=frozenset())
_CUT = re.compile(r"\[cut:([^\][]*)\]")       # not "[" either: a scan stops at the next marker, so a text of many "[cut:" is read in linear time
PAGE_HOLDS_MORE = "(the page holds more)"


def unreadable_cuts(messages: list[dict], readers=None) -> list[str]:
    """The cut markers in what a model call is sent that the call cannot read past (R-111): a marker is readable only
    when it names a tool the call has: `more("…")` or `grep("…")` with a handle, or a tool by name (`page.get c3 reads it
    whole`, `paper.get …`). A model's own earlier turns are not looked at."""
    readers = READERS.get() if readers is None else readers
    pats = [re.compile(rf"(?<![\w.]){re.escape(r)}\(\"" if "." not in r else rf"(?<![\w.]){re.escape(r)}\b") for r in readers]
    out = []
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if m.get("role") == "assistant" or not isinstance(c, str):
            continue
        for mm in _CUT.finditer(c):
            if not any(p.search(mm.group(1)) for p in pats):
                out.append(mm.group(0)[:200])
        if PAGE_HOLDS_MORE in c and not ({"page.get", "page.search"} & set(readers)):
            out.append(PAGE_HOLDS_MORE)
    return out


def _how(handle: str | None, at: int | None = None) -> str:
    if not handle:
        return "the rest was not kept"
    return (f'read on with more("{handle}"' + (f", {at}" if at is not None else "") + f') or search it with grep("{handle}", "<pattern>")')


def _head(text: str, n: int) -> str:
    """At most n characters from the start, ending at a line's end when one is near."""
    if len(text) <= n:
        return text
    cut = text.rfind("\n", 0, n)
    return text[:cut] if cut > n * 0.6 else text[:n]


def view(out: Out | str, kind: str | None = None, handle: str | None = None, *, room: int | None = None) -> str:
    """What the model reads of `out`: the whole when it fits `room` (the kind's limit by default), else a cut by the shape
    of the text that ends with what was left out and how to read it."""
    if isinstance(out, str):
        out = Out(out, kind or "other")
    kind = kind or out.kind
    text, n = out.text, len(out.text)
    room = room or limit(kind)
    if n <= room:
        return text
    if out.sections:
        return _by_section(out, room, handle)
    if kind in ("program", "python"):                     # errors and results come last: the start and the end
        head = _head(text, int(room * 0.35))
        tail_n = room - len(head)
        tail = text[n - tail_n:]
        nl = tail.find("\n")
        if 0 <= nl < tail_n * 0.4:
            tail = tail[nl + 1:]
        a, b = len(head), n - len(tail)
        return (f"{head}\n… [cut: characters {_n(a)} to {_n(b)} of {_n(n)} left out; {_how(handle, a)}]\n{tail}")
    head = _head(text, room)
    left = text[len(head):]
    extra = ""
    if kind == "compiler":
        more_errors = len(re.findall(r"(?m)^\S.*\berror\b", left))
        extra = f", {more_errors} more error{'s' if more_errors != 1 else ''} among them" if more_errors else ""
    elif kind == "search":
        extra = f", {left.count(chr(10)) + 1} more lines"
    return f"{head}\n… [cut: {_n(n - len(head))} of {_n(n)} characters left out{extra}; {_how(handle, len(head))}]"


def _by_section(out: Out, room: int, handle: str | None) -> str:
    """A structured output cut by leaving out whole sections, lowest rank first; a part that is to be kept is cut by
    characters only when the kept parts alone do not fit."""
    secs = list(out.sections)
    dropped: list[str] = []
    size = lambda: sum(len(s.text) + 1 for s in secs)          # noqa: E731
    while size() > room:
        cands = [i for i, s in enumerate(secs) if not s.keep]
        if not cands:
            break
        i = min(cands, key=lambda i: (secs[i].rank, -i))
        dropped.append(secs[i].name)
        secs.pop(i)
    text = "\n".join(s.text for s in secs)
    note = []
    if dropped:
        names = []
        for d in dropped:
            if d not in names:
                names.append(d)
        note.append("left out: " + ", ".join(names))
    if len(text) > room:
        text = _head(text, room)
        note.append("the rest cut")
    shown = len(text)
    return f"{text}\n… [cut: {_n(len(out.text) - shown)} of {_n(len(out.text))} characters; {'; '.join(note)}; {_how(handle)}]"


def marked(text, n: int, what: str = "") -> str:
    """At most about n characters of a part of a prompt or of a field, with a visible marker when cut. `what` says where
    the rest is, when it is somewhere."""
    s = str(text or "")
    if len(s) <= n:
        return s
    return s[:n] + f" … [cut: {_n(len(s) - n)} more characters" + (f"; {what}" if what else "") + "]"


def window(text: str, at: int, kind: str, handle: str) -> str:
    """`more`: the stretch of a kept output from character `at`, as much as the kind's limit, saying what follows."""
    n = len(text)
    at = max(0, min(int(at), n))
    room = limit(kind)
    part = text[at:at + room]
    end = at + len(part)
    head = f"[{handle}: characters {_n(at)} to {_n(end)} of {_n(n)}]\n"
    tail = f'\n… [{_n(n - end)} characters follow; more("{handle}", {end})]' if end < n else "\n[the end]"
    return head + part + tail


def grep(text: str, pattern: str, handle: str, *, around: int = 2, room: int | None = None) -> str:
    """`grep`: the lines of a kept output that match `pattern` (a regular expression, or the words as written when it is
    not one; case ignored), each with `around` lines on either side, numbered; at most the 'other' limit."""
    try:
        rx = re.compile(pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I)
    lines = text.splitlines()
    hits = [i for i, ln in enumerate(lines) if rx.search(ln)]
    if not hits:
        return f"No line of {handle} matches “{pattern}” ({_n(len(lines))} lines)."
    keep: list[int] = []
    for i in hits:
        for j in range(max(0, i - around), min(len(lines), i + around + 1)):
            if not keep or j > keep[-1]:
                keep.append(j)
    out, prev = [], None
    for j in keep:
        if prev is not None and j != prev + 1:
            out.append("…")
        out.append(f"{j + 1}{':' if j in hits else '-'} {lines[j]}")
        prev = j
    body = f"{len(hits)} matching line{'s' if len(hits) != 1 else ''} of {_n(len(lines))} in {handle}:\n" + "\n".join(out)
    room = room or limit("other")
    if len(body) > room:
        body = _head(body, room) + "\n… [more matches cut; narrow the pattern]"
    return body
