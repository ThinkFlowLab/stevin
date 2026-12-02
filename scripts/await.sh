#!/usr/bin/env bash
# await.sh — wait until nothing matching a pattern is running any more, then say so.
#
# The hand-typed shape was `until ! pgrep -f "bin/pytest -m slow"; do sleep 20; done`,
# which from a tool shell waits for itself: the shell's own argv holds the pattern, so
# pgrep matches it and the loop never ends. stevin_pids in lib.sh drops this process, its
# ancestors, the helper doing the matching and every shell running with -c (see
# scripts/README.md, "Matching processes"); the built-in patterns spell their first
# letter as a class as a second guard.
#
# Waits only. It never kills anything.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/await.sh (slow|fast|driver|lean|PATTERN) [--tail FILE] [--lines N]
                        [--every S] [--timeout S] [--dry-run]

  slow|fast     the pytest suites        driver   any agents driver
  lean          lean/lake/comparator/nanoda       PATTERN  any pgrep -f regex

  --tail FILE   show the end of FILE once the wait is over
  --lines N     how many lines (default 8)
  --every S     poll interval in seconds (default 20)
  --timeout S   give up after S seconds and exit 2 (default 7200)
  --dry-run     print what it would watch, wait for nothing

exit: 0 nothing is running (any more) · 2 timed out
USAGE
}

WHAT=""; TAIL=""; LINES=8; EVERY=20; TIMEOUT=7200
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    --tail)    TAIL="${2:?--tail needs a file}"; shift 2 ;;
    --lines)   LINES="${2:?--lines needs a value}"; shift 2 ;;
    --every)   EVERY="${2:?--every needs a value}"; shift 2 ;;
    --timeout) TIMEOUT="${2:?--timeout needs a value}"; shift 2 ;;
    --*) die "await: unknown flag $1 (try --help)" ;;
    *) [ -z "$WHAT" ] || die "await: one pattern at a time"; WHAT="$1"; shift ;;
  esac
done
[ -n "$WHAT" ] || { usage; exit 1; }

HOW=line
case "$WHAT" in
  slow)   PATTERN='[b]in/pytest .*-m slow'; LABEL="the slow suite" ;;
  fast)   PATTERN='[b]in/pytest'          ; LABEL="a pytest run" ;;
  driver) PATTERN='[a]gents.driver'       ; LABEL="an agents driver" ;;
  lean)   PATTERN="$STEVIN_LEAN"; HOW=prog     ; LABEL="a kernel run (lean, lake, comparator, nanoda)" ;;
  *)      PATTERN="$WHAT"                 ; LABEL="$WHAT" ;;
esac

if [ "$DRY_RUN" = 1 ]; then
  printf '+ poll every %ss, up to %ss, for a process matching %q\n' "$EVERY" "$TIMEOUT" "$PATTERN"
  printf '  (stevin_pids: not us, not our ancestors, not the matcher, not a -c shell)\n'
  [ -n "$TAIL" ] && printf '+ tail -n %s %q\n' "$LINES" "$TAIL"
  exit 0
fi

start="$(date +%s)"
if ! stevin_running "$PATTERN" "$HOW"; then
  say "$(date '+%H:%M:%S') $LABEL: not running"
else
  say "$(date '+%H:%M:%S') waiting for $LABEL (pid $(stevin_pids "$PATTERN" "$HOW" | tr '\n' ' '))"
  while stevin_running "$PATTERN" "$HOW"; do
    if [ $(( $(date +%s) - start )) -ge "$TIMEOUT" ]; then
      warn "$(date '+%H:%M:%S') $LABEL still running after ${TIMEOUT}s, giving up on the wait"
      exit 2
    fi
    sleep "$EVERY"
  done
  say "$(date '+%H:%M:%S') $LABEL: done after $(( $(date +%s) - start ))s"
fi

if [ -n "$TAIL" ]; then
  if [ -f "$TAIL" ]; then section "$TAIL"; tail -n "$LINES" "$TAIL" | sed 's/^/  /'
  else warn "await: no such file $TAIL"; fi
fi
