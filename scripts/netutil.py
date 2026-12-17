#!/usr/bin/env python3
"""Two network questions the shell scripts ask:

    python3 scripts/netutil.py subnet <address> [<prefix length>]   the network an address is in (scripts/tablet.sh)
    python3 scripts/netutil.py free-port                            a TCP port free on 127.0.0.1 now (vm/test-distros.sh)

Standard library only."""

from __future__ import annotations

import ipaddress
import socket
import sys


def subnet(address: str, prefix: int = 24) -> str:
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(argv: list[str]) -> int:
    if argv[:1] == ["subnet"] and len(argv) in (2, 3):
        print(subnet(argv[1], int(argv[2]) if len(argv) == 3 and argv[2] else 24))
    elif argv == ["free-port"]:
        print(free_port())
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
