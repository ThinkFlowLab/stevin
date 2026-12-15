# sandbox/

Where a program that a model wrote is run. Nothing else in the repository executes model output, except the kernel service, which uses the same walls for Lean (`kernel/confine.py`).

| file | what |
|---|---|
| `chain.py` | The confinement chain as argv, pure. Read its docstring first. |
| `supervise.py` | The trusted main process of a run's systemd unit, outside the walls: wall clock, clipped output, memory peak, OOM, CPU seconds. Standard library only. |
| `runner.py` | Runs a `Spec` and stops the unit by name on timeout or cancel; `python_spec` for the Experimenter's programs; `self_test`, the known escapes sent through the real chain. |
| `docker.py` | The second backend, a container without network for Sage, GAP, PARI/GP, Maxima and Singular. Fixed argv; the image comes from the configuration only. Under rootless Docker the container runs as its uid 0, which is the user outside (the only uid that can write the run's directory there), every capability still dropped. |
| `service.py` | Port 8610: `GET /info`, `POST /run`. Two runs at a time over both backends. Answers 503 unless the self-test passed. |
| `client.py` | The agents' client; errors are values. |
| `pyproject.toml`, `uv.lock` | The tool venv (`sandbox/.venv`): what a Python program may import. Never the server's venv. |
| `Dockerfile` | The container image: upstream SageMath pinned by digest, with `/home/sage` opened so the plain user can run it. |

**What a run gets.** No network and no socket of any family (not TCP, not docker.sock, not the user bus, not WSL's vsock), no `io_uring`, no capability, no GPU (no run reaches one; `/info` says `"gpu": false`, which the Experimenter's and the Chair's prompts repeat), its own PID namespace with a fresh `/proc`, a private 64 MB `/dev/shm`, `/usr` and a few files of `/etc` and `/dev` read-only, the tool venv and its interpreter, and one writable scratch directory under `.run/sandbox/<id>/work` (on disk: `/tmp` is RAM here). The home directory and the repository do not exist for it. 1 GiB of memory with swap forbidden, so a run over the cap is killed and reported as `killed: "oom"`; 256 tasks; a wall clock (60 s by default, 600 s at most); 64 KB of each output stream; all threads at nice 19 and idle I/O, with the slice capped at 2 GiB and 700% CPU over all runs. The numbers are in `config/budgets.toml [sandbox]`.

**Tools.** Python 3.13 with sympy, mpmath, numpy, scipy, networkx, python-flint, gmpy2, z3-solver, python-sat, matplotlib, more-itertools, cypari2 (PARI in-process), galois (with numba), primecountpy, pypdf, pypdfium2 (page images of a page's papers; not PyMuPDF, whose AGPL does not fit the release). Ghostscript from `/usr` turns a PostScript paper into a PDF inside the walls, with `-dSAFER`; `tests/test_parsers_slow.py` asks it for `%pipe%` and `/etc/passwd`. In the container: SageMath and what it ships. Add a Python package in `sandbox/pyproject.toml`, then `./stevinctl setup`.

**Set-up.** `./stevinctl setup` builds the tool venv. `./stevinctl setup sage` builds the container image (a 3 GB pull, once). `./stevinctl start` starts the service; `./stevinctl status` shows the self-test.

**Rootless Docker.** Docker run by the user, with no root daemon (`dockerd-rootless-setuptool.sh install`), works too: the service reads it from `docker info` and says so in `/info` (`dockerRootless`). Its socket is the user's, so the service needs `DOCKER_HOST` (for example `unix:///run/user/<uid>/docker.sock`) in its environment; a user service gets it from a line `DOCKER_HOST=unix://${XDG_RUNTIME_DIR}/docker.sock` in `~/.config/environment.d/`.

**Tests.** `uv run pytest tests/test_sandbox_pure.py tests/test_confine.py` (fast); `./stevinctl test slow` runs the attack set of `tests/test_sandbox_slow.py` through the real walls, the container's part too when the image is there (`-m docker` selects it alone). When a new escape is found, add it to `runner.SELF_TEST` and to the attack set.

**Known limits.** Landlock here is ABI v3, file rules only; the network is closed by the namespace and the seccomp filter instead. A run can fill its scratch directory up to the file-size limit many times over; the service reports more than `scratch_mb` as `killed: "disk"` and deletes it. Runs at their caps evict Mathlib's page cache and make the rest of a machine with 8 GiB swap a little.

**Figures.** `stevindraw/` is what a program draws with when its picture is to become ink on the page: `stevindraw.py` (the palette of five colours, a weight on every line (its thickness, 1 an ordinary line, matplotlib's width over 1.5 pt), 2D primitives, single-stroke labels with a small TeX subset, `capture`, a matplotlib renderer that keeps lines and outlines and refuses raster images), `stevindraw_solid.py` (solids as signed distance functions, ray-marched on a grid, outlines and edges in full and hidden edges dashed), `stevindraw_font.py` (Roman and Greek simplex Hershey glyphs, from the MIT-licensed Hershey-Fonts 2.1.0 package; the Hershey data is free to use with its origin acknowledged). The modules are not installed in the venv: `agents/figure.py` sends them as input files with every figure program and puts `import sys; sys.path.insert(0, '.')` in front of it, since Python runs isolated (`-I`). The program leaves `figure.json`; nothing here knows the page. Checks: `tests/test_stevindraw.py` (fast, runs `tests/stevindraw_checks.py` with this venv's Python); the author's seven examples through the real walls in `tests/test_sandbox_slow.py` (`tests/fixtures/figures/`).
