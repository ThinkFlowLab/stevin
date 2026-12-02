#!/usr/bin/env bash
# LeanSearch self-hosted on the worker's GPU, for every account: otherwise every account asks the public leansearch.net
# through its egress gateway, and an outage there (502s and 503s) pauses it behind the gateway's breaker for everyone.
# The worker has a TITAN RTX (Turing, 24 GB, no bfloat16)
# and no Docker, so the box's arrangement (vLLM's container, search/vm/docker-compose.yml) becomes a Python venv and a
# confined systemd unit: search/vm/embed_service.py serves Qwen3-Embedding-8B in float16 on 127.0.0.1:8002, and the box's
# own search/vm/leansearch_service.py serves the index on 127.0.0.1:8090. Run as root ON the worker, from the admin's
# checkout; it lasts hours (the index), so detached:
#
#   sudo systemd-run --unit=stevin-leansearch -p CPUWeight=20 -p Nice=10 bash ~/stevin/hosted/leansearch-worker.sh <admin account>
#   journalctl -u stevin-leansearch -f                     (and ~<admin>/.stevin-search-deploy/leansearch.log)
#   (the absolute path: systemd-run starts in /; after a failed run, sudo systemctl reset-failed stevin-leansearch)
#
# CPUWeight and Nice: the check's float32 reference runs the 8B model on every core for about a quarter of an hour; with
# them the accounts' Lean runs go first and the check takes what they leave.
#
# Stages, each leaving a marker in ~<admin>/.stevin-search-deploy/ so that a rerun continues at the first unfinished one:
#   l1-venv        ~/stevin-search/embed-venv: torch (CUDA), transformers, numpy; the versions written to the log, and one
#                  float16 product on the GPU (a torch without Turing's kernels fails here, not hours later)
#   l2-model       Qwen/Qwen3-Embedding-8B (about 16 GB) into ~/hf-cache
#   l3-corpus      the LeanSearch project's published descriptions (Mathlib v4.28.0-rc1) and their names (names.tsv.gz,
#                  also to search/data for search/describe.py); Lean's list of constants from search/data
#   l4-embed-unit  stevin-embed.service (the GPU's device nodes and localhost, nothing else), then /health
#   l5-check       search/vm/embed_check.py --reference --corpus: 200 real descriptions (the longest, the richest in LaTeX,
#                  at random) and 50 queries; finite, the largest activation at least 2x below float16's maximum, every
#                  embedding within cosine 0.999 of float32 on the CPU, the rankings the same; a failure stops here
#   l6-index       search/vm/leansearch_index.py: about 310 000 descriptions embedded (hours: the night), with ours from
#                  search/data/descriptions.jsonl (search/describe.py) for the declarations newer than the published corpus
#   l7-service     stevin-leansearch.service on 127.0.0.1:8090, then one query
# Nothing changes for the accounts until the switch, by hand, once l7 answers:
#   [worker.search] leansearch = "http://127.0.0.1:8090" in /etc/stevin/worker.toml, then sudo bash hosted/update.sh --when-idle
#
# --check-only   runs l1 to l5 and stops (about an hour: the venv, the downloads, the check)
# --dry-run      says which stages would run, changes nothing
#
# On a machine without a GPU that holds the 8B model (a restricted zone's):
# --cpu                       the model in float32 on the CPU (about 32 GB of memory), for the queries alone; no l5
# --index-from URL            the index built elsewhere (hosted/leansearch-bundle.sh on the worker) downloaded in place of
#                             l3 and l6, refused unless its Mathlib is this machine's (pins.env)
# --sha256 HEX                the archive's sha256, checked before it is unpacked; without it, a GitHub release asset
#                             (https://api.github.com/repos/<owner>/<repo>/releases/assets/<id>) is checked against the
#                             digest GitHub reports for it
# --token-file FILE           a GitHub token for a release asset of a private repository (an api.github.com asset URL)
set -euo pipefail
usage() { sed -n '2,41p' "$0" | sed 's/^# \{0,1\}//'; }
ADMIN=""; ONLY_CHECK=0; DRY=0; CPU=0; INDEX_FROM=""; SHA=""; TOKEN_FILE=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --check-only) ONLY_CHECK=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --cpu) CPU=1; shift ;;
    --index-from) INDEX_FROM="${2:?--index-from needs a URL}"; shift 2 ;;
    --sha256) SHA="${2:-}"; shift 2 ;;
    --token-file) TOKEN_FILE="${2:-}"; shift 2 ;;
    -*) echo "unknown option $1 (try --help)"; exit 2 ;;
    *) ADMIN="$1"; shift ;;
  esac
