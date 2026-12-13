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
address, a key and a model name. If it is a reasoning model, turn its reasoning off for reading
([Reasoning models](#reasoning-models-turn-reasoning-off)).

## First use

<p align="center">
<img src="https://raw.githubusercontent.com/ThinkFlowLab/stevin/main/ink/figures/first-use.gif" width="900"
     alt="A capital sigma is drawn on a sketchpad through five points. Beside it the same stroke appears as code: a list holding one dict, whose points are five pairs of coordinates. An arrow labelled read leads to a reading of kind expression with the text $\sum$. An arrow labelled items leads to one item with its kind, name and text.">
</p>

The strokes are a list, one dict per stroke, each with the `points` the pen went through. Here a capital sigma is
drawn in one stroke through five points. The library draws it as a picture and asks the model.

`read` returns a `Reading` object: what the model read, with the picture that was sent. `items` takes that object as
it is, as its second argument, and returns the items found in it.

```python
import asyncio
from stevin_ink import Model, items, read

strokes = [
    {"points": [[160, 40], [40, 40], [100, 120], [40, 200], [160, 200]]},
]
model = Model("https://api.example.org/v1", "sk-...", "some-vision-model")

async def main():
    reading = await read(model, strokes=strokes)          # or: await read(model, image=png_or_jpeg_bytes)
    if not reading.ok:
        return print("not read:", reading.error)
    print(reading.kind, reading.text)                     # expression $\sum$
    found = await items(model, reading)                   # the Reading that read returned
    for item in found.items if found.ok else []:
        print(item.kind, item.name, item.text)            # other lone-sum-sign A bare summation symbol ...

asyncio.run(main())
```

The comments show what one model answered. Another may word it differently. A pen gives more than `[x, y]`:
pressure, and the time of every point (*Strokes*, below).

## What it does

stevin-ink is a library that reads scientific handwriting with a vision model, for any Python application to
import. A **profile** defines what a domain's notes contain, and an application can add its own. The mathematics
profile ships with the library, and chemistry, below, is a second one. The library began as the handwriting
recognition of [Stevin](https://github.com/ThinkFlowLab/stevin), a research partner for mathematicians.

### Read

`read` takes the strokes a canvas recorded, or a picture as PNG or JPEG bytes, and returns a **reading**: the writing as text with its formulas
in LaTeX, any drawing described in words, and the kind of ink (an expression, a group of lines, a diagram). Strokes
are drawn to an image as the writer saw them, with the pen's pressure as line width. A failure is a reading that says
so. Nothing raises.

### Split into items

`items` takes a reading and returns typed **items**: each a kind, a name, its text and its fields. With the
mathematics profile the kinds are claim, definition, assumption, example, question, note, diagram and other. A
`Context` holds what the page already contains, so that a claim can use a name an earlier definition gave.

```python
from stevin_ink import Context, Row
found = await items(model, reading, context=Context(rows=[Row("d1", "sum-free", "A set is sum-free if ...")]))
```

### Extend to another domain

A profile says what the model is told when it reads a domain's notes, and which kinds of items it may return. An
application defines one in a few lines and passes it to `read` and `items`, without changes to the library.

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

The mathematics profile (below) also settles a row's kind by rules in code and composes its own messages. A profile
can do the same through `compose`, `parse` and `split` (*Interface*).

## Reasoning models: turn reasoning off

A reading is a transcription: a model that reasons (thinks) first gains nothing from it, and spends time and tokens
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
- `await read(model, *, strokes=None, image=None, profile=MATHEMATICS, ids=None, kind=None, mime=None, max_bytes=5 MB) -> Reading`.
- `await items(model, reading, *, profile=MATHEMATICS, context=None, settled=None, log=None) -> Items`.
- `Reading`: `ok`, `error`, `kind` (expression, group or diagram), `text`, `description`, `latex`, `image` and `mime`
  (what was sent: `png` is the image when it is a PNG, which it always is for strokes, and None for a JPEG), `transform`
  (for strokes: page (x, y) to pixel ((x − x0)·scale, (y − y0)·scale)), `ids`, `rows`, `model`, `seconds`, `raw`,
  `unreachable`, and `record` (the writing and the drawing together). `Reading.of_image(bytes)` is an image with no
  transcription, for `items` to read itself. `Reading.typed(text)` is text known exactly.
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
Reading that says so. Nothing raises.

## Images

PNG or JPEG, told apart by their bytes, at most `max_bytes` (5 MB by default), sent without re-encoding.

## What `items` uses of a Reading

`text` and `description` (the transcription: both None means there is none, and then the model reads the image),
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

It has no surface to write on. A sketchpad belongs to the application. No page, no records, no marks, no proofs, no
agents beyond the one step from a reading to items. No retry of an unreachable model, no waiting, no metering, no
consent: an application that needs them passes its own caller. No key of its own and no configuration of its own.

## Build

`uv build` in this directory makes the wheel and the sdist in `dist/`. In Stevin's checkout it is a member of the uv
workspace, installed editable by `uv sync`. Tests: `tests/test_ink.py` in the repository.

What changed in each version: [CHANGELOG.md](https://github.com/ThinkFlowLab/stevin/blob/main/ink/CHANGELOG.md).

## Licence

Apache-2.0.
