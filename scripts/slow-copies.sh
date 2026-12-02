#!/usr/bin/env bash
# slow-copies.sh — the slow suite in N copies of the repository at once.
#
# Runs on a machine with the cores for it, where `scripts/check.sh slow --here` writes the list
# of the working tree's files; not meant to be run on a laptop. The tests write kernel/lean/Solutions/
# <name>.lean, so two cannot share a checkout: each copy (~/stevin-box/w<k>) is rebuilt from
# the list at every run, keeping only its kernel/lean/.lake and the checker tools, and runs
# one pytest. Tests go longest first to the least-loaded copy, by the durations the last
# run left in ~/stevin-box/durations.json. tests/test_sandbox_slow.py, test_parsers_slow.py and test_report_compile_slow.py are left out: they
# check the checkout's own walls and its sandbox's venv, and run there. Writes only under ~/stevin-box.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/slow-copies.sh [--copies N] [--dry-run]     (through check.sh --here)

  --copies N  copies of the repository, one pytest each (default 8)
  --dry-run   print the plan and the commands, run none

  reads   ~/stevin-box/files.txt       the files of the working tree, one per line (check.sh writes it)
          ~/stevin-box/durations.json  seconds per test from the last run (absent: every test counts 1 s)
  writes  ~/stevin-box/w<k>/           the copies        ~/stevin-box/part<k>.txt|.log  what each ran

exit: 0 every copy passed · 1 one failed
USAGE
}

N=8
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    --copies) N="${2:?--copies needs a number}"; shift 2 ;;
    *) die "slow-copies: unknown argument $1 (try --help)" ;;
  esac
done

BOX="${STEVIN_BOX_DIR:-$(box_dir)}"
FILES="$BOX/files.txt"
export PATH="$HOME/.local/bin:$HOME/.elan/bin:$PATH"
[ -s "$FILES" ] || die "slow-copies: no $FILES; run scripts/check.sh slow --here"
mkdir -p "$BOX"

# ---- the copies: exactly the listed files, plus what each keeps between runs ----------------
started="$(date +%s)"
for k in $(seq 0 $((N - 1))); do
  W="$BOX/w$k"
  if [ "$DRY_RUN" = 1 ]; then printf '+ rebuild %s from %s\n' "$W" "$FILES"; continue; fi
  mkdir -p "$W"
  find "$W" -mindepth 1 \( -path "$W/kernel/lean/.lake" -o -path "$W/kernel/tools" \) -prune -o -type f -print0 | xargs -0 -r rm -f
  rsync -a --files-from="$FILES" "$ROOT/" "$W/"
  rsync -a --delete "$ROOT/kernel/tools/" "$W/kernel/tools/"
  # kernel/lean requires Mathlib through this link (gitignored, so not among the files): the copy points where the checkout does
  [ -L "$ROOT/kernel/lean/mathlib-project" ] && ln -sfn "$(readlink -f "$ROOT/kernel/lean/mathlib-project")" "$W/kernel/lean/mathlib-project"
  mkdir -p "$W/kernel/lean/Solutions" "$W/kernel/lean/Scratch"
done

# ---- the plan --------------------------------------------------------------------------------
if [ "$DRY_RUN" = 0 ]; then
  # the copies run in the checkout's environment as it stands: it is brought up to date once, here, and no copy
  # syncs it, since a sync from a copy would point the workspace's own packages (ink/) at that copy while the
  # others import them
  (cd "$ROOT" && uv sync --frozen -q) || die "slow-copies: uv sync failed in $ROOT"
  # the kernel's tests skip themselves without a built kernel/lean: a fresh copy is built before it is asked what there is
  [ -d "$BOX/w0/kernel/lean/.lake" ] || (cd "$BOX/w0/kernel/lean" && lake build Challenges >/dev/null 2>&1) || true
  (cd "$BOX/w0" && UV_PROJECT_ENVIRONMENT="$ROOT/.venv" uv run --frozen --no-sync pytest -m slow --ignore=tests/test_sandbox_slow.py --ignore=tests/test_parsers_slow.py --ignore=tests/test_report_compile_slow.py \
     --collect-only -q -p no:cacheprovider 2>/dev/null | grep '::' > "$BOX/ids.txt") || die "slow-copies: collection failed in $BOX/w0"
