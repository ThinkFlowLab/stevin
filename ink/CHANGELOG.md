# stevin-ink: changes

Versions are calendar names, `YYYY.MM.N`: the year and month of the release and a number counted from 0 within that
month. A version that would break code written for the one before it says so at the top of its entry, and what to
change. Releases are made from Stevin's repository by a tag `ink-vYYYY.MM.N` (its `RELEASING.md`).

## 2026.12.0

The first release on PyPI.

- `read(model, strokes=…)` or `read(model, image=…)` reads pen strokes or a PNG or JPEG image with a vision model the
  caller supplies (`Model`: an OpenAI-compatible endpoint, a key and a model name), and returns a `Reading`: the text
  with its formulas in LaTeX, a description of any drawing, and the kind of ink.
- `items(model, reading, …)` splits a reading into a profile's typed items.
- Profiles: the mathematics profile is built in; an application adds a `Profile` of its own for another domain.
- Failures come back as values (`reading.ok`, `reading.error`), not as exceptions.
- Python 3.11 or later; it needs aiohttp and Pillow, and reads no configuration file and no environment variable.
