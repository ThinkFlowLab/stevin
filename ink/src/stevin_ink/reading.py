"""Reading ink. `read_items` reads strokes or an image and splits them into typed items in one call, the model reading
the image itself; this is how Stevin's page reads a lasso. The two steps it joins are also there: `read` turns strokes or
an image into a Reading (a transcription), `items` splits a Reading into typed items, for an application whose model
for the items reads text only. Each returns a value whatever happens; none raises for a model, a network or the ink."""

from __future__ import annotations

import math
from functools import partial
from typing import Callable

from stevin_ink.group import group
from stevin_ink.mathematics import MATHEMATICS
from stevin_ink.model import Caller
from stevin_ink.prompts import language_line, split as split_reply
from stevin_ink.render import render
from stevin_ink.replies import extract_json, text_field
from stevin_ink.shapes import Context, Item, Items, Parsed, Profile, Reading, sniff

MAX_IMAGE_BYTES = 5 * 1024 * 1024
DEFAULT_PRESSURE = 0.5
# Asked after a reply that is not of the profile's shape, in the same conversation, once.
RETRY = "That was not valid JSON of the required shape: {}. Reply with the JSON object only."


def strokes_of(strokes: list) -> list[dict]:
    """Strokes in the page's full shape, whatever shape they came in: an `id` per stroke (its index when absent), and
    each point as [x, y, pressure, tiltX, tiltY, dt] (pressure 0.5, tilt 0 and dt 0 where missing). A point is a list of
    two to six numbers, x and y finite. ValueError for anything else."""
    out = []
    if not isinstance(strokes, (list, tuple)):
        raise ValueError("strokes must be a list")
    for n, s in enumerate(strokes):
        if not isinstance(s, dict) or not isinstance(s.get("points"), (list, tuple)) or not s["points"]:
            raise ValueError(f"stroke {n}: needs a non-empty list `points`")
        pts = []
        for p in s["points"]:
            if not isinstance(p, (list, tuple)) or not 2 <= len(p) <= 6 or not all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in p):
                raise ValueError(f"stroke {n}: a point must be 2 to 6 finite numbers, x and y first")
            full = list(p) + [DEFAULT_PRESSURE, 0, 0, 0][len(p) - 2:]
            pts.append(full[:6])
        t0 = s.get("t0", 0)
        if not isinstance(t0, (int, float)) or isinstance(t0, bool):
            raise ValueError(f"stroke {n}: t0 must be a number of milliseconds")
        out.append({**s, "id": str(s["id"]) if s.get("id") is not None else f"s{n}", "points": pts, "t0": t0})
    if len({s["id"] for s in out}) != len(out):
        raise ValueError("two strokes have the same id")
    return out


def _ink_kind(text: str | None, description: str | None) -> str:
    """The kind of an image's ink from what was read: a drawing alone is a diagram, one written line an expression,
    anything more a group."""
    if description and not text:
        return "diagram"
    return "expression" if text and "\n" not in text and not description else "group"


def _ink(caller: str, model: Caller, strokes: list | None, image: bytes | None, ids: list[str] | None, kind: str | None,
         mime: str | None, max_bytes: int) -> tuple[dict | None, str | None]:
    """The image a model is sent for strokes or an image, as a Reading's fields, or None and why it cannot be made.
    Strokes are grouped, classified and rendered to a PNG; an image is checked and kept as it is."""
    if (strokes is None) == (image is None):
        return None, f"{caller} takes strokes or an image, one of the two"
    if getattr(model, "vision", True) is False:
        return None, "this model reads text only, and reading ink needs an image"
    if strokes is not None:
        try:
            chosen = strokes_of(strokes)
            g = group(chosen, ids, kind)
            by_id = {s["id"]: s for s in chosen}
            png, tf = render([by_id[i] for i in g.ids], g.row_height)
        except (ValueError, KeyError, TypeError, IndexError) as e:
            return None, f"the strokes cannot be read: {e}"
        return {"kind": g.kind, "image": png, "mime": "image/png", "transform": tf, "ids": g.ids, "rows": len(g.rows)}, None
    if not isinstance(image, (bytes, bytearray)) or not image:
        return None, "the image must be bytes"
    if len(image) > max_bytes:
        return None, f"the image is {len(image)} bytes, more than {max_bytes}"
    mime = mime or sniff(bytes(image))
    if mime is None:
        return None, "the image is neither PNG nor JPEG"
    return {"kind": kind, "image": bytes(image), "mime": mime}, None


