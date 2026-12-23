# scripts/

The errands that were typed by hand often enough to be worth writing down: watching a
live session, waiting for a background suite, running the suites under their wall
clocks, asking what the machine has left, and bringing the services back after a code
change.

**`./stevinctl` stays the entry point.** Nothing here replaces one of its commands, and where
`./stevinctl` already owns a task the table below points at it rather than at a second way of
doing the same thing. These scripts are for what sat *between* `./stevinctl` commands.

Every script here:

- starts with `set -euo pipefail` and sources `lib.sh`;
- is **idempotent** — running it twice changes nothing the first run did not already
  change (only `restart.sh`, `tablet.sh up|down`, `wt.sh new|rm|refresh`, `release.sh --write|--publish`, `fresh-install.sh`, which writes only under its `--dir`, and `check.sh --here`, which writes the
  copies under `~/stevin-box`, or `~/stevin-box-<offset>` in a worktree slot, change anything at all; the rest only read);
- takes **`--dry-run`**, which prints the commands it would run and runs none of them;
- takes `--help`;
- matches processes through `stevin_pids` in `lib.sh`, never a bare `pgrep -f` (see
  *Matching processes* below), and sees only its own installation's: a process of another account, or of another
  installation of this account (`~/stevin`, `~/stevin-wt/wt<k>` and their slow-suite copies), is left out;
