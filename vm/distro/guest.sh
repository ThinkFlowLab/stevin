#!/usr/bin/env bash
# vm/distro/guest.sh: inside one distribution's VM (vm/test-distros.sh), as the person the README speaks to, a user
# with sudo and nothing of Stevin's. Follows the README: git, curl and uv, the clone (a bundle while the repository is
# private), `./stevinctl setup` with Enter's answers (--tier 2, the key from a file); where setup's check names a
# command for a missing package, that command is run as the person would, and setup again. Then c1 through the
# certificate check against the kernel it set up (tests/test_c1_replay.py), and one claim live: a typed row through a
# program's routes (server/external.py), the headless driver formalising, signing as the answers file says, searching
# and certifying it with the account's model service. Every finding is a line KEY=VALUE in ~/result.env; logs in ~/logs/.
set -uo pipefail
OUT="$HOME/result.env"; LOGS="$HOME/logs"; mkdir -p "$LOGS"; : > "$OUT"
put() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr '\n' ' ' | sed 's/ *$//')" >> "$OUT"; }
t() { date +%s; }
fail() { put verdict "$1"; put stage "$2"; exit 0; }
. /etc/os-release
put distro "$PRETTY_NAME"; put kernel "$(uname -r)"; put lsm "$(cat /sys/kernel/security/lsm 2>/dev/null)"
put memory_gb "$(awk '/MemTotal/ {printf "%.1f", $2/1048576}' /proc/meminfo)"

# 1. what the README asks for before the clone: git, curl, uv
if command -v apt-get >/dev/null; then pm="sudo DEBIAN_FRONTEND=noninteractive apt-get install -y"; sudo apt-get update -q >"$LOGS/pm.log" 2>&1
elif command -v dnf >/dev/null; then pm="sudo dnf install -y"
elif command -v zypper >/dev/null; then pm="sudo zypper --non-interactive install"
else fail "no package manager known to this script" prerequisites; fi
missing=""; for p in git curl; do command -v "$p" >/dev/null || missing="$missing $p"; done
[ -z "$missing" ] || $pm $missing >>"$LOGS/pm.log" 2>&1 || fail "git or curl did not install" prerequisites
put prerequisites "${missing:-none missing}"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh 2>"$LOGS/uv.log" | sh >>"$LOGS/uv.log" 2>&1
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || fail "uv did not install" prerequisites

# 2. the clone
# a clone already here (a VM kept with --keep, run again) is used as it is, its files as they stand
[ -d stevin/.git ] || { git init -q stevin && git -C stevin fetch -q "$HOME/stevin.bundle" refs/vm/test \
  && git -C stevin checkout -q -b main FETCH_HEAD; } || fail "the bundle did not clone" clone
cd stevin
[ -f .run/server.pid ] && ./stevinctl stop >/dev/null 2>&1        # what an earlier run here left running

# 3. setup, the commands its check names, setup again
t0=$(t); rounds=0; named=""
while :; do
  rounds=$((rounds + 1))
  ./stevinctl setup --tier 2 --model-service openrouter --key-file "$HOME/key" --no-start </dev/null >"$LOGS/setup-$rounds.log" 2>&1
  rc=$?
  [ "$rc" = 0 ] && break
  cmds="$(grep -oE 'sudo (apt|dnf|zypper|pacman) (install|-S) [A-Za-z0-9._+ -]+|systemctl --user start [A-Za-z0-9.@-]+|sudo sysctl -w [a-z._]+=[0-9]+' "$LOGS/setup-$rounds.log" \
          | sed 's/ *$//' | awk '!seen[$0]++')"
  if [ -z "$cmds" ] || [ "$rounds" -ge 3 ]; then
    put setup_rounds "$rounds"; put setup_said "$(grep -E '^setup|lacks|needed|not ' "$LOGS/setup-$rounds.log" | tail -6)"
    fail "setup failed" setup
  fi
  named="$named${named:+; }$(printf '%s' "$cmds" | paste -sd';')"
  while IFS= read -r c; do
    case "$c" in
      "sudo apt install "*) c="sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ${c#sudo apt install }" ;;
      "sudo dnf install "*) c="sudo dnf install -y ${c#sudo dnf install }" ;;
      "sudo zypper install "*) c="sudo zypper --non-interactive install ${c#sudo zypper install }" ;;
      "sudo pacman -S "*) c="sudo pacman -S --noconfirm ${c#sudo pacman -S }" ;;
    esac
    $c >>"$LOGS/pm.log" 2>&1 || { put setup_named "$named"; fail "a command setup named failed: $c" packages; }
  done <<< "$cmds"
done
put setup_rounds "$rounds"; put setup_named "${named:-nothing}"; put setup_seconds $(( $(t) - t0 ))
# this script's own uv runs below (the configuration, c1) with the installation's uv cache, as ./stevinctl gives its
# processes: a cache in the home directory would be this test's, not setup's
[ -d local ] && export XDG_CACHE_HOME="$PWD/local/cache"

