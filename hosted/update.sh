#!/usr/bin/env bash
# Every installation on the worker to the newest code the admin pushed to /srv/stevin/repo.git (a hosted installation).
# Run as root ON the worker:
#   sudo bash hosted/update.sh [account…]                      every named account now (all when none is named)
#   sudo bash hosted/update.sh --when-idle [options] [account…] each one once its user is away (R-143)
# Per account: pull, the venvs again when a lock file changed, the indexes the admin's account has built since (the named
# theorems, the Mathlib index, the constants dump: gitignored, so no pull brings them), the configuration from the registry
# and the user unit again, then scripts/restart.sh (which stops the page drivers first; the server starts a fresh one at the next tap), which
# migrates the account's pages to the new code's format first; an account whose pages cannot be migrated goes back to the code it had. Updating
# interrupts the agents at work on that account's pages.
#
# --when-idle updates an account only when its user has not acted for --idle-min minutes (default 10) and no job is at
# work on any of its pages (GET /api/idle), asking again every --poll seconds (default 30) until every account behind
# the repository is updated; an account at the newest code and configured from the registry as it is now is left alone,
# and a server that does not answer is updated at once. The open page reloads by itself and says "Stevin has been
# updated" with what changed. To keep it running after the ssh session ends:
#   sudo systemd-run --unit=stevin-update bash hosted/update.sh --when-idle      (then: journalctl -u stevin-update -f)
# A developer's account (`developer = true` in the registry) is left alone unless named: its checkout is on
# the developer's own branches, so it is never pulled and never restarted; named, it gets the indexes, the configuration
# and the unit. --developers updates them as any other (pull, venvs, restart), but only a checkout on main with
# nothing uncommitted; one on a branch or with changes is configured only, and says why. A developer's main comes from
# the worker's bare repository, never from GitHub, whose login is the developer's own.
# --dry-run says what it would do and changes nothing.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
usage() { sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; }
WHEN_IDLE=0; IDLE_MIN=10; POLL=30; DRY=0; DEVS=0; users=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --when-idle) WHEN_IDLE=1; shift ;;
    --idle-min) IDLE_MIN="${2:?--idle-min needs minutes}"; shift 2 ;;
    --poll) POLL="${2:?--poll needs seconds}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --developers) DEVS=1; shift ;;
    -*) echo "unknown option $1 (try --help)"; exit 2 ;;
    *) users+=("$1"); shift ;;
  esac