async def read(model: Caller, *, strokes: list | None = None, image: bytes | None = None, profile: Profile = MATHEMATICS,
               ids: list[str] | None = None, kind: str | None = None, mime: str | None = None,
               max_bytes: int = MAX_IMAGE_BYTES, language: str | None = None) -> Reading:
    """Strokes or an image read by the model with the profile's reading prompt.

    `strokes`: in the page's own shape or a short one (`strokes_of`); grouped into lines, classified, rendered to a
    PNG and sent; `ids` reads only those strokes, `kind` overrides the grouping's kind. `image`: PNG or JPEG bytes,
    recognised by their content (`mime` overrides that), at most `max_bytes`, sent as they are; the Reading keeps them
    in `image` with their `mime` (`png` is None for a JPEG) and has no transform. `language`: the name of the language
    the model describes a drawing in, such as "Simplified Chinese" (`prompts.LANGUAGE`, added to the prompt only when
    given); what is written is transcribed as written, never translated."""
    base, error = _ink("read", model, strokes, image, ids, kind, mime, max_bytes)
    if base is None:
        return Reading(ok=False, error=error)
    reply = await model.complete([{"role": "user", "content": profile.reading + language_line(language)}], image=base["image"], mime=base["mime"],
                                 sampling=profile.reading_sampling)
    if reply.content is None:
        return Reading(ok=False, error=reply.error or "no reply", seconds=reply.seconds, unreachable=reply.unreachable,
                       reply=reply, **base)
    if not reply.content.strip():
        return Reading(ok=False, error="empty completion", seconds=reply.seconds, reply=reply, **base)
    parts = (profile.split or partial(split_reply, "unified"))(reply.content)
    base["kind"] = base["kind"] or _ink_kind(parts.get("text"), parts.get("description"))
    return Reading(ok=True, text=parts.get("text"), description=parts.get("description"), latex=parts.get("latex"),
                   model=reply.model, seconds=reply.seconds, usage=reply.usage, raw=reply.content, reply=reply, **base)


def plain_compose(reading: Reading, context: Context, *, image: bool, settled: str | None = None) -> str:
    """The user message of the items step for a profile that writes none: the reading, the items already there, and
    what to reply."""
    rows = "\n".join(f"- {r.ref or '?'} ({r.name}): {r.text}" for r in context.rows) or "(none)"
    if reading.text is None and reading.description is None:
        head = "There is no transcription: read the image yourself; your reading is the record."
    elif reading.exact:
        head = f"Typed text, exact (the record):\n{reading.record}"
    else:
        head = f"Transcription of the ink (the record):\n{reading.record}"
        if settled is not None:
            head += f"\nWhere a reading of the image differed from it ({settled}), the transcription is right."
    exact = "".join(f"\n- {s}" for s in context.exact)
    return (head + (f"\n\nParts of the ink are known exactly:{exact}" if exact else "")
            + f"\n\nItems already there:\n{rows}\n\n"
            + ("Read the image and reply with the JSON." if image and not reading.exact and settled is None
               else "Reply with the JSON."))


def json_items(text: str, kinds: tuple[str, ...]) -> Parsed:
    """A reply {"reading": str, "items": [{"kind", "text", "name"?, ...}]} for a profile that parses none; every other key
    of an item goes into its `fields`. ValueError when it is not of that shape or names a kind not in `kinds`."""
    d = extract_json(text)
    if not isinstance(d, dict) or not isinstance(d.get("items"), list):
        raise ValueError('no JSON object with "items"')
    out = []
    for c in d["items"]:
        if not isinstance(c, dict):
            raise ValueError("an item is not an object")
        if c.get("kind") not in kinds:
            raise ValueError(f"kind {c.get('kind')!r} is not one of {', '.join(kinds)}")
        out.append(Item(kind=c["kind"], text=text_field(c, "text"), name=text_field(c, "name", False),
                        fields={k: v for k, v in c.items() if k not in ("kind", "text", "name")}))
    return Parsed(reading=text_field(d, "reading", False) or "", items=out)


