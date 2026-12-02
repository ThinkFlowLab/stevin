"""A call that reasoned at length, kept and learnt from.

A call can write hundreds of thousands of tokens of reasoning and no answer, while a retry with the same messages
answers in seconds, and a later turn runs away again. Without the reasoning text, why a call went nowhere cannot be
read.

So the reasoning is kept and learnt from, rather than a call interrupted (a model cannot be paused, its own
account of its progress is a guess, and reading 300 000 tokens back costs about what writing them did).
- A call's reasoning is written to logs/reasoning/ when it passes KEEP_TOKENS or the call ends without an answer; the log
  line and the job's `told` record name the file. Code counts its repeats: the passage that recurs most, how often, and
  from which token on.
- The retry of a call that only reasoned is told that the failed attempt went nowhere. The note is kept for the rest of
  the job and given to that agent's later calls too (agents/told.Counting), since later turns run away again after a
  retry has recovered.

The note says how long the attempt reasoned and the shape of its loop, never its words, and no call reads the failed
reasoning. A sentence in the context is likelier to be repeated, and a loop echoed into the history sustains itself
(DITTO, Contextual Drag). The kept file and the log line still carry the passage, for the reader, never for the model.

Open, to decide once the logs show the cases: whether a retry that repeats too should end the stage with its reason
instead of trying again."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "logs" / "reasoning"
KEEP_TOKENS = 10_000            # a call that reasons this much is kept, answered or not: low enough
                                # that healthy long reasoning is kept to calibrate the loop detector against


def repeats(text: str) -> dict:
    """The passage that recurs most in a reasoning text: {"passage", "count", "fromToken", "repeated"} (`repeated`: how
    many distinct passages recur three times or more), or {} when nothing does. A passage is a sentence or a line of 30
    characters or more, compared with its spacing and case normalised."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text or "") if len(p.strip()) >= 30]
    norm = [" ".join(p.lower().split()) for p in parts]
    counts = Counter(norm)
    recurring = [(n, c) for n, c in counts.items() if c >= 3]
    if not recurring:
        return {}
    best, count = max(recurring, key=lambda nc: (nc[1] * min(len(nc[0]), 200), len(nc[0])))
    first = parts[norm.index(best)]
    at = (text or "").find(first)
    return {"passage": first[:300], "count": count, "fromToken": max(0, at) // 4, "repeated": len(recurring)}


def keep(text: str, *, name: str, tag: str, model: str, tokens: int, answered: bool, provider: str | None = None,
         reasoning: dict | None = None, temperature: float | None = None, finish: str | None = None) -> tuple[str, dict]:
    """Write a call's reasoning to logs/reasoning/<day>/<time>-<agent>-<tag>.txt with a head saying what it was (the
    model, who served it and how it was asked, so that loops can be told apart by them); return the
    path relative to the repository and its repeats."""
    rep = repeats(text)
    day, now = time.strftime("%Y%m%d"), time.strftime("%H%M%S")
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"{name}-{tag}")[:60]
    path = DIR / day / f"{now}-{safe}.txt"
    n = 2
    while path.exists():
        path = DIR / day / f"{now}-{safe}-{n}.txt"
        n += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    head = (f"agent {name} · {tag} · {model} · {tokens} reasoning tokens · {'answered' if answered else 'no answer written'} · "
            f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            + f"served by {provider or 'a provider the stream did not name'} · reasoning {json.dumps(reasoning) if reasoning is not None else 'not said'}"
            + f" · temperature {temperature if temperature is not None else 'not said'} · finish {finish or 'not said'}\n" + (f"repeats: {rep['count']}× from token {rep['fromToken']}: {rep['passage']}\n" if rep else "repeats: none counted\n")
            + "-" * 80 + "\n")
    path.write_text(head + (text or "(the provider sent no reasoning text)"), encoding="utf-8")
    try:
        return str(path.relative_to(ROOT)), rep
    except ValueError:
        return str(path), rep


def note_text(tokens: int, rep: dict) -> str:
    """The message the retry gets: that the failed attempt reasoned without answering, and the shape of its loop if it
    had one; never a word of what it wrote."""
    parts = [f"A previous attempt at this turn reasoned for {tokens} tokens without writing an answer."]
    if rep:
        parts.append(f"It went round in a loop from about token {rep['fromToken']}, one passage {rep['count']} times.")
    parts.append("Do not go round again: settle what you can, and write your answer in the form asked, even if it is "
                 "partial or says what you could not do.")
    return " ".join(parts)


def with_note(messages: list[dict], note: str) -> list[dict]:
    """The messages with the note added to the system message (or as one, when there is none)."""
    if messages and messages[0].get("role") == "system" and isinstance(messages[0].get("content"), str):
        return [{**messages[0], "content": messages[0]["content"] + "\n\n" + note}, *messages[1:]]
    return [{"role": "system", "content": note}, *messages]
