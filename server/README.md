# server/

The workspace server, and the only writer of marks (invariant 1). One
aiohttp process (`uv run python -m server.app`, port 8765, `[server]` in
`config/endpoints.toml`) serves the client page, the page API and one WebSocket per open page.

- `paths.py`: every file path built from a name Stevin did not choose (a route's input, an archive's manifest, a
  record, a service's reply, a program's request) is built by `inside(base, *names)`, where it is built and never on
  a caller's check: each name one entry of its directory, the result normalised and refused (`ValueError`) unless it
  lies inside `base`. The page store, papers, reports, audio, capture, the corpus, the kernel's Lean files, the
  sandbox's input files and the MCP server's exports use it.
- `refs.py`: pure, standard library only. A row's identifier `ref`, a kind letter and a number (c3, d1, q2, e1, n1;
  x computation, f diagram, o other), one counter per kind per page over every `claim` event ever logged, so a
  number is never reused and a re-fold gives the same refs; the fold is the one authority and overwrites any `ref`
  an event carries. `m` is a research task's report (`report_rows.py`), counted over Research taps, not `claim` events. Another page's row is `p<page>/<ref>`. Also `applies_to`, the rule attaching a note (kind
  `note`, a brief to the agents) to the rows it is about: the rows it names in `about` or in its prose outside
  formulas, else the other rows of its lasso, else the whole page; the fold puts the result on the note as
  `appliesTo` and on every row it covers as `record.brief` (distinct from `record.notes`, the lanes at work).
- A `told` event is the driver's record of what one job was told and pulled: the refs
  the index listed, the definitions and notes given, every tool call, the calls and cost, the status
  and the first prompt in full. Evidence, so a cancel never withdraws it and it ends no lane's note;
  `record_of` pushes a summary (`record.told`, the last three) and the prompt is fetched by a tap.
