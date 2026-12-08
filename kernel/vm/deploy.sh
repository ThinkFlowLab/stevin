#!/usr/bin/env bash
# The kernel service on a server the author controls (invariant 5). Runs ON that machine, after a
# checkout of the workspace's commit is put in ~/stevin-kernel and kernel/vm/pins.env beside this file (MATHLIB_REV=,
# TOOLCHAIN=, MATHLIB_PROJECT=, SLOTS=: the workspace machine's values, kernel/README.md).
# Idempotent: every step checks before it acts, so a rerun after a code change only refreshes and restarts.
#
#   the toolchain and Mathlib   the workspace's revision at the workspace's absolute path (kernel/lean/lakefile.toml requires
#                               the packages by that path), oleans from Mathlib's cache, never built here
#   the checker tools           comparator, lean4export, nanoda and landrun as the slow suite's setup left them
#                               (~/src/mathagent/kernel/tools, ~/go/bin/landrun); kernel/tools/setup.sh builds them
#   the venv                    uv sync in ~/stevin-kernel
#   config/endpoints.local.toml [kernel] slots for this machine's cores, host 127.0.0.1 (reached through the tunnel only)
#   the unit                    a systemd --user unit, stevin-kernel.service, with lingering on: the walls of every Lean
#                               run are transient units of the same user manager (sandbox/chain.py)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TREE="${STEVIN_KERNEL_TREE:-$HOME/stevin-kernel}"
# shellcheck disable=SC1091
. "$HERE/pins.env"                                   # MATHLIB_REV, TOOLCHAIN, MATHLIB_PROJECT, SLOTS
export PATH="$HOME/.local/bin:$HOME/.elan/bin:$HOME/go/bin:$PATH"
say() { printf '%s\n' "$*"; }
die() { printf 'kernel deploy: %s\n' "$*" >&2; exit 1; }

# 1. Mathlib at the workspace's path and revision
project="${MATHLIB_PROJECT/#\~/$HOME}"
if [ ! -f "$project/lake-manifest.json" ]; then
  say "Mathlib project missing at $project: fetch it on this machine first (kernel/README.md)"; exit 1
fi
rev="$(python3 -c "import json,sys; print(next(p['rev'] for p in json.load(open(sys.argv[1]))['packages'] if p['name']=='mathlib'))" "$project/lake-manifest.json")"
[ "$rev" = "$MATHLIB_REV" ] || die "Mathlib here is $rev, the workspace's is $MATHLIB_REV"
[ "$(cat "$TREE/kernel/lean/lean-toolchain")" = "$TOOLCHAIN" ] || die "toolchain mismatch"
elan toolchain list | grep -q "${TOOLCHAIN#leanprover/lean4:}" || elan toolchain install "$TOOLCHAIN"
ln -sfn "$project" "$TREE/kernel/lean/mathlib-project"        # kernel/lean requires Mathlib's packages through this link
say "mathlib $rev at $project"

# 2. the checker tools (built binaries, not in git)
# copied again whenever they were built for another toolchain (else the old ones outlive a toolchain move)
if [ ! -x "$TREE/kernel/tools/comparator/.lake/build/bin/comparator" ] \
   || [ "$(cat "$TREE/kernel/tools/comparator/lean-toolchain" 2>/dev/null)" != "$TOOLCHAIN" ]; then
  [ -x "$HOME/src/mathagent/kernel/tools/comparator/.lake/build/bin/comparator" ] || die "no built comparator on this machine (kernel/tools/setup.sh)"
  [ "$(cat "$HOME/src/mathagent/kernel/tools/comparator/lean-toolchain")" = "$TOOLCHAIN" ] || die "the built comparator is for another toolchain (kernel/tools/setup.sh)"
  rsync -a --delete "$HOME/src/mathagent/kernel/tools/" "$TREE/kernel/tools/"
fi
command -v landrun >/dev/null || die "no landrun (go install github.com/zouuup/landrun/cmd/landrun@latest)"
say "tools: comparator, nanoda, landrun present"

# 3. the venv and this machine's own settings
(cd "$TREE" && uv sync --frozen -q)
mkdir -p "$TREE/kernel/lean/Challenges" "$TREE/kernel/lean/Solutions" "$TREE/kernel/lean/Scratch"
cat > "$TREE/config/endpoints.local.toml" <<LOCAL
# Written by kernel/vm/deploy.sh: this machine runs the kernel service for the workspace, reached through its SSH tunnel.
[kernel]
host = "127.0.0.1"
slots = ${SLOTS}
LOCAL
say "slots $SLOTS"

# 4. the unit, under a user manager that outlives the SSH session
if [ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]; then
  loginctl enable-linger "$USER" 2>/dev/null || sudo -n loginctl enable-linger "$USER" \
    || die "lingering is off and enabling it needs a password: sudo loginctl enable-linger $USER"
fi
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/stevin-kernel.service" <<UNIT
[Unit]
Description=Stevin kernel service (Lean + the certificate check), for the workspace through its SSH tunnel

[Service]
WorkingDirectory=$TREE
Environment=PATH=$PATH:/usr/local/bin:/usr/bin:/bin
ExecStart=$(command -v uv) run --frozen python -m kernel.service
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable stevin-kernel.service >/dev/null 2>&1
systemctl --user restart stevin-kernel.service
for _ in $(seq 1 60); do
  info="$(curl -s --max-time 3 http://127.0.0.1:8600/info || true)"
  if [ -n "$info" ] && printf '%s' "$info" | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if d['sandbox'].get('ok') is not None else 1)" 2>/dev/null; then
    printf '%s' "$info" | python3 -c "import json,sys; d=json.load(sys.stdin); print('kernel up:', d['machine'], 'slots', d.get('slots'), 'mathlib', str(d['mathlib_rev'])[:7], 'walls', 'ok' if d['sandbox'].get('ok') else 'FAILED: ' + str(d['sandbox'].get('error'))[:300])"
    exit 0
  fi
  sleep 2
done
systemctl --user status stevin-kernel.service --no-pager | tail -20
die "the service did not answer /info within 120 s"
