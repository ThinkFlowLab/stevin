#!/usr/bin/env bash
# LeanSearch's index as one archive for a machine that cannot build it: a
# restricted zone's server, whose GPU cannot hold the 8B embedding model, downloads it and embeds only the queries, on
# its CPU (hosted/leansearch-worker.sh --cpu --index-from). Run ON the worker, as the account whose index it is:
#
#   bash hosted/leansearch-bundle.sh <index directory> <Mathlib revision> <archive.tar.gz>
#   e.g. bash hosted/leansearch-bundle.sh ~/stevin-search/leansearch/index-v4.35.0 56a005855ea17e0b0958f73ec801ae140b0a1679 \
#          ~/leansearch-index-v4.35.0.tar.gz
#
# The archive holds what the service reads (vectors.npy, meta.jsonl, info.json) and `mathlib-rev`, which the zone checks
# against its own Mathlib. It prints the archive's sha256 for the zone's file. Where the archive is put for the zone to
# download is the author's choice; nothing here sends it anywhere.
set -euo pipefail
[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }
DIR="${1:?the index directory}"; REV="${2:?the Mathlib revision it was built for}"; OUT="${3:?the archive to write}"
[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || { echo "the revision is a 40-hex commit"; exit 2; }
for f in vectors.npy meta.jsonl info.json; do [ -s "$DIR/$f" ] || { echo "no $DIR/$f"; exit 1; }; done
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo "$REV" > "$tmp/mathlib-rev"
tar -czf "$OUT" -C "$DIR" vectors.npy meta.jsonl info.json -C "$tmp" mathlib-rev
echo "$OUT: $(du -h "$OUT" | cut -f1), Mathlib $REV"
echo "leansearch_index_sha256 = \"$(sha256sum "$OUT" | cut -d' ' -f1)\""
