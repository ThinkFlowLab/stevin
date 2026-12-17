#!/usr/bin/env python3
"""The device nodes of the base image, added to the distribution's tar (vm/build-wsl.sh, step 5): the build runs in a
user namespace, which cannot make them, so they are copied over from the base image's own tar as entries.

    python3 -I vm/device_nodes.py <base .tar.gz> <the distribution's .tar>

Standard library only."""

from __future__ import annotations

import sys
import tarfile


def add_device_nodes(base: str, out: str) -> list[str]:
    """Every character and block device of `base` appended to `out`; their names."""
    with tarfile.open(base, "r:gz") as src, tarfile.open(out, "a") as dst:
        nodes = [m for m in src if m.ischr() or m.isblk()]
        for m in nodes:
            dst.addfile(m)
    return [m.name for m in nodes]


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(f"   device nodes: {', '.join(add_device_nodes(sys.argv[1], sys.argv[2]))}")
