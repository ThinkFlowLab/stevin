#!/usr/bin/env bash
# wt.sh — worktree slots: more installations of Stevin in this account, each a git worktree on a branch of its own.
# `./stevinctl wt …` runs this.
#
# The account's main installation is ~/stevin, on main, the one its user works in. Slot k is ~/stevin-wt/wt<k>: a git
# worktree of the same repository (one .git, no second clone), with its own server, driver, kernel, sandbox, proxy and
# gateway, its ports at the account's offset + 100·k, its own records (empty, or copies of boards named at creation),
# a fifth of the main installation's daily limit, and a user unit `stevin-wt@<k>` that starts it after a reboot. How
# many slots the account has is the registry's (`worktrees`, hosted/instance.py), which also has the firewall protect
# the slots' ports from other accounts: without it `new` refuses.
#
# This one CHANGES STATE (new, rm, refresh); ls and link only read. --dry-run prints every command, runs none.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

LIVE="${STEVIN_WT_LIVE:-$HOME/stevin}"                 # the account's main installation, whichever checkout this script runs from
WT="${STEVIN_WT_DIR:-$HOME/stevin-wt}"     # STEVIN_WT_LIVE, STEVIN_WT_DIR: the tests' own
UNIT_TEMPLATE="stevin-wt@.service"
WTC="$ROOT/scripts/wt_config.py"     # this checkout's, so that a branch can bring its own

usage() {
  cat <<'USAGE'
usage: ./stevinctl wt new <branch> [--base REF] [--boards A,B] [--daily USD] [--dry-run]
       ./stevinctl wt ls
       ./stevinctl wt rm <k> [--force] [--dry-run]
       ./stevinctl wt refresh <k> [--dry-run]
       ./stevinctl wt link <k>

  new      the lowest free slot k: ~/stevin-wt/wt<k> on <branch> (made from --base, default origin/main, if it does
           not exist yet), its venvs, its config derived from ~/stevin's, copies of the boards named, started by the
           user unit stevin-wt@<k>; prints its ports and address
  ls       every slot: branch, server port, up or down, boards, last activity
  rm       stop slot k, archive its pages and central log to ~/stevin-wt/.archive/, remove the worktree; the branch is
           kept. Refuses while the worktree has changes not committed, unless --force
  refresh  write slot k's config again from ~/stevin's (after hosted/update.sh changed it), install the user unit
           from the slot's checkout again, and restart it
  link     how to reach slot k from your own computer or the tablet
USAGE
}

slot_dir()  { echo "$WT/wt$1"; }
slots_max() { python3 "$WTC" slots "$LIVE"; }
slot_port() { (cd "$(slot_dir "$1")" && port server); }

free_slot() {
  local n k; n="$(slots_max)"
  for k in $(seq 1 "$n"); do [ -e "$(slot_dir "$k")" ] || { echo "$k"; return 0; }; done
  return 1
}

need_slot() {
  [[ "${1:-}" =~ ^[1-9]$ ]] || die "wt: a slot is a number 1 to 9"
  [ -d "$(slot_dir "$1")" ] || die "wt: no slot $1 ($(slot_dir "$1") does not exist)"
}

install_unit() {        # install_unit DIR: the account's unit template from slot DIR's checkout, so that the unit
  # starts what that checkout has (its entry point is the one its branch names)
  run mkdir -p "$HOME/.config/systemd/user"
  run cp "$1/hosted/$UNIT_TEMPLATE" "$HOME/.config/systemd/user/$UNIT_TEMPLATE"
  run systemctl --user daemon-reload
}

write_config() {        # write_config K DIR: the slot's endpoints.local.toml and the settings it copies
  local k="$1" d="$2" f
  if [ "$DRY_RUN" = 1 ]; then say "+ $WTC local $LIVE $k > $d/config/endpoints.local.toml"; return 0; fi
  python3 "$WTC" local "$LIVE" "$k" > "$d/config/endpoints.local.toml.new"
  chmod 600 "$d/config/endpoints.local.toml.new"; mv "$d/config/endpoints.local.toml.new" "$d/config/endpoints.local.toml"
  for f in budgets.local.toml models.local.toml consent.toml formaliser.toml storage.toml; do
    if [ -f "$LIVE/config/$f" ] && [ ! -f "$d/config/$f" ]; then cp -p "$LIVE/config/$f" "$d/config/$f"; fi
  done
  return 0
}

