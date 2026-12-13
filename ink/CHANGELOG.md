# stevin-ink: changes

Versions are `MAJOR.MINOR.PATCH`, by [semantic versioning](https://semver.org/): a change that breaks code written for
the version before raises MAJOR, and its entry says so first and what to change; a new feature that breaks nothing
raises MINOR; a fix raises PATCH. They are independent of Stevin's own release names. Releases are made from Stevin's
repository by a tag `ink-vMAJOR.MINOR.PATCH` (its `RELEASING.md`).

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
