# stevin-ink

stevin-ink is Stevin's handwriting recognition: the component that reads what the mathematician writes and draws on
the page. Strokes or an image go in, and a **reading** comes out: the writing as text with its formulas in LaTeX, any
drawing described on its own, and the kind of ink. A **profile** then splits the reading into typed **items**.

It is built to be extended. A profile says what a domain's notes contain: what the model is told when it reads them,
and which kinds of items it may return. Stevin uses the mathematics profile, whose items are claims, definitions,
examples, questions and the like. Another domain needs only a profile of its own; the chemistry profile below is an
example, with reactions, compounds and conditions as its items.

stevin-ink is a library of its own, so any other Python application (3.11 or later) can import it too. It needs
Pillow and aiohttp, and nothing of Stevin: no configuration file, no environment variable, no kernel, no server,
nothing POSIX-only. The model is the caller's: an OpenAI-compatible endpoint that reads images, given by its address,
a key and a model name. Apache-2.0.

## Use

```python
import asyncio
from stevin_ink import Context, Model, Profile, Row, items, read

model = Model("https://api.example.org/v1", "sk-...", "some-vision-model")

async def main(strokes, photo: bytes):
    reading = await read(model, strokes=strokes)          # or: await read(model, image=photo)
    if not reading.ok:
        return print("not read:", reading.error)
    print(reading.kind, reading.text, reading.description)
    found = await items(model, reading, context=Context(rows=[Row("d1", "sum-free", "A set is sum-free if ...")]))
    for item in found.items if found.ok else []:
        print(item.kind, item.name, item.text, item.fields)
```

## Another domain: a profile of one's own

A profile is the whole of what makes a domain: the prompt for reading the ink, the prompt for splitting the reading
into items, and the kinds those items may have. Handwritten chemistry notes, for example:

```python
CHEMISTRY = Profile(
    id="chemistry", label="Chemistry", description="Reactions and compounds from handwritten notes",
    reading="Transcribe this handwritten page exactly as written; formulas as plain text (H2O, CH3-CH2-OH). "
            "Describe any drawing on its own line beginning 'Diagram:'.",
    items='Split the notes into items. Reply with JSON only: {"reading": "...", "items": [{"kind": "reaction"|"compound"|"condition", "text": "...", "name": "..."}]}',
    kinds=("reaction", "compound", "condition"))

reading = await read(model, strokes=strokes, profile=CHEMISTRY)
found = await items(model, reading, profile=CHEMISTRY)
```

The mathematics profile (below) also settles a row's kind by rules in code and composes its own messages; a profile
can do the same through `compose`, `parse` and `split` (*Interface*).

## Interface

- `Model(url, key, model, *, timeout=30, headers={}, body={}, vision=True, trust_env=False, session=None)`. `url` is the
  base ending in `/v1`, with or without a trailing slash; a call is one non-streamed POST to `<url>/chat/completions`
  with `Authorization: Bearer <key>` and a body of `model`, `messages` and, from the profile, `temperature`, `top_p`
  or `max_tokens` only. Anything more (a `reasoning` field, other keys, other headers) is added through `body` and
  `headers`. Proxy settings are read from the environment only with `trust_env=True`. `await model.health()` lists
  the endpoint's models.
- Any object with `async complete(messages, *, image, mime, sampling) -> Reply` (and optionally `vision = False` for a
  model that reads text only) can stand in for `Model`: an application with a model client of its own (a metering
  proxy, a ledger) passes one, and every call goes through it. Stevin does so.
- `await read(model, *, strokes=None, image=None, profile=MATHEMATICS, ids=None, kind=None, mime=None, max_bytes=5 MB) -> Reading`.
- `await items(model, reading, *, profile=MATHEMATICS, context=None, settled=None, log=None) -> Items`.
- `Reading`: `ok`, `error`, `kind` (expression, group or diagram), `text`, `description`, `latex`, `image` and `mime`
  (what was sent; `png` is the image when it is a PNG, which it always is for strokes, and None for a JPEG), `transform`
  (for strokes: page (x, y) to pixel ((x − x0)·scale, (y − y0)·scale)), `ids`, `rows`, `model`, `seconds`, `raw`,
  `unreachable`, and `record` (the writing and the drawing together). `Reading.of_image(bytes)` is an image with no
  transcription, for `items` to read itself; `Reading.typed(text)` is text known exactly.
- `Items`: `ok`, `items` (each an `Item`: `kind`, `text`, `name`, `fields`), `reading`, `agrees`, `disagreement`,
  `error` (the call failed), `unparsed` (the reply was not of the profile's shape, twice), `why`.
- `Profile(id, label, description, reading, items, kinds, items_image=True, compose=None, parse=None, split=None,
  reading_sampling, items_sampling)`, and `profile.facts()` / `profiles(*extra)` for a chooser.
- Pure: `group`, `render`, `strokes_of`, `stevin_ink.prompts` (the reading prompts and `split`),
  `stevin_ink.mathematics` (the Conjecturer's prompt, `settle_kind`, `parse`, `compose`), `stevin_ink.replies`
  (`extract_json`, `fix_latex_escapes`).

## Strokes

A stroke is a dict with `points`. The page's own shape is `{"id", "pointerId", "author", "t0", "points": [[x, y,
pressure, tiltX, tiltY, dt], ...]}` in page pixels, `t0` in milliseconds and `dt` in milliseconds since the stroke
began. A canvas elsewhere may send less: points as `[x, y]` or `[x, y, pressure]`, no id, no `t0`. What is missing is
filled in (an id per stroke, pressure 0.5, tilt 0, `dt` 0, `t0` 0). What improves the reading when present: `pressure`
(line width, as the writer saw it), `t0` and `dt` (the order of writing, and rejoining a stroke a canvas split in two),
and `pointerId` with `author` (two pens' strokes are never rejoined). A stroke that is not of this shape makes a
Reading that says so; nothing raises.

## Images

PNG or JPEG, told apart by their bytes, at most `max_bytes` (5 MB by default); sent as they are, never re-encoded.

## What `items` uses of a Reading

`text` and `description` (the transcription; both None means there is none, and then the model reads the image),
`kind`, `exact`, and `image` only when there is no transcription or the profile's `items_image` asks for it beside one
(the mathematics profile does) and the model reads images. A caller that kept only the text passes
`Reading(text=..., kind=...)`.

## The mathematics profile

`MATHEMATICS` sends, word for word, what Stevin's page sends: the reading prompt `stevin_ink.prompts.UNIFIED` and, for
the items, the Conjecturer's prompt `stevin_ink.mathematics.CONJECTURER` with the user messages of
`stevin_ink.mathematics.compose`. The kinds are claim, definition, assumption, example, question, note, diagram and
other, and rules in code (`settle_kind`) settle a row's kind whatever the model said. `reading_profile(prompt)` reads
with one of the other prompts of `stevin_ink.prompts.PROMPTS` instead (expression, group, diagram).

## What it does not do

No surface to write on: a sketchpad is the application's. No page, no records, no marks, no proofs, no agents beyond
the one step from a reading to items. No retry of an unreachable model, no waiting, no metering, no consent: an
application that needs them passes its own caller. No key of its own and no configuration of its own.

## Build

`uv build` in this directory makes the wheel and the sdist in `dist/`. In Stevin's checkout it is a member of the uv
workspace, installed editable by `uv sync`. Tests: `tests/test_ink.py` in the repository.