fi
python3 - "$N" "$BOX" "$DRY_RUN" <<'PY'
import json, pathlib, re, sys
n, box, dry = int(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3] == "1"
# an id with spaces or escapes (a Lean statement in a parameter) cannot pass the command line: its function goes whole
unit = lambda i: i.split("[")[0] if re.search(r"[\s\\]", i) else i
try:
    dur = json.loads((box / "durations.json").read_text())
except (OSError, ValueError):
    dur = {}
ids = sorted({unit(i) for i in (box / "ids.txt").read_text().split("\n") if i}) if (box / "ids.txt").exists() else []
load, parts = [0.0] * n, [[] for _ in range(n)]
for i in sorted(ids, key=lambda i: -dur.get(i, 1.0)):
    k = load.index(min(load)); parts[k].append(i); load[k] += dur.get(i, 1.0)
if not dry:
    for k, p in enumerate(parts):
        (box / f"part{k}.txt").write_text("".join(x + "\n" for x in p))
print(f"{len(ids)} tests in {n} copies, planned seconds per copy: {[round(x) for x in load]}")
PY

# ---- the run ---------------------------------------------------------------------------------
declare -a pids=()
for k in $(seq 0 $((N - 1))); do
  W="$BOX/w$k"
  if [ "$DRY_RUN" = 1 ]; then printf '+ (cd %s && uv run pytest -m slow --durations=0 @part%s.txt)\n' "$W" "$k"; continue; fi
  [ -s "$BOX/part$k.txt" ] || continue
  ( cd "$W/kernel/lean" && lake build Challenges >/dev/null 2>&1 || true
    cd "$W" && UV_PROJECT_ENVIRONMENT="$ROOT/.venv" uv run --frozen --no-sync pytest -m slow -q -p no:cacheprovider --durations=0 \
      "@$BOX/part$k.txt" > "$BOX/part$k.log" 2>&1 ) &
  pids+=("$!")
done
[ "$DRY_RUN" = 1 ] && exit 0

rc=0
for p in "${pids[@]}"; do wait "$p" || rc=1; done

# ---- the verdict, and the durations for the next plan ----------------------------------------
for k in $(seq 0 $((N - 1))); do
  [ -s "$BOX/part$k.txt" ] || continue
  printf '  copy %s: %s\n' "$k" "$(grep -E '(passed|failed|error)' "$BOX/part$k.log" | tail -1)"
done
grep -h -E '^(FAILED|ERROR) ' "$BOX"/part*.log | sed 's/^/  /' || true
python3 - "$N" "$BOX" <<'PY'
import json, pathlib, re, sys
n, box = int(sys.argv[1]), pathlib.Path(sys.argv[2])
unit = lambda i: i.split("[")[0] if re.search(r"[\s\\]", i) else i
try:
    dur = json.loads((box / "durations.json").read_text())
except (OSError, ValueError):
    dur = {}
new: dict[str, float] = {}
for k in range(n):
    log = box / f"part{k}.log"
    if log.exists():
        for m in re.finditer(r"^\s*([\d.]+)s (?:setup|call|teardown)\s+(\S+)", log.read_text(), re.M):
            new[unit(m.group(2))] = new.get(unit(m.group(2)), 0.0) + float(m.group(1))
dur.update({k: round(v, 2) for k, v in new.items()})
(box / "durations.json").write_text(json.dumps(dur, indent=1, sort_keys=True) + "\n")
PY
say "  copies: $N in $(( $(date +%s) - started )) s"
exit "$rc"
