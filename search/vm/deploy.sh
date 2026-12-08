#!/usr/bin/env bash
# Deploy the search services on a machine the author controls. Runs ON it, detached:
#     nohup bash ~/stevin-search/deploy.sh > /dev/null 2>&1 &
# With --no-gpu (a machine without a GPU, a hosted installation's worker) it stops after Loogle, the zbMATH mirror and the constants.
# Stage-based and resumable: each stage leaves a marker in ~/.stevin-search-deploy/, so a dropped SSH
# session or a rerun continues at the first unfinished stage. Log: ~/.stevin-search-deploy/deploy.log. What it installs is
# listed in DEPLOY.md next to this file. ~/stevin-search/pins.env (MATHLIB_REV=, TOOLCHAIN=, LOOGLE_REV=origin/master, written by hand; see DEPLOY.md) names the
# Mathlib revision and the toolchain of the workspace's own kernel: Loogle must read the very oleans the kernel checks against.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
STATE="$HOME/.stevin-search-deploy"; mkdir -p "$STATE"
LOG="$STATE/deploy.log"
# shellcheck disable=SC1091
. "$HERE/pins.env"                                  # MATHLIB_REV, TOOLCHAIN, LOOGLE_REV
export PATH="$HOME/.elan/bin:$PATH"
exec 9>"$STATE/lock"; flock -n 9 || { echo "another deploy.sh is running"; exit 3; }
rm -f "$STATE/FAILED"
log() { echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
stage() {  # stage NN-name command...
  local name="$1"; shift
  if [ -f "$STATE/$name.done" ]; then log "skip $name (done $(cat "$STATE/$name.done"))"; return 0; fi
  log "begin $name"; local t0; t0=$(date +%s)
  if "$@" >>"$LOG" 2>&1; then
    echo "$(date '+%F %T') in $(( $(date +%s) - t0 )) s" > "$STATE/$name.done"; log "done  $name in $(( $(date +%s) - t0 )) s"
  else
    echo "$name" > "$STATE/FAILED"; log "FAILED $name (exit $?); see $LOG"; exit 1
  fi
}

s1_elan() {            # Lean's toolchain manager, in the user's home; no toolchain until a project asks for one
  [ -x "$HOME/.elan/bin/elan" ] || curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y --default-toolchain none
  elan --version
}

s2_mathlib() {         # the workspace's revision exactly, with the oleans from Mathlib's cache (no local build of Mathlib)
  mkdir -p "$HERE"
  # On the hosted worker the shared project (hosted/provision-worker.sh) already holds this revision with its oleans and
  # its packages: copied from there, nothing is downloaded a second time and the cache below finds every file present.
  local seed="${MATHLIB_SEED:-/srv/stevin/mathlib}/.lake/packages"
  if [ ! -d "$HERE/mathlib/.git" ] && [ "$(git -c safe.directory='*' -C "$seed/mathlib" rev-parse HEAD 2>/dev/null)" = "$MATHLIB_REV" ]; then
    echo "Mathlib copied from $seed"
    cp -a "$seed/mathlib" "$HERE/mathlib" && mkdir -p "$HERE/mathlib/.lake/packages"
    for p in "$seed"/*; do [ "$(basename "$p")" = mathlib ] || cp -a "$p" "$HERE/mathlib/.lake/packages/"; done
  fi
  [ -d "$HERE/mathlib/.git" ] || git clone --filter=blob:none https://github.com/leanprover-community/mathlib4 "$HERE/mathlib"
  cd "$HERE/mathlib" && git fetch origin "$MATHLIB_REV" && git checkout -q "$MATHLIB_REV"
  [ "$(cat lean-toolchain)" = "$TOOLCHAIN" ] || { echo "Mathlib $MATHLIB_REV wants $(cat lean-toolchain), the workspace's own kernel has $TOOLCHAIN"; return 1; }
  lake exe cache get
  lake env lean --version && ls .lake/build/lib/lean/Mathlib.olean
}

s3_loogle() {          # built with the toolchain of the oleans it will read (its README's rule)
  [ -d "$HERE/loogle/.git" ] || git clone https://github.com/nomeata/loogle "$HERE/loogle"
  cd "$HERE/loogle" && git fetch origin && git checkout -q "${LOOGLE_REV:-origin/master}"
  cp "$HERE/mathlib/lean-toolchain" lean-toolchain
  lake build loogle
  ls -l .lake/build/bin/loogle && git rev-parse HEAD > "$STATE/loogle.rev"
}

s4_index() {           # the first call builds the index (slow, and hungry: it wants the memory) and writes it beside Mathlib.olean
  cd "$HERE/mathlib"
  /usr/bin/time -v lake env "$HERE/loogle/.lake/build/bin/loogle" --index-mode write --json 'Nat.succ_le_iff' | head -c 600
  ls -l .lake/build/lib/lean/Mathlib.loogle-index 2>/dev/null || find .lake/build/lib/lean -maxdepth 1 -name '*loogle*' -ls
}

s5_service() {         # a systemd unit that can talk to localhost and to nothing else, and can write nowhere
  lake_bin="$(command -v lake)"; env_file="$STATE/lake.env"
  (cd "$HERE/mathlib" && lake env printenv | grep -E '^(LEAN_PATH|LEAN_SYSROOT|LD_LIBRARY_PATH|PATH|LEAN_SRC_PATH|LEAN_CC)=' > "$env_file"); echo "lake at $lake_bin"
  sudo tee /etc/systemd/system/stevin-loogle.service >/dev/null <<UNIT
[Unit]
Description=Stevin: Loogle over the pinned Mathlib, for the Lemma retriever (reached through the workspace's SSH tunnel)
After=network.target

[Service]
User=$USER
WorkingDirectory=$HERE/mathlib
EnvironmentFile=$env_file
Environment=STEVIN_LOOGLE_BIN=$HERE/loogle/.lake/build/bin/loogle STEVIN_MATHLIB_REV=$MATHLIB_REV STEVIN_TOOLCHAIN=$TOOLCHAIN STEVIN_LOOGLE_PORT=8088
ExecStart=/usr/bin/python3 $HERE/loogle_service.py
Restart=on-failure
RestartSec=5
# Loogle elaborates the query as Lean text, and a model may have written that text: the unit may speak to localhost only,
# may write nowhere, gains no privilege, and is capped in memory and tasks.
IPAddressDeny=any
IPAddressAllow=localhost
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
LockPersonality=yes
MemoryMax=48G
TasksMax=256

[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload && sudo systemctl enable stevin-loogle.service && sudo systemctl restart stevin-loogle.service   # restart: a running unit keeps its old Mathlib otherwise
  for _ in $(seq 1 60); do curl -fsS 'http://127.0.0.1:8088/info' && break; sleep 5; done
  curl -fsS 'http://127.0.0.1:8088/loogle?q=Nat.succ_le_iff' | head -c 400
}

unit() {               # unit NAME DESCRIPTION EXEC [ENV…]: a service that may speak to localhost only and write nowhere
  local name="$1" desc="$2" exec="$3"; shift 3
  { printf '[Unit]\nDescription=%s\nAfter=network.target\n\n[Service]\nUser=%s\nWorkingDirectory=%s\n' "$desc" "$USER" "$HERE"
    for e in "$@"; do printf 'Environment=%s\n' "$e"; done
    printf 'ExecStart=%s\nRestart=on-failure\nRestartSec=5\n' "$exec"
    printf '%s\n' IPAddressDeny=any IPAddressAllow=localhost 'RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX' NoNewPrivileges=yes ProtectSystem=strict \
      ProtectHome=read-only PrivateTmp=yes PrivateDevices=yes ProtectKernelTunables=yes ProtectKernelModules=yes ProtectControlGroups=yes \
      RestrictNamespaces=yes LockPersonality=yes MemoryMax=16G TasksMax=128 '' '[Install]' WantedBy=multi-user.target
  } | sudo tee "/etc/systemd/system/$name.service" >/dev/null
  sudo systemctl daemon-reload && sudo systemctl enable "$name.service" && sudo systemctl restart "$name.service"
}

# ---- the zbMATH Open mirror: one download of the published dump, a manual refresh; then no request per search ----
ZB="$HERE/zbmath"; ZB_FILE="zbmath-kg-ttl-2026.tar.gz"; ZB_MD5="0846954acba8f9149a30cb91910d3c94"
s6_zbmath_dump() {     # the zbMATH Open Knowledge Graph, doi:10.5281/zenodo.21497975 (CC BY 4.0), one polite request
  mkdir -p "$ZB" && cd "$ZB"
  # into a .part file, resumed on a rerun, kept under its name only once its sum is right (1,621,106,686 bytes)
  if [ ! -s "$ZB_FILE" ]; then
    # a connection that drops is resumed where it stopped, up to 40 times
    local try=0
    # STEVIN_SEARCH_UA: a restricted zone's provisioning names nobody
    until curl -fsSL -C - -A "${STEVIN_SEARCH_UA:-stevin librarian (+https://github.com/ThinkFlowLab/stevin)}" -o "$ZB_FILE.part" \
        "https://zenodo.org/records/21497976/files/$ZB_FILE?download=1"; do
      try=$((try + 1)); echo "attempt $try stopped at $(stat -c %s "$ZB_FILE.part" 2>/dev/null || echo 0) bytes"
      [ "$try" -lt 40 ] || return 1
      sleep 15
    done
    echo "$ZB_MD5  $ZB_FILE.part" | md5sum -c - || { ls -l "$ZB_FILE.part"; rm -f "$ZB_FILE.part"; return 1; }
    mv "$ZB_FILE.part" "$ZB_FILE"
  fi
  echo "$ZB_MD5  $ZB_FILE" | md5sum -c - || { rm -f "$ZB_FILE"; return 1; }
  { [ -d out-ttl-v2 ] || tar xzf "$ZB_FILE"; } && ls out-ttl-v2 | wc -l
}
s7_zbmath_index() { python3 "$HERE/zbmath_index.py" build "$ZB/out-ttl-v2" "$ZB/zbmath.sqlite" 11; ls -l "$ZB/zbmath.sqlite"; }
s8_zbmath_service() {
  unit stevin-zbmath "Stevin: the zbMATH Open mirror, for the Librarian (reached through the workspace's SSH tunnel)" \
    "/usr/bin/python3 $HERE/zbmath_service.py" "STEVIN_ZBMATH_DB=$ZB/zbmath.sqlite" STEVIN_ZBMATH_PORT=8089
  for _ in $(seq 1 12); do curl -fsS 'http://127.0.0.1:8089/info' && break; sleep 2; done
  curl -fsS 'http://127.0.0.1:8089/search?au=Alon+Kleitman&ti=sum-free' | head -c 500
}

# ---- the self-hosted LeanSearch: Lean's own list of constants, the embedding model, the index, the service ----
LS="$HERE/leansearch"; IMAGE="vllm/vllm-openai:v0.29.0"; EMBED_MODEL="Qwen/Qwen3-Embedding-8B"
s9_constants() {       # every constant of the pinned Mathlib with its signature, by Lean itself, in parts side by side (16 took about 8 minutes)
  # one part per two cores, at most one per 8 GB of memory (each Lean holds Mathlib's environment), at most 32
  local n m; n=$(( $(nproc) / 2 )); m=$(( $(awk '/MemTotal/ { print int($2 / 1048576) }' /proc/meminfo) / 8 ))
  (( n > m )) && n=$m; (( n > 32 )) && n=32; (( n < 1 )) && n=1; echo "$n parts"
  mkdir -p "$LS/parts" && rm -f "$LS"/parts/* && cd "$HERE/mathlib"
  for p in $(seq 0 $(( n - 1 ))); do
    STEVIN_PARTS=$n STEVIN_PART=$p STEVIN_OUT="$LS/parts/constants-$p.jsonl" lake env lean "$HERE/DumpConstants.lean" > "$LS/parts/dump-$p.log" 2>&1 &
  done
  wait
  [ "$(grep -l 'constants written' "$LS"/parts/dump-*.log | wc -l)" = "$n" ] || { tail -n 3 "$LS"/parts/dump-*.log; return 1; }
  cat "$LS"/parts/constants-*.jsonl > "$LS/constants.jsonl" && gzip -kf "$LS/constants.jsonl" && wc -l "$LS/constants.jsonl"
}
s10_corpus() {         # the LeanSearch project's published descriptions (Mathlib v4.28.0-rc1, Apache-2.0), one download
  mkdir -p "$LS" && cd "$LS"
  [ -s corpus.jsonl ] || curl -sSL --retry 2 -o corpus.jsonl "https://huggingface.co/datasets/FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl/resolve/main/lsv2-mathlib-v4.28.0-rc1.jsonl"
  python3 -c "import json; out=open('names.tsv','w'); [out.write('.'.join(d['name'])+'\t'+d['kind']+'\n') for d in map(json.loads, open('corpus.jsonl'))]" && gzip -kf names.tsv && wc -l corpus.jsonl
}
s11_embed_model() {    # the embedding model of LeanSearch v2 into the recogniser's Hugging Face cache, then its container beside the recogniser's
  python3 -c "import numpy" 2>/dev/null || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-numpy
  sudo docker run --rm --user "$(id -u):$(id -g)" -e HF_HOME=/hf -e HOME=/tmp -v "$HOME/hf-cache:/hf" --entrypoint python3 "$IMAGE" \
    -c "from huggingface_hub import snapshot_download; print('at', snapshot_download('$EMBED_MODEL'))"
  mkdir -p "$HERE/embed" && cp "$HERE/docker-compose.yml" "$HERE/embed/" && cd "$HERE/embed" && sudo docker compose -p stevin-search up -d
  for _ in $(seq 1 60); do curl -sf http://127.0.0.1:8002/health >/dev/null && break; sleep 10; done
  curl -sf http://127.0.0.1:8002/health && nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
}
s12_leansearch_index() {   # without our own descriptions yet (search/describe.py writes them; copy search/data/descriptions.jsonl to ~/stevin-search/leansearch/) the published ones alone
  [ -s "$LS/descriptions.jsonl" ] || : > "$LS/descriptions.jsonl"
  python3 "$HERE/leansearch_index.py" build "$LS/constants.jsonl" "$LS/corpus.jsonl" "$LS/descriptions.jsonl" "$LS/index"
}
s13_leansearch_service() {
  unit stevin-leansearch "Stevin: LeanSearch over the pinned Mathlib, for the Lemma retriever (reached through the workspace's SSH tunnel)" \
    "/usr/bin/python3 $HERE/leansearch_service.py" "STEVIN_LEANSEARCH_DIR=$LS/index" STEVIN_LEANSEARCH_PORT=8090 "STEVIN_MATHLIB_REV=$MATHLIB_REV"
  for _ in $(seq 1 30); do curl -fsS 'http://127.0.0.1:8090/info' && break; sleep 4; done
  curl -fsS 'http://127.0.0.1:8090/search?q=mean+value+theorem&k=3' | head -c 600
}

stage 01-elan s1_elan
stage 02-mathlib s2_mathlib
stage 03-loogle s3_loogle
stage 04-index s4_index
stage 05-service s5_service
stage 06-zbmath-dump s6_zbmath_dump
stage 07-zbmath-index s7_zbmath_index
stage 08-zbmath-service s8_zbmath_service
stage 09-constants s9_constants
if [ "${1:-}" = "--no-gpu" ]; then         # a machine without a GPU (a hosted installation's worker): Loogle, the mirror
  log "ALL DONE (--no-gpu: no LeanSearch here)"; exit 0      # and Lean's list of constants (for the Lemma retriever's index);
fi                                                           # LeanSearch is the public one, through each egress gateway
stage 10-corpus s10_corpus
stage 11-embed-model s11_embed_model
stage 12-leansearch-index s12_leansearch_index
stage 13-leansearch-service s13_leansearch_service
log "ALL DONE"
