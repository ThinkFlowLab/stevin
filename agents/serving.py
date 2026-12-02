"""How a provider served one call: the detectors and the outcome's name, shared by the model client and the provider
scan (agents/llm.py, agents/provider_scan.py).

OpenRouter routes one open-weight model to many providers, and some serve it worse than its maker intended. What goes
wrong, each the provider's doing rather than the question's:

- `silent`: no line of the reply for the set time;
- `runaway`: the reasoning loops (one passage again and again, or text that compresses to almost nothing) or passes
  the cap without an answer;
- `cut`: the stream ends as if finished in the middle of the reasoning, before any answer;
- `empty`: HTTP 200 with nothing in it;
- `unread`: a call with an image answered without what the image shows.

`answered` is a reply with an answer or a tool call in it. `unreachable` is a provider that refused the call or could
not be asked (HTTP 404, 429, 5xx): nothing is known of its serving.
"""

from __future__ import annotations

import zlib

from agents.reasoning import repeats

# A reasoning in which one passage recurs this often is a loop: healthy calls repeated a passage at most 16 times and
# the loops 201 to 613 times; on four prompts, eight providers never reached 50 in 160 calls and twenty others did in
# 212 of 385.
LOOP_REPEATS = 50
# Text that loops without repeating a whole passage still compresses: this many windows in a row, each of WINDOW
# characters, under COMPRESSED_RATIO of their size.
WINDOW, COMPRESSED_RATIO, COMPRESSED_WINDOWS = 8000, 0.25, 4
# The most a scan's or a probe's reply may write, and what a reasoning without an answer may reach before it is a
# runaway. The detectors cut the scan's runaways at a median of 16 000 tokens; a reply that reaches twice that without
# an answer has failed. It bounds what one asking can cost: under $0.04 for a model under $1 per million tokens.
CAP_TOKENS = 32_000
CHARS_PER_TOKEN = 3.5            # the median of 33 kept reasoning texts (2.7 to 4.7)

FAILURES = ("silent", "runaway", "cut", "empty", "unread")       # the provider's doing
OUTCOMES = ("answered", *FAILURES, "unreachable")


def compressed(text: str) -> bool:
    """Does the text hold COMPRESSED_WINDOWS windows in a row that compress under COMPRESSED_RATIO?"""
    rs = [len(zlib.compress(text[i:i + WINDOW].encode(), 9)) / WINDOW for i in range(0, len(text) - WINDOW + 1, WINDOW)]
    return any(all(x < COMPRESSED_RATIO for x in rs[k:k + COMPRESSED_WINDOWS]) for k in range(len(rs) - COMPRESSED_WINDOWS + 1))


def runaway(reasoning: str) -> str | None:
    """Why a reasoning with no answer yet is a runaway, or None: "repeats 201x from token 3100", "compression",
    "cap 64000"."""
    rep = repeats(reasoning)
    if rep.get("count", 0) >= LOOP_REPEATS:
        return f"repeats {rep['count']}x from token {rep['fromToken']}"
    if compressed(reasoning):
        return "compression"
    if len(reasoning) / CHARS_PER_TOKEN >= CAP_TOKENS:
        return f"cap {CAP_TOKENS}"
    return None


def _plain(text: str) -> str:
    """A transcription for comparing: no spaces, braces or LaTeX spacing commands, lower case."""
    out = text.lower()
    for drop in ("\\,", "\\;", "\\!", "\\left", "\\right", "\\displaystyle", " ", "\n", "{", "}", "$"):
        out = out.replace(drop, "")
    return out


def reads(answer: str, expect: list[str]) -> bool:
    """Does the answer hold every piece of `expect`, compared as `_plain` text?"""
    plain = _plain(answer)
    return all(_plain(piece) in plain for piece in expect)


def classify(*, answer: str, called: bool, reasoning: str, finish: str | None, why: str | None = None,
             expect: list[str] | None = None) -> tuple[str, str]:
    """(outcome, why) of one reply read to its end or stopped: `answer` the content, `called` whether a tool call
    began, `reasoning` its reasoning text, `finish` its finish reason, `why` what stopped the reading ("silent 120 s", a
    runaway's reason, "HTTP 429: …"), `expect` the pieces an image's transcription must hold."""
    if why and why.startswith("silent"):
        return "silent", why
    if why and why.startswith(("HTTP", "stream error", "not asked")):
        return "unreachable", why
    if answer.strip() or called:
        if expect and not called and not reads(answer, expect):
            return "unread", "the answer lacks " + ", ".join(p for p in expect if _plain(p) not in _plain(answer))
        return "answered", finish or "answered"
    if why:
        return "runaway", why
    if finish == "length":
        return "runaway", "finish length"
    if reasoning.strip():
        return "cut", f"ended mid-thought, finish {finish}"
    return "empty", f"nothing in the reply, finish {finish}"