# 4. start, and the kernel's self-test
t0=$(t)
./stevinctl start >"$LOGS/start.log" 2>&1 || { put start_said "$(tail -5 "$LOGS/start.log")"; fail "start failed" start; }
cfg() { uv run python -c "import sys; sys.path.insert(0, '.'); from server.config import load_config; print(load_config()$1)" 2>/dev/null; }
kport="$(cfg "['kernel']['port']")"; sport="$(cfg "['server']['port']")"
# the kernel's self-test (R-63): its walls' probe and a certification, in /info's `sandbox` once done
walls() { curl -s --max-time 3 "http://127.0.0.1:$kport/info" | python3 -c '
import sys, json
s = json.load(sys.stdin).get("sandbox") or {}
c = s.get("certify") or {}
print("pending" if "ok" not in s or ("ok" not in c and s.get("ok")) else "ok" if s["ok"] and c.get("ok") else
      "failed: " + str(s.get("error") or c.get("error") or {k: v for k, v in {**s.get("checks", {}), **c.get("checks", {})}.items() if not v})[:300])' 2>/dev/null; }
for _ in $(seq 1 120); do w="$(walls)"; case "$w" in ok|failed*) break ;; esac; sleep 5; done
put start_seconds $(( $(t) - t0 ))
put self_test "$(grep 'certify shape self-test' logs/kernel.log 2>/dev/null | tail -1 | grep -oE '"seconds": [0-9.]+' | tail -1 | grep -oE '[0-9.]+$') s"
put walls "${w:-no answer}"
[ "$w" = ok ] || fail "the kernel's self-test did not pass" kernel

# 5. c1 through the certificate check
t0=$(t)
if uv run pytest -q -m heavy tests/test_c1_replay.py >"$LOGS/c1.log" 2>&1; then put c1 passed; else put c1 "failed: $(tail -1 "$LOGS/c1.log")"; fi
put c1_seconds $(( $(t) - t0 ))

# 6. one claim live
t0=$(t)
./stevinctl mcp start >"$LOGS/mcp.log" 2>&1
tok="$(cat .run/external.token 2>/dev/null)"
api() { curl -s --max-time 30 -H @<(printf 'Authorization: Bearer %s\n' "$tok") -H "X-Stevin-Client: distro-test" -H 'Content-Type: application/json' "$@"; }
B=distro-test
page="$(api -X POST -d '{}' "http://127.0.0.1:$sport/api/external/boards/$B/pages" | python3 -c 'import sys,json; print(json.load(sys.stdin)["page"])' 2>/dev/null)"
[ -n "$page" ] || { put live "no page: $(api -X POST -d '{}' "http://127.0.0.1:$sport/api/external/boards/$B/pages" | head -c 300)"; fail "the live claim's page was refused" live; }
api -X POST -d "{\"kind\": \"claim\", \"text\": \"$(cat "$HOME/claim.txt")\"}" "http://127.0.0.1:$sport/api/external/pages/$B/$page/rows" >"$LOGS/row.json"
printf '{"signer": "distro-test", "default_choice": 0, "claims": [{"match": "", "sign": true, "search": true}]}\n' > "$HOME/answers.json"
timeout 3600 ./stevinctl agents run --board "$B" --page "$page" --answers "$HOME/answers.json" >"$LOGS/live.log" 2>&1
api "http://127.0.0.1:$sport/api/external/pages/$B/$page" >"$LOGS/live-page.json"
put live "$(python3 -c 'import sys,json; r=json.load(open(sys.argv[1]))["rows"]; print(" ".join(",".join(x.get("marks") or ["none"]) for x in r) or "no row")' "$LOGS/live-page.json" 2>/dev/null)"
put live_cost_usd "$(api "http://127.0.0.1:$sport/api/external/status" | python3 -c 'import sys,json; print(json.load(sys.stdin)["money"]["spentTodayUsd"])' 2>/dev/null)"
put live_seconds $(( $(t) - t0 ))
du -sh "$HOME" 2>/dev/null | cut -f1 | { read -r d; put disk "$d"; }
# what setup left in the home directory outside the clone (a self-contained installation keeps it in stevin/local/)
outside="$(cd "$HOME" && du -sh .elan .local/share/stevin .local/share/uv .cache go .apikeys .config/go 2>/dev/null | tr '\t' ' ' | paste -sd ';')"
put outside "${outside:-nothing}"
case "$(grep '^live=' "$OUT")" in *proved*) put verdict ok ;; *) put verdict "the live claim was not proved" ;; esac
[ "$(grep '^c1=' "$OUT")" = c1=passed ] || { sed -i '/^verdict=/d' "$OUT"; put verdict "c1 failed"; }
