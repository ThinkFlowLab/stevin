#!/usr/bin/env bash
# run-watch.sh — one look at a live session: the driver, its log, the page's marks,
# what the kernel is chewing on, and what went outside today.
#
# The snapshot one would otherwise type by hand
# (date; the driver's pid and elapsed; tail of its log; the fold of /api/pages;
# whether a lean is running). Read-only: it starts nothing and stops nothing.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/run-watch.sh [--board B] [--page P] [--lines N] [--claim SHORT]
                            [--follow [SECONDS]] [--dry-run]

  --board/--page   which page (default: the running driver, else the newest log)
  --lines N        lines of the driver's log to show (default 12)
  --claim SHORT    one claim in full instead of every claim in one line each
  --follow [S]     repeat every S seconds (default 30) until interrupted
  --dry-run        print what it would run, run nothing
USAGE
}

BOARD=""; PAGE=""; LINES=12; CLAIM=""; FOLLOW=0; EVERY=30
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    --board) BOARD="${2:?--board needs a value}"; shift 2 ;;
    --page)  PAGE="${2:?--page needs a value}"; shift 2 ;;
    --lines) LINES="${2:?--lines needs a value}"; shift 2 ;;
    --claim) CLAIM="${2:?--claim needs a value}"; shift 2 ;;
    --follow) FOLLOW=1; case "${2:-}" in ''|--*) shift ;; *) EVERY="$2"; shift 2 ;; esac ;;
    *) die "run-watch: unknown argument $1 (try --help)" ;;
  esac
done

if [ -z "$BOARD" ] || [ -z "$PAGE" ]; then
  found="$(newest_run)"
  [ -n "$found" ] || die "run-watch: no driver running and no logs/agents-*.log; say --board B --page P"
  [ -n "$BOARD" ] || BOARD="${found% *}"
  [ -n "$PAGE" ]  || PAGE="${found#* }"
fi

SERVER_PORT="$(port server)"
[ -n "$SERVER_PORT" ] || die "run-watch: the configuration does not load here"

snapshot() {
  say "== $(date '+%F %H:%M:%S') · $BOARD/$PAGE"

  section "driver"
  local pid; pid="$(pid_of "agents-$BOARD-$PAGE")"
  if [ -n "$pid" ]; then
    say "  running, pid $pid, up $(elapsed "$pid")"
  elif [ -f ".run/agents-$BOARD-$PAGE.pid" ]; then
    say "  not running (stale pid file; the server starts a fresh driver at the next lasso or tap)"
  else
    say "  not running"
  fi

  section "log · last $LINES lines of logs/agents-$BOARD-$PAGE.log"
  if [ -f "logs/agents-$BOARD-$PAGE.log" ]; then
    capture tail -n "$LINES" "logs/agents-$BOARD-$PAGE.log" | sed 's/^/  /'
  else
    say "  no log yet"
  fi

  section "page"
  if [ "$DRY_RUN" = 1 ]; then
    printf '+ %s\n' "python3 scripts/_fold.py $SERVER_PORT $BOARD $PAGE ${CLAIM:-'(all claims)'}"
  else
    python3 - "$SERVER_PORT" "$BOARD" "$PAGE" "$CLAIM" <<'PY'
import json, sys, urllib.error, urllib.request
port, board, page, only = sys.argv[1:5]
url = f"http://127.0.0.1:{port}/api/pages/{board}/{page}"
try:
    with urllib.request.urlopen(url, timeout=5) as r:
        d = json.load(r)
except urllib.error.URLError as e:
    print(f"  server not answering on {url} ({e.reason}) · ./stevinctl start"); sys.exit(0)
except Exception as e:                                               # noqa: BLE001
    print(f"  {url}: {type(e).__name__} {e}"); sys.exit(0)

claims = d.get("claims") or []
print(f"  {len(d.get('strokes') or [])} strokes, {len(claims)} claims, "
      f"{len(d.get('regions') or [])} regions, seq {d.get('seq')}")
picked = [c for c in claims if c.get("short") == only] if only else claims
if only and not picked:
    print(f"  no claim {only!r} on this page"); sys.exit(0)
for c in picked:
    r = c.get("record") or {}
    marks = ",".join(c.get("marks") or []) or "-"
    print(f"  {c.get('short','?'):24} {marks:8} {str(c.get('smallPrint') or '')[:90]}")
    if only or len(picked) == 1:
        notes = [(n.get("lane"), str(n.get("text"))[:60]) for n in (r.get("notes") or [])]
        reqs = [(q.get("verb"), str(q.get("id"))[-6:]) for q in (r.get("requests") or [])]
        print(f"  {'':24} search={(r.get('search') or {}).get('status')} "
              f"stmt={(r.get('statement') or {}).get('id')} "
              f"cert={'yes' if r.get('certificate') else 'no'}")
        print(f"  {'':24} notes={notes}")
        print(f"  {'':24} reqs ={reqs}")
    elif r.get("notes"):
        lanes = " ".join(sorted({str(n.get("lane")) for n in r["notes"] if n.get("lane")}))
        if lanes:
            print(f"  {'':24} at work: {lanes}")
PY
  fi

  section "kernel"
  local lean; lean="$(stevin_pids "$STEVIN_LEAN" prog | head -4 || true)"
  if [ -n "$lean" ]; then
    local p
    for p in $lean; do
      say "  $(progname "$p") pid $p, up $(elapsed "$p"), $(ps -o pcpu= -p "$p" 2>/dev/null | tr -d ' ')% cpu"
    done
  else
    say "  nothing running behind the walls"
  fi
  local slice=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/stevin.slice/stevin-kernel.slice
  if [ -r "$slice/memory.current" ]; then
    say "  stevin-kernel.slice: $(( $(cat "$slice/memory.current") / 1048576 )) MiB now, peak $(( $(cat "$slice/memory.peak" 2>/dev/null || echo 0) / 1048576 )) MiB"
  fi

  section "outside today (logs/egress.jsonl)"
  if [ -f logs/egress.jsonl ] && [ "$DRY_RUN" != 1 ]; then
    python3 - <<'PY'
import collections, datetime, json
today = datetime.date.today().isoformat()
by = collections.Counter(); last = None
for line in open("logs/egress.jsonl", errors="replace"):
    try: d = json.loads(line)
    except Exception: continue                                       # noqa: BLE001
    if str(d.get("at") or d.get("ts") or "").startswith(today):
        by[d.get("service", "?")] += 1
        last = d
if not by:
    print("  nothing went outside today")
else:
    print("  " + " · ".join(f"{k}: {v}" for k, v in by.most_common()))
    print(f"  last: {str(last.get('at') or last.get('ts'))[11:19]} {last.get('service')} "
          f"{str(last.get('q') or last.get('url') or '')[:70]}")
PY
  elif [ "$DRY_RUN" = 1 ]; then
    printf '+ %s\n' "python3 (summarise logs/egress.jsonl for today)"
  else
    say "  no logs/egress.jsonl"
  fi
}

if [ "$FOLLOW" = 1 ] && [ "$DRY_RUN" != 1 ]; then
  while true; do snapshot; printf '\n-- again in %ss (ctrl-c to stop)\n\n' "$EVERY"; sleep "$EVERY"; done
else
  snapshot
fi
