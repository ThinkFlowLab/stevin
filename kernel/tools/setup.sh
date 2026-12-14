#!/usr/bin/env bash
# Idempotent setup of the certificate-check toolchain:
#   comparator (leanprover, tag matching kernel/lean/lean-toolchain) + its lean4export,
#   landrun (Landlock sandbox, Go), nanoda (external Rust kernel), and a first build of the
#   challenge library. Prints a summary block. Safe to re-run.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
LEAN_PROJ="${LEAN_PROJ:-$ROOT/kernel/lean}"
TOOLCHAIN="$(cat "$LEAN_PROJ/lean-toolchain")"
TAG="${TOOLCHAIN#leanprover/lean4:}"
summary=()
note() { echo "== $*"; summary+=("$*"); }
t() { date +%s.%N; }
elapsed() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.1f", b - a }'; }

# From v4.35.0 the certificate check is the toolchain's own `lake comparator`: comparator, lean4export and
# nanoda come with it and are not built here; landrun stays for the compile turns and builds. An earlier kernel project
# kept for re-checks (kernel/lean-v4.34.1) uses the comparator built here before: LEAN_PROJ=kernel/lean-v4.34.1 builds it.
MINOR="$(echo "$TAG" | sed -n 's/^v4\.\([0-9]*\).*/\1/p')"
LAKE=0; [ -n "$MINOR" ] && [ "$MINOR" -ge 35 ] && LAKE=1
if [ "$LAKE" = 1 ]; then
  note "certificate check: lake comparator of $TOOLCHAIN (its exporter and checkers ship with the toolchain)"
  if command -v bwrap >/dev/null; then note "bwrap: $(bwrap --version)"; else note "bwrap MISSING: lake comparator cannot run (apt install bubblewrap)"; fi
fi

if [ "$LAKE" != 1 ]; then
# ---- comparator + lean4export ------------------------------------------------------------
cd "$HERE"
if [ ! -d comparator/.git ]; then git clone --quiet https://github.com/leanprover/comparator comparator; fi
cd comparator
git fetch --quiet --tags origin
# A toolchain without a comparator tag of its own (v4.34.1, a patch release): the commit named in pins.env here, built
# with our toolchain, since lean4export must read oleans of exactly the Lean that wrote them. The certificate's
# environment names the commits and the toolchain (kernel/env.py).
# shellcheck disable=SC1091
[ -f "$HERE/pins.env" ] && . "$HERE/pins.env"
if git rev-parse --quiet --verify "refs/tags/$TAG" >/dev/null; then
  git checkout --quiet "$TAG"
elif [ -n "${COMPARATOR_REV:-}" ] && [ "${COMPARATOR_TOOLCHAIN:-}" = "$TOOLCHAIN" ]; then
  if [ "$(git rev-parse HEAD)" != "$COMPARATOR_REV" ] || [ "$(cat lean-toolchain)" != "$TOOLCHAIN" ]; then
    git checkout --quiet -- lean-toolchain 2>/dev/null || true
    git checkout --quiet "$COMPARATOR_REV" && echo "$TOOLCHAIN" > lean-toolchain
    rm -rf .lake/packages/lean4export .lake/build     # cloned again at the revision comparator's manifest pins ($LEAN4EXPORT_REV)
  fi
else
  note "comparator: no tag $TAG and no pin for it in kernel/tools/pins.env"; exit 1
fi
note "comparator at $(git describe --tags --always) (toolchain $(cat lean-toolchain))"
t0=$(t); lake build 2>&1 | tail -3; note "comparator lake build: $(elapsed "$t0" "$(t)") s, exit ${PIPESTATUS[0]}"
[ -z "${LEAN4EXPORT_REV:-}" ] || [ "${COMPARATOR_TOOLCHAIN:-}" != "$TOOLCHAIN" ] || [ "$(git describe --tags --exact-match 2>/dev/null)" = "$TAG" ] \
  || { [ "$(git -C .lake/packages/lean4export rev-parse HEAD)" = "$LEAN4EXPORT_REV" ] || { note "lean4export is not at $LEAN4EXPORT_REV"; exit 1; }
       echo "$TOOLCHAIN" > .lake/packages/lean4export/lean-toolchain; }        # it must read oleans of exactly our Lean
( cd .lake/packages/lean4export && t0=$(t) && lake build 2>&1 | tail -2 && echo "lean4export build: $(elapsed "$t0" "$(t)") s" )
COMPARATOR="$HERE/comparator/.lake/build/bin/comparator"
LEAN4EXPORT="$HERE/comparator/.lake/packages/lean4export/.lake/build/bin/lean4export"
[ -x "$COMPARATOR" ] && note "comparator binary: $COMPARATOR" || note "comparator binary MISSING"
[ -x "$LEAN4EXPORT" ] && note "lean4export binary: $LEAN4EXPORT" || note "lean4export binary MISSING"

fi

