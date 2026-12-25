# stevin-ink: changes

Versions are `MAJOR.MINOR.PATCH`, by [semantic versioning](https://semver.org/): a change that breaks code written for
the version before raises MAJOR, and its entry says so first and what to change; a new feature that breaks nothing
raises MINOR; a fix raises PATCH. They are independent of Stevin's own release names. Releases are made from Stevin's
repository by a tag `ink-vMAJOR.MINOR.PATCH` (its `RELEASING.md`).

## 1.3.0

- A stroke can be a filled shape, for printed or typeset text given as glyph outlines or a solid mark: `render`, and
  so the image `read` and `read_items` send, fills a stroke that has `fill` (closed polygons, by the even-odd rule)
  instead of drawing a line through its points, and takes the optional `clear` lines out of that fill only. A stroke
  without `fill` is drawn as before. The README's *Filled shapes* says what each key holds, with an example.
- The mathematics profile reads an *editing note*: a note that says how the rows are to be arranged, grouped into a
  section with a title or put in an order. Its item carries `fields["editing"] = True`, beside the rows it names in
  `about`. The prompt gains five lines on it (an editing note is one row with the whole text, what it asks the
  section's sentences to say included) and the field `"editing"` in the reply's shape; nothing else changes.
- The mathematics profile's item names always start with a letter: a name the model starts with a number,
  `12-digit-palindrome`, becomes `row-12-digit-palindrome`, where it was kept as it was. An item's `depends_on` names
  another item of the reply by the name that item is given, also when the model's name for it was changed.

## 1.2.0

- `read_items`, `read` and `items` take `language`, a language's name such as `"Simplified Chinese"`: the model
  describes drawings, and writes the text and name of each item, in that language, and transcribes what is written
  as written, never translated. It adds one sentence to the prompt (`stevin_ink.prompts.LANGUAGE`). Without
  `language` nothing changes: the prompts are byte for byte those of 1.1.0.

## 1.1.0

- `read_items(model, strokes=…)` or `read_items(model, image=…)` reads the ink and writes its items in one call: the
  ink is made a picture as `read` makes it and sent to the items step with no transcription, so the model reads the
  writing and any drawing itself. This is how Stevin's page reads a selection of ink. It returns `Items`, whose new
  field `ink` is the Reading of what was sent, with the model's reading as its text and the kind of ink settled from
  the items. With the mathematics profile it sends the same bytes as `items(model, Reading.of_image(png))`.
- `read` followed by `items` is unchanged, and is now described as the route for two models: a vision model that
  transcribes, and one for the items that may read text only.
- The README's first use shows `read_items`, and a second animation shows the two models; the animation under the
  title names `read_items`.

## 1.0.1

- A call that times out says so, and what to do: `no answer within 30 s, the Model's timeout. A reasoning model may
  still be thinking: turn its reasoning off for reading […], or give the Model a longer timeout.` It said only
  `TimeoutError:` before. A timeout is still not `unreachable`.
- The README's new section *Reasoning models: turn reasoning off* gives the `body` that turns reasoning off on
  OpenRouter, DeepSeek's own API, Qwen served by vLLM or SGLang, and Gemini's OpenAI-compatible API. stevin-ink does
  not send one by itself.

## 1.0.0

The first release on PyPI.

- `read(model, strokes=…)` or `read(model, image=…)` reads pen strokes or a PNG or JPEG image with a vision model the
  caller supplies (`Model`: an OpenAI-compatible endpoint, a key and a model name), and returns a `Reading`: the text
  with its formulas in LaTeX, a description of any drawing, and the kind of ink.
- `items(model, reading, …)` splits a reading into a profile's typed items.
- Profiles: the mathematics profile is built in; an application adds a `Profile` of its own for another domain.
- Failures come back as values (`reading.ok`, `reading.error`), not as exceptions.
- Python 3.11 or later; it needs aiohttp and Pillow, and reads no configuration file and no environment variable.