async def items(model: Caller, reading: Reading, *, profile: Profile = MATHEMATICS, context: Context | None = None,
                settled: str | None = None, log: Callable[[str], None] | None = None,
                language: str | None = None) -> Items:
    """The reading split into the profile's kinds of item, in one call, asked once more when the reply is not of the
    profile's shape.

    Of the Reading it uses `text` and `description` (the transcription; both None means there is none, and the model
    reads the image), `kind`, `exact` (text known exactly: no image is sent), and `image` with `mime` only when there is
    no transcription, or when the profile's `items_image` asks for it beside one and the model reads images. A caller
    that keeps only the text passes Reading(text=..., kind=...) and no image is needed. `context`: the items already
    there and the parts known exactly. `settled`: a person chose the transcription over the model's differing reading,
    which said this; the items are written again from the transcription alone. `log` is told of a retry. `language`:
    the name of the language the model writes the items and any drawing's description in, such as "Simplified
    Chinese" (`prompts.LANGUAGE`, added to the system message only when given); what is written is never translated."""
    context = context or Context()
    sees = getattr(model, "vision", True) is not False
    transcribed = reading.text is not None or reading.description is not None
    if not transcribed and not reading.exact and settled is None and not (sees and reading.image):
        return Items(ok=False, error="nothing to read: no transcription, and no image the model can read")
    user = (profile.compose or plain_compose)(reading, context, image=sees, settled=settled)
    image = None
    if sees and not reading.exact and settled is None and (not transcribed or profile.items_image):
        image = reading.image
    parse = profile.parse or (lambda t: json_items(t, profile.kinds))
    messages = [{"role": "system", "content": profile.items + language_line(language)}, {"role": "user", "content": user}]
    reply, why = None, None
    for _ in range(2):
        reply = await model.complete(messages, image=image, mime=reading.mime or "image/png", sampling=profile.items_sampling)
        if reply.content is None:
            return Items(ok=False, error=reply.error or "no reply", model=reply.model, seconds=reply.seconds, reply=reply)
        try:
            parsed = parse(reply.content)
        except ValueError as e:
            why = str(e)
            if log is not None:
                log(f"reply not parseable ({e}); retrying once")
            messages = messages + [{"role": "assistant", "content": reply.content},
                                   {"role": "user", "content": RETRY.format(e)}]
            continue
        if reading.exact:                          # nothing to disagree with: the text is what was typed
            parsed.agrees, parsed.reading = True, reading.record
        elif settled is not None:
            parsed.reading = reading.record
        return Items(ok=True, items=parsed.items, reading=parsed.reading, agrees=parsed.agrees,
                     disagreement=parsed.disagreement, model=reply.model, seconds=reply.seconds, reply=reply)
    return Items(ok=False, unparsed=why, model=reply.model, seconds=reply.seconds, reply=reply)


def _items_kind(found: Items, given: str | None) -> str:
    """The kind of the ink read in one call, from its items as Stevin's page settles it: a diagram among them makes a
    diagram, one item on one line an expression, anything else a group. `given`, the caller's `kind`, wins."""
    if given:
        return given
    if any(i.kind == "diagram" for i in found.items):
        return "diagram"
    return "expression" if len(found.items) == 1 and "\n" not in found.reading else "group"


async def read_items(model: Caller, *, strokes: list | None = None, image: bytes | None = None,
                     profile: Profile = MATHEMATICS, ids: list[str] | None = None, kind: str | None = None,
                     mime: str | None = None, max_bytes: int = MAX_IMAGE_BYTES, context: Context | None = None,
                     log: Callable[[str], None] | None = None, language: str | None = None) -> Items:
    """Strokes or an image read and split into the profile's items in one call, by a model that reads images.

    The ink is made an image as `read` makes it (the same PNG for the same strokes) and sent to the items step with no
    transcription, so the model reads the writing and any drawing itself and writes the items from what it saw: this is
    how Stevin's page reads a lasso. The Items' `reading` is the model's reading; `ink` is the Reading of what was sent,
    its `text` that reading and its `kind` settled from the items (`kind` here overrides it). `strokes`, `image`, `ids`,
    `mime` and `max_bytes` are as for `read`; `context`, `log` and `language` as for `items`."""
    base, error = _ink("read_items", model, strokes, image, ids, None if strokes is None else kind, mime, max_bytes)
    if base is None:
        return Items(ok=False, error=error)
    sent = Reading(**base)
    found = await items(model, sent, profile=profile, context=context, log=log, language=language)
    reply = found.reply
    found.ink = Reading(ok=found.ok, error=found.why, text=found.reading or None,
                        kind=_items_kind(found, kind) if found.ok else sent.kind, model=found.model,
                        seconds=found.seconds, usage=reply.usage if reply else None, raw=reply.content if reply else None,
                        unreachable=reply.unreachable if reply else False, reply=reply,
                        **{k: v for k, v in base.items() if k != "kind"})
    return found
