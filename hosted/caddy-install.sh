#!/usr/bin/env bash
# Caddy for the users' door, from its GitHub release, checked against its sha512, with its systemd unit (apart from
# provision-front.sh so that a restricted zone's server, which is its own front, installs the same Caddy:
# hosted/provision-zone.sh). Run as root. Idempotent: a Caddy of this version is left as it is.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
# Caddy's apt repository at Cloudsmith answers 402 Payment Required (checked 2026-10-09), so the release is fetched
# instead, pinned and checked against the sha512 of Caddy's checksums file. Unattended upgrades do not touch it: a
# new Caddy is a new CADDY_VERSION and its two sums here, then this script again.
CADDY_VERSION=2.10.2
declare -A CADDY_SHA512=(
  [amd64]=747df7ee74de188485157a383633a1a963fd9233b71fbb4a69ddcbcc589ce4e2cc82dacf5dbbe136cb51d17e14c59daeb5d9bc92487610b0f3b93680b2646546
  [arm64]=6ce061a690312ab38367df3c5d5f89a2e4a263e7300d300d87356211bb81e79b15933e6d6203e03fbf26f15cc0311f264805f336147dbdd24938d84b57a4421c
)
if [ "$(caddy version 2>/dev/null | cut -d' ' -f1)" != "v$CADDY_VERSION" ]; then
  arch="$(dpkg --print-architecture)"; sum="${CADDY_SHA512[$arch]:?no Caddy sum for $arch}"
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  curl -fsSL -o "$tmp/caddy.tar.gz" "https://github.com/caddyserver/caddy/releases/download/v$CADDY_VERSION/caddy_${CADDY_VERSION}_linux_$arch.tar.gz"
  echo "$sum  $tmp/caddy.tar.gz" | sha512sum -c --quiet -
  tar -xzf "$tmp/caddy.tar.gz" -C "$tmp" caddy
  install -m 0755 "$tmp/caddy" /usr/bin/caddy.new && mv /usr/bin/caddy.new /usr/bin/caddy
fi
getent group caddy >/dev/null || groupadd --system caddy
id caddy >/dev/null 2>&1 || useradd --system --gid caddy --create-home --home-dir /var/lib/caddy --shell /usr/sbin/nologin caddy
install -d -m 0755 /etc/caddy
[ -f /etc/caddy/Caddyfile ] || printf '# replaced by stevin-front apply\n' > /etc/caddy/Caddyfile
cat > /etc/systemd/system/caddy.service <<'UNIT'
# Written by hosted/provision-front.sh: the unit of Caddy's own Debian package.
[Unit]
Description=Caddy
Documentation=https://caddyserver.com/docs/
After=network.target network-online.target
Requires=network-online.target

[Service]
Type=notify
User=caddy
Group=caddy
ExecStart=/usr/bin/caddy run --environ --config /etc/caddy/Caddyfile
ExecReload=/usr/bin/caddy reload --config /etc/caddy/Caddyfile --force
TimeoutStopSec=5s
LimitNOFILE=1048576
PrivateTmp=true
ProtectSystem=full
# the admin API's socket (hosted/front.py): Caddy's own, 0700
RuntimeDirectory=caddy
RuntimeDirectoryMode=0700
AmbientCapabilities=CAP_NET_ADMIN CAP_NET_BIND_SERVICE

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload && systemctl enable --quiet caddy
caddy version
