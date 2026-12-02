"""Every proof file on record put through the glue again: no assembly comes out worse than the baseline count. Reads
this account's pages and the nightly copies in place; skipped where there are none. Marked slow: it runs on the worker
in `scripts/check.sh all --here`."""

from __future__ import annotations

import pytest

from agents import assemble, glue_corpus

pytestmark = pytest.mark.slow

# what today's glue makes wrong when every recorded assembly is done again: parts recorded before `restore_page` carry
# the page's definitions without their markers
BASELINE = {"a definition not as signed": 2}


def test_no_recorded_assembly_comes_out_worse_than_measured():
    paths = glue_corpus.pages()
    if not paths:
        pytest.skip("no records on this machine")
    found: dict[str, list[str]] = {}
    for c in glue_corpus.corpus(paths):
        if c.kind != "assembly":
            continue
        try:
            again = assemble.assemble(c.parts, c.last)
        except ValueError as e:
            found.setdefault(f"refused: {e}", []).append(f"{c.page} seq {c.seq}")
            continue
        for p in glue_corpus.structure(again, c.theorem, statement=c.statement, parts=c.parts):
            key = "a definition not as signed" if p.startswith("the definition of") else p
            found.setdefault(key, []).append(f"{c.page} seq {c.seq}")
    worse = {k: v for k, v in found.items() if len(v) > BASELINE.get(k, 0)}
    assert not worse, worse
