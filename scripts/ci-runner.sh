#!/usr/bin/env bash
# ci-runner.sh — GitHub Actions runners of our own on this machine, for this repository.
#
# A private repository's jobs on GitHub's runners are billed minutes; on a runner of our own they cost
# nothing but this machine. The workflows take the runner the repository's variable CI_RUNNER names
# (a label) and GitHub's when there is none, so this script, not a workflow, decides where CI runs.
#
# A job runs what a pull request's author wrote, so a runner is confined: bubblewrap shows it the
# system read-only and hides every home directory, whatever else lives on the home's disk, /srv, /tmp
# and the user's bus; it writes only under its own directory, ~/actions-runner/<k>. It keeps the
# network, which a job needs, and with it this machine's local ports. Its systemd user unit holds it
# to a memory ceiling, and to half an ordinary process's share of a busy CPU.
#
# Never for a public repository: there anyone's pull request would run here.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  cat <<'USAGE'
usage: scripts/ci-runner.sh add [N] [--memory SIZE] [--label L] [--dry-run]
       scripts/ci-runner.sh rm [--dry-run]
       scripts/ci-runner.sh status
       scripts/ci-runner.sh run K CMD…

  add [N]         runners 1..N exist, are registered with the repository and run (default 2); then
                  the repository's variable CI_RUNNER is the label, so the jobs come here
  rm              the variable is deleted (jobs go back to GitHub's runners), every runner is
                  stopped, unregistered and its directory removed
  status          each runner's unit, memory now and at its peak, and what the walls hide
  run K CMD…      CMD inside runner K's walls and under its ceiling, as a job's step runs: to see
                  what a job sees, or what it takes
  --memory SIZE   a runner's memory ceiling, its jobs and its /tmp included (default 6G)
  --label L       the label the runners carry and CI_RUNNER names (default stevin-ci)
  --dry-run       print the commands, run none
USAGE
}

BASE="$HOME/actions-runner"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT=stevin-ci-runner
MEMORY=6G
LABEL=stevin-ci
CMD="${1:-}"; [ $# -gt 0 ] && shift
N=2
if [ "$CMD" = run ]; then K="${1:?run needs the number of a runner}"; shift; RUN=("$@"); set --; fi
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in
    --memory) MEMORY="${2:?--memory needs a value}"; shift 2 ;;
    --label) LABEL="${2:?--label needs a value}"; shift 2 ;;
    [0-9]*) N="$1"; shift ;;
    *) die "ci-runner: unknown argument $1 (try --help)" ;;
  esac
done

repo() { gh repo view --json nameWithOwner --jq .nameWithOwner; }

# What a runner may not see: every home, every other mount of the disks that hold them (a /home
# bound from a data disk is also reachable at the disk's own mount point), and the shared places.
hidden() {
  local src
  { printf '%s\n' /home /srv /tmp /var/tmp /run/user /mnt /media
    src="$(findmnt -rn -o SOURCE -T "$HOME" | sed 's/\[.*//')"
    [ -n "$src" ] && findmnt -rn -o TARGET -S "$src" | grep -vx / || true
  } | sort -u | while read -r p; do [ -d "$p" ] && printf '%s\n' "$p"; done
}

# The confinement as argv for runner K, one word per line.
walls() {
  local d="$BASE/$1" p
  printf '%s\n' /usr/bin/bwrap --die-with-parent --unshare-pid --unshare-ipc --clearenv \
    --setenv HOME "$d/home" --setenv USER "$(id -un)" --setenv LANG C.UTF-8 \
    --setenv PATH "$d/bin:/usr/local/bin:/usr/bin:/bin" \
    --ro-bind / / --dev /dev --proc /proc
  hidden | while read -r p; do printf '%s\n' --tmpfs "$p"; done
  printf '%s\n' --bind "$d" "$d" --chdir "$d"
}

write_unit() {
  local k="$1" argv
  argv="$(walls "$k" | tr '\n' ' ')"
  run mkdir -p "$UNIT_DIR"
  [ "$DRY_RUN" = 1 ] && { say "+ write $UNIT_DIR/$UNIT-$k.service (MemoryMax=$MEMORY)"; return 0; }
  cat > "$UNIT_DIR/$UNIT-$k.service" <<EOF
# Written by scripts/ci-runner.sh; change it there.
[Unit]
Description=Stevin: CI runner $k (GitHub Actions, confined)
After=network-online.target

[Service]
ExecStart=$argv$BASE/$k/run.sh
MemoryMax=$MEMORY
MemorySwapMax=0
CPUWeight=50
Restart=always
RestartSec=10
TimeoutStopSec=120

[Install]
WantedBy=default.target
EOF
}

fetch_runner() {   # the latest release, checked against the digest GitHub publishes for it
  local name digest
  read -r name digest < <(gh api repos/actions/runner/releases/latest \
    --jq '.assets[] | select(.name|test("linux-x64-[0-9.]+\\.tar\\.gz$")) | "\(.name) \(.digest)"')
  [ -n "${digest:-}" ] || die "ci-runner: no linux-x64 runner in the latest release"
  TARBALL="$BASE/cache/$name"
  [ -f "$TARBALL" ] && return 0
  mkdir -p "$BASE/cache"
  curl -fsSL -o "$TARBALL.part" "https://github.com/actions/runner/releases/latest/download/$name"
  echo "${digest#sha256:}  $TARBALL.part" | sha256sum -c --quiet
  mv "$TARBALL.part" "$TARBALL"
}

