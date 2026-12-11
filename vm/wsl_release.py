"""The Windows install's release files (vm/README.md): the WSL image in parts, each under GitHub's limit of 2 GiB per
release file, and `install-stevin.ps1` with the release's address and every part's name, size and sha256, and the
image's, written into it. `vm/build-wsl.sh` runs it after the image; it also makes them from an image built before.

    python3 -I vm/wsl_release.py IMAGE --tag TAG --repo OWNER/NAME [--out DIR] [--part-bytes N]

DIR defaults to `release-<the image's name without .wsl>` beside the image; the image itself is left as it is.
Standard library only, like the build.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "wsl" / "install-stevin.ps1"
MARK = "# @build@"                       # the template's line that the release's values replace
PART_BYTES = 1_900_000_000              # under GitHub's 2 GiB (2,147,483,648 bytes) per release file, with room
CHUNK = 1 << 20
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
TAG = re.compile(r"20[0-9]{2}\.(0[1-9]|1[0-2])(-rc[1-9][0-9]*)?")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def split(image: Path, out: Path, part_bytes: int = PART_BYTES) -> tuple[dict, list[dict]]:
    """The image written as `<name>.part1`, `.part2`, … in `out`, each at most `part_bytes`: (the image's name, size
    and sha256, the parts' in order). One pass over the image."""
    if part_bytes <= 0:
        raise ValueError(f"a part of {part_bytes} bytes")
    step = min(CHUNK, part_bytes)
    out.mkdir(parents=True, exist_ok=True)
    whole = hashlib.sha256()
    parts: list[dict] = []
    with image.open("rb") as src:
        while True:
            chunk = src.read(step)
            if not chunk:
                break
            name = f"{image.name}.part{len(parts) + 1}"
            h, size = hashlib.sha256(), 0
            with (out / name).open("wb") as dst:
                while chunk:
                    whole.update(chunk)
                    h.update(chunk)
                    dst.write(chunk)
                    size += len(chunk)
                    if size + step > part_bytes:
                        break
                    chunk = src.read(step)
            parts.append({"name": name, "size": size, "sha256": h.hexdigest()})
    return {"name": image.name, "size": sum(p["size"] for p in parts), "sha256": whole.hexdigest()}, parts


def render(template: str, *, tag: str, repo: str, image: dict, parts: list[dict]) -> str:
    """The install script: the template with its `# @build@` line replaced by the release's values."""
    if not TAG.fullmatch(tag) or not REPO.fullmatch(repo):
        raise ValueError(f"not a release: {repo} {tag}")
    for f in [image, *parts]:                # every value goes into PowerShell between single quotes
        if not NAME.fullmatch(f["name"]) or not re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) or int(f["size"]) <= 0:
            raise ValueError(f"not a file of the release: {f}")
    if template.count(MARK) != 1:
        raise ValueError(f"the template has {template.count(MARK)} lines {MARK!r}, not one")

    def entry(f: dict) -> str:
        return f"[pscustomobject]@{{ Name = '{f['name']}'; Size = [int64]{int(f['size'])}; Sha256 = '{f['sha256']}' }}"
    block = "\n".join([
        f"# written by vm/wsl_release.py for {repo} {tag}",
        f"$Release = 'https://github.com/{repo}/releases/download/{tag}'",
        f"$Image = {entry(image)}",
        "$Parts = @(",
        *(f"  {entry(p)}" for p in parts),
        ")",
    ])
    line = next(ln for ln in template.splitlines() if ln.startswith(MARK))
    return template.replace(line, block)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vm/wsl_release.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("image", type=Path)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--part-bytes", type=int, default=PART_BYTES)
    a = ap.parse_args(argv)
    out = a.out or a.image.parent / f"release-{a.image.name.removesuffix('.wsl')}"
    image, parts = split(a.image, out, a.part_bytes)
    script = render(TEMPLATE.read_text(encoding="utf-8"), tag=a.tag, repo=a.repo, image=image, parts=parts)
    (out / "install-stevin.ps1").write_text(script, encoding="utf-8")
    (out / "SHA256SUMS").write_text("".join(f"{f['sha256']}  {f['name']}\n" for f in [image, *parts]))
    print(f"{out}: {len(parts)} parts of {image['name']} ({image['size']} bytes, sha256 {image['sha256'][:12]}…), "
          f"install-stevin.ps1 for {a.repo} {a.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
