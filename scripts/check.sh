#!/usr/bin/env bash
# check.sh — the test suites with the wall clocks that were always typed in front of
# them, one verdict line each.
#
# `./stevinctl test` runs a suite; this runs the sequence that precedes a commit here
# (fast, then slow) under `timeout`, so a hung compile or a model call that never
# answers ends the run instead of the session. Reads the repo, writes nothing but
# pytest's own cache.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/check.sh [fast|slow|browser|net|gpu|glue|public|all]… [--here [N]] [-k EXPR] [--file F]… [--part K/N] [--dry-run]

  fast   the default suite, across the cores: at most 16 at once, or exactly FAST_WORKERS (timeout 600s)
  slow   -m slow, through the real checker (timeout 1750s)
  browser -m browser, the client in headless Chrome ($STEVIN_CHROME, or one found; BROWSER_WORKERS at once,
         default 1; timeout 600s);
         with no Chrome every test skips and the verdict says skipped, never passed
  net    -m net, through the proxy         (timeout 900s)
  gpu    -m gpu, the search services       (timeout 900s)
  glue   every recorded proof file and assembly done again with today's glue and judged by Lean
         (scripts/glue-replay.py; the worker only, with --here; GLUE_SLOTS Lean at once, default 48;
         oracle M on a rotating sample; fresh shapes from a cheap model only with GLUE_SHAPES=1, for at most
         GLUE_BUDGET dollars, default 1.00) (timeout 2400s)
         then every recorded page's archive and report built again (scripts/records-export.py), EXPORT_PDF of them
         (default 1) through the running server with the report's PDF
  public the Lean readers over this installation's Mathlib sources (scripts/public-lean.py): a sample of
         PUBLIC_SAMPLE files (default 500, rotating daily), PUBLIC_SLOTS Lean at once (default 32); a crash, a span
         out of place or a round trip that changes a declaration fails it (timeout 1800s)
  all    fast, browser, slow, and glue and public with --here
  (no argument is the same as `fast`)

  --here [N] the slow suite in N copies on this machine (default 16, scripts/slow-copies.sh),
             with this machine's config/*.local.toml and service tokens in each copy: for a machine
             with the cores, such as a hosted installation's worker. Not with -k or --file.
  -k EXPR    pass a selector through to pytest
  --file F   run one file (repeatable); implies the suite it belongs to
  --part K/N only the K-th of every N tests (tests/conftest.py): N jobs run a suite between them, as CI does
  --dry-run  print the commands, run none

exit: 0 every suite passed · 1 one failed · 124 one hit its wall clock
USAGE
}

declare -a SUITES=() FILES=() KSEL=()
HERE=0
COPIES=16
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    fast|slow|browser|net|gpu|glue|public) SUITES+=("$1"); shift ;;
    all) SUITES+=(fast browser slow ALLGLUE); shift ;;
    --here) HERE=1; shift; case "${1:-}" in ''|*[!0-9]*) ;; *) COPIES="$1"; shift ;; esac ;;
    -k) KSEL=(-k "${2:?-k needs an expression}"); shift 2 ;;
    --file) FILES+=("${2:?--file needs a path}"); shift 2 ;;
    --part) [[ "${2:-}" =~ ^([1-9][0-9]*)/([1-9][0-9]*)$ ]] && [ "${BASH_REMATCH[1]}" -le "${BASH_REMATCH[2]}" ] \
              || die "check: --part needs K/N with 1 <= K <= N"; export STEVIN_PART="$2"; shift 2 ;;
    *) die "check: unknown argument $1 (try --help)" ;;
  esac
done
[ "${#SUITES[@]}" -gt 0 ] || SUITES=(fast)
# `all` takes the glue replay where it can run: on the worker, with --here
declare -a S2=()
for s in "${SUITES[@]}"; do
  if [ "$s" = ALLGLUE ]; then [ "$HERE" = 1 ] && S2+=(glue public); else S2+=("$s"); fi
