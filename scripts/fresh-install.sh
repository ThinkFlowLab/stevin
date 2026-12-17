#!/usr/bin/env bash
# scripts/fresh-install.sh [--branch B] [--source REPO] [--dir D] [--port-offset N] [--key-file F] [--prefetch] [--keep] [--dry-run]
#
# The basic install as a stranger gets it (R-96): a clean clone of a branch, `./stevinctl setup --tier 2` under a HOME of
# its own (so that no elan, Mathlib, uv cache, Go module or key of this account is reused), then the whole of c1 through
# the certificate check against the kernel it set up (tests/test_c1_replay.py, `heavy`). Every step's seconds and the
# disk it took are printed, and whatever setup left in the HOME outside the clone (a self-contained installation keeps
# all of it in the clone's local/).
#
# It changes nothing of this account: everything is under --dir (default ~/stevin-fresh), and the installation listens
# at the ports moved by --port-offset (default 1300) so that it meets no other installation on this machine. The key
# file is copied in. --keep leaves it running; else it is stopped at the end (the directory stays, for a second run,
# which then measures an install over an existing one). Downloads about 7 GB the first time.
#
# --prefetch: as a virtual machine's image is built, `./stevinctl setup --prefetch` first (the downloads and builds,
# before any configuration), then the setup with the key over it, each timed: the second is what a person waits for
# at the image's first launch.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
BRANCH="$(git rev-parse --abbrev-ref HEAD)"; SOURCE="$(git rev-parse --show-toplevel)"; DIR="$HOME/stevin-fresh"
OFFSET=1300; KEY="$HOME/.apikeys/openrouter_ai"; KEEP=0; PREFETCH=0
while [ $# -gt 0 ]; do case "$1" in
  --branch) BRANCH="$2"; shift 2 ;; --source) SOURCE="$2"; shift 2 ;; --dir) DIR="$2"; shift 2 ;;
  --port-offset) OFFSET="$2"; shift 2 ;; --key-file) KEY="$2"; shift 2 ;; --keep) KEEP=1; shift ;; --prefetch) PREFETCH=1; shift ;;
  --dry-run) DRY_RUN=1; shift ;; --help|-h) sed -n 2,16p "$0"; exit 0 ;; *) die "unknown argument $1" ;;
esac; done
[ -r "$KEY" ] || die "no key at $KEY (--key-file)"
H="$DIR/home"; C="$H/stevin"
t() { date +%s; }
step_t=$(t)
lap() { local now; now=$(t); say "   … $(( now - step_t )) s"; step_t=$now; }
# the fresh HOME: this account's PATH for git, curl, uv and go, nothing of its HOME's tools or caches, and no elan
# the session's user bus stays: the kernel and the sandbox confine every run in a transient unit of the user's systemd
in_fresh() { (cd "$C" && env -i HOME="$H" USER="$USER" LOGNAME="$USER" TERM=dumb LANG=C.UTF-8 \
  XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}" \
  PATH="$(dirname "$(command -v uv)"):$(dirname "$(command -v go)"):/usr/local/bin:/usr/bin:/bin" "$@"); }

section "a clean clone of $BRANCH from $SOURCE into $C"
if [ ! -d "$C/.git" ]; then run git clone --quiet --branch "$BRANCH" "$SOURCE" "$C"
else run git -C "$C" fetch --quiet origin "$BRANCH" && run git -C "$C" checkout --quiet -B "$BRANCH" FETCH_HEAD; fi
run install -m 600 "$KEY" "$H/key"
# the ports, moved off every other installation of this machine; the one line a stranger would not need. With
# --prefetch it is written after the prefetch, which, as in an image's build, runs with no configuration at all.
ports() {
  if [ "$DRY_RUN" = 0 ] && ! grep -q '^\[instance\]' "$C/config/endpoints.local.toml" 2>/dev/null; then
    # local/, as the first setup of a clone without a configuration makes it (./stevinctl): this one is written first
    mkdir -p "$C/local"
    in_fresh python3 -m server.install config --model-service openrouter >/dev/null
    printf '\n[instance]\nport_offset = %s\n' "$OFFSET" >> "$C/config/endpoints.local.toml"
  fi
}
[ "$PREFETCH" = 1 ] || ports
lap

start=$(t)
if [ "$PREFETCH" = 1 ]; then
  section "./stevinctl setup --prefetch"
  run in_fresh ./stevinctl setup --prefetch
  prefetched=$(( $(t) - start ))
  lap
  # what --prefetch must not have written: the configuration beyond the ports' line, a key, a consent
  [ "$DRY_RUN" = 1 ] || { [ ! -f "$C/config/consent.toml" ] && [ -z "$(ls -A "$C/local/keys" 2>/dev/null)" ] \
    && [ ! -f "$C/config/endpoints.local.toml" ] || die "--prefetch wrote a configuration, a consent or a key"; }
  ports
fi
section "./stevinctl setup --tier 2 --key-file … --no-start"
run in_fresh ./stevinctl setup --tier 2 --model-service openrouter --key-file "$H/key" --no-start
lap
section "./stevinctl start"
run in_fresh ./stevinctl start
lap
total=$(( $(t) - start ))

section "c1 through the certificate check against this installation's kernel"
# the kernel answers once its self-test passed; `start` waits up to five minutes for it, this as long again
# read with this checkout's code: the branch installed may be older than it
kport="$(cd "$ROOT" && python3 -m server.config --root "$C" get kernel.port 2>/dev/null || echo 0)"
[ "$DRY_RUN" = 1 ] || for _ in $(seq 1 60); do curl -s --max-time 3 -o /dev/null "http://127.0.0.1:$kport/info" && break; sleep 5; done
# with the installation's own uv cache, as ./stevinctl gives its processes: a cache in the HOME would be this test's
run in_fresh env XDG_CACHE_HOME="$C/local/cache" uv run pytest -q -m heavy tests/test_c1_replay.py
lap

section "what it took"
if [ "$DRY_RUN" = 0 ]; then
  [ "$PREFETCH" = 1 ] && say "prefetch: ${prefetched} s; then setup and start: $(( total - prefetched )) s"
  say "setup and start: ${total} s"
  du -sh "$C/local/"* "$C" 2>/dev/null || true
  outside="$(cd "$H" && find . -mindepth 1 -maxdepth 4 -not -path './stevin' -not -path './stevin/*' -not -name key | sort)"
  say "in the HOME outside the clone: ${outside:-nothing}"
  in_fresh ./stevinctl --version
fi
[ "$KEEP" = 1 ] || run in_fresh ./stevinctl stop
