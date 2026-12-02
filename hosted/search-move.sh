#!/bin/bash
# search-move.sh <user> <version> [--undo]: point the worker's Loogle and LeanSearch at the Mathlib of another toolchain
# (a move to a new toolchain). Built beforehand without root, beside the running services: Loogle and its index in
# ~<user>/stevin-search-<version>/ (search/vm/deploy.sh stages 02 to 04, MATHLIB_SEED=/srv/stevin/mathlib-<version>, its
# state in .state/), LeanSearch's index in ~<user>/stevin-search/leansearch/index-<version> (leansearch_index.py --reuse).
# This writes one systemd drop-in per unit and restarts them; --undo removes the drop-ins, and the units serve what they
# served before. Every account's workspace refuses an answer about another revision than its kernel's, so move the
# accounts the same day (hosted/update.sh). Run as root: sudo bash hosted/search-move.sh <admin> v4.35.0
set -euo pipefail
U="${1:?usage: search-move.sh <user> <version> [--undo]}"; V="${2:?version, e.g. v4.35.0}"; UNDO="${3:-}"
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
H="$(getent passwd "$U" | cut -d: -f6)"
N="$H/stevin-search-$V"
for unit in stevin-loogle stevin-leansearch; do
  d="/etc/systemd/system/$unit.service.d"
  if [ "$UNDO" = "--undo" ]; then rm -f "$d/mathlib-$V.conf"; continue; fi
  mkdir -p "$d"
done
if [ "$UNDO" != "--undo" ]; then
  REV="$(sed -n 's/^MATHLIB_REV=//p' "$N/pins.env")"; TC="$(sed -n 's/^TOOLCHAIN=//p' "$N/pins.env")"
  [ -x "$N/loogle/.lake/build/bin/loogle" ] || { echo "no Loogle built in $N" >&2; exit 1; }
  ls "$N"/mathlib/.lake/build/lib/lean/*loogle* >/dev/null 2>&1 || { echo "no Loogle index in $N/mathlib" >&2; exit 1; }
  [ -s "$N/.state/lake.env" ] || { echo "no $N/.state/lake.env" >&2; exit 1; }
  [ -s "$H/stevin-search/leansearch/index-$V/vectors.npy" ] || { echo "no LeanSearch index $H/stevin-search/leansearch/index-$V" >&2; exit 1; }
  cat > /etc/systemd/system/stevin-loogle.service.d/mathlib-$V.conf <<CONF
# hosted/search-move.sh $U $V: Loogle over Mathlib $REV ($TC); remove this file to serve the earlier one again
[Service]
WorkingDirectory=$N/mathlib
EnvironmentFile=
EnvironmentFile=$N/.state/lake.env
Environment=STEVIN_LOOGLE_BIN=$N/loogle/.lake/build/bin/loogle STEVIN_MATHLIB_REV=$REV STEVIN_TOOLCHAIN=$TC
CONF
  cat > /etc/systemd/system/stevin-leansearch.service.d/mathlib-$V.conf <<CONF
# hosted/search-move.sh $U $V: LeanSearch's index of Mathlib $REV; remove this file to serve the earlier one again
[Service]
Environment=STEVIN_LEANSEARCH_DIR=$H/stevin-search/leansearch/index-$V STEVIN_MATHLIB_REV=$REV
CONF
fi
systemctl daemon-reload
systemctl restart stevin-loogle.service stevin-leansearch.service
sleep 5
for u in stevin-loogle stevin-leansearch; do printf '%s: %s\n' "$u" "$(systemctl is-active $u.service)"; done
curl -fsS 'http://127.0.0.1:8088/search?q=Nat.succ_le_iff' 2>/dev/null | head -c 300; echo
