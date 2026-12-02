#!/usr/bin/env bash
# mathlib.sh <dir> [--dry-run]: Mathlib at the kernel's toolchain, prebuilt from Mathlib's own cache, for this account:
# the Lake project kernel/lean requires Mathlib's packages from (through the link kernel/lean/mathlib-project, made by
# ./stevinctl from [kernel] mathlib_project). What ./stevinctl setup runs on a computer with nothing of Lean yet.
#
#   1. elan, Lean's toolchain manager, in ~/.elan, if it is not there (elan's own installer, with no default toolchain);
#   2. the toolchain kernel/lean/lean-toolchain names;
#   3. <dir>: a Lake project requiring Mathlib at the tag of that toolchain (hosted/mathlib-lakefile.toml), its packages
#      at the commits of the manifest kept for that toolchain (hosted/mathlib-manifest-<tag>.json, fetched one small
#      request each by hosted/lake-prefetch.sh), or resolved by `lake update` where there is none;
#   4. Mathlib's prebuilt files from its cache (`lake exe cache get`, asked twice: the second finishes what the first
#      dropped), then `lake build Mathlib` for the trace files the cache leaves unwritten and anything it did not bring.
#
# About 6 GB and a quarter of an hour on a good connection. Idempotent: a project whose Mathlib is already built is left
# as it is. hosted/provision-mathlib.sh does the same as root for every account of a hosted worker.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DIR="${1:?usage: kernel/tools/mathlib.sh <dir> [--dry-run]}"; DIR="${DIR/#\~/$HOME}"
DRY=0; [ "${2:-}" = "--dry-run" ] && DRY=1
TOOLCHAIN="$(cat "$ROOT/kernel/lean/lean-toolchain")"; TAG="${TOOLCHAIN#leanprover/lean4:}"
export PATH="$HOME/.elan/bin:$PATH"
say() { echo "mathlib: $*"; }

# built: its manifest and Mathlib's root module compiled (kernel/tools/setup.sh then checks from kernel/lean that nothing
# is out of date, with `lake build Mathlib --no-build`; a shared project another account owns cannot be asked here)
if [ -f "$DIR/lake-manifest.json" ] && [ -f "$DIR/.lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean" ]; then
  say "$DIR: Mathlib built"; exit 0
fi
say "$DIR: Mathlib $TAG for $TOOLCHAIN (about 6 GB)"
if [ "$DRY" = 1 ]; then
  say "would install elan if missing, the toolchain, the project, Mathlib's cache, and build its traces"; exit 0
fi
# 1, 2
if ! command -v elan >/dev/null; then
  say "elan, from elan.lean-lang.org, into ~/.elan"
  curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y --default-toolchain none --no-modify-path
fi
elan toolchain install "$TOOLCHAIN" >/dev/null
# 3
mkdir -p "$DIR"
sed "s/^rev = \".*\"/rev = \"$TAG\"/" "$ROOT/hosted/mathlib-lakefile.toml" > "$DIR/lakefile.toml"
echo "$TOOLCHAIN" > "$DIR/lean-toolchain"
if [ ! -f "$DIR/lake-manifest.json" ] && [ -f "$ROOT/hosted/mathlib-manifest-$TAG.json" ]; then
  cp "$ROOT/hosted/mathlib-manifest-$TAG.json" "$DIR/lake-manifest.json"
fi
if [ -f "$DIR/lake-manifest.json" ]; then bash "$ROOT/hosted/lake-prefetch.sh" "$DIR"; fi
cd "$DIR"
[ -f lake-manifest.json ] || lake update
# 4
for try in 1 2; do
  lake exe cache get && break
  say "cache get: try $try of 2 left files missing"
done
lake build Mathlib
ls .lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean >/dev/null
say "$DIR: Mathlib $TAG built"
