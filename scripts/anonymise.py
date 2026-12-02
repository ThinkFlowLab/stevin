#!/usr/bin/env python3
"""Recorded material made anonymous: accounts, people, hosts and home paths replaced by neutral names, by a mapping
kept outside this tree, so that a fixture can still be traced to the page it came from by whoever holds the mapping.

    scripts/anonymise.py apply --map FILE [PATH ...]       rewrite each text file the mapping changes, in place
    scripts/anonymise.py check --denylist FILE [PATH ...]  exit 1 on any line a pattern of the denylist matches

PATH defaults to tests/fixtures/ and config/forecast-seed.json; a directory is read whole. Compressed files are read
and written as they are kept: `.gz` re-packed with no time and no name, so the same text gives the same bytes on every
run; `.xz` with the default preset. A binary file (a PDF, an image, a Word file) is checked, never rewritten.

The mapping is TOML:

    [[replace]]
    from = "Ada Lovelace"
    to = "author1"

Replacements are literal, longest first, and only at word boundaries: "kai" is not touched inside "kaiser". A second
`apply` changes nothing. Standard library only.
"""
from __future__ import annotations

import argparse
import gzip
import io
import lzma
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import records  # noqa: E402

DEFAULT = ("tests/fixtures", "config/forecast-seed.json")


def mapping(path: Path) -> list[tuple[str, str]]:
    """(from, to) pairs, the longest `from` first, so that a full name is replaced before its parts."""
    pairs = [(str(r["from"]), str(r["to"])) for r in tomllib.loads(path.read_text()).get("replace", [])]
    for a, b in pairs:
        if not a or b == a:
            raise ValueError(f"a replacement needs a `from` and a different `to`: {a!r} -> {b!r}")
    return sorted(pairs, key=lambda p: -len(p[0]))


def replace(text: str, pairs: list[tuple[str, str]]) -> str:
    """Every `from` at word boundaries replaced by its `to`, in one pass, so that no replacement is replaced again."""
    if not pairs:
        return text
    table = dict(pairs)
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(a) for a, _ in pairs) + r")(?![\w])")
    return pattern.sub(lambda m: table[m.group(0)], text)


def files(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in paths or DEFAULT:
        q = (ROOT / p) if not Path(p).is_absolute() else Path(p)
        if q.is_dir():
            out += sorted(f for f in q.rglob("*") if f.is_file())
        elif q.is_file():
            out.append(q)
    return out


def _pack(path: Path, text: str) -> bytes:
    data = text.encode()
    if path.suffix == ".gz":
        buf = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as g:
            g.write(data)
        return buf.getvalue()
    if path.suffix == ".xz":
        return lzma.compress(data)
    return data


def apply(pairs: list[tuple[str, str]], paths: list[str]) -> list[Path]:
    """Rewrite each text file the mapping changes; the files changed."""
    changed = []
    for f in files(paths):
        text = records._text(f)
        if text is None:
            continue
        new = replace(text, pairs)
        if new != text:
            f.write_bytes(_pack(f, new))
            changed.append(f)
    return changed


def check(patterns: list[re.Pattern], paths: list[str]) -> list[str]:
    """`path:line: pattern` for every line a pattern matches; a binary file is read as Latin-1, so that its metadata
    is searched too."""
    bad = []
    for f in files(paths):
        text = records._text(f)
        if text is None:
            text = f.read_bytes().decode("latin-1")
        for n, line in enumerate(text.splitlines(), 1):
            for pat in patterns:
                if pat.search(line):
                    bad.append(f"{f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}:{n}: {pat.pattern}")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply")
    a.add_argument("--map", type=Path, required=True)
    a.add_argument("paths", nargs="*")
    c = sub.add_parser("check")
    c.add_argument("--denylist", type=Path, required=True)
    c.add_argument("paths", nargs="*")
    args = ap.parse_args(argv)
    if args.cmd == "apply":
        changed = apply(mapping(args.map), args.paths)
        for f in changed:
            print(f"rewritten {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}")
        print(f"anonymise: {len(changed)} files rewritten")
        return 0
    bad = check(records.load_denylist(args.denylist), args.paths)
    for b in bad:
        print(b)
    print(f"anonymise: {'ok' if not bad else f'{len(bad)} lines'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
