"""The two steps: `read` turns strokes or an image into a Reading, `items` splits a Reading into typed items.
Both return a value whatever happens; neither raises for a model, a network or the ink."""

from __future__ import annotations

import math
from functools import partial
from typing import Callable

from stevin_ink.group import group
from stevin_ink.mathematics import MATHEMATICS
from stevin_ink.model import Caller
from stevin_ink.prompts import split as split_reply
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


async def read(model: Caller, *, strokes: list | None = None, image: bytes | None = None, profile: Profile = MATHEMATICS,
               ids: list[str] | None = None, kind: str | None = None, mime: str | None = None,
               max_bytes: int = MAX_IMAGE_BYTES) -> Reading:
    """Strokes or an image read by the model with the profile's reading prompt.

    `strokes`: in the page's own shape or a short one (`strokes_of`); grouped into lines, classified, rendered to a
    PNG and sent; `ids` reads only those strokes, `kind` overrides the grouping's kind. `image`: PNG or JPEG bytes,
    recognised by their content (`mime` overrides that), at most `max_bytes`, sent as they are; the Reading keeps them
    in `image` with their `mime` (`png` is None for a JPEG) and has no transform."""
    if (strokes is None) == (image is None):
        return Reading(ok=False, error="read takes strokes or an image, one of the two")
    if getattr(model, "vision", True) is False:
        return Reading(ok=False, error="this model reads text only, and reading ink needs an image")
    if strokes is not None:
        try:
            chosen = strokes_of(strokes)
            g = group(chosen, ids, kind)
            by_id = {s["id"]: s for s in chosen}
            png, tf = render([by_id[i] for i in g.ids], g.row_height)
        except (ValueError, KeyError, TypeError, IndexError) as e:
            return Reading(ok=False, error=f"the strokes cannot be read: {e}")
        base = {"kind": g.kind, "image": png, "mime": "image/png", "transform": tf, "ids": g.ids, "rows": len(g.rows)}
    else:
        if not isinstance(image, (bytes, bytearray)) or not image:
            return Reading(ok=False, error="the image must be bytes")
        if len(image) > max_bytes:
            return Reading(ok=False, error=f"the image is {len(image)} bytes, more than {max_bytes}")
        mime = mime or sniff(bytes(image))
        if mime is None:
            return Reading(ok=False, error="the image is neither PNG nor JPEG")
        base = {"kind": kind, "image": bytes(image), "mime": mime}
    reply = await model.complete([{"role": "user", "content": profile.reading}], image=base["image"], mime=base["mime"],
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
                settled: str | None = None, log: Callable[[str], None] | None = None) -> Items:
    """The reading split into the profile's kinds of item, in one call, asked once more when the reply is not of the
    profile's shape.

    Of the Reading it uses `text` and `description` (the transcription; both None means there is none, and the model
    reads the image), `kind`, `exact` (text known exactly: no image is sent), and `image` with `mime` only when there is
    no transcription, or when the profile's `items_image` asks for it beside one and the model reads images. A caller
    that keeps only the text passes Reading(text=..., kind=...) and no image is needed. `context`: the items already
    there and the parts known exactly. `settled`: a person chose the transcription over the model's differing reading,
    which said this; the items are written again from the transcription alone. `log` is told of a retry."""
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
    messages = [{"role": "system", "content": profile.items}, {"role": "user", "content": user}]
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
