#!/usr/bin/env bash
# vm/test-distros.sh [--only a,b] [--ref REF] [--key-file F] [--claim TEXT] [--memory GB] [--cpus N] [--work DIR] [--keep] [--dry-run]
# vm/test-distros.sh --table DIR/runs/<date>   (the table of a run again, from its files)
#
# The README's install tried on other Linux distributions, each in a QEMU/KVM VM of its own on this machine, all at once:
#   1. the distribution's official cloud image (vm/distros.env), downloaded once into DIR/images and checked against
#      its publisher's checksum, each VM booting as soon as its own image is in; a copy-on-write disk of 60 GB over it;
#   2. cloud-init, served over HTTP to the VM alone (QEMU's user network reaches this machine's loopback at 10.0.2.2):
#      a user `stranger` with sudo and this run's ssh key, lingering so that its systemd user manager outlives a login,
#      as a desktop session's does; nothing of Stevin's. An image without cloud-init gets the same user typed on its
#      serial console as root (vm/distro/console-setup.py, the image's documented password in vm/distros.env);
#   3. Stevin at REF as a git bundle, the key file and the claim copied in, and vm/distro/guest.sh run there over ssh:
#      the README's steps, setup's check and the commands it names, c1 through the certificate check, one claim live
#      with the model service (its money counted against that installation's own daily limit);
#   4. one table: each distribution, its kernel, what setup named, the minutes, c1, the live claim and its cost.
# Each VM's console, the guest's logs and its result.env are kept in DIR/runs/<date>/<name>/. The VMs are stopped at the
# end unless --keep (then `ssh -p <port> -i DIR/key stranger@127.0.0.1` reaches one; the port is in DIR/runs/<date>/<name>/ssh-port).
# Needs qemu-system-x86_64, qemu-img and /dev/kvm. Downloads the images once (about 3 GB) and, in each VM, what setup
# downloads (about 7 GB). Defaults: every distribution, REF the checkout's HEAD, the key ~/.apikeys/openrouter_ai,
# 12 GB and 8 cores per VM, DIR ~/stevin-distro-tests.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"
. "$ROOT/scripts/lib.sh"
ONLY=""; TABLE=""; REF=HEAD; KEY="$HOME/.apikeys/openrouter_ai"; MEM=12; CPUS=8; WORK="$HOME/stevin-distro-tests"; KEEP=0
CLAIM="For every natural number n, n * (n + 1) is even."
while [ $# -gt 0 ]; do case "$1" in
  --only) ONLY="$2"; shift 2 ;; --ref) REF="$2"; shift 2 ;; --key-file) KEY="$2"; shift 2 ;; --claim) CLAIM="$2"; shift 2 ;;
  --memory) MEM="$2"; shift 2 ;; --cpus) CPUS="$2"; shift 2 ;; --work) WORK="$2"; shift 2 ;; --keep) KEEP=1; shift ;;
  --dry-run) DRY_RUN=1; shift ;; --table) TABLE="$2"; shift 2 ;; --help|-h) sed -n 2,21p "$0"; exit 0 ;; *) die "unknown argument $1" ;;
esac; done
mapfile -t ROWS < <(grep -v '^#' "$HERE/distros.env" | grep '|')
if [ -n "$ONLY" ]; then
  mapfile -t ROWS < <(printf '%s\n' "${ROWS[@]}" | grep -E "^($(echo "$ONLY" | tr ',' '|'))\|")
  [ "${#ROWS[@]}" -gt 0 ] || die "none of $ONLY in vm/distros.env"
fi
RUN="$WORK/runs/$(date +%Y-%m-%d-%H%M)"; IMAGES="$WORK/images"

