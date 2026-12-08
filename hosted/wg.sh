#!/usr/bin/env bash
# The WireGuard tunnel between the front and the worker (a hosted installation, hosted/README.md). The worker is behind a NAT and has no
# public address, so it is the one that dials: it keeps the tunnel open with a keepalive every 25 s, and the front reaches
# the users' servers at the worker's tunnel address. Run as root on each machine.
#
#   wg.sh key                                   make this machine's key if it has none; print its public key
#   wg.sh front  <worker public key>            the front's side: listen on 51820/udp, one peer, the worker's address only
#   wg.sh worker <front public key> <front ip>  the worker's side: dial the front, accept nothing else on the tunnel
#   wg.sh status
#   wg.sh addresses                             the front's and the worker's tunnel addresses (no root needed)
#
# Addresses: the front <net>.1, the worker <net>.2, nothing else on <net>.0/24. The /24 is WG_NET (three octets), else the
# one this machine's tunnel already has, so that a rerun keeps it, else 10.87.0: any private /24 the two machines do not
# otherwise use. The site's own is the site's, not the code's. Idempotent.
set -euo pipefail
DIR="${WG_DIR:-/etc/wireguard}"
PORT=51820
die() { echo "wg.sh: $*" >&2; exit 1; }
if [ -z "${WG_NET:-}" ] && [ -r "$DIR/wg0.conf" ]; then
  WG_NET="$(sed -n 's|^Address = \([0-9]*\.[0-9]*\.[0-9]*\)\.[0-9]*/24$|\1|p' "$DIR/wg0.conf" | head -n 1)"
fi
WG_NET="${WG_NET:-10.87.0}"
[[ "$WG_NET" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || die "WG_NET is three octets, e.g. 10.87.0: $WG_NET"
FRONT_ADDR=$WG_NET.1; WORKER_ADDR=$WG_NET.2
[ "${1:-}" = addresses ] && { echo "front $FRONT_ADDR worker $WORKER_ADDR"; exit 0; }
[ "$(id -u)" = 0 ] || die "run as root"
command -v wg >/dev/null || { apt-get update -qq && apt-get install -y -qq wireguard; }

key() {
  umask 077; mkdir -p "$DIR"
  [ -s "$DIR/stevin.key" ] || wg genkey > "$DIR/stevin.key"
  wg pubkey < "$DIR/stevin.key"
}

valid_key() { [[ "$1" =~ ^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw480]=$ ]] || die "not a WireGuard public key: $1"; }

up() {   # up <config text>
  umask 077
  printf '%s\n' "$1" > "$DIR/wg0.conf"
  systemctl enable --quiet wg-quick@wg0
  systemctl restart wg-quick@wg0
  wg show wg0
}

case "${1:-}" in
  key) key ;;
  front)
    valid_key "${2:-}"
    key >/dev/null
    up "[Interface]
Address = $FRONT_ADDR/24
ListenPort = $PORT
PrivateKey = $(cat "$DIR/stevin.key")

[Peer]
# the worker: it dials in, from wherever its NAT puts it
PublicKey = $2
AllowedIPs = $WORKER_ADDR/32" ;;
  worker)
    valid_key "${2:-}"
    [[ "${3:-}" =~ ^[0-9.]+$ ]] || die "the front's public IP address"
    key >/dev/null
    up "[Interface]
Address = $WORKER_ADDR/24
PrivateKey = $(cat "$DIR/stevin.key")

[Peer]
# the front: the one peer; only its tunnel address may speak on the tunnel
PublicKey = $2
Endpoint = $3:$PORT
AllowedIPs = $FRONT_ADDR/32
PersistentKeepalive = 25" ;;
  status) wg show wg0 2>/dev/null || echo "no tunnel"; ping -c 1 -W 2 "$( [ "$(ip -4 addr show wg0 2>/dev/null | grep -c $FRONT_ADDR)" = 1 ] && echo $WORKER_ADDR || echo $FRONT_ADDR )" >/dev/null 2>&1 && echo "the other end answers" || echo "the other end does not answer" ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
