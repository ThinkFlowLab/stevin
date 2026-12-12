#!/usr/bin/env bash
# scripts/release.sh <tag> [--write | --publish] [--dry-run]
#
# A release: the code at a tag, with the index files a basic install downloads attached to
# it (config/indexes.toml). Tags are calendar names, YYYY.MM-rcN for a candidate and YYYY.MM for a release; the
# version in pyproject.toml is the same in PEP 440's form (2026.12rc1).
#
#   (no flag)  says what it would do: the files, their sha256, the repository, the tag. Changes nothing.
#   --write    builds any index file that is missing (server/install.py, as setup does), and writes the repository,
#              the tag and every file's sha256 into config/indexes.toml, the version into pyproject.toml and the tag
#              into README.md's Windows install (as `release` moves, below): a change that goes in by pull request.
#   --publish  after RELEASING.md's checklist, ticked in the --write pull request's description: on main, at that
#              pull request's merge, tags the commit, pushes the tag, and makes a GitHub
#              release (a pre-release for an -rcN tag) with the files attached, and moves the branch `release`, which
#              README.md's install clones, to it: at every release, and at a candidate only while no release is out
#              yet (a fast-forward, which git refuses otherwise). An outward act: run it only when the maintainer has
#              said so.
#
# The Windows install (vm/README.md): when vm/build-wsl.sh built the image of this commit, its release files (the image
# in parts and install-stevin.ps1, in $WSL_BUILD/release-stevin-<version>-<commit>/, WSL_BUILD by default
# ~/stevin-vm-build) are checked against their SHA256SUMS and attached too; without them the release carries none.
#
# The repository is the one `gh` sees here; config/indexes.toml names the repository a stranger downloads from.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n 2,17p "$0"; }
TAG=""; MODE=say
while [ $# -gt 0 ]; do
  take_common "$1" && { shift; continue; }
  case "$1" in --write) MODE=write; shift ;; --publish) MODE=publish; shift ;; -*) die "release: unknown $1" ;; *) TAG="$1"; shift ;; esac
done
[[ "$TAG" =~ ^20[0-9]{2}\.(0[1-9]|1[0-2])(-rc[1-9][0-9]*)?$ ]] || die "release: a tag is YYYY.MM or YYYY.MM-rcN, not '${TAG}'"
VERSION="${TAG/-rc/rc}"
REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
cd "$ROOT"
# the files the release carries: every index file config/indexes.toml does not mark `release = false`
mapfile -t FILES < <(python3 -c "
import tomllib
s = tomllib.load(open('config/indexes.toml', 'rb'))
for name, f in s['files'].items():
    if f.get('release', True) is not False:
        print(name + '\t' + f['dest'])")

section "release $TAG of $REPO (version $VERSION)"
for line in "${FILES[@]}"; do
  name="${line%%$'\t'*}"; dest="${line#*$'\t'}"
  if [ -f "$dest" ]; then say "  $name: $dest, $(du -h "$dest" | cut -f1), sha256 $(sha256sum "$dest" | cut -c1-12)…"
  else say "  $name: $dest is missing; --write builds it"; fi
done
# the Windows install's files, from the WSL build of this commit (vm/wsl_release.py)
WIN="${WSL_BUILD:-$HOME/stevin-vm-build}/release-stevin-$VERSION-$(git rev-parse HEAD | cut -c1-12)"
if [ -f "$WIN/install-stevin.ps1" ]; then say "  Windows: $WIN, $(du -sh "$WIN" | cut -f1), install-stevin.ps1 and $(ls "$WIN" | grep -c '\.part[0-9]*$') parts"
else say "  Windows: no WSL build of this commit ($WIN); the release carries no Windows install (vm/build-wsl.sh makes it)"; fi
[ "$MODE" = say ] && { say "nothing changed (--write, then --publish)"; exit 0; }

if [ "$MODE" = write ]; then
  section "the index files, built where missing"
  run uv run python -m server.install indexes
  section "config/indexes.toml and pyproject.toml"
  run uv run python -m server.install stamp-release "$REPO" "$TAG"
  run sed -i "0,/^version = \"[^\"]*\"/s//version = \"$VERSION\"/" pyproject.toml
  run uv lock
  # README.md installs what the branch `release` is at, on both systems: every release, and a candidate only while
  # no release is out yet
  if [[ "$TAG" != *-rc* ]] || ! git tag --list '20[0-9][0-9].[01][0-9]' | grep -q .; then
    section "README.md's Windows install"
    run sed -i -E "s#(releases/download/)[^/]+(/install-stevin\\.ps1)#\\1$TAG\\2#" README.md
  else say "README.md's Windows install stays at the newest release; $TAG is installed from https://github.com/$REPO/releases/download/$TAG/install-stevin.ps1"; fi
  say "now a pull request with these files and uv.lock; after its merge, --publish on main"
  exit 0
fi

section "publish"
[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || die "release: --publish runs on main"
git fetch -q origin main
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || die "release: main is not origin/main"
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "release: the checkout has changes"
python3 -c "import tomllib,sys; s=tomllib.load(open('config/indexes.toml','rb')); sys.exit(not (s['repo']=='$REPO' and s['tag']=='$TAG'))" \
  || die "release: config/indexes.toml does not name $REPO $TAG (--write first, by pull request)"
assets=()
for line in "${FILES[@]}"; do
  name="${line%%$'\t'*}"; dest="${line#*$'\t'}"
  want="$(python3 -c "import tomllib; print(tomllib.load(open('config/indexes.toml','rb'))['files']['$name']['sha256'])")"
  [ "$(sha256sum "$dest" | cut -d' ' -f1)" = "$want" ] || die "release: $dest is not the file config/indexes.toml names"
  assets+=("$dest#$name")
done
if [ -f "$WIN/install-stevin.ps1" ]; then
  grep -q "^\$Release = 'https://github.com/$REPO/releases/download/$TAG'\$" "$WIN/install-stevin.ps1" \
    || die "release: $WIN/install-stevin.ps1 does not download from $REPO $TAG (vm/wsl_release.py --tag $TAG --repo $REPO)"
  (cd "$WIN" && sha256sum --quiet -c SHA256SUMS --ignore-missing) || die "release: a file in $WIN differs from its SHA256SUMS"
  for f in "$WIN"/*.part[0-9]* "$WIN/install-stevin.ps1"; do assets+=("$f"); done
fi
# README.md's Windows install names this release: it must carry the script that command downloads
if grep -q "releases/download/$TAG/install-stevin\\.ps1" README.md && [ ! -f "$WIN/install-stevin.ps1" ]; then
  die "release: README.md's Windows install downloads install-stevin.ps1 from $TAG, and there is no WSL build of this commit to attach ($WIN; vm/build-wsl.sh makes it)"
fi
pre=(); [[ "$TAG" == *-rc* ]] && pre=(--prerelease)
run git tag -a "$TAG" -m "Stevin $TAG"
run git push origin "$TAG"
run gh release create "$TAG" "${pre[@]}" --title "Stevin $TAG" --notes "Stevin $TAG. The index files a basic install downloads (config/indexes.toml) are attached, and on Windows install-stevin.ps1 with the WSL image in parts when they were built." "${assets[@]}"
# the branch README.md's install clones (`git clone --branch release`), which ./stevinctl update moves along
if [[ "$TAG" != *-rc* ]] || ! git tag --list '20[0-9][0-9].[01][0-9]' | grep -q .; then
  run git push origin "$TAG^{commit}:refs/heads/release"
else say "release: the branch release stays at the newest release; $TAG is tried with ./stevinctl update --to $TAG"; fi
