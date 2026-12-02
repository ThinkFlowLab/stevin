# recog/

The workspace's side of handwriting and diagram recognition. Recognition itself (grouping strokes, rendering them, the
prompts, the call, splitting a reply, and the Conjecturer's step from a reading to rows) is the library `stevin_ink`
in `ink/` (its README), which other applications import too; what is here is what only this installation has: its
configuration and its bench. The recognised text is the record and is shown back in the margin's rows; ink is never
replaced (R-2).

One recogniser, one prompt, for every lasso. The grouping still says what the ink looks like — expression, group or diagram — and that kind stays on the record, but it picks no model: a lasso around a sentence, a formula and a sketch together cannot be called one of the three, and a split by kind is slower and loses the writing beside a drawing where one prompt returns both. There is no single-expression reader: such a reader (Uni-MuMER) cannot read the prose a mathematician writes beside the formula ("P i c k", `\iint_{hallo}`).

In the library (`ink/src/stevin_ink/`):

- `group.py`: strokes into rows by vertical overlap of their boxes; rejoins strokes the client split at 4000 points; `classify` names the kind: one row is an `expression`, several are a `group`, a sketch is a `diagram`; a caller's override wins. The kind labels the ink on the record and tells the Conjecturer what it is looking at; it chooses no model.
- `render.py`: Pillow render of the selected strokes, cropped and scaled so a row is about 48 px, pressure-width segments with the constants of `client/ink.js`; returns PNG bytes and the page-to-pixel transform.
- `prompts.py`: Uni-MuMER's own prompt for expressions; a transcription prompt that forbids correction; a description prompt that forbids interpretation; and `unified`, one prompt for any selection, which transcribes the writing and describes any drawing on its own `Diagram:` line; `split`, a reply into `text` (the writing) and `description` (the drawing).
- `mathematics.py`: the mathematics profile: the Conjecturer's prompt, its user messages, the rules that settle a row's kind, and the parsing of its reply.

Here:

- `client.py`: a `[recogniser]` or `[bench.*]` section of `config/endpoints.toml` as the library's `Model` (the URL, the model, a bearer-token file, `timeout_s`, and a `reasoning` field sent verbatim), and `recognise(kind, png, cfg)`, which reads a rendered selection and returns a dict; errors come back as values, never exceptions, and a refused connection or HTTP 502/503/504 is marked `unreachable`.
- `bench.py`: the same ink through several routes, timed (`./stevinctl bench recog --board B --page P --route current --route deepseek-flash --repeat 3`). It re-renders the selections the page's record already holds, appends nothing, and writes the numbers to a JSON file (`--out`, by default a timestamped one). Routes come from `[bench.*]` in `config/endpoints.toml`; `--union` benches several selections as one, the mixed lasso the three-way split cannot represent.

The server route `POST /api/pages/{board}/{page}/recognise` (in `server/app.py`) groups, renders, calls the recogniser with the configured prompt, appends a `recognition` event (with `kind`, `prompt`, `text`, `description`, the model's `seconds` and `queue_ms`/`group_ms`/`render_ms`) to the page log and broadcasts it. The endpoint, model and prompt are in `config/endpoints.toml` `[recogniser]` (R-27); changing `prompt` to `group` or `diagram` puts the old per-kind behaviour back for one run. Whatever shows or forwards a recognition uses `server.store.reading`, which joins the writing and the drawing: no reader may take one half.

The workspace runs no separate recogniser: the Conjecturer reads the lasso's image (R-29) through the library's `items` with the mathematics profile, its calls going through the agents' model client (`agents/conjecturer.Caller`: the metering proxy, the ledger, consent), and the bench names its routes in `config/endpoints.toml [bench.*]`. Uni-MuMER's prompt stays in the library's `prompts.py` for the bench.

Tests: `tests/test_recog.py` (pure), `tests/test_ws.py` (the route with a fake recogniser), `tests/test_ink.py` (the library alone, against a fake endpoint).