cmd_new() {
  local branch="" base="origin/main" boards="" daily=""
  while [ $# -gt 0 ]; do
    take_common "$1" && { shift; continue; }
    case "$1" in
      --base)   base="${2:?--base needs a ref}"; shift 2 ;;
      --boards) boards="${2:?--boards needs names}"; shift 2 ;;
      --daily)  daily="${2:?--daily needs dollars}"; shift 2 ;;
      -*) die "wt new: unknown option $1 (try --help)" ;;
      *) [ -z "$branch" ] || die "wt new: one branch"; branch="$1"; shift ;;
    esac
  done
  [ -n "$branch" ] || die "wt new: which branch? (./stevinctl wt new feat/<what>)"
  [ "$(slots_max)" -gt 0 ] || die "wt new: this account has no worktree slots. The admin sets \`worktrees = N\` for it in
/etc/stevin/worker.toml and runs hosted/update.sh: that also has the firewall protect the slots' ports."
  local b
  for b in ${boards//,/ }; do [ -d "$LIVE/server/pages/$b" ] || die "wt new: no board $b in $LIVE/server/pages"; done
  local k d; k="$(free_slot)" || die "wt new: all $(slots_max) slots are taken (./stevinctl wt ls; ./stevinctl wt rm <k>)"
  d="$(slot_dir "$k")"
  section "slot $k: $d on $branch"
  run mkdir -p "$WT"
  run git -C "$LIVE" fetch -q origin
  if git -C "$LIVE" rev-parse -q --verify "refs/heads/$branch" >/dev/null \
     || git -C "$LIVE" rev-parse -q --verify "refs/remotes/origin/$branch" >/dev/null; then
    run git -C "$LIVE" worktree add -q "$d" "$branch"
  else
    run git -C "$LIVE" worktree add -q -b "$branch" "$d" "$base"
  fi
  [ "$DRY_RUN" = 1 ] || cd "$d"
  section "config (ports at offset $(python3 -c "import tomllib,sys; print(int(tomllib.load(open('$LIVE/config/endpoints.local.toml','rb'))['instance'].get('port_offset',0)) + 100*$k)"))"
  run mkdir -p "$d/config" "$d/logs" "$d/.run" "$d/server/pages"
  write_config "$k" "$d"
  if [ "$DRY_RUN" = 1 ]; then say "+ $WTC spending $LIVE ${daily:+--daily $daily} > $d/config/spending.toml"
  else python3 "$WTC" spending "$LIVE" ${daily:+--daily "$daily"} > "$d/config/spending.toml"; fi
  section "indexes (hard links: a rebuild replaces a file by rename, so a link never sees half of one)"
  local f
  for f in $(cd "$LIVE" && ls -1 kernel/mathlib.sqlite corpus/names/names.sqlite search/data/* 2>/dev/null); do
    [ -f "$LIVE/$f" ] || continue
    run mkdir -p "$d/$(dirname "$f")"
    run ln -f "$LIVE/$f" "$d/$f"
  done
  section "venvs, the kernel project and the earlier toolchain's"
  # not started here: the unit starts the slot once its records are in place, so that its start migrates them
  if [ "$DRY_RUN" = 1 ]; then say "+ (cd $d && ./stevinctl setup --no-start)"
  else (cd "$d" && ./stevinctl setup --no-start); fi
  python3 "$WTC" earlier "$LIVE" | while read -r lean_dir mathlib; do
    if [ -f "$d/$lean_dir/lean-toolchain" ]; then run bash "$d/kernel/tools/earlier.sh" "$d/$lean_dir" "$mathlib"; fi
  done
  section "records"
  if [ -f "$LIVE/server/pages/lessons.jsonl" ]; then run cp -p "$LIVE/server/pages/lessons.jsonl" "$d/server/pages/"; fi
  for b in ${boards//,/ }; do
    run cp -a "$LIVE/server/pages/$b" "$d/server/pages/"
    say "  copied board $b"
  done
  section "the user unit stevin-wt@$k"
  install_unit "$d"
  run systemctl --user enable --now "stevin-wt@$k"
  if [ "$DRY_RUN" = 1 ]; then return 0; fi
  local p; p="$(slot_port "$k")"
  say "waiting for the slot's server on $p (the kernel's self-test takes a minute)"
  local i; for i in $(seq 1 120); do
    curl -fs -o /dev/null "http://127.0.0.1:$p/api/boards" && break
    sleep 5
  done
  curl -fs -o /dev/null "http://127.0.0.1:$p/api/boards" || die "wt new: slot $k's server does not answer on $p (journalctl --user -u stevin-wt@$k; $d/logs/)"
  section "slot $k is up"
  say "  branch  $branch"
  say "  dir     $d"
  say "  server  http://127.0.0.1:$p/"
  python3 "$WTC" links "$LIVE" "$k" --user "$(id -un)" --port "$p" | sed 's/^/  /'
  say "  work there: cd $d (a Claude session started there works on this slot only)"
}

cmd_ls() {
  local n k d p state boards last
  n="$(slots_max)"
  say "the account's main installation: $LIVE on $(git -C "$LIVE" branch --show-current), server $(cd "$LIVE" && port server)"
  say "worktree slots: $n"
  for k in $(seq 1 "$n"); do
    d="$(slot_dir "$k")"
    if [ ! -d "$d" ]; then say "  wt$k  free"; continue; fi
    p="$(slot_port "$k")"
    if curl -fs -o /dev/null "http://127.0.0.1:${p:-0}/api/boards"; then state=up; else state=down; fi
    boards="$(find "$d/server/pages" -mindepth 1 -maxdepth 1 -type d ! -name '.*' 2>/dev/null | wc -l)"
    last="$(find "$d/server/pages" -name '*.jsonl' -printf '%TY-%Tm-%Td %TH:%TM\n' 2>/dev/null | sort | tail -1)"
    say "  wt$k  $(git -C "$d" branch --show-current)  server ${p:-?}  $state  boards $boards  last ${last:-none}"
  done
}

cmd_rm() {
  local k="" force=0
  while [ $# -gt 0 ]; do
    take_common "$1" && { shift; continue; }
    case "$1" in --force) force=1; shift ;; *) k="$1"; shift ;; esac
  done
  need_slot "$k"
  local d branch dirty; d="$(slot_dir "$k")"; branch="$(git -C "$d" branch --show-current)"
  # a smoke test's challenge files are the kernel's, not anyone's work
  dirty="$(git -C "$d" status --porcelain | grep -v ' kernel/lean/Challenges/SmokeW' || true)"
  if [ -n "$dirty" ] && [ "$force" = 0 ]; then
    die "wt rm: slot $k ($branch) has changes not committed:
$dirty
commit or stash them, or --force to lose them"
  fi
  section "stopping slot $k"
  run systemctl --user disable --now "stevin-wt@$k" || true
  if [ "$DRY_RUN" = 1 ]; then say "+ (cd $d && ./stevinctl agents stop; ./stevinctl stop)"
  else (cd "$d" && ./stevinctl agents stop >/dev/null 2>&1; ./stevinctl stop) || true; fi
  local a; a="$WT/.archive/$(date +%Y-%m-%d-%H%M)-wt$k-${branch//\//-}"
  section "archiving to $a"
  run mkdir -p "$a"
  if [ -d "$d/server/pages" ]; then run cp -a "$d/server/pages" "$a/pages"; fi
  if [ -f "$d/logs/stevin.jsonl" ]; then run cp -p "$d/logs/stevin.jsonl" "$a/"; fi
  section "removing the worktree (the branch $branch stays)"
  run git -C "$LIVE" worktree remove --force "$d"
  say "slot $k is free"
}

cmd_refresh() {
  local k=""
  while [ $# -gt 0 ]; do take_common "$1" && { shift; continue; }; k="$1"; shift; done
  need_slot "$k"
  local d; d="$(slot_dir "$k")"
  write_config "$k" "$d"
  install_unit "$d"
  if [ "$DRY_RUN" = 1 ]; then say "+ (cd $d && scripts/restart.sh)"; else (cd "$d" && scripts/restart.sh); fi
}

cmd_link() {
  need_slot "${1:-}"
  local p; p="$(slot_port "$1")"
  say "slot $1's server: http://127.0.0.1:$p/ on the worker"
  say "from your own computer:  ssh -N -L $p:127.0.0.1:$p <the worker>   then http://localhost:$p/"
  python3 "$WTC" links "$LIVE" "$1" --user "$(id -un)" --port "$p"
}

sub="${1:-}"; [ $# -gt 0 ] && shift
case "$sub" in
  new) cmd_new "$@" ;;
  ls|list) cmd_ls ;;
  rm) cmd_rm "$@" ;;
  refresh) cmd_refresh "$@" ;;
  link) cmd_link "$@" ;;
  -h|--help|"") usage ;;
  *) die "wt: unknown command $sub (try --help)" ;;
esac
