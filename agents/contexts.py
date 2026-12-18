"""One proof-search rule for a row and for a hidden step (R-93, R-179; doc/spec/4-proof/proof-search.md): at most
CONTEXTS fresh contexts of CONTEXT_TURNS turns each. A context ends on a proof, a decline, five turns without a proof
or eight without progress, or its turns; the next one opens only after a failure, and only when the caller can give
it something from that failure (a sheet written from it, or its last file). What follows the last failure stays the
caller's: a row is planned, a step split or planned further.

Measured in spike 2: at equal turns fresh contexts of about ten turns close more than one long context, and a fourth
attempt still adds a little where a fifth hardly does. `[formal] contexts` and `[formal] context_turns` set them."""

from __future__ import annotations

from typing import Awaitable, Callable

CONTEXTS = 4
CONTEXT_TURNS = 10


def of(budgets: dict | None) -> tuple[int, int]:
    """(contexts, turns per context) from config/budgets.toml `[formal]`, else the defaults."""
    f = (budgets or {}).get("formal", {}) or {}
    return max(1, int(f.get("contexts", CONTEXTS))), max(1, int(f.get("context_turns", CONTEXT_TURNS)))


async def over(n: int, run: Callable[[int], Awaitable[dict | None]], done: Callable[[dict | None], bool],
               next_: Callable[[int, dict | None], Awaitable[bool]]) -> dict | None:
    """Runs context 0, then while it is not `done` and fewer than `n` have run, asks `next_(k, got)` to prepare context
    k + 1 from context k's failure (False: there is none) and runs it. Returns what the last context returned."""
    got = None
    for k in range(n):
        got = await run(k)
        if done(got) or k == n - 1 or not await next_(k, got):
            return got
    return got
