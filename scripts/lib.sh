# scripts/lib.sh — what every script under scripts/ shares. Sourced, never run.
#
# Every script here is read-only unless its name says otherwise, idempotent (running
# it twice changes nothing a first run did not already change) and takes --dry-run,
# which prints the commands it would run and runs none of them.

[ -n "${STEVIN_LIB_SOURCED:-}" ] && return 0
STEVIN_LIB_SOURCED=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DRY_RUN=0

# --- saying things ------------------------------------------------------------

say()     { printf '%s\n' "$*"; }
section() { printf '\n== %s\n' "$*"; }
warn()    { printf '%s\n' "$*" >&2; }
die()     { printf '%s\n' "$*" >&2; exit 1; }

# run CMD…: run it, or under --dry-run print it and return 0.
run() {
  if [ "$DRY_RUN" = 1 ]; then printf '+ %s\n' "$*"; return 0; fi
  "$@"
}

# capture CMD…: like run, but its output is the point. Under --dry-run prints the
# command and produces nothing, so a caller reading the output sees an empty answer
# rather than a stale one.
capture() {
  if [ "$DRY_RUN" = 1 ]; then printf '+ %s\n' "$*" >&2; return 0; fi
  "$@"
}

# --- processes ----------------------------------------------------------------
#
# pgrep -f matches against a whole command line, and the shell that invokes these
# scripts carries the pattern in its own argv — so a bare `pgrep -f pytest` from a
# tool shell matches the tool shell, and `until ! pgrep -f …` never ends. Two guards,
# both cheap:
#   1. stevin_pids drops this process and every one of its ancestors.
#   2. the patterns written here spell their first letter as a class, `[p]ytest`,
#      which matches "pytest" but not the literal "[p]ytest" in our own argv.

# stevin_pids PATTERN [prog]: the pids whose command line matches PATTERN, never ours and
# never a command shell. Two things are dropped, and both had to be:
#   - this process and every ancestor of it;
#   - any shell running with -c, because such a shell carries in its own argv
#     whatever it was asked to run. Tool shells of other sessions are neither our
#     ancestors nor our children, so the ancestor walk alone does not reach them:
#     measured here, a bare `pgrep -f "bin/pytest -m slow"` answered with five
#     unrelated `/bin/bash -c` shells and nothing else.
# A shell is never the thing these scripts wait for (pytest is python, a driver is
# python, lean is a binary), so dropping it costs nothing and closes the hole.
# With a second argument "prog", PATTERN is matched against the basename of argv[0]
# instead of the whole command line. That is the difference between "the kernel is
# busy" and a list of every wrapper around it: the confinement chain passes the
# program's name down its own argv, so systemd-run, supervise.py and two unshares all
# carry the word "comparator" and match a whole-line search.
# Only this installation's: a process of another account (its cwd unreadable) or of another
# installation of this account (its cwd under that one's checkout or slow-suite copies: ~/stevin, ~/stevin-wt/wt<k>,
# ~/stevin-box, ~/stevin-box-<offset>) is never ours to wait for or to report.
stevin_pids() {
  python3 - "$1" "$$" "${2:-line}" "$ROOT" "$(box_dir)" <<'JMPIDS'
import glob, os, re, sys

pattern, me, how, root, box = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
home = os.path.expanduser("~")
mine = {os.path.realpath(root), os.path.realpath(box)}
others = {os.path.realpath(p) for p in [f"{home}/stevin", f"{home}/stevin-box", *glob.glob(f"{home}/stevin-wt/*"),
                                        *glob.glob(f"{home}/stevin-box-*")]} - mine

def under(path, roots):
    return any(path == r or path.startswith(r + "/") for r in roots)
try:
    rx = re.compile(pattern)
except re.error as e:
    sys.exit(f"stevin_pids: {pattern!r} is not a regex: {e}")

def ppid_of(pid):
    try:
        # "pid (comm) state ppid …", and comm may hold spaces and parentheses
        stat = open(f"/proc/{pid}/stat").read()
        return stat[stat.rindex(")") + 2:].split()[1]
    except (OSError, ValueError, IndexError):
        return None

# Both this helper and the script that called it: the helper is handed the pattern
# on its own command line, so without this it reports itself as a match every time.
ours = set()
for start in (me, str(os.getpid())):
    pid = start
    while pid and pid not in ("0", "1") and pid not in ours:
        ours.add(pid)
        pid = ppid_of(pid)

SHELLS = {"bash", "sh", "dash", "zsh", "ksh", "ash"}
for pid in os.listdir("/proc"):
    if not pid.isdigit() or pid in ours:
        continue
    try:
        argv = [a for a in open(f"/proc/{pid}/cmdline", "rb")
                .read().decode("utf-8", "replace").split("\0") if a]
    except OSError:
        continue                                  # it went away, or is not ours
    if not argv:
        continue                                  # a kernel thread
    if os.path.basename(argv[0]) in SHELLS and "-c" in argv[1:2]:
        continue
    try:
        cwd = os.path.realpath(os.readlink(f"/proc/{pid}/cwd"))
    except OSError:
        continue                                  # another account's: not ours to see
    if under(cwd, others) and not under(cwd, mine):
        continue                                  # another installation of this account's
    if rx.search(os.path.basename(argv[0]) if how == "prog" else " ".join(argv)):
        print(pid)
JMPIDS
}