done
SUITES=("${S2[@]}")
[ "$HERE" = 1 ] && { [ "${#KSEL[@]}" -eq 0 ] && [ "${#FILES[@]}" -eq 0 ] || die "check: --here runs the whole slow suite; drop -k and --file"; }

# slow_here: N copies on this machine (scripts/slow-copies.sh under STEVIN_BOX_DIR), each with this machine's
# configuration: the local overrides (Mathlib's path, the services' token files) and the
# tokens themselves, kept 0600 by rsync -a. The sandbox's walls are this checkout's, tested here meanwhile.
slow_here() {
  local box="${STEVIN_BOX_DIR:-$(box_dir)}" local_log copies_log lrc=0 brc=0 took started
  section "slow here in $COPIES copies (wall clock 900s), and the sandbox's own tests in this checkout"
  if [ "$DRY_RUN" = 1 ]; then
    printf '+ git ls-files --cached --others --exclude-standard, config/*.local.toml, .run/*.token > %s/files.txt
' "$box"
    printf '+ STEVIN_BOX_DIR=%s scripts/slow-copies.sh --copies %s
+ uv run pytest -m slow -q tests/test_sandbox_slow.py tests/test_parsers_slow.py tests/test_report_compile_slow.py
' "$box" "$COPIES"
    return 0
  fi
  started="$(date +%s)"
  mkdir -p "$box"
  { git -c core.quotePath=false ls-files --cached --others --exclude-standard; ls config/*.local.toml .run/*.token 2>/dev/null; } \
    | while IFS= read -r f; do [ -e "$f" ] && printf '%s\n' "$f"; done > "$box/files.txt"
  local_log="$(mktemp)"; copies_log="$(mktemp)"
  timeout 600 uv run pytest -m slow -q tests/test_sandbox_slow.py tests/test_parsers_slow.py tests/test_report_compile_slow.py > "$local_log" 2>&1 & local lpid=$!
  STEVIN_BOX_DIR="$box" timeout 900 "$ROOT/scripts/slow-copies.sh" --copies "$COPIES" > "$copies_log" 2>&1 || brc=$?
  wait "$lpid" || lrc=$?
  took=$(( $(date +%s) - started ))
  sed 's/^/  /' "$copies_log" | tail -n 30
  say "  sandbox here: $(tail -n 1 "$local_log")"
  [ "$lrc" = 0 ] || tail -n 30 "$local_log" | sed 's/^/  | /'
  rm -f "$local_log" "$copies_log"
  if [ "$brc" = 124 ] || [ "$lrc" = 124 ]; then say "  -> slow HIT ITS WALL CLOCK after ${took}s"; return 124; fi
  if [ "$brc" = 0 ] && [ "$lrc" = 0 ]; then say "  -> slow passed in ${took}s (copies and sandbox)"; return 0; fi
  say "  -> slow FAILED after ${took}s (copies exit $brc, sandbox exit $lrc)"; return 1
}

wall_of() { case "$1" in fast|browser) echo 600 ;; slow) echo 1750 ;; net|gpu) echo 900 ;; esac; }
args_of() {
  case "$1" in
    # fast: across the cores (pytest-xdist), at most 16 at once; worksteal hands a slow test's neighbours to idle
    # workers. 16 workers take 17 s and 1.9 GiB on the worker, 32 take 15 s and 3.2 GiB. FAST_WORKERS is exactly that
    # many: more than the cores helps on fast cores (on 4 of the worker's, 8 workers take 28 s and 4 take 52 s, since
    # most of the suite waits on clocks), not on slow ones, where each worker's collection of the suite costs 8 s of CPU.
    fast) if [ -n "${FAST_WORKERS:-}" ]; then printf '%s\n' -q -n "$FAST_WORKERS" --dist worksteal
          else printf '%s\n' -q -n auto --maxprocesses 16 --dist worksteal; fi ;;
    slow) printf '%s\n' -m slow -q ;;
    # browser: one at a time unless BROWSER_WORKERS says more (each test its own server and Chrome; 4 on 4 cores take
    # 34 s where one takes 59 s)
    browser) if [ "${BROWSER_WORKERS:-1}" -gt 1 ]; then printf '%s\n' -m browser -q -n "$BROWSER_WORKERS" --dist worksteal
             else printf '%s\n' -m browser -q; fi ;;
    net)  printf '%s\n' -m net -q -s ;;
    gpu)  printf '%s\n' -m gpu -q -s ;;
  esac
}

rc=0
glue_here() {
  local started took code=0
  section "glue (wall clock 2400s): every recorded part and assembly again, judged by Lean"
  if [ "$HERE" != 1 ]; then say "  -> glue skipped: it runs on the worker, with --here (64 cores; the records)"; return 0; fi
  # fresh shapes (a model's rewrites of accepted files, money) only when asked: GLUE_SHAPES=1
  local args=(--slots "${GLUE_SLOTS:-48}")
  if [ "${GLUE_SHAPES:-0}" = 1 ]; then args+=(--budget "${GLUE_BUDGET:-1.00}"); else args+=(--no-model); fi
  if [ "$DRY_RUN" = 1 ]; then printf '+ uv run python scripts/glue-replay.py %s\n+ uv run python scripts/record-invariants.py\n+ uv run python scripts/records-export.py --pdf %s\n' "${args[*]}" "${EXPORT_PDF:-1}"; return 0; fi
  started=$(date +%s)
  timeout 2400 uv run python "$ROOT/scripts/glue-replay.py" "${args[@]}" > "$ROOT/logs/glue-replay.log" 2>&1 || code=$?
  took=$(( $(date +%s) - started ))
  grep -E '^glue replay:|^  ' "$ROOT/logs/glue-replay.log" | tail -n 30 | sed 's/^/  /'
  if [ "$code" = 124 ]; then say "  -> glue HIT ITS WALL CLOCK after ${took}s"; return 124; fi
  # the records' invariants, checked by Lean; a new violation fails the suite. Its Lean runs shrink to the memory left
  # free, so beside the other suites of `all --here` it takes twice as long as alone (about 1000 s alone on the worker)
  local icode=0
  timeout "${RECORD_INVARIANTS_S:-2400}" uv run python "$ROOT/scripts/record-invariants.py" > "$ROOT/logs/record-invariants.log" 2>&1 || icode=$?
  grep -E '^record invariants:|^  (NEW|checked|violations)' "$ROOT/logs/record-invariants.log" | tail -n 20 | sed 's/^/  /'
  [ "$icode" = 124 ] && say "  -> record invariants HIT THEIR WALL CLOCK (RECORD_INVARIANTS_S=${RECORD_INVARIANTS_S:-2400})"
  [ "$icode" != 0 ] && [ "$code" = 0 ] && code=$icode
  # every recorded page's archive and report built again, and one through the running server with its PDF
  local ecode=0
  timeout 900 uv run python "$ROOT/scripts/records-export.py" --pdf "${EXPORT_PDF:-1}" > "$ROOT/logs/records-export.log" 2>&1 || ecode=$?
  grep -E '^records export:|^  ' "$ROOT/logs/records-export.log" | tail -n 20 | sed 's/^/  /'
  [ "$ecode" != 0 ] && [ "$code" = 0 ] && code=$ecode
  if [ "$code" = 0 ]; then say "  -> glue passed in ${took}s"; return 0; fi
  say "  -> glue FAILED (exit $code) after ${took}s (logs/glue-replay.log)"; return 1
}

public_here() {
  local started took code=0
  section "public (wall clock 1800s): the Lean readers over Mathlib's sources"
  local args=(--sample "${PUBLIC_SAMPLE:-500}" --slots "${PUBLIC_SLOTS:-32}")
  if [ "$DRY_RUN" = 1 ]; then printf '+ uv run python scripts/public-lean.py %s\n' "${args[*]}"; return 0; fi
  started=$(date +%s)
  timeout 1800 uv run python "$ROOT/scripts/public-lean.py" "${args[@]}" > "$ROOT/logs/public-lean.log" 2>&1 || code=$?
  took=$(( $(date +%s) - started ))
  grep -E '^public-lean:|^  ' "$ROOT/logs/public-lean.log" | grep -v '^  -> ' | tail -n 30 | sed 's/^/  /'
  if [ "$code" = 124 ]; then say "  -> public HIT ITS WALL CLOCK after ${took}s"; return 124; fi
  if [ "$code" = 2 ]; then say "  -> public skipped: no Mathlib sources at this installation's kernel"; return 0; fi
  if [ "$code" = 0 ]; then say "  -> public passed in ${took}s"; return 0; fi
  say "  -> public FAILED (exit $code) after ${took}s (logs/public-lean.log)"; return 1
}

for suite in "${SUITES[@]}"; do
  if [ "$suite" = public ]; then
    set +e; public_here; code=$?; set -e
    case "$code" in 0) ;; 124) [ "$rc" = 0 ] && rc=124 ;; *) rc=1 ;; esac
    continue
  fi
  if [ "$suite" = glue ]; then
    set +e; glue_here; code=$?; set -e
    case "$code" in 0) ;; 124) [ "$rc" = 0 ] && rc=124 ;; *) rc=1 ;; esac
    continue
  fi
  if [ "$suite" = slow ] && [ "$HERE" = 1 ]; then
    set +e; slow_here; code=$?; set -e
    case "$code" in 0) ;; 124) [ "$rc" = 0 ] && rc=124 ;; *) rc=1 ;; esac
    continue
  fi
  wall="$(wall_of "$suite")"
  declare -a cmd=(timeout "$wall" uv run pytest)
  while IFS= read -r a; do cmd+=("$a"); done < <(args_of "$suite")
  [ "${#KSEL[@]}" -gt 0 ] && cmd+=("${KSEL[@]}")
  [ "${#FILES[@]}" -gt 0 ] && cmd+=("${FILES[@]}")

  section "$suite (wall clock ${wall}s)"
  if [ "$DRY_RUN" = 1 ]; then printf '+ %s\n' "${cmd[*]}"; continue; fi
  if [ "$suite" = fast ] && git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
    # a fixture git ignores passes here and fails in every clean clone and in CI (*.log, say)
    ignored="$(git -C "$ROOT" ls-files -o -i --exclude-standard -- tests/fixtures)"
    if [ -n "$ignored" ]; then
      printf '%s\n' "$ignored" | sed 's/^/  ignored by git: /'
      say "  -> fast FAILED: fixtures git ignores (an exception in .gitignore, then git add)"; rc=1; continue
    fi
  fi

  started="$(date +%s)"
  set +e
  out="$("${cmd[@]}" 2>&1)"
  code=$?
  set -e
  took=$(( $(date +%s) - started ))
  # every failure by name (pytest's short summary), then the last lines; the last four alone may name few of them
  printf '%s\n' "$out" | grep -E '^(FAILED|ERROR) ' | sed 's/^/  /' || true
  printf '%s\n' "$out" | grep -vE '^(FAILED|ERROR) ' | tail -n 4 | sed 's/^/  /'
  case "$code" in
    0)   # a run where every test skipped (no Chrome, no service) tested nothing: said as such, not as a pass
         if printf '%s\n' "$out" | tail -n 1 | grep -q ' skipped' && ! printf '%s\n' "$out" | tail -n 1 | grep -q ' passed'; then
           say "  -> $suite skipped on $(hostname): every test skipped (pytest -rs says why)"
         else say "  -> $suite passed in ${took}s"; fi ;;
    124) say "  -> $suite HIT ITS WALL CLOCK at ${wall}s"; [ "$rc" = 0 ] && rc=124 ;;
    *)   say "  -> $suite FAILED (exit $code) after ${took}s"; rc=1 ;;
  esac
done
exit "$rc"
