# tests/

Every test of the repository, in one flat folder, run with pytest from the repository's root (`pythonpath` in
`pyproject.toml`). `scripts/check.sh` runs the suites with their wall clocks and a verdict line; which suite needs
what, and how long it takes, is the table in `AGENTS.md` (*Run and test*).

## Names

- `test_<subject>.py`: the tests of one module or one behaviour, `<subject>` the module's name where there is one
  (`test_marks.py` for `server/marks.py`, `test_leanfile.py` for `agents/leanfile.py`) and a short phrase where the
  behaviour spans modules (`test_c1_replay.py`, `test_glue_mutations.py`).
- `test_<subject>_<suite>.py`: the tests of the same subject that need more than the fast suite has: `_slow`,
  `_browser`, `_net`, `_gpu`. The suffix is for the reader; what puts a test in a suite is its marker
  (`pytestmark = pytest.mark.slow`, or a mark on one test), so a file may hold fast tests and a few marked ones, and a
  few files with a marker have no suffix.
- A test's own name says the behaviour it checks as a sentence: `test_a_stopped_recheck_leaves_no_process_behind`.
- A file not starting with `test_` is shared by tests and collects nothing: `conftest.py` (what every test shares, the
  watchdog), `watchdog.py` (a test that does not end names itself and where it waits), `browser_check.py` (runs a
  check page of `client/probe/` in headless Chrome), `client_names.py` (names read from the client's source),
  `fake_agents.py` (a fake kernel service and canned model replies for the pipeline tests), `snippets_record.py`,
  `stevindraw_checks.py`, and `record_outlines.py`, the script that records Lean's outlines of the texts the fast
  tests ask for (below).

## Markers

The fast suite is every test with none of these; `pyproject.toml` defines them.

| Marker | Needs |
|---|---|
| `slow` | the built Lean project and the certificate tools |
| `browser` | a Chrome (`$STEVIN_CHROME`, the Windows one under WSL, or one on the `PATH`) |
| `net` | the metering proxy and a model service's key; costs money |
| `gpu` | the search services where the configuration puts them |
| `docker` | dockerd and the sandbox image; always `slow` as well |
| `heavy` | the running kernel, for minutes; run by name only |

## Fixtures

`fixtures/` holds what the tests read, one folder per kind:

- `lean/`: every known route by which a proof could cheat the checker, one file each (`exploit<n>_<what>.lean`); a
  newly found route is added here.
- `ink/`, `pages/`: recorded pages, anonymised (`scripts/anonymise.py`), which the fold and the agents replay without
  a model.
- `agents/`: the scripted answers a headless driver run takes (`--answers`).
- `glue/`: Lean files the proof's glue once got wrong (`glue/found/`, R-258).
- `outlines/`: Lean's outlines of the texts the fast suite asks about (`recorded.jsonl`), so that the fast suite needs
  no Lean; `record_outlines.py` records the missing ones with this installation's kernel.
- `formats/`: a recorded page in each older format of the record and the state it folds to (R-244; its README).
- the rest (`c1/`, `comparator/`, `figures/`, `papers/`, `snippets/`, `zbmath/`, …) belong to the test that names them.

## Tests that pass on any machine

`AGENTS.md` (*Writing a test*) has the rules a test is written by. The check, before the pull request,
is the test run many times under load:

```
taskset -c 0-3 uv run pytest -n 16 --repeat 200 tests/test_x.py::test_name
```

`--repeat N` (`conftest.py`) runs each selected test N times, as `[r0]` to `[rN-1]`, and pytest-xdist spreads them over
its 16 workers; `taskset -c 0-3` keeps them on four cores, as on CI's `ubuntu-24.04` runner, where the load makes a
race show. It takes seconds for most tests. A whole file, or the whole fast suite, can be repeated the same way (the
suite five times over: `taskset -c 0-15 uv run pytest -n 32 --repeat 5`, about a minute on 16 cores).

What CI's runner has that a development machine may not: four cores shared by the job's workers, no terminal (a
terminal's end-of-file character there is NUL), util-linux 2.39, Python 3.12 and 3.14, no Lean, and no installation
of Stevin.
