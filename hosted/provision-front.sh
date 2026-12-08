#!/usr/bin/env bash
# The front of a hosted installation: a small machine with a public address, the only machine the users reach.
# It holds the door and nothing else: Caddy on 443 (and 80 for the certificate), the WireGuard end the worker dials, the list
# of users with their tokens. No pages, no keys, no models. Run as root ON the front, from a copy of hosted/:
#
#   sudo bash provision-front.sh <host name> <worker's WireGuard public key> [acme e-mail]
#
# Idempotent. The provider's security group must let 80/tcp, 443/tcp and 51820/udp in; this script sets the host's own
# firewall to the same and ssh. The tunnel's /24 is WG_NET, as for hosted/wg.sh, the same on both machines. A tool that
# stops the instance is used by hand only, never on a timer, since a stop takes the service offline for everyone.
set -euo pipefail
HOST="${1:?host name, e.g. stevin.example.org}"
WORKER_KEY="${2:?the WireGuard public key of the worker (hosted/wg.sh key there)}"
EMAIL="${3:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
export DEBIAN_FRONTEND=noninteractive

echo "== packages: WireGuard, nftables, unattended upgrades; Caddy from its GitHub release"
rm -f /etc/apt/sources.list.d/caddy-stable.list /usr/share/keyrings/caddy-stable-archive-keyring.gpg   # an earlier run's
apt-get update -qq
apt-get install -y -qq curl wireguard nftables unattended-upgrades python3 qrencode
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null
bash "$HERE/caddy-install.sh"     # Caddy from its GitHub release, checked, and its unit (shared with provision-zone.sh)

echo "== ssh: keys only"
cat > /etc/ssh/sshd_config.d/60-stevin.conf <<'SSH'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
SSH
systemctl reload ssh 2>/dev/null || systemctl reload sshd

echo "== firewall: ssh, http, https, the tunnel; nothing else"
cat > /etc/nftables.conf <<'NFT'
#!/usr/sbin/nft -f
# Written by hosted/provision-front.sh.
flush ruleset
table inet stevin {
	chain input {
		type filter hook input priority filter; policy drop;
		iif lo accept
		ct state established,related accept
		ct state invalid drop
		meta l4proto { icmp, ipv6-icmp } accept
		udp dport 68 accept
		tcp dport { 22, 80, 443 } accept
		udp dport 51820 accept
	}
	chain forward {
		type filter hook forward priority filter; policy drop;
	}
}
NFT
nft -c -f /etc/nftables.conf && systemctl enable --quiet nftables && systemctl restart nftables

echo "== the tunnel"
bash "$HERE/wg.sh" front "$WORKER_KEY"

echo "== the door"
install -d -m 0700 /etc/stevin
install -m 0755 "$HERE/front.py" /usr/local/sbin/stevin-front
if [ ! -f /etc/stevin/users.toml ]; then
  ( umask 077
  { printf '[front]\nhost = "%s"\nworker = "%s"\n' "$HOST" "$(bash "$HERE/wg.sh" addresses | cut -d' ' -f4)"
    [ -z "$EMAIL" ] || printf 'email = "%s"\n' "$EMAIL"; } > /etc/stevin/users.toml )
fi
install -d -o caddy -g caddy /var/log/caddy
chown -R caddy:caddy /var/log/caddy         # an earlier run's log file, made by root
stevin-front apply
echo
echo "front ready. Its WireGuard public key, for the worker: $(bash "$HERE/wg.sh" key)"
echo "add a user:  sudo stevin-front add <name> <server port on the worker>   (hosted/instance.py ports on the worker)"
