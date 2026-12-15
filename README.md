# Images for pull requests to other projects

This branch holds no code and shares no history with `main`. It keeps screenshots that pull requests to other
projects link to, at a commit, so that the link keeps showing what was reviewed. Do not delete the branch or rewrite
it: a removed commit breaks those links. Add a new commit instead.

## `sciencediscovery/d1/`

For the pull request that adds Stevin as a built-in source to
[ScienceDiscovery](https://github.com/openJiuwen-ai/sciencediscovery). Taken on Linux with Chrome at 1600×1000.

| File | What it shows |
| --- | --- |
| `1-stevin-page-ink-and-margin.webp` | A Stevin page: a question and an idea written by hand, and the margin with the claims, the signed statements and their state. The page is the test fixture `tests/fixtures/ink/problem1-16.jsonl.gz`. |
| `2a-stevin-gear-mcp.webp` | Stevin's settings (the gear, Services tab): MCP on, one board open to programs, and the server's address and token to copy. |
| `2b-sd-mcp-servers-en.webp`, `-zh.webp` | ScienceDiscovery's Settings, MCP servers: Stevin built in, connected, switched on for sessions. |
| `3a-sd-permission-en.webp`, `-zh.webp` | A session asks before it calls a Stevin tool. |
| `3b-sd-answer-en.webp`, `-zh.webp` | A question about a claim on that page, answered from Stevin's records: the claim, its signed statement and the kernel's certificate. |

## `sciencediscovery/d3/`

For the pull request that adds reading handwriting and sketches to ScienceDiscovery's composer, with Stevin's
`stevin-ink` library. Taken on Linux with Chrome at 1600×1000, device scale 1; each frame in English (`-en`) and
Chinese (`-zh`). The handwriting is the test fixture `tests/fixtures/ink/handwriting-sum-free-16.json`, written on a
tablet; the drawing is a wheel drawn on a Stevin page. The readings are real, by DeepSeek's `deepseek-flash`, with
`stevin-ink` 1.2.0, which reads the picture and writes its items in one call, in the interface's language: a
drawing is described in it, and writing is transcribed as written.

| File | What it shows |
| --- | --- |
| `1a-composer-before-*.webp` | The composer on ScienceDiscovery's `main`. |
| `1b-composer-after-*.webp` | The same composer with the change: the pen button. |
| `2a-sketch-drawn-*.webp` | The pad with one handwritten line from the fixture, replayed stroke by stroke. |
| `2b-sketch-read-*.webp` | What was read, as text with LaTeX, to check before inserting. |
| `2c-sketch-inserted-*.webp` | The composer afterwards: the text, and the drawing attached. |
| `3a-file-card-*.webp` | An attached image with its Read action: the wheel's strokes drawn on white (a circle on a line, a point $P$ on top, its radius $r$, a curved arrow for the turning). |
| `3b-file-read-*.webp` | What was read from it: a drawing, described with its labels, in English or in Chinese. |