- `store.py`: the append-only page store. Every page of a board is one JSONL file,
  `server/pages/<board>/<page>.jsonl` (gitignored; a deleted page moves to `<board>/.trash/`),
  one event per line exactly as it arrived plus the server's `seq` and `ts`. **The log is never
  rewritten**: undo is `erase`/`restore`, a move is a `move` event, forgetting is a `forget`
  tombstone, a cancelled job is a `cancel` event whose withdrawn ids `withdrawn()` computes.
  A `gap` event is the Formaliser's word that Mathlib has nothing to state a claim with
  (R-47): a record like a statement, so the tap that asked is answered and the row's small
  print says what is lacking until the next tap. `validate()` is the schema of every event (`EVENT_TYPES`, `REQUEST_VERBS`, `LANES`, `CANCELS`,
  `LEMMA_SOURCES`, …) and refuses a mark key (`MARK_KEYS`) at any depth. `fold()` turns the events
  into the page's state: strokes, recognitions, regions with their lifetime, the row `order`,
  `settings` (`lookups`, `model`, `critic_model`, `effort`, turned into each role's table by `server/config.role_config`), and every claim with its mark and `record` (`record_of`, `_reply_view`); `state()`
  is cached until the next append. `reading()` joins a recognition's writing and drawing; every
  reader of a recognition uses it.
- `figures.py`: pure, standard library only. An agent's plot or diagram made ink: `check` (the palette, finite numbers, the caps of `[figure]`), `scale` and `place` (45 % of the last `view` event's width, the empty place nearest the view's centre, at or below it first, else below the lowest ink), `cut` (strokes of at most `SEG_PX` = 10 page px, dashes 6 on 5 off, so the whole-stroke eraser takes only what it touches), `row` (the server's claim of kind `diagram`, ref f<n>, `from` the row it was drawn for). The WebSocket handler places an agent's `figure` before it is logged; the fold expands its strokes (ids `<figure id>.<i>`) and makes it a region that is done at once.
- `speech.py`: voice. `POST /api/pages/{board}/{page}/speech` takes a WAV from the page's talk button, keeps it in `server/pages/<board>/<page>.audio/<id>.wav` with a JSON of what was heard, transcribes it at `[speech]` (`transcribe`; through the proxy when `via_proxy`); the browser sends the transcript as a `say` of source `voice`, which the Chair reads as a transcript, not condensed. Nothing is logged here. `main` also serves HTTPS on `[server] tls_port` (8766) when `config/tls/server.crt` exists, for the tablet, and `GET /tablet/ca.crt` gives the local authority's public certificate (`scripts/tablet/certs.py`).
- The `forecast` event (`agents/forecast_live.py`): folded onto its answer by `replyId` in `store._reply_view` (`forecast`, the last one, with every verdict kept; each step's `costly`); no node, no mark; one line per forecast in the Chair's timeline.
- `timeline.py`: the page's history for the Chair, pure: one line per event that says something (`lines_of`), rows by identifier, forgotten rows marked, jobs reduced to their outcome and cost; over `CAP_CHARS` (40 000) the oldest part folded per row. The `say` and `chair` events (the conversation, R-102) are folded into `state.thread`; only the browser may send a `say` and only the agents' socket a `chair`, and a `say` starts the page's driver as a tap does.
- `catalogue.py`: a model service's `/models` list as rows (id, name, context, prices per million tokens, reasoning, images, maker, upstream), for the gear's dialog through the proxy and for setup's picker, and `fetch`, the picker's GET of a service's list before the proxy runs: OpenRouter's without the key (public), OpenAI's and Anthropic's with it in the header each reads; and the prices those two lists lack, from each service's own Markdown price page (`PRICE_PAGES`, `page_prices`: the section's tables read by their columns' names, the first tier of a tiered price). `check_speech`: whether a service transcribes and under which spelling of the speech model, by a second of silence sent to its `/audio/transcriptions` under each spelling in turn (its model list cannot say: OpenRouter's names no transcription model); Anthropic is not asked.
- `model_picker.py`: the installation's three models chosen in the terminal (`./stevinctl models`, `./stevinctl setup`): the list's request and what it sends shown and asked first (R-96); per model a full-screen list (stdlib `curses`) filtered as one types, sorted by name, price or context (Tab), paged, the configured model marked, Enter chooses and Esc goes back to the previous model; line by line where curses cannot draw (`<` goes back). The three are then shown with their prices and confirmed; a no chooses again. For a model service whose replies report no cost, the chosen models' prices come from its price page (`catalogue.PRICE_PAGES`, read by the columns' names) or are asked, and are written as `[upstream.<name>.prices]` for the metering proxy. `Picker` holds the state apart from the terminal. Writes `config/endpoints.local.toml` through `install.set_keys`, which keeps every other key, comment and table, and heads the gear's shortlist; nothing when all three are kept. After the list, the speech check (`install.speech_step`: the spelling written as `[speech] model`, or `[speech] unavailable` with why, which turns the talk buttons off); `--no-speech` when setup has just made it.
- `update.py`: `./stevinctl update [--check] [--to TAG] [--yes]`, an installation moved to the newest release after its own (tags `YYYY.MM`, `YYYY.MM-rcN` fetched from `origin`; a candidate offered only to an installation on one): forward only, to a release whose history holds the checkout's commit, never over changes to tracked files or a checkout with commits no release has; a clone of `main` with nothing of its own goes to the next release that holds its commit, and is told so until it is out. A clone of the branch `release` (the README's install) is fast-forwarded along it, any other checked out at the release, detached. `adopt` (also `--adopt`, which setup runs where there is no `.git`): a release downloaded as a zip or tar.gz made a checkout of the release its version names, the files untouched, judged by the folder's own `.git` and never a repository around it; when its files are not the release's, the folder is left as it was. The plan said (the commits, the release's page, whether Lean and Mathlib change), asked, then Stevin stopped (its user unit where it has one), the release checked out detached, `./stevinctl setup --no-start` of that release, and Stevin started again as it ran before. Standard library only, run with the computer's python3. `tests/test_update.py`.
- `releases.py` (R-268): the check for updates, under its consent: once a day (an hour after a failure) the server asks the egress gateway's `releases` service for Stevin's releases on GitHub, kept in `.run/release-check.json`; `newest` picks the release after the installation's version by `update.py`'s rule; `GET /api/release` is the page's notice (the release, its notes, the folder to type `./stevinctl update` in, whether under WSL), `POST` with its tag dismisses it for every device (`.run/release-seen`). Not on a hosted account (`[instance] public_origin`). The page's side is `client/update.js`. `tests/test_releases.py`.
- `typeset.py`: the typeset object (R-99). `invalid` and `mask_invalid` check a `typeset` and a `mask` event; `materialise` adds the box the outline fills (the outline is logged as the page sent it, never laid out again); `stroke_of` is the object as one stroke of the fold (its box's corners as points, `typeset`, `source`, `outline`, `masks`), `shifted` moves it with its masks. The fold keeps a `mask` on its object, relative to it, so that a move takes it along; an `erase` or `restore` of a mask's id takes it off or puts it back where the object now lies. `contours` and `polygons` flatten the outline, and `render_strokes` hands it to `stevin_ink.render` as `fill` and `clear` (the recogniser's image, the archive's `ink.png`, the bench); the report's figure fills the same polygons (`report_figures.strokes_pdf`). `invalid` also refuses an outline that draws outside its box (an em of slack) or with a number out of range, and one with more path data than its source can need (`OUTLINE_PER_CHAR`, `OUTLINE_MAX`); `materialise` keeps only the outline's own keys, and the ack does not send the outline back. A renderer skips an object it cannot draw (`drawable`) rather than fail the page. `intact` is what a lasso reads exactly (`typed.lasso_reading`): no mask that takes any of the outline (`mask_meets`) and no other ink on its box.
- `typed.py`: typed text as ink in single-stroke glyphs, as older pages hold it and as a `text` event is laid out and logged (the text tool's own commit is a typeset object, `typeset.py`). `materialise` lays out a client's `text` event (source, tap point, size, colour) in stevindraw's Hershey glyphs (`sandbox/stevindraw/stevindraw_font.typeset`, loaded by path: standard library only) and adds strokes, box, weight and font; `stroke_events` unpacks them for the fold (ids `<text id>.<i>`, each with `typed`, glyph `g`, `line`, `span`); `invalid` checks the event. The WebSocket handler lays out every `text` before it is logged, refuses one from the agents' socket, and returns the laid-out event in the ack; the fold lists the sources whose ink stands as `texts` (and so `page.json` in the archive), each with `status`: its `current` source (characters erased to their last stroke taken out), whether it is `intact` (no glyph partly erased, every line moved by one offset) and its offset `dx`, `dy`. `lasso_reading` is the rule of R-101: a lasso of intact typed texts held whole is read with no model (`recognise_selection` writes a `recognition` of model `typed` at once), any other carries the intact ones as `known`. `ensure_driver` keeps `Pages.starting`, so that a lasso and its instant reading start one driver, not two.
- `marks.py`: pure, standard library only. The four marks computed from a claim's records by
  fixed rules (`mark_of`, `_rules`), run inside the fold; the verbs a row offers (`FORMAL_VERBS`,
  `GENIUS_VERBS`, `EXPERIMENTER_VERBS`, `LIBRARIAN_VERBS`; `formalisable`, `worked`); the small
  print of an `open` row and the provenance of a Genius reply (`provenance`, `pointer_print`,
  `literature_print`); the progress note per lane (`active_notes`, `LANE_ENDS`), the lane of a verb (`lane_of`) and the row's warning sign (`fault_of`: a lane whose last note ended on an `error` and was not tapped since; `record.fault`, not a mark; a region's `error`, `errorBy` recogniser (the reading, which is the Conjecturer's) or conjecturer, and `errorTs`); and the rules
  behind the rows the server writes for a literature find (`literature_key`,
  `literature_row_due`) and the step citations joined to an adopted claim (`step_citations`).
- `app.py`: routes and the WebSocket. `GET /` is the welcome page (`client/welcome.html`: the boards, the
  operator's notice where `[instance] notice` names one, and the link to the About page) unless the address
  names a board; `GET /about` is the About page (`about.py`: the commit and `ACKNOWLEDGEMENTS.md`, rendered with raw HTML
  off); `GET /api/boards` lists the boards
  newest first (a directory with at least one page log), `POST /api/boards/{board}/archive` moves a board whole to `<pages>/.archive/<board>@<stamp>` (its pages closed, its drivers stopped; kept for analysis, out of the list) and `POST /api/archive/{id}/restore` brings it back unless the name is taken, `GET /api/boards?archived=1` lists them; `GET /api/me` says who works here (`[instance] author`, for the
  events the page writes); every request passes `origin.py` first (R-226): `Host` names this server (an IP address,
  `localhost`, the front's name from `[instance] public_origin`, or one of `[server] names`) and `Origin`, when sent, is
  the origin of `Host`, else 403; the agents' socket and the drivers' routes take only a loopback peer with the drivers'
  token (`.run/agents.token`, written by `bearer.py` at the server's start, sent by `agents/bus.py`); `[server] host` may be a list. `GET /api/pages/{board}/{page}` (folded state),
  `GET/POST /api/boards/{board}[/pages]`, `DELETE /api/pages/…` (tells every socket `closed`),
  `GET …/archive` and `…/export` (R-20), `GET …/events/{id}` (a program and its output, kept out
  of the margin push), `GET /api/status` and `/api/budget` (the strip; with `?board=&page=` the models are that page's, and `choice` is what the gear offers), `GET /api/models/catalogue` (OpenRouter's models through the metering proxy, kept an hour) and `PUT /api/models/quick` (the gear's three, into `config/models.local.toml`), `GET /api/corpus`,
  the page's papers (`/api/pages/{b}/{p}/papers`: POST a file or {arxiv|url},
  GET the list, `…/search`, `…/{id}/file|at|results|cites|retry` (`results`: every result of the outline with its statement in full, for `client/results.html`), and `PUT …/{id}/pages` from the page's driver only;
  `server/papers.py`), `PUT /api/consent/domains`, `PUT /api/consent/mcp` (the gear's MCP section: a board, All boards, New boards; R-264), `GET /api/mcp` and `GET /api/mcp/token` (whether `stevin-mcp` runs, its address, and its token for the computer's own browser alone; R-263), `/probe/` (the pointer probe). `WS /ws?board=&page=`: the
  client sends, the server validates, appends, acks with `seq` and broadcasts. After any
  claim-side event the server pushes the fold to every socket (`push_margin`; the client never
  computes a mark). The server itself: reads a lasso in the background (`recognise_selection`,
  `start_recognition`, `resume_recognitions`); freezes a signed statement as a kernel challenge
  and appends `search ready` (`on_signature`, R-10, R-14); writes the row an `adopt` tap makes, of the step's
  or idea's own kind with that kind's verbs (`adopted_claim`) and the rows a verified literature find makes (`literature_rows`); and starts
  a page's driver at the first lasso or tap and again after it retired (`ensure_driver`,
  `spawn_driver`, `[agents] autostart`); a driver that ends other than on purpose has every note it left in force and every region it was reading closed on an error (`watch_driver`, `driver_fell`). `GET /api/log?board=&page=&at=|before=|after=` is the page's part of the central log, for the view a row's warning sign opens.
- `external.py` (R-259 to R-261, `doc/spec/6-runtime/programs.md`): a program as a client, the fourth class of writer
  beside the page, the drivers and the server. Its routes are under `/api/external/` and take a loopback peer with the
  token of its class (`.run/external.token`, written at the server's start) and the program's name in `X-Stevin-Client`,
  never one of `schema.RESERVED_AUTHORS` (the agents', the server's) nor `[instance] author`; each asks consent to MCP
  first (R-264, `consent.access`): off, every route refuses; a board not open is answered as one that is not there:
  `status`, the boards and a board's pages, a new page, a page's rows as records (`record`: the identifier
  `stevin:<board>/<page>/<ref>`, the marks the fold computed, the point of the record read at), one row in full (`full`),
  a typed row (the Chair's ask's path: `chair_ask`, `typed.materialise`, `asked_row`; `row_names` checks a definition's
  `defines`, an assumption's `fixes` and a note's `about`, rows of the page), a request for a verb (the job is
  the `request` event), a job's Stop, an adoption, the changes since a seq with a wait of ten seconds at most, and the
  claims as Markdown, the archive and the quick report. It writes only `text`, `request` and `adopt`, each with
  `via: "external"` and `client`, which `store.validate` requires and the WebSocket handler refuses from a socket; it
  moves no checkpoint of the hold, and nothing is awaited between its read of the page and its write. A board or page name starts with a letter or a digit, and a page that does not exist
  is 404, never made. `GET /api/external/mathlib?q=&mode=name|words|pattern|meaning&k=` searches the pinned Mathlib as the
  agents' `lean.find` does (the index, Loogle, LeanSearch), every hit one the index holds. `tests/test_external.py`. A proof offered from outside (R-262): `POST …/rows/{row}/proofs {lean}`
  writes the program's `offer` (the text's hash and length) with a note of the formal lane and answers with the job;
  refused while the formal lane is at work on the row or the storage hold is on. `certify_offer` runs in the background,
  asks the kernel through `agents/kernel_client.KernelClient.certify` against the signed statement's frozen challenge,
  and the server writes the `certificate` (author `kernel`, `offered`, `offerId`, `client`, the text as `solution`, no
  `axioms`: the check lists none) from the kernel's answer; an accepted one starts the page's driver, whose Critic writes
  the breakdown (`agents/driver.offered_unexplained`). The program's Stop, the page's Stop or halt, and the server's end
  stop it and say so. A program's view of a certificate and of the status leaves out the machine that checked
  (`program_env`).
  `tests/test_offered_proof.py`, and the exploit routes through the door to a real kernel in
  `tests/test_offered_proof_slow.py`.
- `bearer.py`: the kernel's and the sandbox's own token where `[kernel]` or `[sandbox] token_file` names a file
  (`./stevinctl start` writes it): the services refuse everything but `GET /info` without it, and fail closed when the file is
  missing; `headers` is what their clients send. For a machine with one installation per account.
- `stevinlog.py`: the central log, `logs/stevin.jsonl` (`STEVIN_LOG` overrides; the tests point it at a temporary file): `write` (one dated line, its process, a driver's page; tokens and keys removed; open, append, close, so every process shares the file; rotated at 32 MB), `install` (a service's `logging`, not its access log), `around` (the page's lines and those of every page's services, at a moment or by offset, for `GET /api/log`). The drivers, this server and the workspace's own kernel and sandbox services write it.
- `filelock.py`: `held(path)`, the exclusive lock on a lock file that makes a read-change-write one step across processes (the central log's rotation and line, `consent.save`, the providers' learned files): `flock` where the system has `fcntl`, `msvcrt.locking` of the first byte on Windows, which has not. Standard library only. The kernel's pool of Lean runs keeps its own `flock` (Linux only).
- `archive.py`: the R-20 zip: record, fold, `claims.md`, `ink.png`, the signed statements and
  accepted proofs as byte-exact Lean files, comparator configs, a manifest with hashes.
  `./stevinctl recheck <zip>` re-runs the certificate check on it (`kernel/recheck.py`). `archive_files` gives its members,
  which the report's bundle reuses.
- `prose.py` (R-43, R-287): agent prose as tokens, pure. Markdown with LaTeX between dollars, read by markdown-it-py (with `bare_link`, which makes a bare http or https address a link, as the browser does)
  under an explicit list of rules, the formulas claimed by a parser rule (`math_at`) before Markdown reads them:
  `block_tokens` for free prose, `inline_tokens` for one field of a record, `plain_spans` for the formulas of a text
  that is not Markdown. The browser reads the same grammar (`client/prose.js`); `compact` gives the form of
  `tests/fixtures/prose/tokens.json`, the token streams both must produce.
- `report_tex.py`, `report_build.py`, `report_figures.py` (artifact mode, R-137, R-138,
  `doc/spec/5-agents/report.md`): the page as a technical report. `report_tex` is pure. It turns the fold into LaTeX with
  sections around macros (`\result{c3}`, `\row`, `\rowtext`, `\answer`, `\experiment`, `\fig`, `\research`, `\cite`) that code
  expands. Once a row stands in a section of the margin, the sections are the margin's (`margin_sections`, read from the
  fold, in the margin's order), then `other` with the rows no section holds, the table and how the page was worked; a
  research report row is set out with its headings as subsections and its sources in the bibliography (`research_tex`);
  a page with every row unplaced keeps the fixed `SECTIONS`. `check_prose` refuses what else it can name that would say more than the record (an unknown row or key, a
  theorem-like environment written by hand, a mark word alone in a styling command, the commands of `FORBIDDEN`, a row
  set out in a section the margin does not put it in).
  `default_prose` is the prose without a model. The page's own text becomes LaTeX by walking `prose.py`'s tokens: `tex_text` (one field an agent wrote, inline
  Markdown), `tex_prose` (a signed statement's read-back, the Critic's breakdown and the turns of the Chair, block
  Markdown: itemize, enumerate, quote, a listing, a bold line for a heading) and `tex_plain` (what is not Markdown: the
  mathematician's words, a passage, a note code wrote). Whatever the text, all three give balanced braces, environments
  closed in order, no command of `FORBIDDEN` as a control word or as an environment's name (the list names the commands
  that link to an address or include a picture, among others; a command of TeX that is not on it is not refused), no
  command with `color` in its name, and a mark word alone in bold, emphasis, typewriter or an underline set plain. A
  formula passes `math_ok` or is set as text: its environments are from a fixed list of mathematics environments, it
  sets no colour, and a mark word alone in one of its styling commands is set plain. A mark word spelt in several
  elements or commands, or set in bold by a font switch of a formula, is not searched for.
  `report_build` assembles the bundle: `report/` sources with `build.sh`, `experiments/` (every program on the
  record, byte-exact, with `run.py`), the archive's `lean/` and record, a README, and a manifest `./stevinctl recheck` reads.
  `compile_pdf` runs pdflatex and bibtex as one sandbox run. `report_figures` writes a diagram row's ink as a vector PDF.
  `camera_ready` runs each plot's program again in the sandbox for a PDF with real text, kept when its ink matches the
  record (`same_ink`); `report_figures.timeline_pdf` draws the page's history. Served at `GET …/report.zip`, the quick
  report (prose by code); `./stevinctl artifact --board B --page P` saves one; `./stevinctl setup tex` checks TeX Live.
- `sections.py` (R-279 to R-281): the margin's sections. A `section` event (the Chair's, through `page.section`) is a
  title and a body of parts, each the Chair's text or a row by id, set in by the page with its own statement and mark;
  `replaces` writes one again under the same identifier (s1, s2, …). `fold` gives the standing sections
  (`state.sections`), each row's forgotten rows taken out and named; a `forget` or `unforget` naming `sectionId` removes
  or brings one back. `write_refusal` decides at the write (invariant 9): a row stands in one section, a note, a syllabus
  or an exercise in none, a return refused when a row of it was placed since, none on a tutor page. A section written
  from editing notes (`notes`, R-282) stands while they do; one with `refused` flags its note, once. `settle` writes a
  section from notes that take the place of fallen ones (the note's typed text edited, or its ink read again; `_ink`
  follows a text's `replaces`) as `replaces` of the fallen section, so it keeps its identifier, and the older stands
  again when an undo brings its notes back; `retyped_note` tells the server (`app.reread_text`) to lasso an edited
  editing note's new text at once. `fold_all` gives
  each editing note's state, which the fold puts on the note (`editing`: its section, not applied and why, its rows
  in a section written since, or being written) with its small print; where two sections stand on a row after an
  undo, the later written keeps it.
- `report_rows.py` (R-288): a research task's report as a row of its own, kind `report`, made by the fold from the
  Research tap and its `literature` event of kind `research`, with no event of its own: `m<n>` per Research tap in log
  order, titled by the report's bottom line (`agents/research_report.bottom_line`), at work while its task runs, gone
  when the task was stopped before its report; no mark. The row it was asked on carries `reportRow` on that literature.
  A `forget` naming the tap forgets a report whose task has ended (`forgotten_reports`): the row leaves the fold and
  the row it was asked on leaves that literature out of its record; an `unforget` brings both back. The identifiers
  are `refs.report_refs_of`.
- `reports.py` (R-139 to R-141): the written report's `report` events (requested, stop, go by the
  mathematician or the Chair's tap; running with its stage, asking with the Chair's questions, done, failed, stopped by
  the driver), their fold (`state.reports`) and where a finished one is kept, `<board>/<page>.reports/<id>/`. Routes:
  `POST …/reports {action: write|stop|go}`, `GET …/reports`; from the driver only, `POST …/reports/{id}/try` (the gates
  and a compile of a draft) and `PUT …/reports/{id}` (the final build, kept); `GET …/reports/{id}/bundle.zip|report.pdf`.

Tests: `tests/test_store.py`, `test_marks.py`, `test_ws.py`, `test_cancel.py`, `test_archive.py`, `test_prose.py`, `test_report_tex.py`, `test_report_margin.py`, `test_report_writer.py` (`test_report_compile_slow.py`, `-m slow`), `test_typed.py`, `test_typeset.py`
(fast, no model and no kernel: the fold is pure, so most behaviour is tested by folding events).
- `defs.py` (R-155): the page's definitions, pure: `table` (every definition row with Lean, signed and latest, or read by the Critic on a tutor page), gates 1 and 3 (`sign_refusal`), reach over `uses`.
- `history.py` (R-156 to R-159): commits, tags, branches and resets in the page's own log, pure: `visible` (a branch's events, its parent's up to the fork, without what a reset discarded; an event without `branch` takes the branch of what it refers to), `fold` (the history the page shows), `dropped_by_reset`. `PageStore.state(branch)` and `state_at(commit)`; the socket takes `?branch=`; each branch has its pushes and its driver.
- `review.py` (R-160 to R-162): a change of signed meaning, pure: `clashes` (by the kernel's hashes), the pending fold with its `reach`, `held` (Prove, Formalise, Re-formalize and signatures held), `forget_refusal`, `accept_events` (retire, carry a signature only on the kernel's word, commit). `app.after_append` writes the commit at the first clash and Accept's events.
- `fix.py` (R-265): a tutor page's Fix, pure: its problems (rows with the warning sign, derived results outdated, names with two definitions), the fold (`active`, `rounds`, `last`, `modelsChanged`), the refusal of the tap, the forgets a round's reply makes (written by `app.fix_forgets` at once) and the summary.
- `copy.py` (R-163): rows copied across pages and branches, pure: what they reach, the target's own definitions reused, a clash refused with the diff or renamed, marks travelling with an unchanged file. `POST /api/pages/{b}/{p}/copy`.
- `providers.py` (R-246, `doc/spec/6-runtime/models.md`): the providers a model's calls leave out, per kind of call (`text`, `image`), each with its reason and counts. `load` reads the tracked `config/providers.json` with this installation's `config/providers.scan.local.json` over it, model by model, again whenever a file changes; `ignored(model, kind)` is what `agents/llm.py` puts into `provider.ignore` at every call; `write_scan` is the provider scan's (`agents/provider_scan.py`). `tests/test_provider_scan.py`. Trust (R-250, `doc/spec/6-runtime/providers.md`): `trust`, `ranked`, `preferred` and `best_ranked`, from a provider's measured samples and what its live calls added or took (`adjust`, `observed` by task bucket in `config/providers.stats.local.json`). The trial's verdicts (R-249): `convict` (left out until a probe is passed; the call kept in `config/providers.prompts.local.json`) and `released`. Probes (R-251): `probe_due` (one an hour over all processes), `probed`. What the installation learns of passing failures (R-247): `failed` and `served`, called by `agents/llm.py` for every call a provider failed or answered, exclude a provider for a kind of call it failed twice in a week with no answer between, for two weeks, only while another provider is known to serve that kind; `restore` puts one back; `config/providers.local.json` under a file lock, each change a line of `logs/providers.jsonl`. `tests/test_providers_learned.py`.
