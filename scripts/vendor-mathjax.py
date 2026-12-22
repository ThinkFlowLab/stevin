#!/usr/bin/env python3
"""Vendor MathJax's SVG output into client/vendor/mathjax/ (the typeset objects of the sheet: client/typeset.js).

MathJax lays a formula out as SVG paths, so that the record holds its outline and no renderer needs a font
(doc/spec/2-page/typed-text-and-keys.md, R-99). Two packages of the npm registry, each checked against its sha1:
`mathjax` (the combined `tex-svg.js`, Apache-2.0) and `@mathjax/mathjax-newcm-font` (the dynamic parts of its default
font, glyphs from the New Computer Modern fonts, GUST Font License). Of the font's dynamic files only those that
mathematics in Latin script needs are kept (`DYNAMIC`); a character of another file is drawn as a box (client/typeset.js).
Writes client/vendor/mathjax/: tex-svg.js, LICENSE, FONTS-LICENSE, newcm/svg/dynamic/*.js.

    scripts/vendor-mathjax.py [--dry-run]
"""

import argparse
import hashlib
import io
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "client" / "vendor" / "mathjax"
VERSION = "4.1.3"
PACKAGES = {
    "mathjax": (f"https://registry.npmjs.org/mathjax/-/mathjax-{VERSION}.tgz", "00975837f93b879aad55ca8afa1c9f902451df56"),
    "font": (f"https://registry.npmjs.org/@mathjax/mathjax-newcm-font/-/mathjax-newcm-font-{VERSION}.tgz",
             "cb107f923c22962f627d90fab2b01c532fd2d8db"),
}
# the font's dynamic ranges that mathematics written in Latin script reaches: blackboard, calligraphic, script and
# fraktur letters, sans-serif and monospace alphabets, arrows, symbols and shapes, accents, accented Latin letters
DYNAMIC = ("accents", "arrows", "calligraphic", "double-struck", "fraktur", "latin", "marrows", "math", "monospace",
           "mshapes", "sans-serif", "script", "shapes", "symbols", "variants")
FONTS_LICENSE = """The glyphs of client/vendor/mathjax/ (in tex-svg.js and newcm/svg/dynamic/) are MathJax's
MathJax-NewCM font, made by MathJax's font tools from the New Computer Modern fonts by Antonis Tsolomitis, which are
distributed under the GUST Font License, version 1.0 (below). MathJax's own code is under the Apache License 2.0
(LICENSE beside this file).

"""


def fetch(url: str, sha1: str) -> tarfile.TarFile:
    with urllib.request.urlopen(url, timeout=60) as r:       # noqa: S310 (the registry's https URL, checked by its sha1)
        data = r.read()
    got = hashlib.sha1(data).hexdigest()       # noqa: S324 (the registry publishes sha1 for every package)
    if got != sha1:
        raise SystemExit(f"{url}: sha1 {got}, expected {sha1}")
    return tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")


def member(tar: tarfile.TarFile, name: str) -> bytes:
    f = tar.extractfile(f"package/{name}")
    if f is None:
        raise SystemExit(f"{name} is not in the package")
    return f.read()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="fetch and check, write nothing")
    args = ap.parse_args()
    mj = fetch(*PACKAGES["mathjax"])
    font = fetch(*PACKAGES["font"])
    gfl = urllib.request.urlopen("https://tug.org/fonts/licenses/GUST-FONT-LICENSE.txt", timeout=60).read().decode()   # noqa: S310
    files = {"tex-svg.js": member(mj, "tex-svg.js"), "LICENSE": member(mj, "LICENSE"),
             "FONTS-LICENSE": (FONTS_LICENSE + gfl).encode()}
    for name in DYNAMIC:
        files[f"newcm/svg/dynamic/{name}.js"] = member(font, f"svg/dynamic/{name}.js")
    total = sum(len(b) for b in files.values())
    print(f"MathJax {VERSION}: {len(files)} files, {total / 1e6:.2f} MB")
    if args.dry_run:
        return 0
    if OUT.exists():
        shutil.rmtree(OUT)
    for name, data in files.items():
        (OUT / name).parent.mkdir(parents=True, exist_ok=True)
        (OUT / name).write_bytes(data)
    print(f"written {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
