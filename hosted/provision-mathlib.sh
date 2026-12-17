#!/bin/bash
# provision-mathlib.sh <toolchain-version> [--dry-run]: a shared Mathlib project for another toolchain beside the ones
# there are, /srv/stevin/mathlib-<version>, owned by lean and read-only to everyone else, exactly as step 2 of
# provision-worker.sh makes /srv/stevin/mathlib (the old one stays for the accounts not
# yet moved and for re-checks of certificates graded with it). Run as root: sudo bash hosted/provision-mathlib.sh v4.35.0
# Idempotent; checks the disk first (about 6 GB).
set -euo pipefail
V="${1:?usage: provision-mathlib.sh <toolchain version, e.g. v4.35.0> [--dry-run]}"
DRY=0; [ "${2:-}" = "--dry-run" ] && DRY=1
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="/srv/stevin/mathlib-$V"
put() { local t; t="$(mktemp)"; cat > "$t"; install -o "$1" -g "$1" -m "$2" "$t" "$3"; local rc=$?; rm -f "$t"; return $rc; }
case "$V" in v4.*) ;; *) echo "not a toolchain version: $V" >&2; exit 2 ;; esac
free_gb=$(df -BG --output=avail /srv | tail -1 | tr -dc 0-9)
echo "$DIR: Mathlib $V for leanprover/lean4:$V; ${free_gb} GB free on /srv"
[ "$free_gb" -ge 20 ] || { echo "less than 20 GB free on /srv; stopping" >&2; exit 1; }
if [ "$DRY" = 1 ]; then echo "would make $DIR as lean, fetch Mathlib $V's cache, build its traces"; exit 0; fi
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
install -d -o lean -g lean -m 0755 "$DIR"
sed "s/^rev = \".*\"/rev = \"$V\"/" "$HERE/mathlib-lakefile.toml" | put lean 0644 "$DIR/lakefile.toml"
echo "leanprover/lean4:$V" | put lean 0644 "$DIR/lean-toolchain"
# Mathlib's packages fetched at their commits before Lake looks (hosted/lake-prefetch.sh: in a restricted zone
# the web proxy may refuse Lake's own fetch of Mathlib), from the manifest kept here for this version; Lake then fetches
# nothing. A version without one is resolved by `lake update` below, as before.
if [ ! -f "$DIR/lake-manifest.json" ] && [ -f "$HERE/mathlib-manifest-$V.json" ]; then
  put lean 0644 "$DIR/lake-manifest.json" < "$HERE/mathlib-manifest-$V.json"
fi
if [ -f "$DIR/lake-manifest.json" ]; then
  # lean cannot read this checkout: the script comes on its standard input, and the packages are read here, as root
  pkgs="$(python3 -I "$HERE/../server/config.py" lake-packages "$DIR")"
  runuser -u lean -- env HOME=/srv/stevin/lean-home USER=lean LOGNAME=lean LAKE_PACKAGES="$pkgs" \
    bash -s "$DIR" < "$HERE/lake-prefetch.sh"
fi
# Through a web proxy, Mathlib's cache tool takes eight files at a time instead of curl's fifty: curl reads the lean
# account's ~/.curlrc beside the tool's own settings.
if [ -n "${https_proxy:-}${HTTPS_PROXY:-}" ]; then
  echo "parallel-max = 8" | put lean 0644 /srv/stevin/lean-home/.curlrc
fi
runuser -u lean -- env HOME=/srv/stevin/lean-home USER=lean LOGNAME=lean DIR="$DIR" bash -lc '
  [ -x ~/.elan/bin/elan ] || curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y --default-toolchain none
  export PATH=$HOME/.elan/bin:$PATH
  cd "$DIR" && { [ -f lake-manifest.json ] || lake update; } || exit 1
  # The cache of Mathlib, unless the web proxy turns its files away (in a zone the proxy may answer with a 302 to its own
  # warning page, which the cache tool, following redirects to https only, counts as a failure and retries five times
  # per file, hours for a few thousand files). One file is asked first; when it does not come as
  # itself, or STEVIN_MATHLIB_CACHE=off, the cache is skipped and the build below compiles Mathlib from its sources.
  probe="$(curl -sS -o /dev/null --max-time 30 -w "%{http_code} %{redirect_url}" \
    https://cache.mathlib.org/mathlib4-master/f/06cb3a32c06401de.ltar 2>&1 || true)"
  if [ "${STEVIN_MATHLIB_CACHE:-on}" = off ]; then echo "Mathlib cache: off (STEVIN_MATHLIB_CACHE=off): built from source"
  # skipped on a redirect (the proxy warning page) or no answer at all; any other answer (a 404 for a file since
  # pruned, say) leaves the decision to the cache tool itself
  elif [[ "${probe%% *}" =~ ^(3..|000)$ ]]; then echo "Mathlib cache: a file came as \"$probe\", not itself: skipped, built from source"
  else
    # the cache fetches only what is still missing, so a second try finishes what a proxy dropped
    for try in 1 2; do
      lake exe cache get && break
      echo "cache get: try $try of 2 left files missing"
    done
  fi
  # the trace files the cache leaves unwritten, written once by their owner (provision-worker.sh step 2),
  # and whatever the cache did not bring
  lake build Mathlib && ls .lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean'
chmod -R a+rX,go-w "$DIR"
echo "done: $DIR ($(du -sh "$DIR" | cut -f1)); point [worker] mathlib_project at it when the accounts move"
