#!/usr/bin/env bash
# How fast the zone's web proxy passes each host provisioning downloads from (a download at under 10 kB/s would
# make provisioning's gigabytes take weeks; is it every host, or some, or archives only?). Run on
# the zone's server:
#
#   bash hosted/zone-test-speed.sh [zone file, default /root/zone.toml]
#
# The proxy is $https_proxy, else the zone file's web_proxy. From each host, the first 8 MB of a file provisioning
# fetches from it (or the whole file when smaller), for at most 60 s, to /dev/null; text and archives both, since a
# scanning proxy may treat them differently. One line per host: what came, how fast, and curl's error if any. About ten
# minutes at worst.
set -u
[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && { sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }
ZONE="${1:-/root/zone.toml}"
if [ -z "${https_proxy:-}" ] && [ -r "$ZONE" ]; then
  https_proxy="$(python3 -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["zone"]["web_proxy"])' "$ZONE" 2>/dev/null)"
fi
[ -n "${https_proxy:-}" ] || { echo "no proxy: set https_proxy, or give the zone file"; exit 2; }
export https_proxy http_proxy="$https_proxy" HTTPS_PROXY="$https_proxy" HTTP_PROXY="$https_proxy"
echo "proxy: $https_proxy"
printf '%-34s %6s %10s %7s %9s  %s\n' "what (host)" "status" "bytes" "seconds" "kB/s" "curl"

try() {           # try <label> <url>
  local label="$1" url="$2" err out rc
  err="$(mktemp)"
  out="$(curl -sSL -r 0-8388607 -o /dev/null --max-time 60 -w '%{http_code} %{size_download} %{time_total}' "$url" 2>"$err")"
  rc=$?
  read -r code bytes secs <<< "$out"
  printf '%-34s %6s %10s %7.1f %9.1f  %s\n' "$label" "${code:-?}" "${bytes:-0}" "${secs:-0}" \
    "$(python3 -c "print(${bytes:-0} / 1024 / max(${secs:-0}, 0.001))")" "$([ "$rc" = 0 ] && echo ok || echo "exit $rc: $(head -c 80 "$err" | tr '\n' ' ')")"
  rm -f "$err"
}

# a Python wheel's URL, from PyPI's JSON (itself a small text download)
wheel="$(curl -sS --max-time 30 https://pypi.org/pypi/numpy/json 2>/dev/null | python3 -c '
import json, sys
d = json.load(sys.stdin)
print(next((u["url"] for u in d["urls"] if u["filename"].endswith("manylinux_2_28_x86_64.whl")), d["urls"][0]["url"]))' 2>/dev/null)"

try "GitHub, text (raw)"                "https://raw.githubusercontent.com/leanprover-community/mathlib4/master/Mathlib.lean"
try "GitHub, archive (release asset)"   "https://github.com/leanprover/elan/releases/latest/download/elan-x86_64-unknown-linux-gnu.tar.gz"
try "GitHub, git (Mathlib's pack)"      "https://codeload.github.com/leanprover-community/mathlib4/tar.gz/refs/tags/v4.35.0"
try "Mathlib's cache (reachable only)" "https://cache.mathlib.org/"   # its front page answers 404: reachability, not speed
try "Hugging Face, text (tokenizer)"    "https://huggingface.co/Qwen/Qwen3-Embedding-8B/resolve/main/tokenizer.json"
try "Hugging Face, model (safetensors)" "https://huggingface.co/Qwen/Qwen3-Embedding-8B/resolve/main/model-00001-of-00004.safetensors"
try "Zenodo (zbMATH dump)"              "https://zenodo.org/records/21497976/files/zbmath-kg-ttl-2026.tar.gz?download=1"
try "PyPI (a wheel)"                    "${wheel:-https://pypi.org/simple/numpy/}"
try "PyTorch (CPU wheels' index)"       "https://download.pytorch.org/whl/cpu/torch/"
try "Go (dl.google.com)"                "https://dl.google.com/go/go1.26.8.linux-amd64.tar.gz"
echo
echo "Mathlib's cache answers 404 for its front page: any status there means it is reachable."
echo "A host at a few kB/s is held back by the proxy; one at hundreds of kB/s or more is fine. If only archives and"
echo "binaries are slow, the proxy is scanning them: the zone's IT can exempt the hosts above from scanning."
