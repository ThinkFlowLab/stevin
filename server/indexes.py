"""The indexes on this machine that the agents read and that no service reports: the index of named
theorems (corpus/names.py) and the Mathlib index (kernel/mathlib_index.py), with the Mathlib constants dump it is built
from. Without them the agents go on, quieter: the Librarian finds no theorem by its name, and a Mathlib name cannot be
told from a missing one. Each problem says what it costs and the command that mends it; the status strip, `/api/status`
and `./stevinctl status` show them.

`python -m server.indexes` prints the problems, one per line, or "ok"."""

from __future__ import annotations

import sys


def problems(kernel_rev: str | None = None) -> list[dict]:
    """[{"index", "state", "text", "fix"}], empty when every index is there and current. `kernel_rev`: the Mathlib the
    kernel in use compiles against; an index of another revision names declarations the kernel may not have."""
    from corpus import names
    from kernel import mathlib_index
    out = []
    if not names.available():
        out.append({"index": "names", "state": "missing", "fix": "./stevinctl corpus names build",
                    "text": "no index of named theorems: the Librarian cannot find a theorem by its name"})
    if not mathlib_index.available():
        out.append({"index": "mathlib", "state": "missing", "fix": "./stevinctl retriever build",
                    "text": "no Mathlib index: Mathlib names go unchecked, and the Lemma retriever finds nothing"})
        return out
    meta = mathlib_index.status()
    rev = meta.get("rev") or ""
    if kernel_rev and rev and rev != kernel_rev:
        out.append({"index": "mathlib", "state": "stale", "fix": "./stevinctl retriever build",
                    "text": f"the Mathlib index is of Mathlib {rev[:7]}, the kernel's is {kernel_rev[:7]}"})
    elif not kernel_rev and mathlib_index.stale():
        out.append({"index": "mathlib", "state": "stale", "fix": "./stevinctl retriever build",
                    "text": f"the Mathlib index is of Mathlib {rev[:7]}, not of the checkout's"})
    if str(meta.get("complete") or "yes") != "yes":
        out.append({"index": "mathlib", "state": "incomplete", "fix": "search/vm/DEPLOY.md (stage 09-constants), copied to search/data/",
                    "text": "the Mathlib index lacks the names Lean generates (built without the constants dump)"})
    return out


def main() -> int:
    found = problems(sys.argv[1] if len(sys.argv) > 1 else None)
    for p in found:
        print(f"  {p['text']}: {p['fix']}")
    if not found:
        print("  named theorems and Mathlib: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
