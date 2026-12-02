#!/usr/bin/env python3
"""Vendor Lean's input-method table into client/vendor/ (the text tool's Lean input: client/leaninput.js).

The table is `abbreviations.json` of vscode-lean4 (Apache-2.0), the one Lean's editors use: `\\forall` gives ∀, `\\N` gives
ℕ. The installed extension carries it inlined in its bundle as `JSON.parse('…')`, so it is taken from there, with no
network: the JS string literal is decoded, then the JSON. Writes client/vendor/lean-abbreviations.json and its licence.

    scripts/vendor-lean-abbrevs.py [--extension DIR] [--dry-run]
"""

import argparse
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "client" / "vendor" / "lean-abbreviations.json"
LICENCE = ROOT / "client" / "vendor" / "lean-abbreviations.LICENSE"
DEFAULT_GLOB = "/mnt/c/Users/*/.vscode/extensions/leanprover.lean4-*"
# spot checks against the table as Lean's editors behave
KNOWN = {"forall": "∀", "N": "ℕ", "R": "ℝ", "in": "∈", "le": "≤", "ne": "≠", "to": "→", "and": "∧", "sub": "⊆",
         "a": "α", "_1": "₁", "^-1": "⁻¹", "<": "⟨", "Z": "ℤ", "int": "ℤ", "integral": "∫", "exists": "∃"}

_ESC = re.compile(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)", re.S)
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


def js_string(lit: str) -> str:
    """The value of the body of a JS single-quoted string literal."""
    def one(m):
        e = m.group(1)
        if e.startswith("u{"):
            return chr(int(e[2:-1], 16))
        if e[0] == "u" and len(e) == 5:
            return chr(int(e[1:], 16))
        if e[0] == "x" and len(e) == 3:
            return chr(int(e[1:], 16))
        return _SIMPLE.get(e, e)
    s = _ESC.sub(one, lit)
    # the bundle writes characters outside the BMP as surrogate pairs \ud835\udd39; join them
    return s.encode("utf-16", "surrogatepass").decode("utf-16")


def extract(bundle: str) -> dict:
    i = bundle.find('"forall":"∀"')
    if i < 0:
        i = bundle.find('"forall":"\\u2200"')
    j = bundle.rfind("JSON.parse('", 0, i)
    if i < 0 or j < 0:
        raise SystemExit("no abbreviation table found in the bundle")
    k = m = j + len("JSON.parse('")
    while bundle[m] != "'":
        m += 2 if bundle[m] == "\\" else 1
    return json.loads(js_string(bundle[k:m]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extension", help=f"the extension's directory (default: the newest of {DEFAULT_GLOB})")
    ap.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    a = ap.parse_args()
    ext = Path(a.extension) if a.extension else (sorted(Path(p) for p in glob.glob(DEFAULT_GLOB)) or [None])[-1]
    if not ext or not (ext / "dist" / "extension.js").exists():
        print("no vscode-lean4 extension found; pass --extension", file=sys.stderr)
        return 1
    table = extract((ext / "dist" / "extension.js").read_text(encoding="utf-8"))
    wrong = {k: (table.get(k), v) for k, v in KNOWN.items() if table.get(k) != v}
    if wrong:
        print(f"spot checks failed: {wrong}", file=sys.stderr)
        return 1
    version = json.loads((ext / "package.json").read_text(encoding="utf-8")).get("version", "?")
    print(f"{len(table)} abbreviations from vscode-lean4 {version} ({ext}); {sum('$CURSOR' in v for v in table.values())} place the caret")
    if a.dry_run:
        return 0
    OUT.write_text(json.dumps(table, ensure_ascii=False, sort_keys=True, indent=0) + "\n", encoding="utf-8")
    LICENCE.write_text(f"client/vendor/lean-abbreviations.json is abbreviations.json of vscode-lean4 {version}\n"
                       "(https://github.com/leanprover/vscode-lean4), extracted by scripts/vendor-lean-abbrevs.py from the\n"
                       "installed extension's bundle, unchanged. Its licence follows.\n\n"
                       + (ext / "LICENSE.txt").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} and {LICENCE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
