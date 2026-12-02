#!/usr/bin/env bash
# The health of every account's installation on the worker, one verdict line each.
#
#   sudo bash hosted/health.sh [-v] [account…]     every account in the registry when none is named
#
# Per account: the user unit (stevin.service), then `./stevinctl status` run in its checkout by hosted/as.sh, read for the
# words it uses when something is wrong (a service not running, walls or sandbox UNSAFE, a fake landrun, a search
# service not answering, the kernel unreachable from the server, an index problem). The checkout's branch and commit
# are shown, and how far behind and ahead of /srv/stevin/repo.git's main it is. -v prints each account's whole status.
# Read-only: it starts, stops and restarts nothing. Exit 0 when every account is healthy, 1 otherwise.
set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo bash $0 $*" >&2; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)"
VERBOSE=0; users=()
for a in "$@"; do
  case "$a" in
    -v|--verbose) VERBOSE=1 ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) users+=("$a") ;;
  esac
done
[ "${#users[@]}" -gt 0 ] || mapfile -t users < <(/usr/local/sbin/stevin-instance ports | cut -d' ' -f1)
BARE=(-c safe.directory='*' --git-dir=/srv/stevin/repo.git)     # root reads a repository it does not own
main_rev="$(git "${BARE[@]}" rev-parse --short refs/heads/main 2>/dev/null || echo '?')"

# lines of `./stevinctl status` that mean something is wrong
BAD='not running|UNSAFE|landrun FAKE|OFF in the config|not answering|unreachable|Traceback|Error|: run |: rebuild|missing'

bad=0
printf '%-12s %-7s %-34s %s\n' account verdict "checkout (main $main_rev)" problems
for U in "${users[@]}"; do
  if ! id "$U" >/dev/null 2>&1; then printf '%-12s %-7s %s\n' "$U" FAIL "no such account"; bad=1; continue; fi
  uid="$(id -u "$U")"
  unit="$(runuser -u "$U" -- env XDG_RUNTIME_DIR="/run/user/$uid" systemctl --user is-active stevin.service 2>/dev/null)"
  out="$(timeout 120 bash "$HERE/as.sh" "$U" ./stevinctl status 2>&1)"; rc=$?
  # the checkout's branch, commit and changed files, as its user; the counts in the bare repository, which has every
  # commit pushed to it (a user's checkout has not fetched main's newer commits, so it cannot count them itself),
  # or in the checkout for a commit never pushed (a developer's)
  read -r b c d < <(bash "$HERE/as.sh" "$U" bash -c \
    'echo "$(git rev-parse --abbrev-ref HEAD) $(git rev-parse HEAD) $(git status --porcelain -uno | wc -l)"' 2>/dev/null)
  if [ -z "${c:-}" ]; then co="?"
  else
    if git "${BARE[@]}" cat-file -e "$c^{commit}" 2>/dev/null; then
      n="$(git "${BARE[@]}" rev-list --count "$c..main" 2>/dev/null || echo '?')"
      m="$(git "${BARE[@]}" rev-list --count "main..$c" 2>/dev/null || echo '?')"
    else
      read -r n m < <(bash "$HERE/as.sh" "$U" bash -c 'git rev-list --left-right --count "'"$main_rev"'...HEAD" 2>/dev/null || echo "? ?"')
    fi
    co="$(echo "$b ${c:0:7}, $n behind, $m ahead, $d changed" | sed 's/, 0 ahead//; s/, 0 changed$//')"
  fi
  probs=()
  [ "$unit" = active ] || probs+=("stevin.service ${unit:-unknown}")
  [ "$rc" -eq 0 ] || probs+=("stevinctl status exit $rc")
  while IFS= read -r l; do probs+=("$(echo "$l" | sed 's/^ *//')"); done < <(echo "$out" | grep -E "$BAD")
  if [ "${#probs[@]}" -eq 0 ]; then v=ok; else v=FAIL; bad=1; fi
  printf '%-12s %-7s %-34s %s\n' "$U" "$v" "${co:-?}" "$(printf '%s; ' "${probs[@]}" | sed 's/; $//')"
  if [ "$VERBOSE" -eq 1 ]; then echo "$out" | sed 's/^/    /'; echo; fi
done
[ "$bad" -eq 0 ] && echo "verdict: every account healthy" || echo "verdict: some account unhealthy (sudo bash $0 -v <account> for its whole status)"
exit "$bad"
