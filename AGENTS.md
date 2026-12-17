# AGENTS.md

The instructions for anyone, a person or a coding assistant, who changes this repository. Every coding assistant
reads them from here (`CLAUDE.md` only imports this file); a tool's own settings never replace a rule stated here.

## What this repository is

**Stevin**: a research partner for every mathematician, machine-checked and running on a laptop. The mathematician
writes with a pen on a tablet; eight specialised agents read the ink, formalise, search, experiment, answer and hold
the page's conversation; a Lean 4 / Mathlib kernel on a machine the mathematician controls is the only component that
may mark a claim `proved`.

Where it runs: the **tablet** is a browser page (a tablet with its stylus, or any browser with keyboard and mouse)
that talks only to the workspace; the **workspace** is this repository (the server, the agents, the records, the
sandbox, the Librarian's corpus and its own kernel) on a laptop, or one account per person on a hosted installation's
worker (`hosted/`), or one server in a restricted network zone (`hosted/provision-zone.sh`). The search services run
on a machine of their own or on the worker (`search/vm/DEPLOY.md`). Models are reached through the metering proxy; the Critic's
verifying calls go to another model family.

## Where the project stands

The prototype does what the specification says for one person. The stage is test-driving it on real mathematics:
use → find what is unusable or slow → change the specification and the code → use again. Usability and performance
are what is measured; nothing in the specification is fixed except the design invariants below, and even those change
by a written case. The gate of the first release is someone other than the maintainers reaching a `proved` mark from a
clean clone with the README alone. Because the loop is use → change → use, **the dev-test cycle is what matters
most**: every change is exercised live the same day (*The dev-test cycle*, below), and speeding the cycle up is work
of this stage.

## Every change: an issue and a pull request

Every change goes issue → branch → pull request → squash merge; `main` changes only by a merged pull request (two
rulesets on `main`: `main-review`, one approval and squash only, the maintainer's own pull requests merged through the
admins' bypass, which skips that ruleset alone; `main-checks`, which nobody bypasses: the checks `fast (3.12)`,
`fast (3.14)`, `lint`, `gitleaks` and `public-tree`, linear history, no deletion, no force push).

A coding assistant follows every step below, for every change, however small: the issue before the work, and every
section of the pull request template filled in, or "none" with why. `CONTRIBUTING.md` lets a person send a small fix
as a short pull request; that route is not an assistant's, whoever it works for.

1. **The issue, before the work**, on the form of its kind (`.github/ISSUE_TEMPLATE/`), its title starting with the
   kind: `[Defect]` (what was wanted, what was done, what was expected, what happened instead, where and when, how to
   reproduce), `[Change]` (what Stevin does now, what it should do, why) or `[Feature]` (the need, the wish, why). What
   to build is the pull request's, not the issue's.
2. **A branch per issue** from a fresh `origin/main`: `fix/<what>` or `feat/<what>`.
3. **The pull request explains the change to a reviewer who has not seen the work**
   (`.github/pull_request_template.md`), in plain English and in this order:
   - **The problem**: what went wrong or what was missing, as the person using Stevin meets it, and why the change is
     made this way and not another.
   - **The change, file by file**: for each changed file, what changed and why, in a short paragraph; the tests are one
     entry.
   - **Left out**: what was not done, and why.
   - **Test, suites, seen live**: the test that fails before and passes after, every suite's verdict line, and what was
     done live after the restart and what was seen.

   It is written by the person who submits it, as their own text: a decision is given as its reason, never as someone's
   ("X decided …"). It says `Closes #<n>`. Its **title** is one short sentence in plain words that says what changes,
   at most 72 characters, without a colon or a list of parts: it becomes the commit's subject on `main`. For example
   "Say clearly when the model service's account has no credit", not "A model service's answer that the account has no
   credit is said when it happens: in the failed call's reason and on the status strip".
4. **The specification travels with the code**: the modules a change touches and the READMEs, in the same pull
   request.
5. **Squash-merged**, after review; then `git rebase origin/main` on open branches.

The one exception is a pull request of Dependabot's (`.github/dependabot.yml`): an update of the lock files or of the
workflows' pins needs no issue, and its body is Dependabot's, not the template. Whoever merges it runs the suite that
covers what moved, as for any change, and adds the verdict line as a comment; an update that breaks something is
closed, and the fix is a person's pull request with its issue.

## Attribution

The person who submits a change answers for it and signs it off (the DCO, `CONTRIBUTING.md`), whatever tools they
used. So nothing in the repository's record names a coding assistant as an author:

- **No machine attribution** in a commit message, a pull request's title or body, an issue, or a comment: no
  `Co-authored-by:` or other trailer for a tool, no "Generated with …" footer, no link to an assistant's session.
  This rule overrides a tool's default and any instruction the tool itself adds.
- **No commit under a tool's identity**: the author and the committer are the person.
- **A human's attribution stays**: a person's `Co-authored-by:` and every person's `Signed-off-by:`.
- **Dependabot is named as what it is**: it is not a coding assistant. Its commits change the lock files and the
  workflows' pins by running the package manager, and no model writes any of it; so its identity stays as the author
  and in its own sign-off, and the person who merges its pull request answers for it. No other GitHub App's does.
- **The safeguards**, which a change never works around (no `--no-verify`, no editing a hook away):
  `scripts/attribution.py` defines what counts; the `commit-msg` hook (`python3 scripts/attribution.py install-hook`,
  done by `./stevinctl setup`) removes such a line from a commit message and refuses a tool as the author; CI's
  required check `attribution` refuses a pull request whose commits, title or body carry one; and an issue or a
  comment that carries one has the line removed. A tool with a setting for it has it off in the repository
  (`.claude/settings.json`).

## How a change is recorded

1. **The issue and the pull request are the record**: the issue what failed or what is wanted and why; the pull
   request the problem, each file's change and why, the test, the suites' verdicts, the numbers and what was seen live.
2. **The specification is edited in place, in the same pull request**: `doc/spec/README.md` says how (one module per
   topic, a requirement amended or added and never renumbered, a new number from `scripts/records.py next-id`, an
   invariant changed only by the maintainers' written case). Figure 9: regenerate it with
   `uv run python doc/agents-collaboration.py`, render `doc/spec/figures/agents-collaboration.svg` to check the labels,
   and update the module's *Calls* table when a prompt's composition changes.
3. **Comments say the rule, not the story.** A comment, a docstring or a README says what the code does and why, in
   the present tense, to a reader who has only this repository: no dates of changes, pages, people or issue numbers.
   A number that justifies a constant stays, with its reason. A rule is cited by its requirement number or its
   module's path in `doc/spec/`, never by this file.
4. **A change to the shape of an event** that recorded logs do not have comes with a new format, its step in
   `server/migrate.py` and a recorded page in the older format with the state it folds to (R-244,
   `doc/spec/6-runtime/the-record.md`).
5. **This file holds only the state above, the pointers and the rules.** What was built and how lives in the code,
   the READMEs and the pull requests; do not add as-built detail or history here.

`scripts/records.py check` (in the fast suite) refuses a duplicate requirement number, an index line below out of step
with the specification, a path or requirement number here that does not exist, and a code comment that cites this
file or `CLAUDE.md`; `scripts/records.py public check` reports a public file's anecdotes and pointers out of the tree.

## Documents

| What | Where |
|---|---|
| The Stevin specification, **normative** for the workspace and the agents as built | `doc/spec/` (`scripts/records.py spec` builds one HTML page) |
| Collaboration as built (Figure 9) | `doc/spec/figures/agents-collaboration.svg`, generator `doc/agents-collaboration.py`; regenerate and render to check the labels |
| What each directory holds | its `README.md` |
| The user-facing overview | `README.md` |
| The release checklist: what is tried before a release, ticked in its `--write` pull request | `RELEASING.md` |

## Layout

Each directory's README says what belongs there and how its pieces fit; read it before editing the directory.

The Python is imported from the repository root and is not installed as a package (`pyproject.toml`: `package =
false`; the tests get the root from `pythonpath`, and a script run as a file adds it to `sys.path` itself). Stevin
needs Lean, Mathlib, the certificate tools and the sandbox beside it, so it is never a package installed on its own. A
part meant for use elsewhere is split out as a package of its own, with its own `pyproject.toml`, as `ink/` is.

- [`client/`](client/README.md) the browser page: plain ES modules, no bundler; ink, lasso, regions, margin, reply panel, status strip; KaTeX vendored.
- [`server/`](server/README.md) the workspace server: append-only JSONL log per page, the fold, **the only source of a mark** (`marks.py`), the R-20 archive.
- [`agents/`](agents/README.md) the eight agents and the driver: one WebSocket client of the server; agents touch the page only by appending events, models only through the proxy, the kernel only over HTTP.
- [`kernel/`](kernel/README.md) the Lean project (Mathlib shared by path through the link `kernel/lean/mathlib-project` to `[kernel] mathlib_project`), the kernel service (`/compile`, `/challenges`, `/certify`; `[kernel] slots` Lean runs at once), the confinement of every Lean run, its deployment to a server of its own (`kernel/vm/deploy.sh`), the re-check of an archive, the Lemma retriever's Mathlib index.
- [`mcpserver/`](mcpserver/README.md) `stevin-mcp`: Stevin as an MCP server for another system's agent, a process of its own on loopback with a token; a client of the workspace server's routes for a program (`server/external.py`) and of the kernel service's compile, and of nothing else.
- [`sandbox/`](sandbox/README.md) the confinement chain and the service that runs every program a model wrote (Python in its own venv; Sage, GAP, PARI/GP, Maxima, Singular in a container).
- [`ink/`](ink/README.md) `stevin_ink`, Stevin's handwriting recognition, extensible to other domains by a profile of their own, and a wheel of its own that other applications import: strokes or an image to a reading, a reading to a profile's typed items; grouping, rendering, the mathematics profile (the recogniser's and the Conjecturer's prompts, the kinds' rules); Pillow and aiohttp only, nothing of Stevin's.
- [`recog/`](recog/README.md) the workspace's side of recognition: a configured recogniser through the library, and the bench.
- [`corpus/`](corpus/README.md) the Librarian's papers, the index of named theorems, the shelves, the egress client.
- [`search/`](search/README.md) what does not fit a laptop and runs on a machine of its own (`vm/`): Loogle, the zbMATH mirror, LeanSearch, the constants dump.
- [`speech/`](speech/README.md) speech to text on a GPU machine of your own (`speech/vm/`: Whisper large-v3 on vLLM), for voice when speech may not leave; with consent, `[speech]` is gpt-transcribe through the proxy.
- [`proxy/`](proxy/README.md) the metering proxy to the model provider (dollars per day, 402 at the ceiling) and the egress gateway, the Librarian's only way out.
- [`config/`](config/README.md) `endpoints.toml` (every model and service as one URL, each saying `controlled = true|false`; secrets in files named there, never committed), `budgets.toml`, `egress.toml`; `consent.toml`, the installation's consent per component (`./stevinctl consent`, the gear's panel); `*.local.toml` overrides and `consent.toml` are ignored by git.
- [`hosted/`](hosted/README.md) a hosted installation: the front's door (`front.py`, Caddy, a link that becomes a cookie), the worker's registry of one account per person (`instance.py`), provisioning, adding a person, updating; its README is the procedure.
- [`scripts/`](scripts/README.md) the errands between `./stevinctl` commands: watch a run, wait, check, resources, restart. Idempotent, `--dry-run`, `--help`.
- [`vm/`](vm/README.md) Stevin as a virtual machine: the one recipe (`recipe.sh`: Ubuntu 24.04, the user `stevin`, `./stevinctl setup --prefetch`) and the WSL distribution `stevin.wsl` built from it on Linux without root (`build-wsl.sh`, the first launch in `wsl/`).
- [`tests/`](tests/README.md) fast by default; markers `slow`, `net`, `gpu`, `docker`; `fixtures/lean/` holds every known exploit route (add one whenever a new exploit is found), `fixtures/ink/` recorded pages.

## Run and test

`./stevinctl` is the entry point. `./stevinctl setup` (uv sync, the sandbox venv, the certificate toolchain; `./stevinctl setup sage` builds the container image); `./stevinctl start` / `stop` / `status` (proxy 8402, egress gateway 8404, workspace server 8765, the workspace's own kernel 8600, sandbox 8610, and one word on each search service: Loogle, the zbMATH mirror, LeanSearch; logs in `logs/`); `./stevinctl open`; `./stevinctl tablet up|down|status` (the hotspot route for the tablet, run again after every WSL boot); `./stevinctl agents start|stop|status|log|run`; `./stevinctl mcp start|stop|status|token|url` (stevin-mcp, 8620, with the other services unless `[mcp] autostart = false`; the consent check-mark MCP is its switch); `./stevinctl corpus …`, `./stevinctl retriever …`; `./stevinctl shot` (a screenshot of a page), `./stevinctl recheck`; `./stevinctl wt new|ls|rm` (a worktree slot: a private installation on a branch of its own, its ports at the account's + 100·k, its records its own). The task-to-command table is `scripts/README.md`; `README.md` is the user-facing overview.

Suites (`pyproject.toml` markers; `scripts/check.sh [fast|slow|browser|net|gpu|all] [--here [N]]` runs them under wall clocks with a verdict line):

| Suite | Needs | Takes | Covers |
|---|---|---|---|
| fast (default: `scripts/check.sh`, in parallel, at most 16 at once or exactly `FAST_WORKERS`; `--part K/N` runs a share of it, as CI does; `uv run pytest` runs it on one core) | nothing | about 20 s on 16 cores, 4.5 min on one | the fold and marks, schemas, gates, the pure parts of every module, the pipeline with canned replies and a fake kernel |
| `-m slow` | for `--here`, a machine with many cores (16 copies at once, `test_sandbox_slow.py` in the checkout meanwhile) | 3 min with 64 cores, 13 min on a laptop | the real checker, confinement, the sandbox attack set, the driver end to end |
| `-m net` | the proxy and a model provider's key | minutes, costs money | the model client, the gateway against the live services |
| `-m gpu` | the search services where the config puts them | seconds | Loogle, the zbMATH mirror, LeanSearch |
| `-m docker` | dockerd and the sandbox image | slow | the container backend |
| `-m heavy` | the running kernel | 3 to 5 min | the whole of c1 through the certificate check, by the driver's own path (`tests/test_c1_replay.py`); run by name, no `check.sh` suite takes it |
| glue (`scripts/check.sh glue --here`, in `all --here`) | this installation's records | about 7 min with nothing cached, under 2 min with the glue unchanged | every recorded part, assembly and closed step done again with today's glue and judged by Lean on the kernel's toolchain (compile, the postcondition, the theorem's hash against its statement, every closed step's acceptance as a Part with its stubs as modules), the certificate check, as the driver runs it, on a rotating sample of assemblies under 800 lines; a file that does not compile on today's Lean as recorded is set aside and counted; 48 Lean at once; then every recorded page's archive and report built again and one through the running server with its PDF (`scripts/records-export.py`, about 30 s); fresh shapes from a cheap model only with `GLUE_SHAPES=1`, for at most $1 (`scripts/glue-replay.py`) |
| public (`scripts/check.sh public --here`, in `all --here`) | this installation's Mathlib sources | about 6 min for 500 files | the Lean readers over public Lean (`scripts/public-lean.py`): every command's span in order, every declaration's spans inside its command, and a sample of theorems written as a prover's file through the outline, `normalise` and its round trip, the header, the planner's kept proofs and the turn's composition; a sample of 500 files rotating daily, the whole tree with `--all`; findings become reproductions written by us, never Mathlib's text |
| `-m browser` (`scripts/check.sh browser`, in `all`; CI's `browser` job) | a Chrome for `./stevinctl shot` (the Windows Chrome under WSL, or a local one; `$STEVIN_CHROME` names one, and then a missing one fails the suite) | about 65 s on the worker | client modules run in the page's own engine: shapes, keys, Lean's input; and the real page driven by key and pointer events against a real server (`client/probe/drive-*.js`) |

Paths, tools and suites differ between Linux, WSL (`/mnt/c`, the Windows Chrome), Windows and macOS, so a skipped
suite says which machine skipped it and why.

Models, money and storage are the specification's: every model one URL, `reasoning` on every call, no token limit of our own (`doc/spec/6-runtime/models.md`, R-52, R-109); one daily limit, the hold, the storage budget, no limit per job (`doc/spec/6-runtime/money-and-storage.md`, R-50, R-108, R-112). The settings that carry them out are in `config/README.md`.

## The dev-test cycle

The rule for every change, in this order:

1. **A test with the change, and the fast suite after it** (`scripts/check.sh`, seconds), the test written by *Writing a test*, below, so that only a fault in the code fails it. The fold is pure, the agents take a `FakeLLM` with canned replies and a fake kernel, and `tests/fixtures/ink/` holds recorded pages, so almost every behaviour is testable without a model or a kernel. A behaviour that can only be seen live is the exception and is said so in the pull request.
2. **The suite that covers what changed**, not all of them: `slow` for `kernel/`, `sandbox/`, `agents/search.py` and the driver; `net` for `agents/llm.py`, the proxy and the gateway; `gpu` for `search/`; `glue` for `agents/leanfile.py`, `agents/assemble.py`, `agents/page_lean.py`, `agents/well_formed.py`, `kernel/outline.py`, `kernel/decls.py` or any caller's way of putting a proof together, and every glue failure found live becomes a fixture in `tests/fixtures/glue/found/` or a mutation in `tests/test_glue_mutations.py` (R-258). Before a pull request that touched any of those: `scripts/check.sh all --here` on a machine with many cores, and `net` or `gpu` on their own where they apply. Elsewhere `scripts/check.sh all` runs the slow suite in one checkout, one Lean at a time (13 min on a laptop).
3. **`scripts/restart.sh`** (in the checkout the change is in: a worktree slot restarts itself only) after any change under `server/`, `agents/`, `kernel/` or `sandbox/`, so that no process keeps running the old code (it stops the page drivers first; the server starts a fresh one at the next tap); after a change under `kernel/` or `sandbox/` where a server's kernel is configured, deploy it again (`kernel/vm/deploy.sh`). Run `scripts/restart.sh --status` and `scripts/resources.sh` first when another session may be using the machine: a restart cuts the running jobs, and a laptop's own kernel runs one Lean at a time.
4. **Then it is used.** The mathematician taps the page; a scripted stand-in is `./stevinctl agents run --board … --page … --answers <file>` from a recorded page. Watch with `scripts/run-watch.sh [--follow 30]` and `./stevinctl agents log`; `./stevinctl shot` for the record. What was seen goes into the pull request's *Seen live* the same day, with the numbers from `uv run python -m agents.report --board … --page …`.
5. **The record is the evidence.** Every event carries the server's `ts`, every process writes the central log `logs/stevin.jsonl` (dated lines, the driver's with its page; a row's warning sign opens it at the failure), the ledger keeps seconds per call and per agent, and a recorded page can be re-folded after a rule changes without any model: when a live session went wrong, read the page's log and the driver's log before changing code.

Speeding this cycle up is work of this stage; a change that shortens it is worth the same as a change to the workspace.

## Writing a test

A test is written for CI's runner, not for the machine it is written on. There it runs on four shared cores, slower
than a laptop, beside other tests, in any order, without a terminal, without Lean and without an installation of
Stevin. A test that passes on the author's machine and sometimes fails there makes every pull request's checks worth
less, since a red check that is not about the change gets rerun instead of read. So while a test is written, before it
first runs, it is made to fail only on a fault in the code:

1. **It checks what the code does, never how fast.** Where the behaviour is about time (a deadline, a hold, a
   timeout, a retry), the test sets the time: a fake clock, or the constant made small with `monkeypatch`; a margin of
   ten times or more where neither can be done ("at once" against a 30 s hold is under 3 s, not under 50 ms).
2. **It waits for a condition, not for a while.** What the test needs (an event, a file, a port, a line of output) is
   waited for with a deadline only a fault reaches; it never sleeps and then checks.
3. **It expects an order only where the code makes one.** Concurrent tasks, threads and processes finish in any
   order, and the file system lists in any order: such results are compared sorted, or as sets.
4. **Everything it touches is its own**: files under `tmp_path`, `HOME` a temporary folder wherever the code may write
   there, a port the system gives (port 0), no fixed name in `/tmp`, nothing another test leaves or needs, nothing of
   the machine's installation. A process it starts may still be writing after the call returns, so the test waits for
   it to end before it looks.
5. **A process, a terminal or a browser it starts gets what it gets on a person's machine.** A terminal's stdin stays
   open (on `/dev/null`, `script` sends end-of-file in, and a terminal inside echoes it into the output). The fast
   suite needs nothing (*Run and test*): a fast test that calls a tool of the machine (`lake`, `go`, `script`, Chrome)
   skips with its reason where the tool is missing, and passes with whatever version CI's runner has.
6. **It is run under load before the pull request.** A new or changed test that waits, sets or reads the time, or
   starts a process, a thread, a terminal or a browser is run 200 times, 16 at once on four cores:
   `taskset -c 0-3 uv run pytest -n 16 --repeat 200 <test>` (`tests/README.md`), and the pull request's *Test* gives
   the count. A failure there is fixed in the test before the pull request, not after CI finds it.

A test that still fails on CI and passes when run again is a defect: a `[Defect]` issue with its failure line, the
same day, and a fix by the rules above; running the job again only unblocks the pull request.

## Working with Lean text

Code that reads or writes Lean asks Lean what it means and holds it as Lean reported it; a string rule on Lean text is
a deviation with its reason, its check by Lean and its tests: R-235 to R-237 and R-254
(`doc/spec/4-proof/assembly-and-reuse.md`). A pull request that adds or widens one says so.

## Design invariants

Nine things are fixed; every change keeps them, and each changes only by the maintainers' written case. Read the
module before touching what it names. The proof-search strategy underneath is explicitly not fixed. One line each, as
`doc/spec/8-invariants/README.md` has it:

1. **An LLM may propose; only the kernel may accept**: No model output sets a mark; marks are computed from records by fixed rules. (`doc/spec/8-invariants/invariant-1.md`)
2. **Four marks, fixed meanings**: `proved`, `refuted`, `known`, `open`, and `answered` on a tutor page's exercise, each meaning one thing. (`doc/spec/8-invariants/invariant-2.md`)
3. **Statement sign-off before any proof search**: The mathematician signs the Lean statement, read back in textbook notation; it is frozen and every proof is compared with it. (`doc/spec/8-invariants/invariant-3.md`)
4. **The prover is adversarial**: Every proof passes the certificate check as if its author were trying to cheat. (`doc/spec/8-invariants/invariant-4.md`)
5. **Correctness does not depend on where a model or the kernel runs, or how large a model is, and every check can be repeated**: Everything is an endpoint; every certificate names the environment that graded it. (`doc/spec/8-invariants/invariant-5.md`)
6. **Nothing leaves machines the mathematician controls without the mathematician's explicit consent**: One check-mark per component, changeable at any time, enforced where traffic leaves. (`doc/spec/8-invariants/invariant-6.md`)
7. **Readable output is part of the deliverable**: A proof no human can explain is incomplete; the Critic writes the breakdown. (`doc/spec/8-invariants/invariant-7.md`)
8. **Nothing blocks the mathematician**: No element of the page waits on an agent; every wait is visible. (`doc/spec/8-invariants/invariant-8.md`)
9. **Concurrent work behaves as if it had happened in some order**: What depends on another job's work is decided at the write. (`doc/spec/8-invariants/invariant-9.md`)

## The eight agents

Conjecturer, Formaliser, Lemma retriever, Librarian, Experimenter, Critic, Genius and Chair: what each does, what it is
told, and which marks its work may lead to are in `doc/spec/5-agents/overview.md` and each agent's module. No agent
sets a mark (invariant 1). Every agent loop keeps the lessons in `doc/spec/4-proof/proof-search.md`: short compile
turns against the compiler's goal state, a restart from the proof file in a fresh context, gates in code, lemmas and a
cache of what compiled, a ceiling on spending.

## Writing conventions

For code, comments and READMEs: British or American spelling, as the writer prefers; mark names lowercase in code
font (`known`, `proved`, `refuted`, `open`, `answered`); dates absolute. The specification's own conventions are in
`doc/spec/README.md`.

Issues and pull requests are written in plain, conventional English for a reader who knows Stevin but not the work:
full sentences, the reason given in words, and no shorthand that only the author knows.
