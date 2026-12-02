#!/usr/bin/env bash
# The nightly copy of every account to the admin's home, outside every checkout (the welcome page says so):
#   ~/stevin-backup/<user>/     the account's pages (server/pages/)
#   ~/stevin-reasoning/<user>/  its kept reasoning (logs/reasoning/) and its central log (logs/stevin.jsonl), for the loop
#                               detector's calibration
#   ~/stevin-backup-wt/<user>/wt<k>/  the pages of the account's worktree slots, apart from
#                               ~/stevin-backup, which the glue corpus and the forecast's seed read as real use
# Only adds and updates (no --delete). An account without one of them is skipped for that one.
#
#   hosted/backup.sh <admin>              copy now (what the unit runs, as root)
#   hosted/backup.sh --install <admin>    install this script and the unit and timer (03:30), as root; idempotent
#   hosted/backup.sh --dry-run <admin>    say what would be copied
#
# The folders are made first: rsync cannot create ~/stevin-backup/<user>/ when ~/stevin-backup itself does not exist.
set -euo pipefail
usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; }
MODE=copy
case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --install) MODE=install; shift ;;
  --dry-run) MODE=dry; shift ;;
esac
ADMIN="${1:?the admin account (hosted/backup.sh --help)}"
ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"
[ -n "$ADMIN_HOME" ] || { echo "no account $ADMIN"; exit 1; }

if [ "$MODE" = install ]; then
  [ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
  install -m 0755 "$0" /usr/local/sbin/stevin-backup
  cat > /etc/systemd/system/stevin-backup.service <<UNIT
[Unit]
Description=Stevin: every account's pages, kept reasoning and central log copied to $ADMIN's home (the welcome page says so)

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/stevin-backup $ADMIN
UNIT
  cat > /etc/systemd/system/stevin-backup.timer <<'UNIT'
[Unit]
Description=Stevin: the nightly copy of every account

[Timer]
OnCalendar=*-*-* 03:30
Persistent=true

[Install]
WantedBy=timers.target
UNIT
  systemctl daemon-reload && systemctl enable --now --quiet stevin-backup.timer
  echo "installed: /usr/local/sbin/stevin-backup, stevin-backup.service and .timer (03:30). Copy now: sudo systemctl start stevin-backup"
  exit 0
fi

run() { if [ "$MODE" = dry ]; then echo "would: $*"; else "$@"; fi; }
for u in $(/usr/local/sbin/stevin-instance ports | cut -d" " -f1); do
  h="$(getent passwd "$u" | cut -d: -f6)"
  [ -n "$h" ] || continue
  if [ -d "$h/stevin/server/pages" ]; then
    run mkdir -p "$ADMIN_HOME/stevin-backup/$u"
    run rsync -a "$h/stevin/server/pages/" "$ADMIN_HOME/stevin-backup/$u/"
  fi
  if [ -d "$h/stevin/logs/reasoning" ]; then
    run mkdir -p "$ADMIN_HOME/stevin-reasoning/$u/reasoning"
    run rsync -a "$h/stevin/logs/reasoning/" "$ADMIN_HOME/stevin-reasoning/$u/reasoning/"
  fi
  if [ -f "$h/stevin/logs/stevin.jsonl" ]; then
    run mkdir -p "$ADMIN_HOME/stevin-reasoning/$u"
    run rsync -a "$h/stevin/logs/stevin.jsonl" "$ADMIN_HOME/stevin-reasoning/$u/"
  fi
  for s in "$h"/stevin-wt/wt[1-9]; do
    [ -d "$s/server/pages" ] || continue
    run mkdir -p "$ADMIN_HOME/stevin-backup-wt/$u/$(basename "$s")"
    run rsync -a "$s/server/pages/" "$ADMIN_HOME/stevin-backup-wt/$u/$(basename "$s")/"
  done
done
for d in stevin-backup stevin-reasoning stevin-backup-wt; do
  [ -d "$ADMIN_HOME/$d" ] && run chown -R "$ADMIN:" "$ADMIN_HOME/$d"
done
exit 0
