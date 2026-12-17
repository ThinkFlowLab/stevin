#!/usr/bin/env python3
"""A restricted zone's file (/root/zone.toml, doc: hosted/README.md) and the answers its scripts read, run as root with
`python3 -I`, standard library only:

    zone.py vars <zone file>            the file's [zone] as shell assignments Z_NAME=…, checked (hosted/provision-zone.sh)
    zone.py web-proxy <zone file>       its web proxy (the zone-test-*.sh scripts)
    zone.py host <url>                  a URL's host name
    zone.py has-model <model>           the ids of GET /models on stdin, printed; exit 1 when <model> is not among them
    zone.py wheel-url                   from PyPI's JSON for a package on stdin, a manylinux x86-64 wheel's URL
"""

from __future__ import annotations

import json
import shlex
import sys
import tomllib
from urllib.parse import urlsplit

NEED = ("name", "host", "model_url", "model", "model_key_file", "web_proxy", "github_token_file")
VARS = ("name", "host", "tls", "tls_cert", "tls_key", "model_url", "model", "model_key_file", "web_proxy",
        "github_token_file", "leansearch_index_url", "leansearch_index_sha256")


def zone_vars(z: dict, where: str) -> list[str]:
    """The shell assignments, or SystemExit with what is wrong."""
    missing = [k for k in NEED if not z.get(k)]
    if missing:
        raise SystemExit(f"{where}: [zone] lacks {', '.join(missing)}")
    if z.get("tls", "internal") not in ("internal", "files"):
        raise SystemExit('[zone] tls must be "internal" or "files"')
    return [f"Z_{k.upper()}={shlex.quote(str(z.get(k, 'internal' if k == 'tls' else '')))}" for k in VARS]


def model_ids(answer: dict) -> list[str]:
    return [m["id"] for m in answer["data"]]


def wheel_url(answer: dict) -> str:
    urls = answer["urls"]
    return next((u["url"] for u in urls if u["filename"].endswith("manylinux_2_28_x86_64.whl")), urls[0]["url"])


def zone_of(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f).get("zone") or {}


def main(argv: list[str]) -> int:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "vars" and len(args) == 1:
        print("\n".join(zone_vars(zone_of(args[0]), args[0])))
    elif cmd == "web-proxy" and len(args) == 1:
        print(zone_of(args[0])["web_proxy"])
    elif cmd == "host" and len(args) == 1:
        print(urlsplit(args[0]).hostname or "")
    elif cmd == "has-model" and len(args) == 1:
        ids = model_ids(json.load(sys.stdin))
        print("models:", ", ".join(ids))
        if args[0] not in ids:
            print(f"{args[0]} is not among them", file=sys.stderr)
            return 1
    elif cmd == "wheel-url" and not args:
        print(wheel_url(json.load(sys.stdin)))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