- holds no Python of its own: no `python3 -c "…"` string and no `python3 - <<EOF` block, since only Python in `.py`
  files is read by CodeQL, ruff and the tests. It calls a module's command instead: `python3 -m server.config get
  server.port` for a value of the configuration, `python3 -m server.bearer ensure FILE` for a token, or a file of
  its own under `scripts/`. Two things are allowed: a check that a module imports (`python3 -c "import numpy"`), and
  a `.py` file handed to Python on its standard input (`python3 - < file.py`), for an account that cannot read the
  file's directory (`hosted/zone-check.sh`).
  `tests/test_shell_scripts.py` holds every shell script in the repository to this, `stevinctl` and `hosted/` included.

## Task → script

| Task | Command |
|---|---|
| A release (`YYYY.MM-rcN`): what it would carry; `--write` the index files' sha256, the version and the tag in the README's Windows install, by pull request; `--publish` the tag and the GitHub release with the files (and the Windows install's, when `vm/build-wsl.sh` built this commit), when the maintainer says so, after `RELEASING.md`'s checklist | `scripts/release.sh <tag> [--write\|--publish]` |
| A basic install from a clean clone, as a stranger gets it, under a HOME of its own, with a certificate checked at the end | `scripts/fresh-install.sh [--branch B] [--keep]` (everything under `~/stevin-fresh`, ports + 1300) |
| The same as a virtual machine's image gets it: the downloads and builds first, then the setup with the key over them, each timed | `scripts/fresh-install.sh --prefetch [--dir D]` |
| A private installation for a branch, beside the account's main one | `./stevinctl wt new <branch> [--boards A,B]` (`scripts/wt.sh`; slot k is `~/stevin-wt/wt<k>`, ports + 100·k) |
| Which slots there are, on which branches, up or down | `./stevinctl wt ls` |
| Free a slot after its pull request is merged (pages archived to `~/stevin-wt/.archive/`) | `./stevinctl wt rm <k>` |
| A slot's config again after `hosted/update.sh` changed the account's | `./stevinctl wt refresh <k>` |
| A slot from the tablet: its address on the front, and the line that adds it there | `./stevinctl wt link <k>` |
| The front's Caddy here, for `tests/test_front_switch.py` (the pinned release, sha512 checked) | `scripts/caddy-local.sh` |
| What is this run doing right now? (driver, its log, the page's marks, the kernel, what went outside) | `scripts/run-watch.sh [--board B --page P]` |
| Watch that same page until I stop it | `scripts/run-watch.sh --follow 30` |
| One claim in full: its statement, search, notes and open requests | `scripts/run-watch.sh --claim abc-sum-ge-3-s4` |
| Wait for the slow suite / a driver / a compile to finish, then show the tail | `scripts/await.sh slow --tail logs/server.log` |
| Wait for anything else | `scripts/await.sh '<pgrep -f regex>'` |
| Every error in this installation today, from every process, dated (the central log a row's warning sign opens) | `grep '"level": "error"' logs/stevin.jsonl \| tail` |
| The fast suite under a wall clock, with a verdict line, in parallel (at most 16 at once, or exactly `FAST_WORKERS`; `--part K/N` the K-th of every N tests, as CI splits it) | `scripts/check.sh` |
| Fast, browser, then slow, the sequence before a commit, on a machine with the cores (a hosted installation's worker: 16 copies, ~3 min on 64 cores) | `scripts/check.sh all --here [N]` |
| The slow suite in one checkout, one Lean at a time (~13 min on a laptop) | `scripts/check.sh slow` |
| Every recorded proof file and assembly done again with today's glue, judged by Lean, 48 Lean at once, fresh shapes for at most $1 (the worker; in `all --here`) | `scripts/check.sh glue --here`, or `uv run python scripts/glue-replay.py [--no-model]` |
| Every recorded page's archive and report built again with today's code, one through the running server with its PDF (in the glue suite) | `uv run python scripts/records-export.py [--pdf K] [--only <board>/<page>]` |
| The glue on every proof file on record, by code, no Lean (counts by shape) | `uv run python scripts/glue-corpus.py` |
| One file or one selector through a suite | `scripts/check.sh slow --file tests/test_cancel.py -k tap` |
| Is it slow, or is it out of memory? (7 GiB here, a cold Lean maps 6) | `scripts/resources.sh` |
| Services back up after a code change, drivers stopped first, wait until the server answers | `scripts/restart.sh` |
| What is up, without changing anything | `scripts/restart.sh --status` |
| Which stored fields hold text that was cut (markers, and values at exactly an old cap; read-only, one JSON file with `--out`) | `uv run python scripts/cut-survey.py [--pages DIR …] [--since DATE] [--out FILE]` |
| Which of the agents' prompts and the MCP server's tools changed between two commits, with their diffs, for text written from them elsewhere (read-only; exit 1 when anything named moved) | `uv run python scripts/prompt-drift.py --since REV [--until REV] [--json] NAME… [--tool NAME…]`, or `--all` |
| How often a row's job is tried again, what repeats cost, whether rows share a failure (read-only, one JSON file) | `uv run python scripts/attempts-census.py [--dry-run]` |
| Client checks in the page's own engine, and the real page driven by key and pointer events against a real server (a Chrome: the Windows one under WSL, or one on the PATH; about a minute) | `scripts/check.sh browser` |
| Lean's input-method table again, from the installed vscode-lean4 (no network) | `uv run python scripts/vendor-lean-abbrevs.py [--dry-run]` |
| MathJax and its font for the sheet's typeset objects again, from npm, each package's hash checked | `uv run python scripts/vendor-mathjax.py [--dry-run]` |
| A tablet on the same network as the computer: the door on, then a pairing link and its QR code | `./stevinctl door on`, `./stevinctl restart`, `./stevinctl door pair` (`server/door.py`) |
| A tablet on a network that keeps devices apart, through the computer's own hotspot on Windows with WSL: the door for the hotspot's address, the hotspot, the door's port forwarded (one UAC prompt), and two QR codes, join and pair (`doc/how-to/tablet-hotspot.md`) | `./stevinctl tablet up` |
| The same on Linux, with NetworkManager, no root | `scripts/tablet/hotspot-linux.sh up\|down\|status [--dry-run]` |
| Is the tablet's route in place? | `./stevinctl tablet status` |
| The two QR codes again (join the hotspot, open the page) | `./stevinctl tablet qr [--board B --page P]` |
| Take the route down again | `./stevinctl tablet down` |
| — | — |
| Install deps and the certificate toolchain | `./stevinctl setup` |
| The sandbox container image (Sage, GAP, PARI/GP, Maxima, Singular) | `./stevinctl setup sage` |
| What may leave this computer: show, a tier's defaults, one component (invariant 6; also the gear's panel) | `./stevinctl consent`, `./stevinctl consent tier 2`, `./stevinctl consent kernel on` |
| Install, then a tier's consent | `./stevinctl setup --tier 2` |
| Update to the newest release after this one, the pages, key, settings and consent kept; or say what it would do | `./stevinctl update`, `./stevinctl update --check`, `./stevinctl update --to 2026.12` |
| The three models pages run on without a choice of their own: chosen from the model service's list, or given | `./stevinctl models`, `./stevinctl models --agents ID --prover ID --critic ID`, `./stevinctl setup --models agents=ID,prover=ID,critic=ID` |
| The daily limit over all agents, and the hold on what they spend while you are away | `./stevinctl spending`, `./stevinctl spending daily 30`, `./stevinctl spending hold 10` (or `off`); with a key of weekly limit, `./stevinctl spending markers 5 12` (the UTC hours a working day starts and is split) |
| Start / stop everything, and one word on each search service | `./stevinctl start` · `./stevinctl stop` |
| Kernel, sandbox, proxy, budget and search services in one screen | `./stevinctl status` |
| A driver by hand | `./stevinctl agents start\|stop\|status\|log --board B --page P` |
| Follow a log | `./stevinctl logs server` · `./stevinctl agents log --board B --page P` |
| Stevin as an MCP server for another system's agent: start it, its address, its token | runs with `./stevinctl start`; consent to MCP and its boards, the address and the token in the gear's Services tab; `./stevinctl mcp start\|stop\|status` · `./stevinctl mcp url` · `./stevinctl mcp token` (`mcpserver/README.md`) |
| Loogle, the zbMATH mirror and LeanSearch on a machine of yours | `search/vm/DEPLOY.md` |
| The kernel service on a server of yours (after a change under `kernel/` or `sandbox/`: deploy again) | `kernel/vm/deploy.sh` |
| The Librarian's shelf and the index of named theorems (a paper you want read: a page's Papers panel) | `./stevinctl corpus search\|status\|remove\|prune\|names` |
| The Lemma retriever's Mathlib index | `./stevinctl retriever build\|status\|search` |
| Which providers serve a model badly, for which kind of call; a page's own call asked of every provider | `./stevinctl providers scan [--dry-run] [--report-only] [--from-page <board>/<page> --tag <tag>]` · `./stevinctl providers ls` · `./stevinctl providers probe <model> <provider> text\|image` |
| Screenshot a page with its margin | `./stevinctl shot <board> [page] [prefix]` |
| The session's numbers, for a pull request's *Seen live* (a developer's, not a `./stevinctl` command) | `uv run python -m agents.report --board <board> --page <page> [--date YYYY-MM-DD]` |
| The R-20 archive re-check | `./stevinctl recheck <zip>` |

## Worktree slots (`wt.sh`)

A worktree slot is a developer's private installation on a branch of its own, beside the account's main installation,
so that a change is tried live without touching the installation its user works in. The main installation stays on the
merged code (`main`).

- An account has up to nine slots, as the hosted registry (`hosted/instance.py`) gives it. Slot k lives in
  `~/stevin-wt/wt<k>`.
- Slot k is a full installation of its own: its own server, driver, kernel, sandbox, metering proxy and egress gateway,
  its ports at the account's + 100·k, its own records, systemd slices and files. No process, script or request of a
  slot reaches the account's main installation or another slot.
- The firewall protects a slot's ports from other accounts as it protects the account's own, and `wt.sh new` creates
  no slot without it.
- A slot's daily limit defaults to a fifth of the main installation's.
- A slot has an address of its own on a hosted installation's front (`./stevinctl wt link <k>`).
- A slot removed with `wt.sh rm` leaves its pages archived in `~/stevin-wt/.archive/`, never deleted.

## The tablet's route (`tablet.sh`)

The tablet never uses the office WiFi: it joins the Windows Mobile hotspot the computer
hosts, and Windows forwards the hotspot address's port 8765 into WSL, admitting it from
the hotspot's subnet only (R-18). `tablet.sh up` writes `[server] host = "0.0.0.0"` to
`config/endpoints.local.toml` if the merged config still says localhost, starts the
hotspot (`tablet/hotspot.ps1`, the WinRT tethering API in Windows PowerShell 5.1, no
elevation), applies the forward and the rule through one UAC prompt
(`tablet/forward.ps1`, copied to the Windows temp directory first), restarts the
services if the server still binds localhost, checks the forward from Windows (a request
from WSL comes from WSL's own address, which the rule does not admit) and prints what to
type on the tablet, then draws it as two QR codes at the terminal's left and right edges, so a
scanner sees one at a time (`tablet/qr.py`, half blocks in fixed black on white, 18 lines): the first is a `WIFI:` code the tablet's
scanner offers to join, the second the page's URL, since one code cannot carry both.
`tablet.sh qr` draws them again from the hotspot as it is. The WSL address changes at every WSL boot, so `up` is run
again after one; it rewrites the forward only when the address differs. Voice needs a secure page, so the tablet
opens the page over HTTPS on 8766 with a certificate of `scripts/tablet/certs.py` (`scripts/tablet.sh`).

## The slow suite in copies (`check.sh --here`, `slow-copies.sh`)

The slow suite takes 765 s on a laptop, one Lean at a time because 7 GiB holds one, and not
at all while a live session holds the kernel. On a machine with the cores (a hosted installation's
worker), `check.sh slow --here [N]` writes the working tree's list to
`~/stevin-box/files.txt` (git's list, tracked and untracked but not ignored, plus `config/*.local.toml`
and `.run/*.token`, this machine's Mathlib path and service tokens) and runs `slow-copies.sh` in N
copies (default 16), with `tests/test_sandbox_slow.py`, `test_parsers_slow.py` and
`test_report_compile_slow.py` in the checkout meanwhile, since they check the checkout's own walls.
`slow-copies.sh` rebuilds the copies `~/stevin-box/w<k>` from the list (the tests write
`kernel/lean/Solutions/<name>.lean`, so two cannot share a checkout, and xdist cannot be used),
keeps each copy's `kernel/lean/.lake` and checker tools, builds a fresh copy's `kernel/lean` before
the tests are collected (the kernel's tests skip themselves without it), splits the tests longest
first by the durations the last run left in `~/stevin-box/durations.json`, and runs one pytest per copy;
logs in `~/stevin-box/part<k>.log`.

A machine set up for it needs, besides `./stevinctl setup`, `kernel.apparmor_restrict_unprivileged_userns = 0`
(`/etc/sysctl.d/60-stevin-userns.conf`) on Ubuntu 24.04, which otherwise refuses the `unshare --user`
the walls start with.

## Matching processes

The hand-typed wait was

```sh
until ! pgrep -f "bin/pytest -m slow"; do sleep 20; done    # never ends
```

and it does not end. The shell that runs it carries the pattern in its own argv, so
`pgrep -f` matches the shell itself. Measured on a laptop, that one pattern
answered with five unrelated `/bin/bash -c` shells and no pytest at all.

`stevin_pids` in `lib.sh` reads `/proc` directly and drops three things:

1. this process and every ancestor of it;
2. the helper that does the matching — it is handed the pattern on its own command
   line, so without this it reports itself every time;
3. any shell running with `-c`, because such a shell carries whatever it was asked to
   run in its own argv. Shells of *other* sessions are neither our ancestors nor our
   children, so walking the ancestors alone does not reach them. Nothing these
   scripts wait for is a shell — pytest is python, a driver is python, `lean` is a
   binary — so dropping shells costs nothing.

`stevin_pids PATTERN prog` matches the basename of `argv[0]` instead of the whole command
line, and that is the difference between "the kernel is busy" and a list of every
wrapper around it: the confinement chain passes the program's name down its own argv,
so `systemd-run`, `supervise.py` and two `unshare`s all carry the word "comparator"
and match a whole-line search. `$STEVIN_LEAN` is such a program pattern — `lean`,
`leanchecker`, `lake`, `comparator`, `nanoda` — because one certificate check is all
five in turn, and watching only `lean --json` reports "no lean running" straight
through a replay.

The built-in patterns also spell their first letter as a character class,
`[b]in/pytest`, which matches `bin/pytest` but not the literal `[b]in/pytest` sitting
in our own argv. That is a second, independent guard; neither one is relied on alone.

## Adding one

Source `lib.sh`, define `usage`, and let `take_common` consume `--dry-run` and
`--help`:

```sh
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { cat <<'USAGE'
usage: scripts/thing.sh [--dry-run]
USAGE
}
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    *) die "thing: unknown argument $1 (try --help)" ;;
  esac
done
run some-command          # printed, not run, under --dry-run
```

`lib.sh` also has `say`/`section`/`warn`/`die`, `pid_of NAME` (a live pid from
`.run/NAME.pid`, nothing for a stale file), `elapsed PID`, `port NAME` from
`config/endpoints.toml`, and `newest_run` (the board and page of the driver to look
at). A script that changes state says so at the top of its file and must still be
safe to run twice.

## A page's film

`./stevinctl capture on <board> <page>` keeps beside the page's log what the log lacks (`server/capture.py`): the tickers and
holds the server sends, and, from a page opened with `&capture=1`, the pointer, taps, keys, scrolling and the status strip's
text. A program that plays the log and this file into the client, on the server's own code and a scratch pages directory,
shows the take again with no agents and no models; none is kept in this repository.

`scripts/cache-run.py --log <page.jsonl[.xz]> --until <line> --answers <file> --max-usd X --out <dir>`: a capped scripted run on a copy of a recorded page, the workspace server's own code on a scratch pages directory and the driver headless against it, this installation's proxy, kernel and sandbox; afterwards the run's calls from `logs/stevin.jsonl` per tag (input, cached, written, dollars, providers) in `<dir>/summary.json`. `--fake <replies>` rehearses it for nothing; `--dry-run`.

`scripts/bench.py fetch | prepare | order | run --out <dir> [--memory-gib M] [--wall-h 1] | report <dir> [<dir>…]`: the row's Prove on public Lean statements (miniF2F's test split, PutnamBench) within a budget for each benchmark. Each statement is a row of a page of its own, signed and proved by the headless driver; it counts as proved when its certificate is accepted. The statements go in a fixed shuffled order (`order`, once), so runs and runs cut short compare on their common prefix. Each statement runs on a simulated machine of a size a user would have, a kernel service started for the run: its slice (`STEVIN_KERNEL_SLICE`) gets the machine's memory (15 or 31 GiB for `16gb` and `32gb`) without swap and 8 cores, it reads its own copy of the toolchain and of Mathlib (`~/.cache/stevin-bench/machines/<k>`, about 10 GiB each, dropped from the cache at the start; `STEVIN_KERNEL_PROJECT`, `STEVIN_MATHLIB_PROJECT`, `ELAN_HOME`) and it is asked for the machine's pool of REPLs (1 or 2). By default a run is four tracks, both machine sizes times both benchmarks, side by side in `<dir>/<machine>/<bench>`: the run's memory (`--memory-gib`, or nine tenths of the host's available), each machine counted at its whole memory, goes first to one machine of each size, then to each benchmark, then to more machines per track; tracks that do not fit at once run in waves. Each track's budget is machine time, the statements' wall clock summed, enough to end the run within `--wall-h` (an hour), and money ($2 for miniF2F, $4 for PutnamBench; `--usd`); a statement is stopped at a quarter of its track's money or at 12 min (`--cap-usd`, `--cap-wall-min`), only so that no runaway statement eats the others' budget. `--ids a,b,…` runs only the named statements, in the fixed order. A track stops starting statements once its money or its machine time would be spent. The certificate checks are counted apart, never against a cap or the budget. `--machine none --cpu-h H` runs kernels on the whole server instead, `--at-once N` of them, the budget proving CPU and a statement stopped at `--cap-cpu-min`. Every run samples its kernel slices' memory (per statement the peak, the mean, GiB-hours and time stalled on memory; `memory.jsonl` every 10 s). `report` gives an overview of the tracks, each one's rate with its 95% interval, what was proved as the money, the CPU and the machine time were spent and, for two runs of one benchmark on one machine size, the statements each proved alone and McNemar's exact p; `report --usd`, `--machine-h` and `--cpu-h` cut a run to a smaller budget.
