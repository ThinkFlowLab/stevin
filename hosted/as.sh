#!/usr/bin/env bash
# Run a command as a user's account, in its checkout, with its user manager reachable (the walls start transient units
# there: sandbox/chain.py). Run as root:  hosted/as.sh <user> <command…>   e.g.  hosted/as.sh alice ./stevinctl status
set -euo pipefail
U="${1:?user}"; shift
uid="$(id -u "$U")"; H="$(getent passwd "$U" | cut -d: -f6)"
# runuser, not sudo -u: root needs no password, and it is the same on every Ubuntu (26.04 ships sudo-rs)
exec runuser -u "$U" -- env HOME="$H" USER="$U" LOGNAME="$U" XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
  PATH="/usr/local/bin:/usr/local/go/bin:/usr/bin:/bin" bash -lc 'export PATH="$HOME/.elan/bin:$HOME/go/bin:$HOME/.local/bin:$PATH"; cd ~/stevin && "$@"' as "$@"
