#!/usr/bin/env python3
"""Lean's outlines of the glue tests' texts (kernel/outline.py), recorded so the fast suite needs no Lean.

  uv run python tests/fixtures/glue/make_outlines.py [--kernel http://127.0.0.1:8600]

Run again whenever a mutation is added to tests/test_glue_mutations.py or a fixture here changes; the tests say which
text has no outline. Writes tests/fixtures/glue/outlines.json: {sha of the text: the outline}."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))


def texts() -> list[str]:
    import test_glue_mutations as M
    out = [M.C2, M.S4, M.BASE]
    for name in M.MUTATIONS:
        out.append(M.accepted(M.MUTATIONS[name][0](M.BASE)))
    return list(dict.fromkeys(out))


async def main(url: str) -> None:
    from agents.kernel_client import KernelClient
    from agents.leanfile import sha
    from kernel import outline
    ts = texts()
    c = await KernelClient(url).compile(outline.program(ts), [], timeout_s=600)
    got = outline.parse(c.get("messages") or [])
    out = {sha(t): got[i] for i, t in enumerate(ts) if i in got}
    (HERE / "outlines.json").write_text(json.dumps(out, indent=0, sort_keys=True) + "\n")
    print(f"{len(out)} outlines of {len(ts)} texts")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kernel", default="http://127.0.0.1:8600")
    asyncio.run(main(ap.parse_args().kernel))
