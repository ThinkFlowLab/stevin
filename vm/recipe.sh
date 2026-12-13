#!/usr/bin/env bash
# vm/recipe.sh --bundle FILE --ref REF [--origin URL]
#
# The one recipe of every Stevin VM (vm/README.md), run as root inside the VM's Ubuntu 24.04 root filesystem: a chroot
# while an image is built (vm/build-wsl.sh), cloud-init's runcmd on a machine that boots. It installs what the basic
# install needs from the distribution (git, curl, Go, bubblewrap), the user `stevin` (uid 1000, lingering, so that its
# systemd user manager runs from boot and the kernel can confine every Lean run in a unit of it), uv, a clone of Stevin
# at REF from a git bundle, and then, as that user, `./stevinctl setup --prefetch`: the environments, Lean, Mathlib's
# prebuilt files, landrun and the index files. Nothing that belongs to the person is written: no key, no model choice,
# no consent, no password; the setup that runs at the first launch asks for them.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BUNDLE=""; REF=""; ORIGIN="https://github.com/ThinkFlowLab/stevin.git"; U=stevin
while [ $# -gt 0 ]; do case "$1" in
  --bundle) BUNDLE="$2"; shift 2 ;; --ref) REF="$2"; shift 2 ;; --origin) ORIGIN="$2"; shift 2 ;;
  --help|-h) sed -n 2,11p "$0"; exit 0 ;; *) echo "recipe: unknown argument $1" >&2; exit 2 ;;
esac; done
[ -n "$BUNDLE" ] && [ -n "$REF" ] || { echo "recipe: --bundle FILE --ref REF" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "recipe: runs as root inside the VM's root filesystem" >&2; exit 1; }
grep -q '^VERSION_ID="24.04"' /etc/os-release || { echo "recipe: made for Ubuntu 24.04" >&2; exit 1; }
# shellcheck disable=SC1091
. "$HERE/pins.env"
say() { echo "== recipe: $*"; }

say "the distribution's packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends git curl ca-certificates golang-go bubblewrap >/dev/null
apt-get clean && rm -rf /var/lib/apt/lists/*

say "the user $U (uid 1000), lingering"
id "$U" >/dev/null 2>&1 || useradd -m -u 1000 -s /bin/bash -G adm,sudo "$U"
passwd -l "$U" >/dev/null                        # the first launch asks the person for a password
mkdir -p /var/lib/systemd/linger && touch "/var/lib/systemd/linger/$U"

as_user() { runuser -u "$U" -- env -i HOME="/home/$U" USER="$U" LOGNAME="$U" LANG=C.UTF-8 TERM=dumb \
  PATH="/home/$U/.elan/bin:/home/$U/go/bin:/home/$U/.local/bin:/usr/local/bin:/usr/bin:/bin" "$@"; }

say "uv $UV_VERSION"
as_user bash -c "curl -LsSf https://astral.sh/uv/$UV_VERSION/install.sh | UV_NO_MODIFY_PATH=1 sh -s -- --quiet"

say "Stevin at $REF"
install -o "$U" -g "$U" -m 0644 "$BUNDLE" /tmp/stevin.bundle
as_user bash -c "mkdir -p ~/stevin && cd ~/stevin && { [ -d .git ] || git init --quiet; } \
  && git fetch --quiet /tmp/stevin.bundle '$REF' && git checkout --quiet --detach FETCH_HEAD \
  && { git remote set-url origin '$ORIGIN' 2>/dev/null || git remote add origin '$ORIGIN'; }"
rm -f /tmp/stevin.bundle

say "./stevinctl setup --prefetch"
as_user bash -c 'cd ~/stevin && ./stevinctl setup --prefetch'

say "the user unit that starts Stevin at boot, installed, not enabled: the first launch enables it after setup"
install -d -o "$U" -g "$U" "/home/$U/.config" "/home/$U/.config/systemd" "/home/$U/.config/systemd/user"
install -o "$U" -g "$U" -m 0644 "/home/$U/stevin/hosted/stevin.service" "/home/$U/.config/systemd/user/stevin.service"

say "what only the build needed"
as_user bash -c 'uv cache clean --quiet 2>/dev/null; go clean -cache -modcache 2>/dev/null; rm -rf ~/stevin/logs ~/stevin/.run; true'
