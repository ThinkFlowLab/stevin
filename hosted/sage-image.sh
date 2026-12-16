#!/usr/bin/env bash
# The Sage image (Sage, GAP, PARI/GP, Maxima, Singular; sandbox/Dockerfile) saved once on the worker and loaded by each
# account, instead of each account downloading its 5 GB (29 minutes here). Rootless Docker keeps images per account, so
# each account still holds its own copy (about 4.7 GB); what is shared is the download. Run as root ON the worker:
#   sudo bash hosted/sage-image.sh save                 the admin's account builds the image (./stevinctl setup sage)
#                                                       and saves it to $DIR, about 1.4 GB, readable by every account
#   sudo bash hosted/sage-image.sh enable <account…>    per account: its own rootless Docker daemon (Ubuntu's docker.io,
#                                                       dockerd-rootless-setuptool.sh) when none answers, then
#                                                       ./stevinctl setup sage, which loads the saved file
# The registry's `[worker] sage_image = "<file>"` (/etc/stevin/worker.toml) names the file in each account's configuration
# (hosted/instance.py, written by add-user.sh and update.sh), which is where `setup sage` finds it. An account's sandbox
# looks for the image when it starts: the account's next restart (hosted/update.sh) gives its Experimenter Sage.
# Save again after sandbox/Dockerfile changes (its tag, `[sandbox] docker_image`, changes with it).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${SAGE_IMAGE_DIR:-/srv/stevin/images}"
SETUPTOOL="${DOCKERD_ROOTLESS_SETUPTOOL:-/usr/share/docker.io/contrib/dockerd-rootless-setuptool.sh}"
[ "$(id -u)" = 0 ] || { echo "run as root: sudo bash $0 $*"; exit 1; }
ADMIN="$(stat -c %U /srv/stevin/repo.git)"
image_of() {   # the image the account's checkout names
  bash "$HERE/as.sh" "$1" python3 -c "import tomllib; print(tomllib.load(open('config/endpoints.toml','rb'))['sandbox']['docker_image'])"
}
case "${1:-}" in
  save)
    img="$(image_of "$ADMIN")"
    out="$DIR/$(echo "$img" | tr ':/' '--').tar.gz"
    bash "$HERE/as.sh" "$ADMIN" ./stevinctl setup sage
    install -d -m 755 "$DIR"
    echo "saving $img to $out"
    bash "$HERE/as.sh" "$ADMIN" docker save "$img" | gzip -1 > "$out.part"
    mv "$out.part" "$out"; chmod 644 "$out"
    echo "$out: $(du -h "$out" | cut -f1). Name it in /etc/stevin/worker.toml, [worker] sage_image = \"$out\", then"
    echo "  sudo bash hosted/update.sh            (writes it into every account's configuration)"
    echo "  sudo bash hosted/sage-image.sh enable <account…>" ;;
  enable)
    shift; [ $# -gt 0 ] || { echo "usage: sudo bash $0 enable <account…>"; exit 2; }
    for u in "$@"; do
      echo "== $u"
      grep -q "^$u:" /etc/subuid || { echo "$u: no range in /etc/subuid, which rootless Docker needs (usermod --add-subuids)"; continue; }
      if ! bash "$HERE/as.sh" "$u" docker info >/dev/null 2>&1; then
        # its own daemon, a user service that lingers (add-user.sh enables linger); the tool creates and selects the
        # Docker context `rootless`, which the account's sandbox follows
        bash "$HERE/as.sh" "$u" "$SETUPTOOL" install || { echo "$u: the rootless daemon did not start"; continue; }
      fi
      bash "$HERE/as.sh" "$u" ./stevinctl setup sage || { echo "$u: setup sage failed"; continue; }
      echo "$u: Sage at the account's next restart (sudo bash hosted/update.sh $u, or hosted/as.sh $u scripts/restart.sh)"
    done ;;
  *) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
