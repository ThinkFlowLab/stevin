#!/usr/bin/env bash
# The front's Caddy, unprivileged, for tests on this machine (tests/test_front_switch.py): the release that
# hosted/caddy-install.sh pins, checked against the same sha512, kept in ~/.cache/stevin/caddy-<version>.
# Prints the binary's path. Idempotent.   scripts/caddy-local.sh [--dry-run]
set -euo pipefail
case "${1:-}" in -h|--help) sed -n '2,4p' "$0"; exit 0;; esac
HERE="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL="$HERE/hosted/caddy-install.sh"
VERSION="$(sed -n 's/^CADDY_VERSION=//p' "$INSTALL")"
arch="$(dpkg --print-architecture 2>/dev/null || uname -m)"; [ "$arch" = x86_64 ] && arch=amd64; [ "$arch" = aarch64 ] && arch=arm64
SUM="$(sed -n "s/^ *\[$arch\]=//p" "$INSTALL")"
[ -n "$VERSION" ] && [ -n "$SUM" ] || { echo "no pinned Caddy for $arch in $INSTALL" >&2; exit 1; }
DEST="${XDG_CACHE_HOME:-$HOME/.cache}/stevin/caddy-$VERSION"
if [ -x "$DEST" ]; then echo "$DEST"; exit 0; fi
URL="https://github.com/caddyserver/caddy/releases/download/v$VERSION/caddy_${VERSION}_linux_$arch.tar.gz"
if [ "${1:-}" = --dry-run ]; then echo "would fetch $URL into $DEST" >&2; exit 0; fi
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL -o "$tmp/caddy.tar.gz" "$URL"
echo "$SUM  $tmp/caddy.tar.gz" | sha512sum -c --quiet -
tar -xzf "$tmp/caddy.tar.gz" -C "$tmp" caddy
mkdir -p "$(dirname "$DEST")"; install -m 0755 "$tmp/caddy" "$DEST"
echo "$DEST"
