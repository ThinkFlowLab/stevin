"""stevin_ink: handwriting and sketch recognition, and nothing else.

    reading = await read(Model(url, key, model), strokes=strokes)       # or image=png_or_jpeg_bytes
    found = await items(model, reading)                                 # the reading as typed items

A `Profile` says what the model is told and how its replies are read; `MATHEMATICS` is built in. Failures are values:
a Reading or Items with `ok` false says why. The pure parts (grouping, rendering, the prompts) are importable alone.
"""

from stevin_ink.group import KINDS as INK_KINDS, group
from stevin_ink.mathematics import MATHEMATICS, reading_profile
from stevin_ink.model import Caller, Model
from stevin_ink.reading import MAX_IMAGE_BYTES, items, json_items, plain_compose, read, strokes_of
from stevin_ink.render import render
from stevin_ink.shapes import Context, Item, Items, Parsed, Profile, Reading, Reply, Row, joined, sniff

PROFILES = (MATHEMATICS,)


def profiles(*extra: Profile) -> list[dict]:
    """The facts of the built-in profiles and of `extra` ones, for a chooser: [{id, label, description, kinds}]."""
    return [p.facts() for p in (*PROFILES, *extra)]


__all__ = ["Caller", "Context", "INK_KINDS", "Item", "Items", "MATHEMATICS", "MAX_IMAGE_BYTES", "Model", "PROFILES",
           "Parsed", "Profile", "Reading", "Reply", "Row", "group", "items", "joined", "json_items", "plain_compose",
           "profiles", "read", "reading_profile", "render", "sniff", "strokes_of"]
