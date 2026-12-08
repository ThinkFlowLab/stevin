#!/usr/bin/env bash
# Take one user's installation off the worker (a hosted installation): what hosted/add-user.sh made, undone. Run as root ON the worker:
#
#   sudo bash hosted/remove-user.sh <account> [--dry-run] [--drop-backups] [--yes]
#
# In order: the account's user units (stevin.service and every worktree slot's stevin-wt@<k>) disabled, its linger
# ended and its processes stopped; its tables taken out of the registry (/etc/stevin/worker.toml, `instance.py without`)
# and the firewall written again from it, so its ports are closed on the tunnel; the account deleted with its home (the
# checkout, the pages, the logs, the copy of its key). The nightly copies in the admin's home (~/stevin-backup/<account>/,
# ~/stevin-reasoning/<account>/, ~/stevin-backup-wt/<account>/) are kept, since the glue suite reads ~/stevin-backup;
# --drop-backups deletes them too. The admin's own account is refused.
#
# Deleting the account cannot be undone, so the account's name is asked for before anything changes, unless --yes.
# --dry-run says what would be done and changes nothing. Left for the end, printed: the front's links (stevin-front
# revoke, for the account and each of its slots; in a zone the front is this machine and they are revoked here), a
# developer's jump-host account on the front, and the key at OpenRouter, which deleting the copy here does not revoke.
set -euo pipefail
usage() { sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; }
U=""; DRY=0; DROP=0; YES=0
for a in "$@"; do
  case "$a" in
    -h|--help) usage; exit 0 ;;
    --dry-run) DRY=1 ;;
    --drop-backups) DROP=1 ;;
    --yes) YES=1 ;;
    -*) echo "unknown option $a (try --help)"; exit 2 ;;
    *) [ -z "$U" ] || { echo "one account at a time"; exit 2; }; U="$a" ;;
  esac
done
[ -n "$U" ] || { usage; exit 2; }
[[ "$U" =~ ^[a-z][a-z0-9_-]{0,31}$ ]] || { echo "account: lower-case letters, digits, - and _"; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
REG=/etc/stevin/worker.toml
ADMIN="$(stat -c %U /srv/stevin/repo.git)"; ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"
[ "$U" != "$ADMIN" ] || { echo "$U is the admin's account: it owns the bare repository and is never removed here"; exit 1; }
run() { if [ "$DRY" = 1 ]; then echo "   would: $*"; else "$@"; fi; }
say() { echo "== $*"; }

# what there is: the account, its place in the registry, its slots, whether it is a developer's, the zone
HAS_ACCOUNT=0; id "$U" >/dev/null 2>&1 && HAS_ACCOUNT=1
IN_REG=0; /usr/local/sbin/stevin-instance ports | awk -v u="$U" '$1 == u { f = 1 } END { exit !f }' && IN_REG=1
SLOTS=""; [ "$IN_REG" = 0 ] || SLOTS="$(/usr/local/sbin/stevin-instance slots "$U" | cut -d' ' -f1 | tr '\n' ' ')"
DEV=0; /usr/local/sbin/stevin-instance developers | grep -qx "$U" && DEV=1
ZONE=""; ZONE="$(/usr/local/sbin/stevin-instance zone 2>/dev/null)" || ZONE=""
COPIES=(); for d in "$ADMIN_HOME/stevin-backup/$U" "$ADMIN_HOME/stevin-reasoning/$U" "$ADMIN_HOME/stevin-backup-wt/$U"; do
  [ ! -e "$d" ] || COPIES+=("$d"); done
[ "$HAS_ACCOUNT" = 1 ] || [ "$IN_REG" = 1 ] || { echo "no account $U and no $U in $REG: nothing to remove"; exit 1; }

say "$U"
if [ "$HAS_ACCOUNT" = 1 ]; then H="$(getent passwd "$U" | cut -d: -f6)"; echo "   account, home $H ($(du -sh "$H" 2>/dev/null | cut -f1))"
else echo "   no account (already deleted)"; fi
[ "$IN_REG" = 1 ] && echo "   in the registry${SLOTS:+, worktree slots $SLOTS}" || echo "   not in the registry"
[ "$DEV" = 0 ] || echo "   a developer's account"
if [ "${#COPIES[@]}" -gt 0 ]; then
  [ "$DROP" = 1 ] && echo "   nightly copies, deleted: ${COPIES[*]}" || echo "   nightly copies, kept: ${COPIES[*]}"
fi
if [ "$DRY" = 0 ] && [ "$YES" = 0 ]; then
  read -r -p "This deletes $U and everything in its home, and cannot be undone. Type the account's name to go on: " ans
  [ "$ans" = "$U" ] || { echo "not removed"; exit 1; }
fi

if [ "$HAS_ACCOUNT" = 1 ]; then
  say "the installation stopped"
  uid="$(id -u "$U")"
  if [ -S "/run/user/$uid/bus" ]; then
    units="stevin.service"; for k in $SLOTS; do units+=" stevin-wt@$k.service"; done
    # disabled and stopped through the account's own manager; a unit it does not have is no error
    run runuser -u "$U" -- env XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
      systemctl --user disable --now $units || true
  fi
  run loginctl disable-linger "$U"
  # the user manager and every process left (the transient units of the walls, a login), so that userdel can delete
  run loginctl terminate-user "$U" 2>/dev/null || true
  if [ "$DRY" = 0 ]; then
    for _ in $(seq 1 20); do pgrep -u "$U" >/dev/null || break; sleep 0.5; done
    pkill -KILL -u "$U" 2>/dev/null || true
    for _ in $(seq 1 10); do pgrep -u "$U" >/dev/null || break; sleep 0.5; done
    ! pgrep -u "$U" >/dev/null || { echo "processes of $U still run (pgrep -u $U): not removed further"; exit 1; }
  fi
fi

if [ "$IN_REG" = 1 ]; then
  say "the registry and the firewall"
  new="$(mktemp)"; trap 'rm -f "$new"' EXIT
  python3 "$HERE/instance.py" without "$U" --registry "$REG" > "$new"
  if [ "$DRY" = 1 ]; then
    diff -u "$REG" "$new" | sed 's/^/   /' || true
  else
    install -m 0600 "$new" "$REG.new" && cp -p "$REG" "$REG.before-remove-$U" && mv "$REG.new" "$REG"
    echo "   the registry before is $REG.before-remove-$U"
    bash "$HERE/firewall.sh"
  fi
fi

if [ "$HAS_ACCOUNT" = 1 ]; then
  say "the account and its home"
  run userdel -r "$U" 2>&1 | grep -v 'mail spool' || true
  [ "$DRY" = 1 ] || ! id "$U" >/dev/null 2>&1 || { echo "userdel left $U: see above"; exit 1; }
fi

if [ "$DROP" = 1 ] && [ "${#COPIES[@]}" -gt 0 ]; then
  say "the nightly copies"
  run rm -rf -- "${COPIES[@]}"
fi

echo
[ "$DRY" = 0 ] || echo "(dry run: nothing was changed)"
echo "Left to do:"
names="$U"; for k in $SLOTS; do names+=" $U-wt$k"; done
if [ -n "$ZONE" ]; then
  for n in $names; do echo "  here:              sudo stevin-front revoke $n"; done
else
  for n in $names; do echo "  on the front:      sudo stevin-front revoke $n"; done
  [ "$DEV" = 0 ] || echo "  on the front:      the jump host: Match User $U in /etc/ssh/sshd_config.d/60-stevin.conf, then userdel $U"
  echo "  at OpenRouter:     revoke the key made for $U (deleting the copy here does not)"
fi
