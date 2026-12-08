#!/usr/bin/env bash
# The worker of a hosted installation: the machine, behind a NAT or not, that runs every user's installation, one
# Linux account each, and the services they share. Run as root ON the worker (Ubuntu 26.04; 24.04 as well), from a checkout of this
# repository in the admin's home:
#
#   sudo bash hosted/provision-worker.sh <admin account> <public origin>
#
# e.g. sudo bash hosted/provision-worker.sh <your account> https://stevin.example.org   (WG_NET as for hosted/wg.sh)
#
# The admin account (the author's, with sudo) builds the checker tools once and runs the shared search services; every
# user's account, the admin's own installation included, is made by hosted/add-user.sh. Idempotent: each step checks first.
# What it does, in order:
#   1. packages; uv and Go for everyone; unprivileged user namespaces (the walls) and a check that Landlock is on
#   2. the `lean` account and the shared Mathlib project /srv/stevin/mathlib-<toolchain> (provision-mathlib.sh), read-only to all
#   3. the bare repository /srv/stevin/repo.git that the admin pushes to and every account pulls from
#   4. the admin's checkout: the checker tools built once (comparator, lean4export, nanoda, landrun)
#   5. Loogle and the zbMATH mirror for all (search/vm/deploy.sh --no-gpu, as the admin)
#   6. the registry /etc/stevin/worker.toml, the firewall (nothing in but ssh and, on the tunnel, the users' servers),
#      and the nightly copy of every account's pages to the admin's home
# In a restricted zone, hosted/provision-zone.sh writes the registry with its [zone] first and runs this; the firewall
# is then the zone's (hosted/instance.py nft) and there is no tunnel.
# The tunnel is hosted/wg.sh, run by hand because its keys are exchanged with the front (hosted/README.md).
set -euo pipefail
ADMIN="${1:?the admin account (it must exist and have sudo)}"
ORIGIN="${2:?the public origin, https://<host name of the front>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
id "$ADMIN" >/dev/null || { echo "no account $ADMIN"; exit 1; }
ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"
export DEBIAN_FRONTEND=noninteractive
# runuser, not sudo -u: root needs no password, and it is the same on every Ubuntu (26.04 ships sudo-rs)
as_admin() { runuser -u "$ADMIN" -- env HOME="$ADMIN_HOME" USER="$ADMIN" LOGNAME="$ADMIN" bash -lc "$1"; }
# put <owner> <mode> <dest>: stdin into a file. Not `install /dev/stdin`: uutils' install (Ubuntu 26.04's coreutils, 0.12.0)
# fails with "No such file or directory" when the destination exists, so every rerun stopped there.
put() { local t; t="$(mktemp)"; cat > "$t"; install -o "$1" -g "$1" -m "$2" "$t" "$3"; local rc=$?; rm -f "$t"; return $rc; }
step() { echo; echo "=== $* ==="; }

step "1. packages, uv, Go, the walls' prerequisites"
apt-get update -qq
apt-get install -y -qq build-essential git curl rsync jq sqlite3 python3 python3-venv python3-numpy wireguard nftables \
  uidmap dbus-user-session acl ca-certificates unattended-upgrades ghostscript
[ -x /usr/local/bin/uv ] || curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
# Go builds one tool, landrun, once (kernel/tools/setup.sh). A Go the machine already has is used (a zone's
# server may have one from its packages, and Go's tarball through a slow web proxy is slow);
# otherwise the official tarball.
GO="$(command -v go || ls -1d /usr/lib/go-*/bin/go 2>/dev/null | sort -V | tail -1 || true)"
[ -z "$GO" ] && [ -x /usr/local/go/bin/go ] && GO=/usr/local/go/bin/go
if [ -z "$GO" ]; then
  # each step on its own line: in a chain `a && b && c` a failure does not stop the script under set -e, so a download
  # a web proxy broke would go unnoticed until Go was missing a step later
  want="$(curl -fsSL 'https://go.dev/VERSION?m=text' | head -1)"
  [ -n "$want" ] || { echo "Go's version could not be read from go.dev${https_proxy:+ (through $https_proxy)}"; exit 1; }
  curl -fsSL -o /tmp/go.tgz "https://go.dev/dl/${want}.linux-amd64.tar.gz" \
    || { echo "Go's download failed${https_proxy:+ (through $https_proxy)}"; exit 1; }
  tar -C /usr/local -xzf /tmp/go.tgz
  rm /tmp/go.tgz
  echo 'export PATH=$PATH:/usr/local/go/bin:$HOME/go/bin' > /etc/profile.d/go.sh
  GO=/usr/local/go/bin/go
