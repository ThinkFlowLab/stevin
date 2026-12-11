#!/usr/bin/env bash
# vm/build-wsl.sh [--ref REF] [--work DIR] [--out FILE] [--keep] [--dry-run]
#
# The Stevin WSL distribution, `stevin.wsl`, built on Linux without root (vm/README.md):
#   1. Canonical's Ubuntu 24.04 WSL image (vm/pins.env), downloaded once into DIR and checked against its sha256;
#   2. unpacked in a user namespace that maps this account's subordinate ids (`unshare --map-auto`), so every file keeps
#      its owner; device nodes are left out (a user namespace cannot make them) and copied into the image at 5;
#   3. inside it, a chroot with /proc, /dev and /sys and this computer's resolver: vm/recipe.sh with this checkout's REF
#      as a git bundle, which ends with `./stevinctl setup --prefetch`;
#   4. the WSL files: /etc/wsl.conf, /etc/wsl-distribution.conf, /usr/lib/stevin/ (first-launch, launch, the icon),
#      /etc/profile.d/stevin.sh, stevin-windows.service enabled (vm/wsl/);
#   5. packed with numeric owners, the base image's device nodes added, gzipped: FILE, with its sha256 beside it;
#   6. the Windows install's release files (vm/wsl_release.py): FILE in parts under GitHub's 2 GiB per file, and
#      install-stevin.ps1 with their sha256 and the release's address, in DIR/release-<FILE's name without .wsl>/,
#      which `scripts/release.sh --publish` attaches to the release of this commit.
# Every step's seconds and the sizes are printed. The root filesystem is removed at the end (inside the namespace, since
# its files belong to subordinate ids) unless --keep. Needs uidmap (newuidmap) and a range in /etc/subuid and /etc/subgid.
# Defaults: REF the checkout's HEAD, DIR ~/stevin-vm-build, FILE DIR/stevin-<version>-<commit>.wsl. Downloads about 7 GB.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"
. "$ROOT/scripts/lib.sh"
# shellcheck disable=SC1091
. "$HERE/pins.env"
REF=HEAD; WORK="$HOME/stevin-vm-build"; OUT=""; KEEP=0
while [ $# -gt 0 ]; do case "$1" in
  --ref) REF="$2"; shift 2 ;; --work) WORK="$2"; shift 2 ;; --out) OUT="$2"; shift 2 ;; --keep) KEEP=1; shift ;;
  --dry-run) DRY_RUN=1; shift ;; --help|-h) sed -n 2,15p "$0"; exit 0 ;; *) die "unknown argument $1" ;;
esac; done
command -v newuidmap >/dev/null || die "no newuidmap: the build unpacks the image in a user namespace (sudo apt install uidmap)"
grep -q "^$(id -un):" /etc/subuid && grep -q "^$(id -un):" /etc/subgid \
  || die "no subordinate ids for $(id -un) in /etc/subuid and /etc/subgid (sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 $(id -un))"
