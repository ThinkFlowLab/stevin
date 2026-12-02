"""A driver's account of its model calls: calls, tokens, cost and seconds, per agent (R-21: response times are
measured). No money or time limit lives here (R-50, R-108): the daily limit and the hold are the metering proxy's. What
stays is shape: the prover's turns per claim and the tokens of its compile turns (config/budgets.toml [session]). Pure;
the LLM client charges it after every reply."""

from __future__ import annotations

import statistics
import time
from contextvars import ContextVar
from dataclasses import dataclass, field

# Whose money a charge is, beside the driver's totals: a job's `Counting` sets this around each of its calls,
# so that every dollar charged inside the call reaches the job's `told`, a stopped call's estimate and a slow reply's
# cut-off included, not only a reply that came back (agents/told.py).
CHARGE_TO: ContextVar = ContextVar("charge_to", default=None)


class tally:
    """What the ledger is charged inside a block, beside whoever else counts it (the job's `told`): `with tally() as t:`,
    then `t.cost`. A tool loop's every turn is counted this way, not only its last reply's."""

    def __init__(self):
        self.cost, self._token = 0.0, None

    def __enter__(self):
        outer = CHARGE_TO.get()

        def hook(cost, tokens=None, seconds=None):
            self.cost += cost
            if outer is not None:
                outer(cost, tokens, seconds)
        self._token = CHARGE_TO.set(hook)
        return self

    def __exit__(self, *exc):
        CHARGE_TO.reset(self._token)
        return False


def cache_tokens(usage: dict | None) -> tuple[int, int]:
    """(read, written) prompt-cache tokens of one reply: OpenRouter's `prompt_tokens_details.cached_tokens` and
    `cache_write_tokens` (either at the top or in the details), DeepSeek's own `prompt_cache_hit_tokens` for a read."""
    u = usage or {}
    d = u.get("prompt_tokens_details") or {}
    def n(*vals):
        for v in vals:
            try:
                if v is not None:
                    return int(v or 0)
            except (TypeError, ValueError):
                pass
        return 0
    return (n(d.get("cached_tokens"), u.get("prompt_cache_hit_tokens")),
            n(d.get("cache_write_tokens"), u.get("cache_write_tokens"), d.get("cache_creation_input_tokens")))


class Budget(Exception):
    """A proof search reached its turns per claim (a limit of shape, not of money). Never retried."""