done
[ -n "$ADMIN" ] || { usage; exit 2; }
[ "$DRY" = 1 ] || [ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
id "$ADMIN" >/dev/null || { echo "no account $ADMIN"; exit 1; }
ADMIN_HOME="$(getent passwd "$ADMIN" | cut -d: -f6)"
REPO="$ADMIN_HOME/stevin"; JS="$ADMIN_HOME/stevin-search"; LS="$JS/leansearch"; VENV="$JS/embed-venv"; HF="$ADMIN_HOME/hf-cache"
STATE="$ADMIN_HOME/.stevin-search-deploy"; LOG="$STATE/leansearch.log"
MODEL="Qwen/Qwen3-Embedding-8B"
# shellcheck disable=SC1091
MATHLIB_REV="$(. "$JS/pins.env" 2>/dev/null; echo "${MATHLIB_REV:-}")"
# runuser, not sudo -u (as hosted/provision-worker.sh): root needs no password
as_admin() { runuser -u "$ADMIN" -- env HOME="$ADMIN_HOME" USER="$ADMIN" LOGNAME="$ADMIN" HF_HOME="$HF" bash -lc "$1"; }
log() { if [ "$DRY" = 1 ]; then echo "$*"; else echo "$(date '+%F %T') $*" | tee -a "$LOG"; fi; }
stage() {  # stage NAME FUNCTION: skipped when its marker exists
  local name="$1" fn="$2"
  if [ -f "$STATE/$name.done" ]; then log "skip $name (done $(cat "$STATE/$name.done"))"; return 0; fi
  if [ "$DRY" = 1 ]; then echo "would run $name"; return 0; fi
  log "begin $name"; local t0; t0=$(date +%s)
  if "$fn" >>"$LOG" 2>&1; then
    echo "$(date '+%F %T') in $(( $(date +%s) - t0 )) s" | as_admin "cat > '$STATE/$name.done'"; log "done  $name in $(( $(date +%s) - t0 )) s"
  else
    log "FAILED $name; see $LOG"; exit 1
  fi
}
[ "$DRY" = 1 ] || { as_admin "mkdir -p '$STATE' '$LS' '$HF' && touch '$LOG'"; }

l1_venv_cpu() {         # torch's CPU wheels: no CUDA to fetch or check
  as_admin "cp '$REPO'/search/vm/embed_service.py '$REPO'/search/vm/leansearch_*.py '$JS/'"
  as_admin "[ -x '$VENV/bin/python' ] || uv venv -q --python 3.12 '$VENV'"
  as_admin "UV_HTTP_TIMEOUT=600 VIRTUAL_ENV='$VENV' uv pip install -q --index-strategy unsafe-best-match \
      --extra-index-url https://download.pytorch.org/whl/cpu torch transformers numpy huggingface_hub &&
    '$VENV/bin/python' -c 'import torch, transformers, numpy; print(\"torch\", torch.__version__, \"transformers\", transformers.__version__,
      \"numpy\", numpy.__version__, \"threads\", torch.get_num_threads())'"
}

l1_venv() {
  nvidia-smi --query-gpu=name,compute_cap,memory.total,driver_version --format=csv,noheader
  as_admin "cp '$REPO'/search/vm/embed_service.py '$REPO'/search/vm/embed_check.py '$REPO'/search/vm/leansearch_*.py '$JS/'"
  as_admin "[ -x '$VENV/bin/python' ] || uv venv -q --python 3.12 '$VENV'"
  # the CUDA 12.6 wheels should carry kernels for compute capability 7.5 (Turing); the product at the end says whether they do
  # the CUDA wheels are large (cuDNN alone hundreds of MB): a long timeout and few at once, or one times out
  as_admin "UV_HTTP_TIMEOUT=600 UV_CONCURRENT_DOWNLOADS=4 VIRTUAL_ENV='$VENV' uv pip install -q --index-strategy unsafe-best-match \
      --extra-index-url https://download.pytorch.org/whl/cu126 torch transformers numpy huggingface_hub &&
    '$VENV/bin/python' -c 'import torch, transformers, numpy; print(\"torch\", torch.__version__, \"cuda\", torch.version.cuda,
      \"transformers\", transformers.__version__, \"numpy\", numpy.__version__, \"gpu\", torch.cuda.get_device_name(0),
      torch.cuda.get_device_capability(0)); x = torch.ones(64, 64, device=\"cuda\", dtype=torch.float16); print(\"float16 on the GPU:\", float((x @ x)[0, 0]))'"
}

l2_model() {
  as_admin "'$VENV/bin/python' -c \"from huggingface_hub import snapshot_download; print('at', snapshot_download('$MODEL'))\""
}

unit_embed() {
  local devices="" d where="float16, the worker's GPU" env="STEVIN_EMBED_DTYPE=float16"
  if [ "$CPU" = 1 ]; then where="float32, the CPU"; env="STEVIN_EMBED_DTYPE=float32 CUDA_VISIBLE_DEVICES="
  else
    for d in /dev/nvidia0 /dev/nvidiactl /dev/nvidia-uvm /dev/nvidia-uvm-tools /dev/nvidia-modeset; do
      [ -e "$d" ] && devices+="DeviceAllow=$d rw"$'\n'
    done
  fi
  cat <<UNIT
[Unit]
Description=Stevin: the embedding model of the self-hosted LeanSearch (Qwen3-Embedding-8B, $where)
After=network.target

[Service]
User=$ADMIN
WorkingDirectory=$JS
Environment=HF_HOME=$HF HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 STEVIN_EMBED_MODEL=$MODEL $env STEVIN_EMBED_PORT=8002
ExecStart=$VENV/bin/python $JS/embed_service.py
Restart=on-failure
RestartSec=10
# the GPU's device nodes and nothing else; localhost only; it may write nowhere but the model cache
DevicePolicy=closed
${devices}IPAddressDeny=any
IPAddressAllow=localhost
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$HF
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
LockPersonality=yes
MemoryMax=64G
# torch's pools and transformers' loading take 322 threads on the worker's 128 CPUs (at 256 the load fails with
# "unknown parameter type", a thread that could not be made)
TasksMax=1024

[Install]
WantedBy=multi-user.target
UNIT
}

l3_corpus() {
  as_admin "cd '$LS' &&
    { [ -s corpus.jsonl ] || curl -sSL --retry 2 -o corpus.jsonl https://huggingface.co/datasets/FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl/resolve/main/lsv2-mathlib-v4.28.0-rc1.jsonl; } &&
    { [ -s names.tsv.gz ] || python3 -c \"import json; out=open('names.tsv','w'); [out.write('.'.join(d['name'])+'\\t'+d['kind']+'\\n') for d in map(json.loads, open('corpus.jsonl'))]\" && gzip -f names.tsv; } &&
    cp names.tsv.gz '$REPO/search/data/names.tsv.gz' &&
    { [ -s constants.jsonl ] || gunzip -c '$REPO/search/data/constants.jsonl.gz' > constants.jsonl; } &&
    wc -l corpus.jsonl constants.jsonl"
}

l4_embed_unit() {
  unit_embed > /etc/systemd/system/stevin-embed.service
  systemctl daemon-reload && systemctl enable stevin-embed.service && systemctl restart stevin-embed.service
  for _ in $(seq 1 90); do curl -fsS --noproxy '*' http://127.0.0.1:8002/health && break; sleep 10; done
  echo; curl -fsS --noproxy '*' http://127.0.0.1:8002/health && { [ "$CPU" = 1 ] || nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader; }
}

# github_digest <asset API URL> [header…]: the sha256 GitHub reports for a release asset (its `digest`, "sha256:<hex>"),
# or nothing when it reports none (an asset uploaded before GitHub kept digests)
github_digest() {
  local url="$1"; shift
  curl -fsS --retry 2 "$@" -H "Accept: application/vnd.github+json" "$url" \
    | python3 -I -c 'import json, re, sys; d = str(json.load(sys.stdin).get("digest") or ""); print(d[7:] if re.fullmatch(r"sha256:[0-9a-f]{64}", d) else "")'
}

l6_fetch() {             # the index built on the worker's GPU (hosted/leansearch-bundle.sh): downloaded, checked, unpacked
  local tmp="$LS/index-download.tar.gz" auth=() rev hdr=""
  if [ -n "$TOKEN_FILE" ]; then
    # the token in a header file of root's, not on curl's command line, where every account could read it in ps for the
    # whole download
    hdr="$(mktemp)"; printf 'Authorization: Bearer %s\n' "$(tr -d '[:space:]' < "$TOKEN_FILE")" > "$hdr"
    auth=(-H "@$hdr")
    case "$INDEX_FROM" in https://api.github.com/*) auth+=(-H "Accept: application/octet-stream") ;; esac
  fi
  local want="$SHA"
  if [ -z "$want" ] && [[ "$INDEX_FROM" =~ ^https://api\.github\.com/repos/[^/]+/[^/]+/releases/assets/[0-9]+$ ]]; then
    want="$(github_digest "$INDEX_FROM" "${auth[@]:0:2}")"
    echo "the sha256 GitHub reports for the asset: ${want:-none}"
  fi
  curl -fSL --retry 3 "${auth[@]}" -o "$tmp" "$INDEX_FROM"
  [ -z "$hdr" ] || rm -f "$hdr"
  chown "$ADMIN": "$tmp"
  if [ -n "$want" ]; then echo "$want  $tmp" | sha256sum -c -; else echo "no sha256 to check against: the archive's is $(sha256sum "$tmp" | cut -d' ' -f1)"; fi
  as_admin "rm -rf '$LS/index.new' && mkdir -p '$LS/index.new' && tar -xzf '$tmp' -C '$LS/index.new'"
  rev="$(cat "$LS/index.new/mathlib-rev" 2>/dev/null || true)"
  [ -n "$MATHLIB_REV" ] && [ "$rev" = "$MATHLIB_REV" ] \
    || { echo "the index is of Mathlib ${rev:-?}, this machine's is ${MATHLIB_REV:-? (no pins.env)}: refused"; return 1; }
  as_admin "rm -rf '$LS/index' && mv '$LS/index.new' '$LS/index' && rm -f '$tmp' && cat '$LS/index/info.json'"
}

l5_check() {             # the CPU reference loads the model in float32: about 32 GB of memory, about a quarter of an hour
  as_admin "cd '$JS' && TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 '$VENV/bin/python' embed_check.py --reference --corpus '$LS/corpus.jsonl'"
}

l6_index() {             # resumable by chunk: a stop costs at most the chunk at work; ours, if written, from search/data
  as_admin "cd '$LS' && export PYTHONUNBUFFERED=1 && if [ -s '$REPO/search/data/descriptions.jsonl' ]; then cp '$REPO/search/data/descriptions.jsonl' descriptions.jsonl; else : > descriptions.jsonl; fi &&
    wc -l descriptions.jsonl && '$VENV/bin/python' '$JS/leansearch_index.py' build '$LS/constants.jsonl' '$LS/corpus.jsonl' '$LS/descriptions.jsonl' '$LS/index'"
}

l7_service() {
  cat > /etc/systemd/system/stevin-leansearch.service <<UNIT
[Unit]
Description=Stevin: LeanSearch over the pinned Mathlib, for every account's Lemma retriever and prover
After=network.target stevin-embed.service

[Service]
User=$ADMIN
WorkingDirectory=$JS
Environment=STEVIN_LEANSEARCH_DIR=$LS/index STEVIN_LEANSEARCH_PORT=8090 STEVIN_MATHLIB_REV=$MATHLIB_REV
ExecStart=$VENV/bin/python $JS/leansearch_service.py
Restart=on-failure
RestartSec=5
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
MemoryMax=16G
TasksMax=1024                    # numpy's OpenBLAS starts a thread per CPU, 128 here

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload && systemctl enable stevin-leansearch.service && systemctl restart stevin-leansearch.service
  for _ in $(seq 1 30); do curl -fsS --noproxy '*' http://127.0.0.1:8090/info && break; sleep 4; done
  echo; curl -fsS --noproxy '*' 'http://127.0.0.1:8090/search?q=mean+value+theorem&k=3' | head -c 800; echo
}

if [ "$CPU" = 1 ] || [ -n "$INDEX_FROM" ]; then
  [ "$CPU" = 1 ] && [ -n "$INDEX_FROM" ] || { echo "--cpu and --index-from go together: a CPU cannot build the index in reasonable time"; exit 2; }
  stage l1-venv-cpu l1_venv_cpu
  stage l2-model l2_model
  stage l4-embed-unit-cpu l4_embed_unit
  [ "$DRY" = 1 ] || rm -f "$STATE/l6-fetch.done" "$STATE/l7-service.done"   # a new URL is a new index: fetched again each run
  stage l6-fetch l6_fetch
  stage l7-service l7_service
  log "ALL DONE: LeanSearch answers on 127.0.0.1:8090, the queries embedded on the CPU"
  exit 0
fi
stage l1-venv l1_venv
stage l2-model l2_model
stage l3-corpus l3_corpus
stage l4-embed-unit l4_embed_unit
stage l5-check l5_check
if [ "$ONLY_CHECK" = 1 ]; then log "the check passed (--check-only): run again without it for the index"; exit 0; fi
stage l6-index l6_index
stage l7-service l7_service
log "ALL DONE: LeanSearch answers on 127.0.0.1:8090. The switch: [worker.search] leansearch = \"http://127.0.0.1:8090\" in /etc/stevin/worker.toml, then sudo bash hosted/update.sh --when-idle"
