#!/usr/bin/env bash
# The worker's firewall from the registry (hosted/instance.py nft): nothing in but ssh and, on the tunnel, the users'
# workspace servers. Run as root after every change of the registry (hosted/add-user.sh does). Checked before applied.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
/usr/local/sbin/stevin-instance nft > /etc/stevin/worker.nft.new
nft -c -f /etc/stevin/worker.nft.new
mv /etc/stevin/worker.nft.new /etc/stevin/worker.nft
nft -f /etc/stevin/worker.nft
grep -q 'include "/etc/stevin/worker.nft"' /etc/nftables.conf 2>/dev/null || echo 'include "/etc/stevin/worker.nft"' >> /etc/nftables.conf
systemctl enable --quiet nftables
nft list table inet stevin | grep -E 'policy|dport'