@dataclass
class Ledger:
    max_turns_per_claim: int = 40
    started: float = field(default_factory=time.monotonic)
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_reasoning: int = 0
    tokens_cached: int = 0                  # input tokens read from a provider's prompt cache (part of tokens_in)
    tokens_cache_write: int = 0             # input tokens written to it
    calls: int = 0
    errors: int = 0
    turns: dict[str, int] = field(default_factory=dict)
    by_tag: dict[str, dict] = field(default_factory=dict)     # per agent (the call's tag): calls, tokens, cost
    latency: dict[str, list[float]] = field(default_factory=dict)   # seconds per call, per tag (R-21: response times are measured)
    # per model and provider: calls, and those that failed there (no reply, a slow or empty one, a reply that only thought)
    by_provider: dict[str, dict[str, dict]] = field(default_factory=dict)

    @classmethod
    def from_config(cls, session: dict) -> "Ledger":
        return cls(max_turns_per_claim=int(session.get("max_turns_per_claim", 40)))

    @property
    def elapsed_minutes(self) -> float:
        return (time.monotonic() - self.started) / 60

    def allow_turn(self, claim_id: str) -> None:
        """Count a search turn for a claim; raise Budget at the per-claim cap."""
        n = self.turns.get(claim_id, 0) + 1
        if n > self.max_turns_per_claim:
            raise Budget(f"{self.max_turns_per_claim} turns for claim {claim_id}")
        self.turns[claim_id] = n

    def _tag(self, tag: str) -> dict:
        return self.by_tag.setdefault(tag or "untagged", {"calls": 0, "errors": 0, "tokens_in": 0, "tokens_out": 0,
                                                          "tokens_reasoning": 0, "tokens_cached": 0, "tokens_cache_write": 0,
                                                          "cost_usd": 0.0})

    def _timed(self, tag: str, seconds: float | None) -> None:
        if seconds is not None:
            self.latency.setdefault(tag or "untagged", []).append(round(float(seconds), 3))

    def _served(self, model: str | None, provider: str | None, bad: bool = False, call: bool = True) -> None:
        if not model:
            return
        p = self.by_provider.setdefault(model, {}).setdefault(provider or "not named", {"calls": 0, "errors": 0})
        p["calls"] += int(call)
        p["errors"] += int(bad)

    def provider_failed(self, model: str | None, provider: str | None) -> None:
        """A call already counted turned out to have failed at its provider: a reply with nothing in it, or all thought."""
        self._served(model, provider, bad=True, call=False)

    def charge(self, usage: dict | None, tag: str = "", seconds: float | None = None, *, model: str | None = None,
               provider: str | None = None, bad: bool = False) -> float:
        """Record one reply's usage (OpenRouter shape) and how long it took, under the call's tag and, when `model` is
        given, under the provider that served it (`bad`: a reply that was cut for what the provider did);
        returns the cost of this call."""
        self.calls += 1
        self._served(model, provider, bad)
        t = self._tag(tag)
        t["calls"] += 1
        self._timed(tag, seconds)
        if not usage:
            return 0.0
        tin = int(usage.get("prompt_tokens", 0) or 0)
        tout = int(usage.get("completion_tokens", 0) or 0)
        treas = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0)
        cost = float(usage.get("cost", 0.0) or 0.0)
        # what the provider's prompt cache read and wrote: reads are part of tin
        tcached, twrite = cache_tokens(usage)
        self.tokens_in += tin; self.tokens_out += tout; self.tokens_reasoning += treas; self.cost_usd += cost
        self.tokens_cached += tcached; self.tokens_cache_write += twrite
        t["tokens_in"] += tin; t["tokens_out"] += tout; t["tokens_reasoning"] += treas; t["cost_usd"] = round(t["cost_usd"] + cost, 6)
        t["tokens_cached"] = t.get("tokens_cached", 0) + tcached; t["tokens_cache_write"] = t.get("tokens_cache_write", 0) + twrite
        hook = CHARGE_TO.get()
        if hook is not None and (cost or tin or tout):
            # the job's told keeps the tokens too: a stage's token profile
            hook(cost, {"in": tin, "cached": tcached, "cacheWrite": twrite, "out": tout, "reasoning": treas}, seconds)
        return cost

    def failed(self, tag: str = "", seconds: float | None = None, *, model: str | None = None, provider: str | None = None) -> None:
        """A call that came back without a reply (HTTP error, timeout, unparseable). It cost no tokens
        but it cost the mathematician the wait, so it counts and its seconds are kept."""
        self.calls += 1
        self._served(model, provider, bad=True)
        self.errors += 1
        t = self._tag(tag)
        t["calls"] += 1
        t["errors"] += 1
        self._timed(tag, seconds)

    def seconds(self, tag: str | None = None) -> dict:
        """Response times in seconds: n, median, p90, max, total. All tags together when tag is None."""
        xs = sorted(self.latency.get(tag, []) if tag is not None else [s for v in self.latency.values() for s in v])
        if not xs:
            return {"n": 0, "median": None, "p90": None, "max": None, "total": 0.0}
        return {"n": len(xs), "median": round(statistics.median(xs), 2), "p90": round(xs[min(len(xs) - 1, int(0.9 * len(xs)))], 2),
                "max": round(xs[-1], 2), "total": round(sum(xs), 2)}

    def summary(self) -> dict:
        return {"calls": self.calls, "errors": self.errors, "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
                "tokens_reasoning": self.tokens_reasoning, "tokens_cached": self.tokens_cached,
                "tokens_cache_write": self.tokens_cache_write, "cost_usd": round(self.cost_usd, 4),
                "minutes": round(self.elapsed_minutes, 2), "seconds": self.seconds(), "turns": dict(self.turns),
                "by_tag": {k: {**v, "seconds": self.seconds(k)} for k, v in self.by_tag.items()},
                "latency": {k: list(v) for k, v in self.latency.items()},
                "by_provider": {m: {p: dict(v) for p, v in ps.items()} for m, ps in self.by_provider.items()}}
