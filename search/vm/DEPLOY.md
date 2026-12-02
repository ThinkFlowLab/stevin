# What `deploy.sh` installs on a machine the author controls

Written for a GPU machine (48 cores, 377 GB, A40, Ubuntu 24.04); the hosted trial's worker runs the same services (LeanSearch there by `hosted/leansearch-worker.sh`, without Docker). To deploy: copy `deploy.sh`, `*.py`, `*.lean` and `docker-compose.yml` from here to `~/stevin-search/` on the machine, write `~/stevin-search/pins.env` with the workspace kernel's `MATHLIB_REV=` (`uv run python -c "from kernel import mathlib_index as mi; print(mi.mathlib_rev(mi.project_of()))"`), `TOOLCHAIN=` (`kernel/lean/lean-toolchain`) and `LOOGLE_REV=origin/master`, and run `nohup bash ~/stevin-search/deploy.sh &`; state and log in `~/.stevin-search-deploy/`. Point `[search.*]` in `config/endpoints.local.toml` at the services (ports 8088, 8089, 8090 on the machine's loopback; through an SSH tunnel if the workspace runs elsewhere).

| Stage | What | Where | Needs sudo |
|---|---|---|---|
| 01-elan | elan, Lean's toolchain manager (`elan-init.sh` from elan.lean-lang.org), no default toolchain | `~/.elan` | no |
| 02-mathlib | mathlib4 at the workspace kernel's revision (`pins.env`: `MATHLIB_REV`, `TOOLCHAIN`; refuses a toolchain mismatch), oleans by `lake exe cache get` | `~/stevin-search/mathlib` | no |
| 03-loogle | github.com/nomeata/loogle (Apache-2.0) built with Mathlib's `lean-toolchain` | `~/stevin-search/loogle` | no |
| 04-index | Loogle's search index, written beside `Mathlib.olean` | `~/stevin-search/mathlib/.lake/build/lib/lean/` | no |
| 06-zbmath-dump | the zbMATH Open Knowledge Graph dump (doi 10.5281/zenodo.21497975, 1.6 GB, md5 checked), extracted (10.5 GB of Turtle) | `~/stevin-search/zbmath` | no |
| 07-zbmath-index | `zbmath_index.py`: SQLite FTS5, 2.8 GB, 126 s | `~/stevin-search/zbmath/zbmath.sqlite` | no |
| 08-zbmath-service | `stevin-zbmath.service`: `zbmath_service.py` on 127.0.0.1:8089, confined like Loogle's | `/etc/systemd/system/` | yes |
| 09-constants | `DumpConstants.lean`, sixteen parts side by side (7 minutes): every constant of the pinned Mathlib with its signature, 447 808 lines | `~/stevin-search/leansearch/constants.jsonl(.gz)` | no |
| 10-corpus | the LeanSearch project's published descriptions, `FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl` (Apache-2.0, 332 MB, 310 579 rows) | `~/stevin-search/leansearch/corpus.jsonl` | no |
| 11-embed-model | `python3-numpy` (apt); `Qwen/Qwen3-Embedding-8B` (15 GB) into `~/hf-cache`; container `stevin-embed` on 127.0.0.1:8002 (`docker-compose.yml` here, project `stevin-search`, 0.42 of an A40) | Docker, `~/stevin-search/embed` | yes |
| 12-leansearch-index | `leansearch_index.py`: the descriptions embedded (1024 dimensions, float16), resumable by chunk | `~/stevin-search/leansearch/index` | no |
| 13-leansearch-service | `stevin-leansearch.service`: `leansearch_service.py` on 127.0.0.1:8090, confined | `/etc/systemd/system/` | yes |
| 05-service | `stevin-loogle.service`: `loogle_service.py` on 127.0.0.1:8088, confined (localhost only, read-only file system, no new privileges, 48 GB, 256 tasks) | `/etc/systemd/system/stevin-loogle.service` | yes |

Remove everything: `for s in stevin-loogle stevin-zbmath stevin-leansearch; do sudo systemctl disable --now $s.service; sudo rm /etc/systemd/system/$s.service; done; sudo systemctl daemon-reload`, `cd ~/stevin-search/embed && sudo docker compose -p stevin-search down`, `rm -rf ~/hf-cache/hub/models--Qwen--Qwen3-Embedding-8B`, `rm -rf ~/stevin-search ~/.stevin-search-deploy`, and `~/.elan` if nothing else uses Lean there.

After a Mathlib bump in the workspace: a new `pins.env`, `rm ~/.stevin-search-deploy/0[2-5]*.done` and `deploy.sh` again; the workspace refuses Loogle's answers until the revisions agree. Lean's list of constants (stage 09) is copied to the workspace's `search/data/` (`constants.jsonl.gz`, `names.tsv.gz`), then `./stevinctl retriever build`.

After a Mathlib bump on the hosted worker, beside the running services and without root: Loogle by
`deploy.sh` copied to `~/stevin-search-<version>/` with its own `pins.env`, `STEVIN_SEARCH_STATE=~/stevin-search-<version>/.state`,
`MATHLIB_SEED=/srv/stevin/mathlib-<version>` and every stage but 02–04 marked done (then `lake env printenv` into
`.state/lake.env`, as stage 05 writes it); LeanSearch's index by `leansearch_index.py build <constants> <corpus>
<descriptions> <index-<version>> --reuse <index>`, which embeds only texts the old index lacks.
Then `sudo bash hosted/search-move.sh <user> <version>` (drop-ins; `--undo`), and the accounts the same day.