COMMIT="$(git -C "$ROOT" rev-parse --verify "$REF^{commit}")"
VERSION="$(sed -n 's/^version = "\([^"]*\)".*/\1/p' "$ROOT/pyproject.toml" | head -1)"
OUT="${OUT:-$WORK/stevin-$VERSION-${COMMIT:0:12}.wsl}"
BASE="$WORK/$(basename "$BASE_URL")"; R="$WORK/root"
t() { date +%s; }; T0=$(t); step_t=$T0
lap() { local now; now=$(t); say "   … $(( now - step_t )) s"; step_t=$now; }
in_ns() { unshare --map-auto --map-root-user --mount --pid --fork "$@"; }

section "1. the base image: $BASE_URL"
run mkdir -p "$WORK"
if [ "$DRY_RUN" = 0 ]; then
  if [ ! -f "$BASE" ] || [ "$(sha256sum "$BASE" | cut -d' ' -f1)" != "$BASE_SHA256" ]; then
    curl -fL --progress-bar -o "$BASE.part" "$BASE_URL" && mv "$BASE.part" "$BASE"
  fi
  [ "$(sha256sum "$BASE" | cut -d' ' -f1)" = "$BASE_SHA256" ] || die "$BASE: sha256 is not the one vm/pins.env names"
  say "sha256 $BASE_SHA256 (vm/pins.env)"
fi
lap

section "2. Stevin at $REF ($COMMIT) as a bundle"
run git -C "$ROOT" update-ref refs/vm/build "$COMMIT"
run git -C "$ROOT" bundle create --quiet "$WORK/stevin.bundle" refs/vm/build
run git -C "$ROOT" update-ref -d refs/vm/build
lap

section "3. unpacked, and vm/recipe.sh inside it"
# One script for the namespace: everything that touches the root filesystem runs there, as its root.
NS="$WORK/in-namespace.sh"; [ "$DRY_RUN" = 0 ] || NS="$(mktemp)"
cat > "$NS" <<NSEOF
set -euo pipefail
R='$R'
rm -rf "\$R" && mkdir -p "\$R"
tar --numeric-owner --exclude='dev/*' -xpzf '$BASE' -C "\$R"
mount --rbind /dev "\$R/dev"; mount -t proc proc "\$R/proc"; mount --rbind /sys "\$R/sys"
resolv="\$(readlink "\$R/etc/resolv.conf" || true)"
cp --remove-destination /etc/resolv.conf "\$R/etc/resolv.conf"
mkdir -p "\$R/tmp/stevin-vm"
cp '$HERE/recipe.sh' '$HERE/pins.env' '$WORK/stevin.bundle' "\$R/tmp/stevin-vm/"
chroot "\$R" /bin/bash /tmp/stevin-vm/recipe.sh --bundle /tmp/stevin-vm/stevin.bundle --ref refs/vm/build
rm -rf "\$R/tmp/stevin-vm"
if [ -n "\$resolv" ]; then ln -sfn "\$resolv" "\$R/etc/resolv.conf"; else rm -f "\$R/etc/resolv.conf"; fi
echo "== 4. the WSL files"
install -m 0644 '$HERE/wsl/wsl.conf' "\$R/etc/wsl.conf"
install -m 0644 '$HERE/wsl/wsl-distribution.conf' "\$R/etc/wsl-distribution.conf"
install -d "\$R/usr/lib/stevin" && install -m 0755 '$HERE/wsl/first-launch' '$HERE/wsl/launch' "\$R/usr/lib/stevin/"
install -m 0644 '$HERE/wsl/stevin.ico' "\$R/usr/lib/stevin/stevin.ico"
install -m 0644 '$HERE/wsl/profile.sh' "\$R/etc/profile.d/stevin.sh"
install -m 0644 '$HERE/wsl/stevin-windows.service' "\$R/etc/systemd/system/stevin-windows.service"
ln -sfn /etc/systemd/system/stevin-windows.service "\$R/etc/systemd/system/multi-user.target.wants/stevin-windows.service"
NSEOF
# Packed in a namespace of its own: the mounts above end with theirs (a user namespace cannot unmount what it was
# given), so nothing is mounted while tar reads; /dev, /proc and /sys are left empty, as WSL mounts its own.
PACK="$NS.pack"; [ "$DRY_RUN" = 0 ] || PACK="$(mktemp)"
cat > "$PACK" <<PACKEOF
set -euo pipefail
du -sh '$R' | sed 's/^/   root filesystem: /'
tar --numeric-owner --xattrs --xattrs-include='*' --exclude='./dev/*' --exclude='./proc/*' --exclude='./sys/*' \\
  -C '$R' -cf '$WORK/stevin.tar' .
PACKEOF
if [ "$DRY_RUN" = 1 ]; then printf '+ in a user namespace:\n'; sed 's/^/    /' "$NS"; printf '+ in another:\n'; sed 's/^/    /' "$PACK"
else in_ns bash "$NS"; echo "== 5. packed (the device nodes follow)"; in_ns bash "$PACK"; fi
lap

section "5. the device nodes, gzip, sha256"
if [ "$DRY_RUN" = 0 ]; then
  python3 -I - "$BASE" "$WORK/stevin.tar" <<'PYEOF'
import sys, tarfile
base, out = sys.argv[1:]
with tarfile.open(base, "r:gz") as src, tarfile.open(out, "a") as dst:
    nodes = [m for m in src if m.ischr() or m.isblk()]
    for m in nodes:
        dst.addfile(m)
print(f"   device nodes: {', '.join(m.name for m in nodes)}")
PYEOF
  gzip -6 -c "$WORK/stevin.tar" > "$OUT.part" && mv "$OUT.part" "$OUT" && rm -f "$WORK/stevin.tar"
  (cd "$(dirname "$OUT")" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")
  say "$OUT: $(du -h "$OUT" | cut -f1) ($(stat -c %s "$OUT") bytes), sha256 $(cut -d' ' -f1 "$OUT.sha256")"
fi
lap

section "6. the Windows install's release files: the image in parts and install-stevin.ps1 (vm/wsl_release.py)"
TAG="$(printf '%s' "$VERSION" | sed 's/rc/-rc/')"
REPO="$(python3 -I -c "import tomllib,sys; print(tomllib.load(open(sys.argv[1],'rb'))['repo'])" "$ROOT/config/indexes.toml")"
[ "$DRY_RUN" = 1 ] || python3 -I "$HERE/wsl_release.py" "$OUT" --tag "$TAG" --repo "$REPO"
lap
if [ "$KEEP" = 0 ]; then run in_ns rm -rf "$R"; fi
rm -f "$WORK/stevin.bundle" "$NS" "$PACK"
say "built in $(( $(t) - T0 )) s. On Windows: wsl --install --from-file $(basename "$OUT")"