# STEVIN_LEAN: everything the kernel does behind the confinement chain, not only a compile
# turn. A run shows up as `bin/lean --json`, `bin/leanchecker`, `bin/lake build`, the
# comparator or nanoda, at different stages of one certificate check, and watching only
# the first of those reports "no lean running" through a five-minute replay. It is a
# program name, so it is used as `stevin_pids "$STEVIN_LEAN" prog`.
STEVIN_LEAN='^(lean|leanchecker|lake|comparator|nanoda)$'

# progname PID: what it is running, for a line about it.
progname() {
  basename "$(tr '\0' '\n' < "/proc/$1/cmdline" 2>/dev/null | head -1)" 2>/dev/null || true
}

# stevin_running PATTERN [prog]: true while something other than us matches.
stevin_running() { [ -n "$(stevin_pids "$1" "${2:-line}")" ]; }

# elapsed PID: wall clock since it started, or nothing.
elapsed() { ps -o etime= -p "$1" 2>/dev/null | tr -d ' '; }

# pid_of NAME: the live pid from .run/NAME.pid, or nothing (a stale file says nothing).
pid_of() {
  local f=".run/$1.pid" p
  [ -f "$f" ] || return 0
  p="$(cat "$f" 2>/dev/null)" || return 0
  kill -0 "$p" 2>/dev/null && printf '%s\n' "$p"
}

# --- the configuration the services agree on ----------------------------------

# config ARGS: server/config.py's command on the configuration of the checkout in the current directory, with this
# checkout's code, since that one (a worktree slot's, another branch's) may be older
config() { (cd "$ROOT" && python3 -m server.config --root "$OLDPWD" "$@"); }
port() { config get "$1.port" 2>/dev/null || true; }   # the merged configuration's, moved by [instance] port_offset

# box_dir: where the slow suite's copies live (scripts/slow-copies.sh): ~/stevin-box for an account's main installation,
# ~/stevin-box-<offset> for a worktree slot, so that two installations' slow suites never share copies.
box_dir() {
  local off
  off="$(config port-offset 2>/dev/null || echo 0)"; off=$(( ${off:-0} % 1000 ))
  if [ "${off:-0}" = 0 ]; then echo "$HOME/stevin-box"; else echo "$HOME/stevin-box-$off"; fi
}

# --- argument parsing shared by every script ----------------------------------

# take_common ARG: consume the flags every script understands. Returns 0 if it did.
take_common() {
  case "$1" in
    --dry-run) DRY_RUN=1; return 0 ;;
    -h|--help) usage; exit 0 ;;
  esac
  return 1
}

# newest_run: "board page" of the driver to look at — the one running if there is
# one, else the page whose log was written last. Board names hold dashes
# ("sum-free"), the page never does, so the page is what follows the last dash.
newest_run() {
  local f name
  f="$(ls -t .run/agents-*.pid 2>/dev/null | head -1 || true)"
  if [ -n "$f" ]; then name="$(basename "$f" .pid)"; else
    f="$(ls -t logs/agents-*.log 2>/dev/null | head -1 || true)"
    [ -n "$f" ] || return 0
    name="$(basename "$f" .log)"
  fi
  name="${name#agents-}"
  printf '%s %s\n' "${name%-*}" "${name##*-}"
}
