#!/usr/bin/env bash
# Every git package a Lake manifest names, fetched at its exact commit with one small request each, before Lake looks
# (for a restricted zone: Lake v4.35.0 fetches a new dependency with `git fetch --filter=tree:0` and its checkout then
# asks for every directory and file of Mathlib in one request of 226 KB, which a zone's web proxy may refuse with
# HTTP 403 whether over HTTP/2 or HTTP/1.1). Lake skips a package already at its manifest's commit
# (Lake/Load/Materialize.lean, materializeGitRepo), so after this it fetches nothing. A package at its commit is left as
# it is; one that is not (an interrupted earlier try) is fetched again.
#
#   bash hosted/lake-prefetch.sh <Lake project directory>      (as the project's owner; reads its lake-manifest.json)
#
# An owner who cannot read this checkout (provision-mathlib.sh's account lean) gets the script on standard input, where it
# has no path to find server/config.py by: the caller then gives the packages in LAKE_PACKAGES, as `lake-packages` prints them.
set -euo pipefail
DIR="${1:?the Lake project directory}"
[ -n "${LAKE_PACKAGES+given}" ] || HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
[ -f lake-manifest.json ] || { echo "no lake-manifest.json in $DIR"; exit 1; }
if [ -n "${LAKE_PACKAGES+given}" ]; then PKGS="$LAKE_PACKAGES"
else PKGS="$(python3 -I "$HERE/../server/config.py" lake-packages .)"; fi
while read -r dir name url rev; do
  [ -n "$name" ] || continue
  repo="$dir/$name"
  if [ "$(git -C "$repo" rev-parse HEAD 2>/dev/null || true)" = "$rev" ]; then echo "$name: at ${rev:0:12}"; continue; fi
  rm -rf "$repo"; mkdir -p "$repo"
  git -C "$repo" init -q
  git -C "$repo" remote add origin "$url"
  t0=$(date +%s)
  git -C "$repo" fetch -q --depth 1 origin "$rev"
  git -C "$repo" checkout -q --detach "$rev"
  echo "$name: fetched ${rev:0:12} from $url in $(( $(date +%s) - t0 )) s ($(du -sh "$repo" | cut -f1))"
done <<< "$PKGS"