table() {   # the table of the run in $RUN, from each VM's result.env and host.env
  # a key a guest never reached (openEuler stops at prerequisites) is empty, not a failure under pipefail
  val() { { grep -h -m1 "^$2=" "$RUN/$1/result.env" "$RUN/$1/host.env" 2>/dev/null || true; } | head -1 | cut -d= -f2-; }
  {
    printf '| distribution | kernel | setup named | setup | start | self-test | c1 | live claim | cost | verdict |\n|---|---|---|---|---|---|---|---|---|---|\n'
    for r in "${ROWS[@]}"; do
      n="${r%%|*}"
      s="$(val "$n" setup_seconds)"; st="$(val "$n" start_seconds)"
      printf '| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |\n' "$(d="$(val "$n" distro)"; echo "${d:-$n}")" "$(val "$n" kernel)" \
        "$(val "$n" setup_named)" "${s:+$(( s / 60 )) min}" "${st:+$st s}" "$(val "$n" self_test)" "$(val "$n" c1)" \
        "$(val "$n" live)" "$(val "$n" live_cost_usd)" "$(val "$n" verdict)$(s2="$(val "$n" stage)"; [ -n "$s2" ] && echo " ($s2)")"
    done
  } | tee "$RUN/table.md"
}
if [ -n "$TABLE" ]; then RUN="$(cd "$TABLE" && pwd)"; table; exit 0; fi
for x in qemu-system-x86_64 qemu-img ssh ssh-keygen; do command -v "$x" >/dev/null || die "no $x (sudo apt install qemu-system-x86 qemu-utils openssh-client)"; done
[ -r /dev/kvm ] && [ -w /dev/kvm ] || die "no access to /dev/kvm (the account in the group kvm)"
[ -r "$KEY" ] || die "no key at $KEY (--key-file)"
COMMIT="$(git -C "$ROOT" rev-parse --verify "$REF^{commit}")"

if [ "$DRY_RUN" = 1 ]; then
  section "would test ${COMMIT:0:12} on: $(printf '%s\n' "${ROWS[@]}" | cut -d'|' -f1 | paste -sd' ')"
  for r in "${ROWS[@]}"; do IFS='|' read -r n url _ <<< "$r"; say "  $n: $url"; done
  say "into $RUN; ${MEM} GB and $CPUS cores each"
  exit 0
fi

mkdir -p "$IMAGES" "$RUN"
image() {   # name url algorithm sum -> the checked image's path, a qcow2
  local n="$1" url="$2" alg="$3" sum="$4" f
  f="$IMAGES/$(basename "$url")"
  if [ ! -f "$f" ] || [ "$("${alg}sum" "$f" | cut -d' ' -f1)" != "$sum" ]; then
    curl -fsSL -o "$f.part" "$url" && mv "$f.part" "$f"
  fi
  [ "$("${alg}sum" "$f" | cut -d' ' -f1)" = "$sum" ] || { echo "$n: $f is not the image vm/distros.env names" >&2; return 1; }
  case "$f" in *.xz) [ -f "${f%.xz}" ] || xz -dk "$f"; f="${f%.xz}" ;; esac
  echo "$f"
}
section "Stevin at $REF (${COMMIT:0:12}), the key, cloud-init"
git -C "$ROOT" update-ref refs/vm/test "$COMMIT"
git -C "$ROOT" bundle create --quiet "$RUN/stevin.bundle" refs/vm/test
git -C "$ROOT" update-ref -d refs/vm/test
[ -f "$WORK/key" ] || ssh-keygen -q -t ed25519 -N '' -C stevin-distro-test -f "$WORK/key"
install -m 600 "$KEY" "$RUN/apikey"; printf '%s\n' "$CLAIM" > "$RUN/claim.txt"
SEED="$RUN/seed"; mkdir -p "$SEED"
# one port for the seed server; each VM's ssh at SSH0 + its index
SEED_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
SSH0=$(( 22200 + RANDOM % 500 ))
for i in "${!ROWS[@]}"; do
  n="${ROWS[$i]%%|*}"; mkdir -p "$SEED/$n" "$RUN/$n"
  printf 'instance-id: %s-%s\nlocal-hostname: stevin-%s\n' "$n" "$(date +%s)" "$n" > "$SEED/$n/meta-data"
  cat > "$SEED/$n/user-data" <<EOF
#cloud-config
users:
  - name: stranger
    shell: /bin/bash
    sudo: ALL=(ALL) NOPASSWD:ALL
    lock_passwd: true
    ssh_authorized_keys: ["$(cat "$WORK/key.pub")"]
runcmd:
  - [loginctl, enable-linger, stranger]
EOF
  : > "$SEED/$n/vendor-data"
done
python3 -m http.server "$SEED_PORT" --bind 127.0.0.1 --directory "$SEED" >"$RUN/seed.log" 2>&1 &
SEED_PID=$!
cleanup() { kill "$SEED_PID" 2>/dev/null || true; }
trap cleanup EXIT

