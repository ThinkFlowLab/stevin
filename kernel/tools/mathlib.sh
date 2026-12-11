#!/usr/bin/env bash
# mathlib.sh <dir> [--dry-run]: Mathlib at the kernel's toolchain, prebuilt from Mathlib's own cache, for this account:
# the Lake project kernel/lean requires Mathlib's packages from (through the link kernel/lean/mathlib-project, made by
# ./stevinctl from [kernel] mathlib_project). What ./stevinctl setup runs on a computer with nothing of Lean yet.
#
#   1. elan, Lean's toolchain manager, if there is none (elan's own installer, with no default toolchain), into
#      $ELAN_HOME: the folder's local/elan in a self-contained installation (./stevinctl), else ~/.elan;
#   2. the toolchain kernel/lean/lean-toolchain names;
#   3. <dir>: a Lake project requiring Mathlib at the tag of that toolchain (hosted/mathlib-lakefile.toml), its packages
#      at the commits of the manifest kept for that toolchain (hosted/mathlib-manifest-<tag>.json, fetched one small
#      request each by hosted/lake-prefetch.sh), or resolved by `lake update` where there is none;
#   4. Mathlib's prebuilt files from its cache (`lake exe cache get`, asked twice: the second finishes what the first
#      dropped), then `lake build Mathlib` for the trace files the cache leaves unwritten and anything it did not bring.
#
# About 6 GB and a quarter of an hour on a good connection. Idempotent: a project whose Mathlib is already built is left
# as it is; one this script made counts as built only once `lake build Mathlib` has passed here (the marker
# .stevin-mathlib-built), so that a download stopped half-way goes on at the next run. It writes only into a directory that is missing, empty or its own (the marker .stevin-mathlib, or the
# lakefile it writes): a Lean project of someone else's is never rewritten (`server/install.py` mathlib_problem says
# before step 1's downloads whether one can be used as it is). hosted/provision-mathlib.sh does the same as root for every account of a hosted worker.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DIR="${1:?usage: kernel/tools/mathlib.sh <dir> [--dry-run]}"; DIR="${DIR/#\~/$HOME}"
DRY=0; [ "${2:-}" = "--dry-run" ] && DRY=1
TOOLCHAIN="$(cat "$ROOT/kernel/lean/lean-toolchain")"; TAG="${TOOLCHAIN#leanprover/lean4:}"
export ELAN_HOME="${ELAN_HOME:-$HOME/.elan}"
export PATH="$ELAN_HOME/bin:$PATH"
say() { echo "mathlib: $*"; }

# built: a project this script made, once `lake build Mathlib` passed here and wrote DONE with the tag. Mathlib's root
# module is no sign of it: the cache unpacks its files in the order they arrive, and Mathlib.olean may come among the
# first of 9 000, so a download stopped half-way would pass. A project setup did not make (--mathlib, a hosted worker's
# shared one) is taken as built by its manifest and root module, as before (kernel/tools/setup.sh then checks from
# kernel/lean that nothing is out of date, with `lake build Mathlib --no-build`; a shared project another account owns
# cannot be asked here)
DONE="$DIR/.stevin-mathlib-built"
if [ -f "$DIR/.stevin-mathlib" ]; then
  [ "$(cat "$DONE" 2>/dev/null)" = "$TAG" ] && { say "$DIR: Mathlib built"; exit 0; }
elif [ -f "$DIR/lake-manifest.json" ] && [ -f "$DIR/.lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean" ]; then
  say "$DIR: Mathlib built"; exit 0
fi
say "$DIR: Mathlib $TAG for $TOOLCHAIN (about 6 GB)"
if [ "$DRY" = 1 ]; then
  say "would install elan if missing, the toolchain, the project, Mathlib's cache, and build its traces"; exit 0
fi
LAKEFILE="$(sed "s/^rev = \".*\"/rev = \"$TAG\"/" "$ROOT/hosted/mathlib-lakefile.toml")"
if [ -d "$DIR" ] && [ -n "$(ls -A "$DIR")" ] && [ ! -f "$DIR/.stevin-mathlib" ] \
   && [ "$(cat "$DIR/lakefile.toml" 2>/dev/null)" != "$LAKEFILE" ]; then
  say "$DIR is not empty and setup did not make it: left as it is. Give --mathlib an empty directory, or a project"
  say "whose Mathlib is built for $TOOLCHAIN"
  exit 1
fi
# 1, 2
if ! command -v elan >/dev/null; then
  say "elan, from elan.lean-lang.org, into $ELAN_HOME"
  # fetched before it runs, so that a refusal says the URL (curl alone gives only the status)
  init="$(mktemp)"; u=https://elan.lean-lang.org/elan-init.sh
  curl -sSf -o "$init" "$u" || { say "elan: $u could not be downloaded (curl exit $?)"; rm -f "$init"; exit 1; }
  sh "$init" -y --default-toolchain none --no-modify-path; rm -f "$init"
fi
elan toolchain install "$TOOLCHAIN" >/dev/null
# 3
# a project setup made for another toolchain (Stevin updated to a release on a newer Lean): its manifest pins Mathlib's
# commits for that toolchain, so it goes, and the one for this toolchain, or `lake update`, takes its place below
if [ -f "$DIR/.stevin-mathlib" ] && [ -f "$DIR/lean-toolchain" ] && [ "$(cat "$DIR/lean-toolchain")" != "$TOOLCHAIN" ]; then
  say "$DIR: Mathlib for $(cat "$DIR/lean-toolchain") is replaced by Mathlib $TAG"
  rm -f "$DIR/lake-manifest.json"
fi
mkdir -p "$DIR"
echo "made by Stevin's kernel/tools/mathlib.sh: it may write here" > "$DIR/.stevin-mathlib"
printf '%s\n' "$LAKEFILE" > "$DIR/lakefile.toml"
echo "$TOOLCHAIN" > "$DIR/lean-toolchain"
if [ ! -f "$DIR/lake-manifest.json" ] && [ -f "$ROOT/hosted/mathlib-manifest-$TAG.json" ]; then
  cp "$ROOT/hosted/mathlib-manifest-$TAG.json" "$DIR/lake-manifest.json"
fi
if [ -f "$DIR/lake-manifest.json" ]; then bash "$ROOT/hosted/lake-prefetch.sh" "$DIR"; fi
cd "$DIR"
[ -f lake-manifest.json ] || lake update
# 4
rm -f "$DONE"
for try in 1 2; do
  lake exe cache get && break
  say "cache get: try $try of 2 left files missing"
done
lake build Mathlib
ls .lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean >/dev/null
echo "$TAG" > "$DONE"
say "$DIR: Mathlib $TAG built"