fi
GO_DIR="$(dirname "$(readlink -f "$GO")")"
echo 'kernel.apparmor_restrict_unprivileged_userns = 0' > /etc/sysctl.d/60-stevin-userns.conf
sysctl -q --system
grep -q landlock /sys/kernel/security/lsm || { echo "Landlock is not among this kernel's LSMs ($(cat /sys/kernel/security/lsm)); the walls need it"; exit 1; }
echo "uv $(/usr/local/bin/uv --version), $("$GO" version) at $GO, Landlock on, user namespaces allowed"

step "2. the shared Mathlib project at the kernel's toolchain, owned by lean, read-only to everyone else"
# hosted/provision-mathlib.sh, the Mathlib of the kernel's own toolchain, so that a fresh machine's kernel never finds a
# Mathlib built for another Lean
id lean >/dev/null 2>&1 || useradd --system --create-home --home-dir /srv/stevin/lean-home --shell /bin/bash lean
install -d -o lean -g lean -m 0755 /srv/stevin
TOOLCHAIN="$(cat "$REPO/kernel/lean/lean-toolchain")"
MATHLIB="/srv/stevin/mathlib-${TOOLCHAIN##*:}"
bash "$HERE/provision-mathlib.sh" "${TOOLCHAIN##*:}"

step "3. the bare repository"
# cloned as the admin, whose checkout it reads (as root, git refuses it, "detected dubious ownership in
# repository", the checkout being another user's); a run that stopped half way leaves no repository to keep
[ -f /srv/stevin/repo.git/HEAD ] || rm -rf /srv/stevin/repo.git
if [ ! -d /srv/stevin/repo.git ]; then
  install -d -o "$ADMIN" -g "$ADMIN" -m 0755 /srv/stevin/repo.git
  runuser -u "$ADMIN" -- git clone --bare -q "$REPO" /srv/stevin/repo.git
fi
chmod -R a+rX /srv/stevin/repo.git
# Every account clones and pulls the admin's repository; git (2.35.2 on) refuses that unless it is declared safe.
git config --system --get-all safe.directory 2>/dev/null | grep -qx /srv/stevin/repo.git \
  || git config --system --add safe.directory /srv/stevin/repo.git
echo "push to it from your own computer: git remote add worker $ADMIN@<worker>:/srv/stevin/repo.git (through the front, hosted/README.md)"

step "4. the checker tools, built once in the admin's checkout"
as_admin '
  command -v cargo >/dev/null || curl --proto =https --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
  [ -x ~/.elan/bin/elan ] || curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y --default-toolchain none'
[ -d "$ADMIN_HOME/stevin/.git" ] || as_admin "git clone -q /srv/stevin/repo.git ~/stevin"
# the admin's endpoints, only when it has none: written over on a rerun after add-user.sh, it would undo the account's
# own, hosted/instance.py's, and in a zone the account would run on OpenRouter's defaults
as_admin 'cd ~/stevin && export PATH=$HOME/.cargo/bin:$HOME/.elan/bin:'"$GO_DIR"':/usr/local/go/bin:$PATH &&
  mkdir -p config && { [ -f config/endpoints.local.toml ] || printf "[kernel]\nmathlib_project = \"'"$MATHLIB"'\"\n" > config/endpoints.local.toml; } &&
  ./stevinctl setup'

