#!/usr/bin/env bash
# A developer's account on the worker: run ONCE by the developer, in their own
# account, from its checkout:   hosted/developer-setup.sh [--dry-run]
#
# What it does, each step skipped when already done (idempotent):
#   - gh (GitHub's CLI) into ~/.local/bin, a pinned release checked against its published sha256; no sudo
#   - git's identity checked, and git told to push to GitHub with gh's login
#   - the checkout's origin moved from the worker's bare repository to GitHub, main tracking origin/main
#   - a pre-push hook that refuses any push to main: every change reaches main as a pull request the author merges
#   - the same as a deny rule in this account's own Claude settings (~/.claude/settings.json), so Claude does not try
# Not done here: Claude Code itself (curl -fsSL https://claude.ai/install.sh | bash) and the logins (claude, gh auth login).
# Refused in the admin's account: it merges pull requests and pushes main to the worker's bare repository.
set -euo pipefail
DRY=0
case "${1:-}" in
  -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  --dry-run) DRY=1 ;;
  "") ;;
  *) echo "unknown argument $1 (try --help)"; exit 2 ;;
esac
REPO="$(cd "$(dirname "$0")/.." && pwd)"
GITHUB="https://github.com/ThinkFlowLab/stevin.git"
GH_VERSION=2.102.0
GH_SHA256=bb766f710eef8ede859c18578c72c327597cd4c8a85b06001b1f3843c6019386      # gh_2.102.0_linux_amd64.tar.gz
run() { if [ "$DRY" = 1 ]; then echo "   would: $*"; else "$@"; fi; }
say() { echo "== $*"; }

[ "$(id -u)" != 0 ] || { echo "run as yourself, not root"; exit 1; }
if [ -d /srv/stevin/repo.git ] && [ "$(id -un)" = "$(stat -c %U /srv/stevin/repo.git)" ]; then
  echo "this is the admin's account: it merges pull requests and pushes main to the worker; nothing to set up"; exit 1
fi

say "gh"
export PATH="$HOME/.local/bin:$PATH"
if command -v gh >/dev/null; then
  echo "   $(gh --version | head -1)"
else
  t="$(mktemp -d)"
  run curl -fsSL -o "$t/gh.tar.gz" "https://github.com/cli/cli/releases/download/v$GH_VERSION/gh_${GH_VERSION}_linux_amd64.tar.gz"
  if [ "$DRY" = 0 ]; then
    echo "$GH_SHA256  $t/gh.tar.gz" | sha256sum -c --quiet
    tar -xzf "$t/gh.tar.gz" -C "$t"
    install -D -m 0755 "$t/gh_${GH_VERSION}_linux_amd64/bin/gh" "$HOME/.local/bin/gh"
    echo "   gh $GH_VERSION in ~/.local/bin"
  fi
  rm -rf "$t"
fi
if [ "$DRY" = 0 ] && ! gh auth status >/dev/null 2>&1; then
  echo "   not logged in to GitHub: run  ~/.local/bin/gh auth login  (GitHub.com, HTTPS, log in with a web browser), then this again"
  echo "   (a shell started before ~/.local/bin existed finds gh by name only after: source ~/.profile)"
  exit 1
fi
run gh auth setup-git

say "git's identity"
for k in user.name user.email; do
  v="$(git -C "$REPO" config "$k" || true)"
  if [ -z "$v" ]; then echo "   $k is not set: git config --global $k \"…\", then this again"; [ "$DRY" = 1 ] || exit 1
  else echo "   $k = $v"; fi
done

say "origin"
url="$(git -C "$REPO" remote get-url origin)"
if [ "$url" = "$GITHUB" ]; then
  echo "   already $GITHUB"
else
  echo "   $url -> $GITHUB"
  run git -C "$REPO" remote set-url origin "$GITHUB"
fi
run git -C "$REPO" fetch -q origin
run git -C "$REPO" branch -q -u origin/main main

say "the pre-push hook"
hook="$(git -C "$REPO" rev-parse --git-path hooks)/pre-push"
case "$hook" in /*) ;; *) hook="$REPO/$hook" ;; esac
if [ -f "$hook" ] && ! grep -q 'developer-setup.sh' "$hook"; then
  echo "   $hook exists and is not this script's: left alone; add the refusal of main by hand"
elif [ "$DRY" = 1 ]; then
  echo "   would write $hook"
else
  cat > "$hook" <<'HOOK'
#!/usr/bin/env bash
# Written by hosted/developer-setup.sh: in a developer's account every change reaches main as a pull request.
while read -r _local _sha remote _rsha; do
  if [ "$remote" = refs/heads/main ]; then
    echo "pre-push: main is not pushed from a developer's account; push a branch and open a pull request (gh pr create)" >&2
    exit 1
  fi
done
exit 0
HOOK
  chmod 0755 "$hook"
  echo "   $hook"
fi

say "Claude's settings"
settings="$HOME/.claude/settings.json"
if [ "$DRY" = 1 ]; then
  echo "   would add the deny rules for a push to main to $settings"
else
  mkdir -p "$HOME/.claude"
  python3 -I - "$settings" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
s = json.loads(p.read_text()) if p.exists() and p.read_text().strip() else {}
deny = s.setdefault("permissions", {}).setdefault("deny", [])
rules = ["Bash(git push origin main)", "Bash(git push origin main:*)", "Bash(git push origin HEAD:main*)",
         "Bash(git push * main)", "Bash(git push --force*)", "Bash(git push -f*)"]
added = [r for r in rules if r not in deny]
deny += added
p.write_text(json.dumps(s, indent=2) + "\n")
print(f"   {len(added)} rule(s) added to {p}" if added else f"   already in {p}")
PY
fi
say "done: work on a branch, open a pull request with gh pr create; see AGENTS.md, Every change: an issue and a pull request"
