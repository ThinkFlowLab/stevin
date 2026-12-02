#!/bin/bash
# earlier.sh <lean_dir> <mathlib project>: make a kept earlier kernel project usable for re-checks (kernel/lean-v4.34.1/README.md):
# its `mathlib-project` link and the directories the service writes. Idempotent.
set -euo pipefail
D="${1:?lean_dir}"; M="${2:?mathlib project}"
[ -f "$D/lean-toolchain" ] || { echo "$D: no lean-toolchain" >&2; exit 2; }
[ -d "$M/.lake/packages/mathlib" ] || { echo "$M: no Mathlib built there" >&2; exit 2; }
ln -sfn "$M" "$D/mathlib-project"
mkdir -p "$D/Challenges" "$D/Solutions" "$D/Scratch"
elan toolchain install "$(cat "$D/lean-toolchain")" >/dev/null 2>&1 || true
echo "$D: mathlib-project -> $M, toolchain $(cat "$D/lean-toolchain")"