step "5. Loogle and the zbMATH mirror for every account (LeanSearch, on the GPU, is hosted/leansearch-worker.sh afterwards)"
REV="$(python3 -c "import json; print(next(p['rev'] for p in json.load(open('$MATHLIB/lake-manifest.json'))['packages'] if p['name']=='mathlib'))")"
# search/vm/deploy.sh runs as the admin and writes its system units with sudo, its output going to its log, where a password
# prompt would hang unseen: the admin gets sudo without a password for as long as this script runs, and loses it at its end.
SUDOERS=/etc/sudoers.d/90-stevin-provision
if ! as_admin 'sudo -n true' 2>/dev/null; then
  trap 'rm -f "$SUDOERS"' EXIT
  printf '%s ALL=(root) NOPASSWD: ALL\n' "$ADMIN" > "$SUDOERS.tmp" && chmod 0440 "$SUDOERS.tmp" && mv "$SUDOERS.tmp" "$SUDOERS"
  as_admin 'sudo -n true' || { rm -f "$SUDOERS"; echo "sudo without a password did not take for $ADMIN ($SUDOERS)"; exit 1; }
fi
as_admin "mkdir -p ~/stevin-search && cp ~/stevin/search/vm/deploy.sh ~/stevin/search/vm/*.py ~/stevin/search/vm/*.lean ~/stevin-search/ &&
  printf 'MATHLIB_REV=%s\nTOOLCHAIN=%s\nLOOGLE_REV=origin/master\n' '$REV' '$TOOLCHAIN' > ~/stevin-search/pins.env &&
  MATHLIB_SEED='$MATHLIB' bash ~/stevin-search/deploy.sh --no-gpu"
# the Lemma retriever's index of the shared Mathlib, with Lean's own list of constants; add-user.sh copies it to every account
as_admin 'mkdir -p ~/stevin/search/data && cp ~/stevin-search/leansearch/constants.jsonl.gz ~/stevin/search/data/ && cd ~/stevin && ./stevinctl retriever build | tail -3'
# the index of named theorems (ProofWiki and Mathlib's name maps; corpus/names.py): the
# Librarian finds no theorem by its name without it. The gateway is not up during provisioning, so the one file of a fixed
# Zenodo record (config/egress.toml [services.zenodo]) is fetched directly, as the toolchains above are. update.sh copies it.
as_admin 'cd ~/stevin && mkdir -p corpus/names && f=corpus/names/naturalproofs_proofwiki.json &&
  { [ -s "$f" ] || curl -fsSL -o "$f" "https://zenodo.org/records/4902044/files/naturalproofs_proofwiki.json?download=1"; } &&
  ./stevinctl corpus names build --from "$f" | tail -1'

step "6. the registry, the firewall, the nightly copy"
install -d -m 0700 /etc/stevin
if [ ! -f /etc/stevin/worker.toml ]; then
  printf '[worker]\nwg_address = "%s"\npublic_origin = "%s"\nmathlib_project = "%s"\nmachine = "the Stevin worker"\nkernel_slots = 32\nlean_pool_dir = "/srv/stevin/lean-pool"\nlean_pool = 64\ncpu_quota_percent = 1600\n' \
    "$(bash "$HERE/wg.sh" addresses | cut -d' ' -f4)" "$ORIGIN" "$MATHLIB" > /etc/stevin/worker.toml
fi
# the pool of Lean runs every account's kernel takes a token from (kernel/pool.py): lock files anyone may lock
install -d -m 1777 /srv/stevin/lean-pool
install -m 0755 "$HERE/instance.py" /usr/local/sbin/stevin-instance
bash "$HERE/firewall.sh"
bash "$HERE/backup.sh" --install "$ADMIN"

echo
if /usr/local/sbin/stevin-instance zone >/dev/null; then      # a zone's server is its own front (hosted/provision-zone.sh goes on)
  echo "worker ready, in the zone $(/usr/local/sbin/stevin-instance zone): no tunnel."
  exit 0
fi
echo "worker ready. Next (hosted/README.md): the tunnel (hosted/wg.sh), then hosted/add-user.sh for each user, $ADMIN first."
echo "This machine's WireGuard public key, for the front: $(bash "$HERE/wg.sh" key)"
