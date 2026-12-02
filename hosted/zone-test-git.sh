#!/usr/bin/env bash
# Does git fetch Mathlib through the zone's web proxy, the way Lake does, over HTTP/2 and over HTTP/1.1? (A proxy that
# refuses it makes `lake update` fail with "error: RPC failed; HTTP 403 curl 22 … fatal: expected
# 'packfile' … could not fetch … from promisor remote".) Run on the zone's server:
#
#   bash hosted/zone-test-git.sh [zone file, default /root/zone.toml]
#
# The proxy is $https_proxy, else the zone file's web_proxy. Per way: a clone without file contents
# (--filter=blob:none, as Lake clones), then a checkout of Mathlib v4.35.0, which fetches the contents from the
# "promisor remote", where a 403 comes. Some hundreds of MB each; a few minutes. When a checkout fails, the headers of
# the refused answer are shown, to say who refused it: a Server or Via naming the proxy, or GitHub. Then the way
# provisioning takes (hosted/lake-prefetch.sh): the commit alone, fetched shallow, in one small request. Leaves nothing behind.
set -u
[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }
ZONE="${1:-/root/zone.toml}"
if [ -z "${https_proxy:-}" ] && [ -r "$ZONE" ]; then
  https_proxy="$(python3 -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["zone"]["web_proxy"])' "$ZONE" 2>/dev/null)"
fi
[ -n "${https_proxy:-}" ] || { echo "no proxy: set https_proxy, or give the zone file"; exit 2; }
export https_proxy http_proxy="$https_proxy" HTTPS_PROXY="$https_proxy" HTTP_PROXY="$https_proxy" GIT_TERMINAL_PROMPT=0
echo "proxy: $https_proxy · $(git --version)"
URL=https://github.com/leanprover-community/mathlib4
REV=v4.35.0
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

way() {           # way <label> [git -c options…]
  local label="$1" dir t0 rc; shift
  dir="$WORK/$label"; t0=$(date +%s)
  if ! git "$@" clone -q --filter=blob:none --no-checkout "$URL" "$dir" 2>"$WORK/err"; then
    echo "$label: the clone FAILED after $(( $(date +%s) - t0 )) s: $(tail -3 "$WORK/err" | tr '\n' ' ')"; return
  fi
  echo "$label: cloned in $(( $(date +%s) - t0 )) s"
  t0=$(date +%s)
  git -C "$dir" "$@" checkout -q "$REV" 2>"$WORK/err"; rc=$?
  if [ "$rc" = 0 ]; then echo "$label: checkout of $REV OK in $(( $(date +%s) - t0 )) s"
  else
    echo "$label: the checkout FAILED after $(( $(date +%s) - t0 )) s: $(tail -4 "$WORK/err" | tr '\n' ' ')"
    echo "$label: the answers' headers (who refused):"
    # git 2.53 writes them as "<= Recv header: …", earlier versions as "< …"
    GIT_CURL_VERBOSE=1 git -C "$dir" "$@" checkout -q "$REV" 2>&1 \
      | grep -aiE '(Recv header|^<) *:? *(HTTP/|server:|via:|proxy|x-)|Send header: *(POST|Content-Length)' \
      | sed 's/^.*\(Recv\|Send\) header: */\1: /' | sort | uniq -c | tail -14
  fi
  rm -rf "$dir"
}

shallow() {       # what hosted/lake-prefetch.sh does: the commit alone, in one small request
  local dir="$WORK/shallow" t0 sha
  sha="$(git ls-remote "$URL" "refs/tags/$REV^{}" "refs/tags/$REV" | head -1 | cut -f1)"
  t0=$(date +%s)
  git init -q "$dir" && git -C "$dir" remote add origin "$URL"
  if git -C "$dir" fetch -q --depth 1 origin "${sha:-$REV}" 2>"$WORK/err" && git -C "$dir" checkout -q --detach FETCH_HEAD 2>>"$WORK/err"; then
    echo "shallow: fetched and checked out $REV in $(( $(date +%s) - t0 )) s ($(du -sh "$dir" | cut -f1))"
  else
    echo "shallow: FAILED after $(( $(date +%s) - t0 )) s: $(tail -3 "$WORK/err" | tr '\n' ' ')"
  fi
  rm -rf "$dir"
}

way default
way http1.1 -c http.version=HTTP/1.1
shallow
echo
echo "shallow OK is what provisioning needs (hosted/lake-prefetch.sh fetches every package of Mathlib that way). A FAILED"
echo "checkout's headers say who refused: the proxy (its name in Server or Via) or GitHub (server: GitHub), and the size"
echo "of the request it refused (Content-Length)."