# ---- landrun ------------------------------------------------------------------------------
# landrun into $GOPATH/bin: the folder's local/go in a self-contained installation (./stevinctl), else ~/go
export GOTOOLCHAIN=auto GOBIN="${GOPATH:-$HOME/go}/bin" GOFLAGS=-mod=mod
# every go command writes Go's telemetry under the user's config directory: in a self-contained installation that is
# the folder's local/config, the person's own `go env -w` settings (GOENV) still read from where they are
case "$GOBIN" in
  "$ROOT"/local/*) go() { GOENV="${XDG_CONFIG_HOME:-$HOME/.config}/go/env" XDG_CONFIG_HOME="$ROOT/local/config" command go "$@"; } ;;
esac
# shellcheck disable=SC1091
. "$HERE/pins.env"
if [ ! -x "$GOBIN/landrun" ] || ! "$GOBIN/landrun" --version 2>/dev/null | grep -q " ${LANDRUN_VERSION#v}\$"; then
  t0=$(t); go install "github.com/zouuup/landrun/cmd/landrun@$LANDRUN_VERSION" 2>&1 | tail -3; echo "go install landrun $LANDRUN_VERSION: $(elapsed "$t0" "$(t)") s"
fi
LANDRUN="$GOBIN/landrun"
if [ -x "$LANDRUN" ]; then
  # The flags comparator itself passes (Main.lean, buildLandrunArgs). Without --best-effort landrun refuses a kernel whose
  # Landlock ABI is below the newest, and --ro alone grants no exec, so without them this test fails while the
  # service uses landrun anyway. Rules must also bite: /etc/hostname is not granted, so reading it has to fail. A
  # directory given read-write, as every Lean run has one (/dev/shm), carries Landlock's `refer` right, which a kernel
  # below 5.19 lacks; best effort then applies no rule at all, so the test grants one as the service does.
  if "$LANDRUN" --best-effort --ldd --add-exec --rox /usr --rw /dev/shm -- /bin/true >/dev/null 2>&1 \
     && ! "$LANDRUN" --best-effort --ldd --add-exec --rox /usr --rw /dev/shm -- /usr/bin/cat /etc/hostname >/dev/null 2>&1; then
    note "landrun: $LANDRUN, Landlock file rules hold under this kernel ($(uname -r)); the kernel service's own self-test (GET /info, sandbox) is the authority"
  else note "landrun: $LANDRUN present but FAILED smoke test: Landlock's rules do not hold under this kernel ($(uname -r)), so no Lean run can be confined and nothing can become proved"; LANDRUN_FAILED=1; fi
else note "landrun: MISSING (go install failed)"; LANDRUN_FAILED=1; fi

if [ "$LAKE" != 1 ]; then
# ---- nanoda -------------------------------------------------------------------------------
cd "$HERE"
if [ ! -d nanoda_lib/.git ]; then git clone --quiet https://github.com/ammkrn/nanoda_lib nanoda_lib; fi
cd nanoda_lib
# the commit of pins.env, so that every installation re-checks with the nanoda that graded the certificates
if [ "$(git rev-parse HEAD)" != "$NANODA_REV" ]; then
  git fetch --quiet origin && git checkout --quiet --detach "$NANODA_REV" || { note "nanoda: commit $NANODA_REV not found"; exit 1; }
fi
t0=$(t); cargo build --release 2>&1 | tail -2; note "nanoda cargo build: $(elapsed "$t0" "$(t)") s, exit ${PIPESTATUS[0]}, version $(grep -m1 '^version' Cargo.toml)"
NANODA="$HERE/nanoda_lib/target/release/nanoda_bin"
# its commit beside the binary, for a machine that gets the binary without the checkout (kernel/env.py, invariant 5)
[ -x "$NANODA" ] && echo "$(git rev-parse HEAD) $(git remote get-url origin)" > "$NANODA.commit"
[ -x "$NANODA" ] && note "nanoda binary: $NANODA" || note "nanoda binary MISSING"

# ---- comparator self-tests (its own tests/projects) -----------------------------------------
cd "$HERE/comparator"
export COMPARATOR_LANDRUN="${LANDRUN:-$HERE/comparator/scripts/fake-landrun.sh}" COMPARATOR_LEAN4EXPORT="$LEAN4EXPORT" COMPARATOR_NANODA="$NANODA"
if [ -f runtests.lean ]; then
  t0=$(t); lake env lean --run runtests.lean > "$HERE/comparator-selftest.log" 2>&1; rc=$?
  note "comparator self-tests: exit $rc in $(elapsed "$t0" "$(t)") s (log kernel/tools/comparator-selftest.log)"
fi

fi

# ---- kernel project: must find Mathlib prebuilt, never rebuild it ---------------------------
cd "$LEAN_PROJ"
command -v lake >/dev/null || { note "kernel/lean: no lake on PATH (${ELAN_HOME:-$HOME/.elan}/bin)"; exit 1; }
if lake build Mathlib --no-build >/dev/null 2>&1; then note "kernel/lean: Mathlib found prebuilt via path requires"
else note "kernel/lean: Mathlib NOT up to date under path requires; STOP and switch layout (plan: manifest + symlink)"; exit 1; fi
t0=$(t); lake build Challenges 2>&1 | tail -3; note "kernel/lean lake build Challenges: $(elapsed "$t0" "$(t)") s, exit ${PIPESTATUS[0]}"

echo; echo "---- summary ----"; printf '%s\n' "${summary[@]}"
# a kernel that cannot confine Lean answers 503 forever; setup stops here instead of seeming to finish
[ "${LANDRUN_FAILED:-0}" = 0 ] || exit 1
