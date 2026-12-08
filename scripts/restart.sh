#!/usr/bin/env bash
# restart.sh — bring the workspace's services back up after a code change, and wait
# until they answer.
#
# `./stevinctl start` already restarts a service whose sources changed since it started, but
# it does not stop the page drivers first (a driver started before the change keeps
# running the old code in its own process) and it does not wait for the workspace
# server to answer. That pair — `./stevinctl agents stop; timeout 300 ./stevinctl start` and then
# poll — is what was typed by hand. Idempotent: run it twice and the second run finds
# everything up and changes nothing.
#
# This one CHANGES STATE: it stops drivers and starts services. --dry-run shows it all
# without doing any of it.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/restart.sh [--keep-drivers] [--timeout S] [--wait S] [--status] [--dry-run]

  --keep-drivers  leave the page drivers alone (default: stop them first, so none
                  outlives the change; the server starts a fresh one at the next tap)
  --timeout S     wall clock for ./stevinctl start (default 300)
  --wait S        how long to wait for the workspace server to answer (default 60)
  --status        do nothing, just report what is up (read-only)
  --dry-run       print every command, run none
USAGE
}

KEEP=0; TIMEOUT=300; WAIT=60; STATUS_ONLY=0
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    --keep-drivers) KEEP=1; shift ;;
    --timeout) TIMEOUT="${2:?--timeout needs a value}"; shift 2 ;;
    --wait)    WAIT="${2:?--wait needs a value}"; shift 2 ;;
    --status)  STATUS_ONLY=1; shift ;;
    *) die "restart: unknown argument $1 (try --help)" ;;
  esac
done

SERVER_PORT="$(port server)"
# no fallback to 8765: in a worktree slot that would ask the account's main installation and report it
[ -n "$SERVER_PORT" ] || die "restart: the configuration does not load here (uv run python -c 'import server.config as c; c.load_config()')"
answers() { curl -s -o /dev/null --max-time 3 "http://127.0.0.1:$SERVER_PORT/api/status"; }

if [ "$STATUS_ONLY" = 1 ]; then
  section "services"
  for n in server kernel sandbox proxy egress; do
    p="$(pid_of "$n")"
    if [ -n "$p" ]; then say "  $n: pid $p, up $(elapsed "$p")"; else say "  $n: not running"; fi
  done
  section "drivers"
  found=0
  for f in .run/agents-*.pid; do
    [ -f "$f" ] || continue; found=1
    n="$(basename "$f" .pid)"; p="$(pid_of "$n")"
    if [ -n "$p" ]; then say "  $n: pid $p, up $(elapsed "$p")"; else say "  $n: stale pid file"; fi
  done
  [ "$found" = 1 ] || say "  none"
  section "workspace server"
  if answers; then say "  answering on http://127.0.0.1:$SERVER_PORT/"; else say "  not answering"; fi
  exit 0
fi

if [ "$KEEP" = 0 ]; then
  section "drivers"
  run ./stevinctl agents stop
fi

section "services (timeout ${TIMEOUT}s)"
if [ "$DRY_RUN" = 1 ]; then
  printf '+ %s\n' "timeout $TIMEOUT ./stevinctl start"
  printf '+ %s\n' "poll http://127.0.0.1:$SERVER_PORT/api/status for up to ${WAIT}s"
  printf '+ %s\n' "./stevinctl status"
  exit 0
fi

set +e
timeout "$TIMEOUT" ./stevinctl start
code=$?
set -e
[ "$code" = 124 ] && warn "restart: ./stevinctl start hit its ${TIMEOUT}s wall clock"

section "waiting for the workspace server"
start="$(date +%s)"
until answers; do
  if [ $(( $(date +%s) - start )) -ge "$WAIT" ]; then
    warn "  not answering after ${WAIT}s; see logs/server.log"
    tail -n 5 logs/server.log 2>/dev/null | sed 's/^/  /' || true
    exit 1
  fi
  sleep 2
done
say "  answering after $(( $(date +%s) - start ))s on http://127.0.0.1:$SERVER_PORT/"

section "status"
./stevinctl status
