<h1 align="center">stevin-ink</h1>

<p align="center">
Handwriting recognition for scientific applications, extendable to any domain.<br>
Strokes or a photo go in. Text with LaTeX formulas, sketches described and typed items come out.<br>
Mathematics is built in. An application that imports it adds a profile for its own domain.
</p>

<p align="center">
<a href="#install">Install</a> ·
<a href="#first-use">First use</a> ·
<a href="#what-it-does">What it does</a> ·
<a href="#another-domain-a-profile-of-ones-own">Other domains</a> ·
<a href="#interface">Interface</a> ·
<a href="https://github.com/ThinkFlowLab/stevin/issues">Report an issue</a>
</p>

<p align="center">
<img src="https://raw.githubusercontent.com/ThinkFlowLab/stevin/main/ink/figures/reading.gif" width="900"
     alt="A page of handwriting is written stroke by stroke: a circle with four marked points, a definition, a contour integral equal to the limit of a sum, and a question. As each part is finished it appears below as a typed item, with its formula typeset and its LaTeX source.">
</p>

## Install

```
pip install stevin-ink
```

Python 3.11 or later, on any system. The only packages it needs are Pillow and aiohttp, and it reads no
configuration file and no environment variable.

Reading needs a vision model, which you supply: any OpenAI-compatible endpoint that reads images, given by its
address, a key and a model name. Read in two steps, the items may come from a second model that reads text only.
If it is a reasoning model, turn its reasoning off for reading
([Reasoning models](#reasoning-models-turn-reasoning-off)).

## First use

<p align="center">
<img src="https://raw.githubusercontent.com/ThinkFlowLab/stevin/main/ink/figures/first-use.gif" width="900"
     alt="A capital sigma is drawn on a sketchpad through five points. Beside it the same stroke appears as code: a list holding one dict, whose points are five pairs of coordinates. An arrow labelled read_items leads to what the model read, of kind expression, and below it to one item with its kind, name and text.">
</p>

The strokes are a list, one dict per stroke, each with the `points` the pen went through. Here a capital sigma is
drawn in one stroke through five points.

`read_items` draws the strokes as a picture and asks the model once. The model reads the writing and any drawing in
the picture, and writes the items from what it saw. The model must read images.

```python
import asyncio
from stevin_ink import Model, read_items

strokes = [
    {"points": [[160, 40], [40, 40], [100, 120], [40, 200], [160, 200]]},
]
model = Model("https://api.example.org/v1", "sk-...", "some-vision-model")

async def main():
    found = await read_items(model, strokes=strokes)      # or: await read_items(model, image=png_or_jpeg_bytes)
    if not found.ok:
        return print("not read:", found.why)
    print(found.ink.kind, found.reading)                  # expression The ink is a single large handwritten capital letter $\Sigma$ ...
    for item in found.items:
        print(item.kind, item.name, item.text)            # other sigma-letter The ink is the capital Greek letter $\Sigma$.

asyncio.run(main())
```

`found.reading` is what the model read, and `found.items` the items it wrote. `found.ink` is the picture that was
sent, with the kind of ink settled from the items: a diagram among them makes it a diagram.

The comments show what one model answered (DeepSeek's `deepseek-flash`). Another may word it differently. A pen gives
more than `[x, y]`: pressure, and the time of every point (*Strokes*, below).

### Two models: a transcription first

<p align="center">
<img src="https://raw.githubusercontent.com/ThinkFlowLab/stevin/main/ink/figures/first-use-two-models.gif" width="900"
     alt="The same sigma and its strokes. An arrow labelled read with a vision model leads to a reading of kind expression, whose record describes a large symbol resembling a capital sigma. A second arrow, labelled items with a model that reads text only, leads to one item of kind diagram, written from that description.">
</p>

When no vision model strong enough to write the items is at hand, for example because it has to run on limited
hardware, it is sometimes better to split the transcription and the items over two specialised models, in two calls.
The first call is `read`, with the vision model. It returns the transcription in a `Reading` object. The second call
is `items`, which takes that object and has the text-only model write the items from it.

```python
from stevin_ink import Model, items, read

vision_model = Model("http://localhost:8000/v1", "none", "some-local-vision-model")
text_model = Model("https://api.example.org/v1", "sk-...", "some-text-model", vision=False)

async def main():
    reading = await read(vision_model, strokes=strokes)   # or: await read(vision_model, image=png_or_jpeg_bytes)
    if not reading.ok:
        return print("not read:", reading.error)
    print(reading.kind, reading.record)                   # expression Diagram: A large black symbol resembling a capital Greek letter Sigma ...
    found = await items(text_model, reading)              # the Reading that read returned
    for item in found.items if found.ok else []:
        print(item.kind, item.name, item.text)            # diagram sigma-symbol A large symbol resembling a capital Greek letter $\Sigma$ ...
```

This costs two calls instead of one, and the second model sees only the text. Here the transcription described the
sigma as a drawing, and the items followed it. In one call the same model read it as the letter.

`read` alone gives the transcription, for an application that needs only the text.

## What it does

stevin-ink is a library that reads scientific handwriting with a vision model, for any Python application to
import. A **profile** defines what a domain's notes contain, and an application can add its own. The mathematics
profile ships with the library, and chemistry, below, is a second one. The library began as the handwriting
recognition of [Stevin](https://github.com/ThinkFlowLab/stevin), a research partner for mathematicians.

### Read and split in one call

`read_items` takes the strokes a canvas recorded, or a picture as PNG or JPEG bytes, and returns typed **items**: each
a kind, a name, its text and its fields, with the model's **reading** of the ink (the writing as text with its
formulas in LaTeX, any drawing described in words). Strokes are drawn to an image as the writer saw them, with the
pen's pressure as line width. A failure is a value that says so. Nothing raises.

### Or in two steps

`read` takes the same strokes or picture and returns a **reading** only: a transcription, and the kind of ink (an
expression, a group of lines, a diagram). `items` takes a reading and returns its items, and needs no image when the
reading has a transcription, so its model may read text only.

### Items

With the mathematics profile the kinds of item are claim, definition, assumption, example, question, note, diagram
and other. A `Context` holds what the page already contains, so that a claim can use a name an earlier definition gave.

```python
from stevin_ink import Context, Row
found = await read_items(model, strokes=strokes, context=Context(rows=[Row("d1", "sum-free", "A set is sum-free if ...")]))
```

### In the reader's language

`language` names the language the model writes in itself: the description of a drawing, and the text and name of
each item. What is written is transcribed as written, in its own language and notation, and never translated. Without
`language` the prompts say nothing about language.

```python
found = await read_items(model, strokes=strokes, language="Simplified Chinese")
# found.reading: "图中画有一个位于水平直线上的圆，圆心以黑点标出；从圆心到圆周顶端画有一条蓝色竖直双向箭头，旁标 $r$；……"
```

The same handwritten "Plot $f(x) = x^3$ on $x \in [-1, 1]$" stays in English with `language="Simplified Chinese"`.

### Extend to another domain

A profile says what the model is told when it reads a domain's notes, and which kinds of items it may return. An
application defines one in a few lines and passes it to `read_items`, or to `read` and `items`, without changes to
the library.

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

found = await read_items(model, strokes=strokes, profile=CHEMISTRY)       # one call
reading = await read(model, strokes=strokes, profile=CHEMISTRY)           # or two: the transcription is
found = await items(model, reading, profile=CHEMISTRY)                    # told by the `reading` prompt
```

The mathematics profile (below) also settles a row's kind by rules in code and composes its own messages. A profile
can do the same through `compose`, `parse` and `split` (*Interface*).

## Reasoning models: turn reasoning off

Reading ink is a transcription: a model that reasons (thinks) first gains nothing from it, and spends time and tokens
before it writes. With its reasoning on, a reading can run past the Model's timeout (30 seconds unless you set
`timeout`), and the reading's error then says so: `no answer within 30 s, the Model's timeout`.

stevin-ink does not turn reasoning off by itself. Each service has its own field for it, and a server that does not
know a field may refuse the whole request, so the field is yours to send, through `body`:

| Service | `body` |
|---|---|
| OpenRouter | `{"reasoning": {"enabled": False}}` |
| DeepSeek's own API | `{"thinking": {"type": "disabled"}}` |
| Qwen served by vLLM or SGLang | `{"chat_template_kwargs": {"enable_thinking": False}}` |
| Gemini's OpenAI-compatible API | `{"reasoning_effort": "none"}` |

```python
model = Model("https://openrouter.ai/api/v1", "sk-...", "deepseek/deepseek-v4.1-flash",
              body={"reasoning": {"enabled": False}})
```

A model without reasoning needs nothing. An application with a model client of its own, passed in place of `Model`
(*Interface*), turns reasoning off there.

## Interface

- `Model(url, key, model, *, timeout=30, headers={}, body={}, vision=True, trust_env=False, session=None)`. `url` is the
  base ending in `/v1`, with or without a trailing slash. A call is one non-streamed POST to `<url>/chat/completions`
  with `Authorization: Bearer <key>` and a body of `model`, `messages` and, from the profile, `temperature`, `top_p`
  or `max_tokens` only. Anything more (a `reasoning` field, other keys, other headers) is added through `body` and
  `headers`. Proxy settings are read from the environment only with `trust_env=True`. `await model.health()` lists
  the endpoint's models.
- Any object with `async complete(messages, *, image, mime, sampling) -> Reply` (and optionally `vision = False` for a
  model that reads text only) can stand in for `Model`: an application with a model client of its own (a metering
  proxy, a ledger) passes one, and every call goes through it, as Stevin's do.
- `await read_items(model, *, strokes=None, image=None, profile=MATHEMATICS, ids=None, kind=None, mime=None,
  max_bytes=5 MB, context=None, log=None, language=None) -> Items`. One call: the ink made a picture as `read` makes it, and sent to
  the items step with no transcription. `kind` overrides the kind settled from the items.
- `await read(model, *, strokes=None, image=None, profile=MATHEMATICS, ids=None, kind=None, mime=None, max_bytes=5 MB, language=None) -> Reading`.
- `await items(model, reading, *, profile=MATHEMATICS, context=None, settled=None, log=None, language=None) -> Items`.
- `language`: a language's name as the model reads it ("Simplified Chinese", "English"). When given, one sentence is
  added to the prompt (`stevin_ink.prompts.LANGUAGE`): drawings are described, and items written, in that language;
  what is written is never translated. When not given, the prompts are as they were before the parameter existed.
- `Reading`: `ok`, `error`, `kind` (expression, group or diagram), `text`, `description`, `latex`, `image` and `mime`
  (what was sent: `png` is the image when it is a PNG, which it always is for strokes, and None for a JPEG), `transform`
  (for strokes: page (x, y) to pixel ((x − x0)·scale, (y − y0)·scale)), `ids`, `rows`, `model`, `seconds`, `raw`,
  `unreachable`, and `record` (the writing and the drawing together). `Reading.of_image(bytes)` is an image with no
  transcription, for `items` to read itself. `Reading.typed(text)` is text known exactly.
- `Items`: `ok`, `items` (each an `Item`: `kind`, `text`, `name`, `fields`), `reading`, `agrees`, `disagreement`,
  `error` (the call failed), `unparsed` (the reply was not of the profile's shape, twice), `why`, and from
  `read_items` `ink`: the Reading of what was sent (`image`, `mime`, `transform`, `ids`), its `text` the model's
  reading and its `kind` settled from the items (a diagram among them makes a diagram, one item on one line an
  expression, anything else a group).
- `Profile(id, label, description, reading, items, kinds, items_image=True, compose=None, parse=None, split=None,
  reading_sampling, items_sampling)`, and `profile.facts()` / `profiles(*extra)` for a chooser.
- Pure: `group`, `render`, `strokes_of`, `stevin_ink.prompts` (the reading prompts, `LANGUAGE`, `language_line` and `split`),
  `stevin_ink.mathematics` (the Conjecturer's prompt, `settle_kind`, `parse`, `compose`), `stevin_ink.replies`
  (`extract_json`, `fix_latex_escapes`).

## Strokes

A stroke is a dict with `points`. The page's own shape is `{"id", "pointerId", "author", "t0", "points": [[x, y,
pressure, tiltX, tiltY, dt], ...]}` in page pixels, `t0` in milliseconds and `dt` in milliseconds since the stroke
began. A canvas elsewhere may send less: points as `[x, y]` or `[x, y, pressure]`, no id, no `t0`. What is missing is
filled in (an id per stroke, pressure 0.5, tilt 0, `dt` 0, `t0` 0). What improves the reading when present: `pressure`
(line width, as the writer saw it), `t0` and `dt` (the order of writing, and rejoining a stroke a canvas split in two),
and `pointerId` with `author` (two pens' strokes are never rejoined). A stroke that is not of this shape makes a
Reading that says so. Nothing raises.

### Filled shapes

Besides pen strokes, a stroke can be a filled shape, for what is on the page but is not handwriting: printed or
typeset text given as the outlines of its letters, or a solid mark. `render(strokes)` draws it filled, and since `read`
and `read_items` make their image with `render`, a filled shape is in the image the model is sent as well. A stroke is
a filled shape when it has the key `fill`:

- `fill`: a list of closed polygons, each a list of points `[x, y]` in page pixels. A polygon is closed by joining its
  last point to its first, and one with fewer than three points is skipped. The edges are straight lines, so a curve
  (the Bézier outline of a letter, a circle) must be flattened into short segments by the caller. The polygons are
  filled together by the even-odd rule: a point is inked when it lies inside an odd number of them. A letter "o", for
  example, is two polygons, its outer contour and its hole: a point on the ring is inside one of them and is inked, and
  a point in the hole is inside both and stays white.
- `clear` (optional): a list of lines, each `{"points": [[x, y], ...], "width": w}`, a polyline in page pixels drawn
  `w` page pixels wide with round ends (a line of one point is a disc). What a line covers is taken out of this
  stroke's fill and of nothing else: other strokes' ink under it is still drawn. It is for an application whose eraser
  can remove part of a shape.
- `points`: required, a non-empty list, as for every stroke. They are not drawn; they say where the stroke is. `render`
  crops the image to the box around all the strokes' points (with a margin `pad`, 12 page pixels by default), and takes
  its scale from the median height of the strokes' boxes, which is the height of a line of writing; `read` and
  `read_items` also sort strokes into lines by these boxes. So give the corners of the shape's bounding box, for a line
  of text from the top of its tallest letter to the bottom of its lowest: a part of the fill that lies outside the box
  of all the strokes' points, margin included, is cut off the image.

Pressure, tilt, `width` and `weight` do not apply to a filled stroke: its edges are the polygons'. In grouping it is
one stroke with the box of its points, and rejoining a split stroke can only join it to another for grouping, never
change how it is drawn. A stroke without `fill` is drawn as before, a line through its points.

A ring, a circle with a round hole, cut through by a `clear` line:

```python
import math
from stevin_ink import render

def circle(cx, cy, r, n=64):
    """A circle as a polygon of n points: the edges are straight, so the curve is flattened here."""
    return [[cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)] for i in range(n)]

ring = {
    "points": [[60, 60], [140, 140]],                       # the corners of the ring's box
    "fill": [circle(100, 100, 40), circle(100, 100, 25)],   # the outer contour and the hole
    "clear": [{"points": [[100, 50], [100, 150]], "width": 6}],
}
png, transform = render([ring])
open("ring.png", "wb").write(png)
```

`ring.png` is a black ring on white, 104 pixels square, its hole white, with a white gap 6 pixels wide across the top
and the bottom of the ring where the `clear` line passes. `render` returns the PNG's bytes and `transform`, which maps
a page point (x, y) to the pixel ((x − x0)·scale, (y − y0)·scale), here `{"x0": 48.0, "y0": 48.0, "scale": 1.0,
"width": 104, "height": 104}`.

## Images

PNG or JPEG, told apart by their bytes, at most `max_bytes` (5 MB by default), sent without re-encoding.

## What `items` uses of a Reading

`text` and `description` (the transcription: both None means there is none, and then the model reads the image),
`kind`, `exact`, and `image` only when there is no transcription or the profile's `items_image` asks for it beside one
(the mathematics profile does) and the model reads images. A caller that kept only the text passes
`Reading(text=..., kind=...)`.

## The mathematics profile

`MATHEMATICS` sends, word for word, what Stevin sends. Its items step is the Conjecturer's prompt
`stevin_ink.mathematics.CONJECTURER` with the user messages of `stevin_ink.mathematics.compose`, which is what Stevin's
page sends for a selection of ink, in one call, as `read_items` does. Its reading prompt, which `read` sends, is
`stevin_ink.prompts.UNIFIED`, which Stevin keeps for its recognition benchmark. The kinds are claim, definition,
assumption, example, question, note, diagram and other, and rules in code (`settle_kind`) settle a row's kind
whatever the model said. `reading_profile(prompt)` reads with one of the other prompts of `stevin_ink.prompts.PROMPTS`
instead (expression, group, diagram).

## What it does not do

It has no surface to write on. A sketchpad belongs to the application. No page, no records, no marks, no proofs, no
agents beyond the one step from a reading to items. No retry of an unreachable model, no waiting, no metering, no
consent: an application that needs them passes its own caller. No key of its own and no configuration of its own.

## Build

`uv build` in this directory makes the wheel and the sdist in `dist/`. In Stevin's checkout it is a member of the uv
workspace, installed editable by `uv sync`. Tests: `tests/test_ink.py` in the repository.

What changed in each version: [CHANGELOG.md](https://github.com/ThinkFlowLab/stevin/blob/main/ink/CHANGELOG.md).

## Licence

Apache-2.0.
