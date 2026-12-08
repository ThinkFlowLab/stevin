#!/usr/bin/env bash
# resources.sh — what this machine has left.
#
# WSL has 7 GiB and a cold Lean maps about 6 of them, so "is it slow or is it out of
# memory" is the first question of every long run. Memory, load, the biggest
# processes, the two stevinctl slices' own accounting and any Lean. Read-only.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/resources.sh [--top N] [--dry-run]

  --top N    processes to list by resident size (default 8)
  --dry-run  print what it would read, read nothing
USAGE
}

TOP=8
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    --top) TOP="${2:?--top needs a value}"; shift 2 ;;
    *) die "resources: unknown argument $1 (try --help)" ;;
  esac
done

if [ "$DRY_RUN" = 1 ]; then
  cat <<'PLAN'
+ free -m
+ cat /proc/loadavg; nproc
+ ps -eo rss,pcpu,etime,args --sort=-rss | head
+ read memory.current / memory.peak / pids.current of stevin.slice and its children
+ find lean / lake / comparator / nanoda runs and their resident size
PLAN
  exit 0
fi

say "== $(date '+%F %H:%M:%S') · $(uname -n)"

section "memory (MiB)"
free -m | sed 's/^/  /'

section "load"
say "  $(cat /proc/loadavg) over $(nproc) cpus"

section "biggest $TOP processes (MiB resident)"
ps -eo rss=,pcpu=,etime=,args= --sort=-rss 2>/dev/null | head -n "$TOP" \
  | awk '{ rss = $1 / 1024; $1 = ""; printf "  %7.0f %s\n", rss, substr($0, 1, 110) }'

section "stevinctl slices"
base="/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/stevin.slice"
if [ -d "$base" ]; then
  for d in "$base" "$base"/stevin-*.slice; do
    [ -r "$d/memory.current" ] || continue
    printf '  %-20s %5d MiB now, peak %5d MiB, %s tasks\n' \
      "$(basename "$d")" \
      "$(( $(cat "$d/memory.current") / 1048576 ))" \
      "$(( $(cat "$d/memory.peak" 2>/dev/null || echo 0) / 1048576 ))" \
      "$(cat "$d/pids.current" 2>/dev/null || echo '?')"
  done
else
  say "  no stevin.slice (nothing has run behind the confinement chain since boot)"
fi

section "lean, lake, comparator, nanoda"
lean="$(stevin_pids "$STEVIN_LEAN" prog || true)"
if [ -n "$lean" ]; then
  for p in $lean; do
    say "  $(progname "$p") pid $p, up $(elapsed "$p"), $(ps -o pcpu= -p "$p" 2>/dev/null | tr -d ' ')% cpu, $(( $(ps -o rss= -p "$p" 2>/dev/null || echo 0) / 1024 )) MiB resident"
  done
else
  say "  none running"
fi

section "services"
for n in server kernel sandbox proxy egress; do
  p="$(pid_of "$n")"
  if [ -n "$p" ]; then say "  $n: pid $p, up $(elapsed "$p")"; else say "  $n: not running"; fi
done
