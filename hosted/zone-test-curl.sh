#!/usr/bin/env bash
# Does the zone's web proxy carry a large HTTPS download, over HTTP/2 and over HTTP/1.1? (A proxy that breaks HTTP/2
# makes a download fail with "curl: (16) nghttp2 recv error -902".) Run on the zone's server:
#
#   bash hosted/zone-test-curl.sh [zone file, default /root/zone.toml]
#
# The proxy is $https_proxy, else the zone file's web_proxy. Downloads Go's tarball (about 75 MB, through go.dev's
# redirect to dl.google.com) and elan's release from GitHub (a few MB, through its redirect to
# release-assets.githubusercontent.com), each over HTTP/2 and over HTTP/1.1, to /dev/null.
# One line per try: the HTTP status, the HTTP version spoken, the bytes, the seconds, curl's exit and its error.
set -u
[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && { sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }
ZONE="${1:-/root/zone.toml}"
if [ -z "${https_proxy:-}" ] && [ -r "$ZONE" ]; then
  https_proxy="$(python3 -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["zone"]["web_proxy"])' "$ZONE" 2>/dev/null)"
fi
[ -n "${https_proxy:-}" ] || { echo "no proxy: set https_proxy, or give the zone file"; exit 2; }
export https_proxy http_proxy="$https_proxy" HTTPS_PROXY="$https_proxy" HTTP_PROXY="$https_proxy"
echo "proxy: $https_proxy · curl $(curl --version | head -1 | cut -d' ' -f2)"

try() {           # try <label> <url> [curl options…]
  local label="$1" url="$2" out err rc; shift 2
  err="$(mktemp)"
  out="$(curl -sSL -o /dev/null --max-time 900 -w '%{http_code} HTTP/%{http_version} %{size_download} B %{time_total} s' "$@" "$url" 2>"$err")"
  rc=$?
  printf '%-22s %s  exit %s %s\n' "$label" "$out" "$rc" "$(tr '\n' ' ' < "$err")"
  rm -f "$err"
}

want="$(curl -sSL --max-time 60 'https://go.dev/VERSION?m=text' | head -1)"
want="${want:-go1.27.4}"
go="https://go.dev/dl/${want}.linux-amd64.tar.gz"
gh="https://github.com/leanprover/elan/releases/latest/download/elan-x86_64-unknown-linux-gnu.tar.gz"
try "go, default" "$go"
try "go, HTTP/1.1" "$go" --http1.1
try "github, default" "$gh"
try "github, HTTP/1.1" "$gh" --http1.1
echo
echo "Exit 0 and 200 with the full size: the download went through. A failure only on the default lines: the"
echo "proxy breaks HTTP/2 (provisioning then uses HTTP/1.1). A failure on every line: the proxy refuses the host."