add() {
  command -v bwrap >/dev/null || die "ci-runner: bubblewrap (bwrap) is needed for the confinement"
  loginctl show-user "$(id -un)" -p Linger | grep -q yes \
    || warn "ci-runner: no linger for $(id -un): the runners stop at logout (loginctl enable-linger)"
  local r k d token; r="$(repo)"
  for k in $(seq 1 "$N"); do
    d="$BASE/$k"
    if [ ! -f "$d/.runner" ]; then
      section "runner $k: install and register with $r"
      if [ "$DRY_RUN" = 1 ]; then say "+ unpack the latest runner into $d and config.sh --url https://github.com/$r --labels $LABEL"
      else
        # asked first: an organisation may forbid a repository's own runners, and gh then prints the refusal
        token="$(gh api -X POST "repos/$r/actions/runners/registration-token" --jq .token 2>&1)" \
          || die "ci-runner: no registration token for $r: $token"
        fetch_runner
        mkdir -p "$d/home" "$d/bin"
        tar -xzf "$TARBALL" -C "$d"
        cp -L "$(command -v gh)" "$d/bin/gh"   # the workflows call gh; the account's own is in its hidden home
        (cd "$d" && ./config.sh --unattended --url "https://github.com/$r" --name "$(uname -n)-$k" \
          --labels "$LABEL" --work _work --replace --token "$token")
      fi
    fi
    write_unit "$k"
  done
  run systemctl --user daemon-reload
  for k in $(seq 1 "$N"); do run systemctl --user enable --now "$UNIT-$k.service"; done
  run gh variable set CI_RUNNER --repo "$r" --body "$LABEL"
}

remove() {
  local r d k token; r="$(repo)"
  run gh variable delete CI_RUNNER --repo "$r" || true
  for d in "$BASE"/[0-9]*; do
    [ -d "$d" ] || continue
    k="$(basename "$d")"
    run systemctl --user disable --now "$UNIT-$k.service" || true
    run rm -f "$UNIT_DIR/$UNIT-$k.service"
    if [ -f "$d/.runner" ] && [ "$DRY_RUN" = 0 ]; then
      token="$(gh api -X POST "repos/$r/actions/runners/remove-token" --jq .token 2>&1)" \
        || die "ci-runner: no removal token for $r: $token"
      (cd "$d" && ./config.sh remove --token "$token")
    fi
    run rm -rf "$d"
  done
  run rm -rf "$BASE/cache"
  run systemctl --user daemon-reload
}

status() {
  local d k cg r; r="$(repo)"
  say "CI_RUNNER = $(gh variable get CI_RUNNER --repo "$r" 2>/dev/null || echo '(not set: GitHub-hosted runners)')"
  for d in "$BASE"/[0-9]*; do
    [ -d "$d" ] || continue
    k="$(basename "$d")"
    cg="/sys/fs/cgroup$(systemctl --user show -p ControlGroup --value "$UNIT-$k.service")"
    say "runner $k: $(systemctl --user is-active "$UNIT-$k.service" || true)," \
      "memory $(( $(cat "$cg/memory.current" 2>/dev/null || echo 0) / 1048576 )) MiB now," \
      "$(( $(cat "$cg/memory.peak" 2>/dev/null || echo 0) / 1048576 )) MiB at its peak," \
      "ceiling $(systemctl --user show -p MemoryMax --value "$UNIT-$k.service" | numfmt --to=iec 2>/dev/null || echo '?')," \
      "disk $(du -sh "$d" | cut -f1)"
    # the walls, asked from inside: the account's home and the user's bus are not there
    mapfile -t argv < <(walls "$k")
    if "${argv[@]}" /bin/sh -c "[ ! -e '$HOME/.ssh' ] && [ ! -e '$HOME/.config' ] && [ ! -e '/run/user/$(id -u)/bus' ] && [ \"\$(ls -A /home '$HOME' | tr '\n' ' ')\" = '/home: $(id -un)  $HOME: actions-runner ' ]"; then
      say "  walls: hold ($(hidden | tr '\n' ' ')hidden)"
    else
      warn "  walls: BROKEN, this runner sees the account's home"
    fi
  done
  gh api "repos/$r/actions/runners" --jq '.runners[] | "registered: \(.name) \(.status) busy=\(.busy) \(.labels|map(.name)|join(","))"'
}

run_in() {   # a transient unit with the runner's ceiling, the walls inside it
  [ -d "$BASE/$K" ] || die "ci-runner: no runner $K under $BASE"
  mapfile -t argv < <(walls "$K")
  run systemd-run --user --quiet --wait --pipe --collect -p MemoryMax="$MEMORY" -p MemorySwapMax=0 "${argv[@]}" "${RUN[@]}"
}

case "$CMD" in
  run) run_in ;;
  add) add ;;
  rm) remove ;;
  status) status ;;
  -h|--help|"") usage ;;
  *) die "ci-runner: unknown command $CMD (try --help)" ;;
esac