SSH_OPTS=(-i "$WORK/key" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=5
          -o ServerAliveInterval=30 -o ServerAliveCountMax=20)
one() {   # index: boot, copy, run the guest, fetch its results
  local i="$1" n url alg sum seed base d port t0
  IFS='|' read -r n url alg sum seed <<< "${ROWS[$i]}"; d="$RUN/$n"; port=$(( SSH0 + i )); t0=$(date +%s)
  echo "$port" > "$d/ssh-port"
  base="$(image "$n" "$url" "$alg" "$sum")" || { printf 'verdict=the image did not download or check\nstage=image\n' > "$d/result.env"; return; }
  echo "image_seconds=$(( $(date +%s) - t0 ))" > "$d/host.env"; t0=$(date +%s)
  qemu-img create -q -f qcow2 -F qcow2 -b "$base" "$d/disk.qcow2" 60G
  qemu-system-x86_64 -enable-kvm -cpu host -machine q35 -smp "$CPUS" -m "${MEM}G" -name "stevin-$n" \
    -drive "file=$d/disk.qcow2,if=virtio" -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$port-:22" -device virtio-net-pci,netdev=net0 \
    -smbios "type=1,serial=ds=nocloud;s=http://10.0.2.2:$SEED_PORT/$n/" \
    -display none -chardev "socket,id=con,path=$d/console.sock,server=on,wait=off,logfile=$d/console.log" -serial chardev:con \
    -daemonize -pidfile "$d/qemu.pid"
  case "${seed:-cloud-init}" in
    console:*)   # no cloud-init in the image: the same user, typed on the serial console as root
      IFS=: read -r _ cuser cpass <<< "$seed"
      python3 -I "$HERE/distro/console-setup.py" "$d/console.sock" "$cuser" "$cpass" "$(cat "$WORK/key.pub")" >"$d/console-setup.log" 2>&1 \
        || { printf 'verdict=the console setup failed (console-setup.log)\nstage=boot\n' > "$d/result.env"; return; } ;;
  esac
  local up=0
  for _ in $(seq 1 120); do
    if ssh "${SSH_OPTS[@]}" -p "$port" stranger@127.0.0.1 true 2>/dev/null; then up=1; break; fi; sleep 5
  done
  if [ "$up" = 0 ]; then printf 'verdict=the VM did not answer ssh (cloud-init? console.log)\nstage=boot\n' > "$d/result.env"; return; fi
  echo "boot_seconds=$(( $(date +%s) - t0 ))" >> "$d/host.env"
  scp -q "${SSH_OPTS[@]}" -P "$port" "$RUN/stevin.bundle" "$RUN/claim.txt" "$HERE/distro/guest.sh" stranger@127.0.0.1: \
    && scp -q "${SSH_OPTS[@]}" -P "$port" "$RUN/apikey" stranger@127.0.0.1:key
  ssh "${SSH_OPTS[@]}" -p "$port" stranger@127.0.0.1 'chmod 600 key; bash guest.sh' >"$d/guest.out" 2>&1 || true
  scp -q "${SSH_OPTS[@]}" -P "$port" stranger@127.0.0.1:result.env "$d/" 2>/dev/null || printf 'verdict=no result (guest.out)\nstage=guest\n' > "$d/result.env"
  scp -q -r "${SSH_OPTS[@]}" -P "$port" stranger@127.0.0.1:logs "$d/" 2>/dev/null || true
  echo "total_seconds=$(( $(date +%s) - t0 ))" >> "$d/host.env"
  [ "$KEEP" = 1 ] || { kill "$(cat "$d/qemu.pid")" 2>/dev/null; rm -f "$d/disk.qcow2"; }
}

section "the VMs, all at once ($RUN)"
# wait for the VMs' jobs by pid: a bare wait would also wait for the seed server
JOBS=()
for i in "${!ROWS[@]}"; do one "$i" & JOBS+=("$!"); done
wait "${JOBS[@]}"

section "what each distribution did"
table
say ""
say "logs: $RUN/<name>/ (console.log, guest.out, logs/, result.env)"
[ "$KEEP" = 0 ] || say "kept running: ssh -i $WORK/key -p <$RUN/<name>/ssh-port> stranger@127.0.0.1"