done
# put <owner> <mode> <dest>: stdin into a file. Not `install /dev/stdin`: uutils' install (Ubuntu 26.04's coreutils, 0.12.0)
# fails with "No such file or directory" when the destination exists, so every rerun stopped there.
put() { local t; t="$(mktemp)"; cat > "$t"; install -o "$1" -g "$1" -m "$2" "$t" "$3"; local rc=$?; rm -f "$t"; return $rc; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
NAMED=${#users[@]}
[ "$NAMED" -gt 0 ] || mapfile -t users < <(/usr/local/sbin/stevin-instance ports | cut -d' ' -f1)
declare -A DEV
declare -A DEVELOPER                      # DEV is emptied once --developers lets an account be pulled; this one stays
while read -r u; do [ -n "$u" ] && DEV[$u]=1 && DEVELOPER[$u]=1; done < <(python3 -I "$HERE/instance.py" developers)
if [ "$NAMED" = 0 ] && [ "$DEVS" = 0 ]; then
  kept=()
  for U in "${users[@]}"; do
    if [ -n "${DEV[$U]:-}" ]; then echo "== $U: a developer's checkout, left alone (hosted/update.sh $U: indexes, configuration, unit)"
    else kept+=("$U"); fi
  done
  users=("${kept[@]}")
fi
declare -A PORT
while read -r u p; do PORT[$u]=$p; done < <(/usr/local/sbin/stevin-instance ports)
[ "$DRY" = 1 ] || install -m 0755 "$HERE/instance.py" /usr/local/sbin/stevin-instance

# GIT_TERMINAL_PROMPT=0: a fetch that cannot log in fails and says so, never asks root for a login
as_user() { local U="$1"; shift; runuser -u "$U" -- env HOME="$(getent passwd "$U" | cut -d: -f6)" GIT_TERMINAL_PROMPT=0 "$@"; }

# fetch_main <account>: fetches the code the account is updated to and prints the ref to compare with or merge. A
# developer's origin is GitHub over HTTPS, reached only with the developer's own gh login, which root's runuser does not
# have (none made yet, or kept in a keyring only the developer's session reaches, and git would ask root for a GitHub
# login); main is pushed to the worker's bare repository too, so a developer's main comes from there.
fetch_main() {
  local U="$1" H; H="$(getent passwd "$U" | cut -d: -f6)"
  if [ -n "${DEVELOPER[$U]:-}" ]; then as_user "$U" git -C "$H/stevin" fetch -q /srv/stevin/repo.git main && echo FETCH_HEAD
  else as_user "$U" git -C "$H/stevin" fetch -q && echo '@{u}'; fi
}

# The indexes are built once, in the admin's account, and copied to the others on every update, not only when an account
# is made, so that an index built afterwards reaches everyone. A file newer there than here is copied again.
ADMIN="$(stat -c %U /srv/stevin/repo.git)"; ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"

# In a restricted zone the code comes from GitHub by fetch alone, through the zone's web
# proxy: the admin's checkout fetches from its origin, and the bare repository the others pull from fetches main from it
# too (on the worker the admin pushes to it). Pushing is refused (hosted/provision-zone.sh's pre-push hook).
ZONE=""
if ZONE="$(/usr/local/sbin/stevin-instance zone 2>/dev/null)"; then
  WP="$(/usr/local/sbin/stevin-instance web-proxy)"
  # the machine's own no_proxy kept: replacing it would send a local PyPI mirror to the web proxy, which cannot reach it
  NP="${no_proxy:-${NO_PROXY:-}}"; NP="${NP:+$NP,}localhost,127.0.0.1"
  export http_proxy="$WP" https_proxy="$WP" HTTP_PROXY="$WP" HTTPS_PROXY="$WP" no_proxy="$NP" NO_PROXY="$NP"
  # the zone's web proxy inspects HTTPS and signs with the company's own root, which the system's certificate store holds
  # (uv, with its own built-in roots, refuses it, "invalid peer certificate: UnknownIssuer"; Python's
  # requests and httpx carry their own bundle too): every download is told to trust the system's store
  export UV_SYSTEM_CERTS=1 UV_NATIVE_TLS=1 SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
  if [ "$DRY" = 0 ]; then
    runuser -u "$ADMIN" -- env HOME="$ADMIN_HOME" GIT_TERMINAL_PROMPT=0 https_proxy="$WP" \
      git -C /srv/stevin/repo.git fetch -q origin +refs/heads/main:refs/heads/main
    echo "== $ZONE: /srv/stevin/repo.git main at $(git -C /srv/stevin/repo.git rev-parse --short main), fetched from GitHub"
  fi
fi
# What the admin's account builds or measures and every account reads: the indexes, and the provider scan's result
# (server/providers.py).
INDEX_FILES=(kernel/mathlib.sqlite corpus/names/names.sqlite search/data/constants.jsonl.gz search/data/names.tsv.gz
             config/providers.scan.local.json)

# indexes_behind <account>: the files of INDEX_FILES the admin's account has newer than this one, one per line
indexes_behind() {
  local U="$1" H f; H="$(getent passwd "$U" | cut -d: -f6)"
  [ "$U" = "$ADMIN" ] && return 0
  for f in "${INDEX_FILES[@]}"; do
    [ -f "$ADMIN_HOME/stevin/$f" ] && [ "$ADMIN_HOME/stevin/$f" -nt "$H/stevin/$f" ] && echo "$f"
  done
  return 0
}

sync_indexes() {
  local U="$1" H f; H="$(getent passwd "$U" | cut -d: -f6)"
  for f in $(indexes_behind "$U"); do
    install -D -o "$U" -g "$U" -m 0644 -p "$ADMIN_HOME/stevin/$f" "$H/stevin/$f"
    echo "   $f from $ADMIN's account"
  done
}

# history_of <account> <checkout> <ref>: how the checkout stands to the main it is updated to, one word and a reason:
#   same          ref shares history with HEAD: a fast-forward, as always
#   new           ref's history is new, its one root made from exactly this checkout's HEAD (the root's subject is
#                 "Stevin, from <repository>@<HEAD's full sha>"), and no tracked file is changed: the checkout moves onto
#                 it once, keeping every file git ignores (pages, records, *.local.toml, logs, .run, indexes, venvs)
#   foreign …     ref's history is new and the checkout may not move onto it, with the reason
# The lock files are left out of "changed": update_one puts them back before it pulls.
history_of() {
  local U="$1" C="$2" ref="$3" roots subj from head
  if as_user "$U" git -C "$C" merge-base HEAD "$ref" >/dev/null 2>&1; then echo same; return; fi
  roots="$(as_user "$U" git -C "$C" rev-list --max-parents=0 "$ref")"
  [ "$(wc -l <<< "$roots")" = 1 ] || { echo "foreign: main has no history in common with this checkout and more than one root"; return; }
  subj="$(as_user "$U" git -C "$C" log -1 --format=%s "$roots")"
  from="$(sed -nE 's/^Stevin, from [A-Za-z0-9._-]+@([0-9a-f]{40})$/\1/p' <<< "$subj")"
  [ -n "$from" ] || { echo "foreign: main has no history in common with this checkout, and its first commit names no commit it was made from"; return; }
  head="$(as_user "$U" git -C "$C" rev-parse HEAD)"
  [ "$from" = "$head" ] || { echo "foreign: main's new history was made from ${from:0:12}, this checkout is at ${head:0:12} (update it to that commit first)"; return; }
  [ -z "$(as_user "$U" git -C "$C" status --porcelain --untracked-files=no -- . ':(exclude)uv.lock' ':(exclude)sandbox/uv.lock')" ] \
    || { echo "foreign: a tracked file is changed in this checkout"; return; }
  echo new
}

update_one() {
  local U="$1" H before after ref
  H="$(getent passwd "$U" | cut -d: -f6)"
  echo "== $U"
  if [ -n "${DEV[$U]:-}" ] && [ "$DEVS" = 1 ]; then
    # --developers: pulled like any other, but only from main with nothing uncommitted (never the developer's work)
    local branch dirty
    branch="$(as_user "$U" git -C "$H/stevin" rev-parse --abbrev-ref HEAD)"
    dirty="$(as_user "$U" git -C "$H/stevin" status --porcelain --untracked-files=no)"
    if [ "$branch" = main ] && [ -z "$dirty" ]; then
      if ! { ref="$(fetch_main "$U")" && { as_user "$U" git -C "$H/stevin" merge-base --is-ancestor HEAD "$ref" \
                                            || [ "$(history_of "$U" "$H/stevin" "$ref")" = new ]; }; }; then
        echo "   main does not fast-forward to /srv/stevin/repo.git's main: left alone"; return
      fi
      DEV[$U]=""                          # from here on as any other account: pulled, venvs, configured, restarted
    else
      echo "   on ${branch}${dirty:+, with uncommitted changes}: not pulled"
    fi
  fi
  if [ -n "${DEV[$U]:-}" ]; then
    # a developer's checkout: never pulled, never restarted (the developer runs scripts/restart.sh)
    if [ "$DRY" = 1 ]; then
      echo "   a developer's account: would configure $U, no pull, no restart"
      for f in $(indexes_behind "$U"); do echo "   would copy $f from $ADMIN's account"; done
      return
    fi
    sync_indexes "$U"
    /usr/local/sbin/stevin-instance local "$U" | put "$U" 0600 "$H/stevin/config/endpoints.local.toml"
    /usr/local/sbin/stevin-instance budgets "$U" | put "$U" 0600 "$H/stevin/config/budgets.local.toml"
    put "$U" 0644 "$H/.config/systemd/user/stevin.service" < "$H/stevin/hosted/stevin.service"
    "$HERE/as.sh" "$U" systemctl --user daemon-reload
    echo "   configured; not pulled, not restarted: $U runs scripts/restart.sh"
    return
  fi
  if [ "$DRY" = 1 ]; then
    echo "   would pull, configure and restart $U"
    for f in $(indexes_behind "$U"); do echo "   would copy $f from $ADMIN's account"; done
    return
  fi
  before="$(as_user "$U" git -C "$H/stevin" rev-parse HEAD)"
  ref="$(fetch_main "$U")"
  # the lock files as committed before the pull: where uv installs from a PyPI mirror of its own (a
  # zone's), every install writes the mirror's addresses into them, and a pull of a commit that changes them would refuse
  # ("would be overwritten"); the next install writes them again
  local history moved=0
  history="$(history_of "$U" "$H/stevin" "$ref")"
  case "$history" in
    foreign*) echo "   NOT UPDATED: ${history#foreign: }; left alone"; return 0 ;;
  esac
  as_user "$U" git -C "$H/stevin" checkout -q -- uv.lock sandbox/uv.lock
  if [ "$history" = new ]; then
    # once: onto main's new history, made from this very commit. --keep moves the tracked files only: what only the
    # old history tracked goes, and every file git ignores stays where it is
    echo "   onto main's new history, made from this checkout's commit; every ignored file kept"
    as_user "$U" git -C "$H/stevin" reset -q --keep "$ref"
    moved=1
  else
    as_user "$U" git -C "$H/stevin" merge -q --ff-only "$ref"
  fi
  after="$(as_user "$U" git -C "$H/stevin" rev-parse HEAD)"
  echo "   $before -> $after"
  if ! as_user "$U" git -C "$H/stevin" diff --quiet "$before" "$after" -- uv.lock sandbox/uv.lock kernel/lean/lean-toolchain; then
    "$HERE/as.sh" "$U" bash -c 'elan toolchain install "$(cat kernel/lean/lean-toolchain)" >/dev/null && uv sync -q && uv sync -q --project sandbox'
  fi
  sync_indexes "$U"
  /usr/local/sbin/stevin-instance local "$U" | put "$U" 0600 "$H/stevin/config/endpoints.local.toml"
  /usr/local/sbin/stevin-instance budgets "$U" | put "$U" 0600 "$H/stevin/config/budgets.local.toml"
  # the unit too, from the code just pulled, so that a change to the unit reaches every account
  put "$U" 0644 "$H/.config/systemd/user/stevin.service" < "$H/stevin/hosted/stevin.service"
  "$HERE/as.sh" "$U" systemctl --user daemon-reload
  # the restart migrates the account's pages to the new code's format before its server starts (server/migrate.py); a
  # page it refuses keeps the server down, so the account goes back to the code it had, its pages as they were
  local restarted=1
  "$HERE/as.sh" "$U" scripts/restart.sh | tail -4 || restarted=0
  if ! "$HERE/as.sh" "$U" ./stevinctl records status >/dev/null; then
    echo "   $U: a page could not be migrated (\`./stevinctl records migrate --dry-run\` in $U's account says which); back to $before"
    "$HERE/as.sh" "$U" ./stevinctl stop >/dev/null
    "$HERE/as.sh" "$U" ./stevinctl records restore
    as_user "$U" git -C "$H/stevin" reset -q --keep "$before"
    "$HERE/as.sh" "$U" scripts/restart.sh | tail -4
    return 0
  fi
  [ "$restarted" = 1 ] || return 1
  # worktree slots run branches of their own and are left alone; their config is derived from the one
  # just written, so the account refreshes them when it chooses
  for s in "$H"/stevin-wt/wt[1-9]; do
    [ -d "$s" ] && echo "   slot $(basename "$s") left as it is: ./stevinctl wt refresh ${s##*wt} in $U's account takes the new config"
    [ -d "$s" ] && [ "$moved" = 1 ] && echo "   slot $(basename "$s") is still on the old history: its branch moves across as a patch"
  done
  return 0
}

# behind <account>: its checkout is behind what fetch_main fetched (the admin's from origin, a developer's and the others'
# from the worker's bare repository), or its server runs another version than its checkout (the admin's, whose checkout is
# where commits are made; or a restart that failed)
behind() {
  local U="$1" H running head ref; H="$(getent passwd "$U" | cut -d: -f6)"
  ref="$(fetch_main "$U")"
  [ "$(as_user "$U" git -C "$H/stevin" rev-list --count "HEAD..$ref")" != 0 ] && return 0   # commits to pull; a checkout ahead of it is not behind
  [ -n "$(indexes_behind "$U")" ] && return 0                                                  # an index built since in the admin's account
  # the registry changed since its configuration was written (a new [worker.search] entry, say)
  /usr/local/sbin/stevin-instance local "$U" | cmp -s - "$H/stevin/config/endpoints.local.toml" || return 0
  /usr/local/sbin/stevin-instance budgets "$U" | cmp -s - "$H/stevin/config/budgets.local.toml" || return 0
  running="$(curl -s --max-time 3 "http://127.0.0.1:${PORT[$U]:-0}/api/idle" | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("commit") or "")' 2>/dev/null || true)"
  head="$(as_user "$U" git -C "$H/stevin" rev-parse --short=12 HEAD)"
  [ -n "$running" ] && [ "$running" != "$head" ]
}

# ready <account>: 0 when it may be updated now; prints why either way (server/updates.py verdict)
ready() {
  local U="$1" body code
  body="$(mktemp)"
  code="$(curl -s -o "$body" -w '%{http_code}' --max-time 3 "http://127.0.0.1:${PORT[$U]:-0}/api/idle" || true)"
  python3 -I "$HERE/../server/updates.py" verdict "$IDLE_MIN" "${code:-000}" < "$body"
  local rc=$?; rm -f "$body"; return $rc
}

if [ "$WHEN_IDLE" = 0 ]; then
  for U in "${users[@]}"; do update_one "$U"; done
else
  pending=()
  for U in "${users[@]}"; do
    if behind "$U"; then pending+=("$U"); else echo "== $U: already at the newest code and configuration"; fi
  done
  declare -A said
  while [ ${#pending[@]} -gt 0 ]; do
    left=()
    for U in "${pending[@]}"; do
      if why="$(ready "$U")"; then
        echo "$(date +%H:%M:%S) $U: $why: updating"
        update_one "$U"
      else
        [ "${said[$U]:-}" = "$why" ] || echo "$(date +%H:%M:%S) $U: waiting, $why"
        said[$U]="$why"; left+=("$U")
      fi
    done
    pending=("${left[@]}")
    [ ${#pending[@]} -eq 0 ] || [ "$DRY" = 1 ] && break
    sleep "$POLL"
  done
fi
[ "$DRY" = 1 ] || bash "$HERE/firewall.sh" >/dev/null
# in a zone, everything the zone's server promises, checked again after every update (one verdict line)
[ -z "$ZONE" ] || [ "$DRY" = 1 ] || bash "$HERE/zone-check.sh"
