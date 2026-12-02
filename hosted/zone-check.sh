#!/usr/bin/env bash
# Everything a restricted zone's server promises, checked on the machine as it stands. Run as root ON the zone's
# server; hosted/provision-zone.sh runs it at its end and hosted/update.sh after
# every update. Read-only but for one dry-run push per checkout (refused before anything is sent) and a consent file in
# a temporary directory.
#
#   sudo bash hosted/zone-check.sh [-v]
#
# One line per check, then the verdict line; exit 1 when any check failed.
#   the lock       /etc/stevin-zone.toml is root's, readable, and what the registry says
#   git            the system's pre-push hook refuses every remote but a local path, in every checkout and the bare
#                  repository (a dry-run push to origin)
#   per account    no key for a model outside; the proxy's upstream is the zone's model, every agent's table on it with
#                  `controlled = true` and `vision = false`; the egress gateway's proxy is the zone's; every locked
#                  component stays off even when asked on; no process but the egress gateway has a web proxy in its
#                  environment; a direct connection out is refused; the workspace server listens on the loopback only,
#                  and Caddy's account reaches it;
#                  every host in the egress gateway's log is one config/egress.toml names (or a paper domain the author
#                  allowed), every query in it short
#   the door       Caddy is running
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VERBOSE=0; [ "${1:-}" = "-v" ] && VERBOSE=1
[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && { sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
INST=/usr/local/sbin/stevin-instance
ZONE="$("$INST" zone 2>/dev/null)" || { echo "zone-check: this machine is in no zone (no [zone] in /etc/stevin/worker.toml)"; exit 2; }
WP="$("$INST" web-proxy)"
n=0; fails=0
ok() { n=$((n + 1)); [ "$VERBOSE" = 1 ] && echo "  ok    $*"; return 0; }
bad() { n=$((n + 1)); fails=$((fails + 1)); echo "  FAIL  $*"; }
check() { local what="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$what"; else bad "$what"; fi; }
not() { ! "$@"; }

# the lock
check "the lock /etc/stevin-zone.toml is root's and mode 644" test "$(stat -c '%U %a' /etc/stevin-zone.toml 2>/dev/null)" = "root 644"
check "the lock is what the registry says" cmp -s /etc/stevin-zone.toml <("$INST" zone-policy)

# git
check "git's system pre-push hook is the zone's" test "$(git config --system core.hooksPath)" = /etc/stevin-git-hooks -a -x /etc/stevin-git-hooks/pre-push
hook_refuses() {    # <account> <repository>: the hooks git uses there, as that account (its own settings included), are the
                    # zone's, and the account can run the pre-push hook, which refuses a remote outside. Asked of git and
                    # of the hook directly: git runs a pre-push hook only after it has reached the remote, which from here
                    # it cannot (a dry-run push to GitHub fails before the hook, and the check with it)
  local home hooks
  home="$(getent passwd "$1" | cut -d: -f6)"
  hooks="$(runuser -u "$1" -- env HOME="$home" git -C "$2" rev-parse --git-path hooks 2>/dev/null)"
  [ "$hooks" = /etc/stevin-git-hooks ] || return 1
  # the hook's words captured first: it exits 1 when it refuses, and under pipefail `hook | grep` would fail although grep
  # found them
  local said
  said="$(runuser -u "$1" -- env HOME="$home" "$hooks/pre-push" origin https://github.com/zone-check/refused.git </dev/null 2>&1)"
  grep -q 'refused, nothing leaves the zone' <<< "$said"
}
proxy_takes_zone_inside() {   # <proxy's pid> <checkout>: the running proxy's model services, read by the proxy's own
                              # loader (proxy/upstreams.py) from that process's environment, have as their default
                              # the one named zone, marked controlled
  [ -r "/proc/$1/environ" ] || return 1
  python3 -I - "$2/proxy/upstreams.py" "/proc/$1/environ" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("upstreams", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
with open(sys.argv[2], "rb") as fh:
    env = dict(kv.split("=", 1) for kv in fh.read().decode(errors="replace").split("\0") if "=" in kv)
d = mod.load(env).default
sys.exit(0 if d.name == "zone" and d.controlled else 1)
PY
}
ADMIN="$(stat -c %U /srv/stevin/repo.git)"
check "the bare repository cannot push out of the zone" hook_refuses "$ADMIN" /srv/stevin/repo.git

# per account
mapfile -t ACCOUNTS < <("$INST" ports | cut -d' ' -f1)
for U in "${ACCOUNTS[@]}"; do
  H="$(getent passwd "$U" | cut -d: -f6)"
  PORT="$("$INST" ports | awk -v u="$U" '$1 == u { print $2 }')"
  check "$U: its checkout cannot push out of the zone" hook_refuses "$U" "$H/stevin"
  check "$U: no key for a model outside the zone" test ! -e "$H/.apikeys/openrouter_ai"
  # the configuration and the consent, as the account's own processes read them (server/config.py, server/consent.py)
  out="$(cd /tmp && "$HERE/as.sh" "$U" python3 -c '
import os, sys, tempfile
sys.path.insert(0, ".")
from server import config, consent
cfg, wp = config.load_config(), sys.argv[1]
u = config.upstream(cfg)
print("upstream", "ok" if u["name"] == "zone" and not u["openrouter"] else "FAIL " + u["url"])
roles = [r for r, t in (cfg.get("agents") or {}).items() if isinstance(t, dict) and t.get("url")]
wrong = [r for r in roles if (cfg["agents"][r].get("controlled") is not True or cfg["agents"][r].get("vision") is not False)]
print("agents", "ok" if roles and not wrong else "FAIL " + ",".join(wrong or ["none"]))
print("egress", "ok" if config.egress_proxy(cfg) == wp else "FAIL " + repr(config.egress_proxy(cfg)))
z = consent.zone()
os.environ["CONSENT_FILE"] = os.path.join(tempfile.mkdtemp(), "consent.toml")
consent.save({c: True for c in consent.COMPONENTS}, who="zone-check")
on = [c for c in z.get("locked") or {} if consent.load()[c]]
print("locked", "ok" if z.get("locked") and not on else "FAIL " + (",".join(on) or "no zone file read"))
' "$WP" 2>&1)"
  for k in upstream agents egress locked; do
    line="$(grep "^$k " <<< "$out" | head -1)"
    case "$line" in "$k ok") ok "$U: $k" ;; *) bad "$U: $k: ${line:-$(tail -1 <<< "$out")}" ;; esac
  done
  # environments: only the egress gateway may hold a web proxy. The installation's processes are those ./stevinctl keeps a pid
  # file for (the services, the page drivers) and everything they started; the account's own login shells are not
  # among them (the admin's shell, with the zone's proxy set, is no leak).
  leaky=""; seen=0
  tree() { local p; echo "$1"; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do tree "$p"; done; }
  for f in "$H"/stevin/.run/*.pid; do
    [ -f "$f" ] || continue
    name="$(basename "$f" .pid)"; [ "$name" = egress ] && continue
    pid="$(cat "$f" 2>/dev/null)"; [ -n "$pid" ] && [ -d "/proc/$pid" ] || continue
    for p in $(tree "$pid"); do
      seen=$((seen + 1))
      # read whole first: under pipefail a `tr | grep -q` that stops at the first match may count as no match
      envs="$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null || true)"
      grep -qiE '^(https?|all)_proxy=.' <<< "$envs" \
        && leaky+=" $p($name: $(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | cut -c1-40))"
    done
  done
  check "$U: no process of the installation but the egress gateway has a web proxy ($seen looked at)${leaky:+:$leaky}" \
    test -z "$leaky" -a "$seen" -gt 0
  check "$U: a direct connection out is refused" not runuser -u "$U" -- curl --noproxy '*' -sS -m 8 -o /dev/null https://github.com
  addrs="$(ss -ltnH "sport = :$PORT" | awk '{print $4}' | sed 's/:[0-9]*$//' | sort -u | tr '\n' ' ')"
  check "$U: the server on port $PORT listens on the loopback only (${addrs:-not listening})" test "$addrs" = "127.0.0.1 "
  # the proxy forwards to the zone's own model as to a machine inside, asking no consent (without it every model call
  # is refused, "consent: models may not leave this computer")
  ppid="$(cat "$H/stevin/.run/proxy.pid" 2>/dev/null)"
  check "$U: the proxy takes the zone's model for one inside (its default model service is zone, controlled)" \
    proxy_takes_zone_inside "${ppid:-0}" "$H/stevin"
  # the door: Caddy's own account reaches the server through the firewall (if it is reset, every link answers 502)
  check "$U: Caddy reaches the server on port $PORT" runuser -u caddy -- curl -sS -o /dev/null -m 8 "http://127.0.0.1:$PORT/"
  # the egress gateway's log: every host one egress.toml names (or a paper domain the author allowed), every query short
  out="$(python3 -I - "$H/stevin" <<'PY' 2>&1
import json, sys, tomllib
from pathlib import Path
from urllib.parse import urlsplit
root = Path(sys.argv[1])
eg = tomllib.loads((root / "config" / "egress.toml").read_text())
hosts = {h for s in eg.get("services", {}).values() for h in s.get("hosts") or []}
try:
    domains = set((tomllib.loads((root / "config" / "consent.toml").read_text()).get("papers") or {}).get("domains") or [])
except OSError:
    domains = set()
def known(host, service):
    return service == "web" or host in hosts or host in domains or any(h.startswith(".") and host.endswith(h) for h in hosts)
odd, long, n = [], [], 0
log = root / "logs" / "egress.jsonl"
for line in (log.open() if log.exists() else []):
    try:
        r = json.loads(line)
    except ValueError:
        continue
    n += 1
    host = urlsplit(r.get("url") or "").hostname or ""
    if r.get("url") and not known(host, r.get("service")):
        odd.append(host)
    if r.get("kind") == "search" and len(str(r.get("asked") or "")) > 300:
        long.append(str(r["asked"])[:60])
print("hosts", "ok" if not odd else "FAIL " + ", ".join(sorted(set(odd))[:5]), n)
print("queries", "ok" if not long else "FAIL " + " | ".join(long[:3]), n)
PY
)"
  for k in hosts queries; do
    line="$(grep "^$k " <<< "$out" | head -1)"
    case "$line" in "$k ok"*) ok "$U: egress $k (${line##* } requests)" ;; *) bad "$U: egress $k: ${line:-$out}" ;; esac
  done
done
[ "${#ACCOUNTS[@]}" -gt 0 ] || echo "  (no accounts yet: hosted/add-user.sh)"

# the door
check "Caddy is running" systemctl is-active --quiet caddy

if [ "$fails" = 0 ]; then echo "zone-check: $ZONE, $n checks passed"; exit 0; fi
echo "zone-check: $ZONE, $fails of $n checks FAILED"; exit 1
