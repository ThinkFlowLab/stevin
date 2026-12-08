#!/usr/bin/env bash
# constants.sh [--dry-run]: Lean's own list of every constant of the pinned Mathlib with its signature,
# search/data/constants.jsonl.gz, which the Lemma retriever's index takes the generated names from (kernel/mathlib_index.py).
# Built by Lean in the Mathlib project [kernel] mathlib_project names (search/vm/DumpConstants.lean), in parts side by side:
# one part per two cores, at most one per 8 GB of memory (each Lean holds Mathlib's environment, about 5 GB), at most 32.
# Sixteen parts take about 8 minutes; a laptop's two or three, an hour or more. No model wrote any of it, so it runs
# unconfined. Setup runs it only when the release's file cannot be downloaded (config/indexes.toml). Idempotent: an
# existing file is kept.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$ROOT/search/data/constants.jsonl.gz"
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
[ "${1:-}" = "--help" ] && { sed -n 2,8p "$0"; exit 0; }
project="$(cd "$ROOT" && python3 -c "import sys; sys.path.insert(0, '.'); from server.config import load_config; print(load_config()['kernel']['mathlib_project'])")"
project="${project/#\~/$HOME}"
[ -f "$project/lake-manifest.json" ] || { echo "constants: no Mathlib project at $project ([kernel] mathlib_project)"; exit 1; }
[ -s "$OUT" ] && { echo "constants: $OUT is there"; exit 0; }
n=$(( $(nproc) / 2 )); m=$(( $(awk '/MemTotal/ { print int($2 / 1048576) }' /proc/meminfo) / 8 ))
(( n > m )) && n=$m; (( n > 32 )) && n=32; (( n < 1 )) && n=1
work="$ROOT/.run/constants"
echo "constants: $n parts side by side in $project, into $work"
[ "$DRY" = 1 ] && exit 0
export PATH="${ELAN_HOME:-$HOME/.elan}/bin:$PATH"
mkdir -p "$work" "$(dirname "$OUT")" && rm -f "$work"/*
cd "$project"
for p in $(seq 0 $(( n - 1 ))); do
  STEVIN_PARTS=$n STEVIN_PART=$p STEVIN_OUT="$work/constants-$p.jsonl" lake env lean "$ROOT/search/vm/DumpConstants.lean" > "$work/dump-$p.log" 2>&1 &
done
wait
[ "$(grep -l 'constants written' "$work"/dump-*.log | wc -l)" = "$n" ] || { tail -n 3 "$work"/dump-*.log; exit 1; }
cat "$work"/constants-*.jsonl | gzip -c > "$OUT.part" && mv "$OUT.part" "$OUT"
echo "constants: $(zcat "$OUT" | wc -l) constants in $OUT"
rm -rf "$work"
