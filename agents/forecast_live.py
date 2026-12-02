"""The Prove forecast on a page (doc/spec/4-proof/forecast.md): computed by the driver from the page's record,
its models, the catalogue's prices and the proxy's limits, and written as a `forecast` event onto the plan's answer. At
the plan (the Ideas answer), at the Prove (the steps stated and the plan compiled), after every first round, as the tree
changes (at most every few seconds), and at the job's end with where it ended. Always in the background: nothing waits
for a forecast (invariant 8), and a forecast that fails says so in the log and nowhere else."""

from __future__ import annotations

import asyncio
import time

from agents import forecast as F
from agents import forecast_rates as R
from agents.bus import new_id

EVERY_S = 5.0                   # a running tree's forecast, at most this often


def _models(ctx: dict) -> tuple[dict, frozenset, bool, object]:
    llm_for = ctx["llm_for"]
    roles = {"model": llm_for("planner"), "prover": llm_for("prover"), "critic": llm_for("verifier")}
    models = {k: getattr(v, "model", None) for k, v in roles.items()}
    models = {k: v for k, v in models.items() if isinstance(v, str)}
    controlled = frozenset(m for k, m in models.items() if getattr(roles[k], "controlled", False) is True)
    cheap = bool(models.get("prover") and models.get("prover") != models.get("model"))
    return models, controlled, cheap, roles["model"]


async def _prices(llm, models: dict) -> dict:
    from agents import llm as L
    try:
        if hasattr(llm, "caps"):
            await llm.caps()
    except Exception:  # noqa: BLE001
        pass
    return {m: dict(L._LIMITS[m]) for m in set(models.values()) if m in getattr(L, "_LIMITS", {})}


def steps_of(record: dict, reply_id: str, *, stage: str) -> list[F.Step]:
    """The plan's steps as the forecast sees them: before the Prove every step pending; once its tree exists, each step
    by its node (facts first), a split's children by theirs, and a step with no node (adopted, or unused) done."""
    answer = next((a for a in record.get("answers") or [] if a.get("id") == reply_id), None) or \
        next((r for r in (record.get("replies") or {}).values() if isinstance(r, dict) and r.get("id") == reply_id), None) or {}
    items = [s.get("item") for s in answer.get("steps") or [] if s.get("item")]
    tree = record.get("tree") or {}
    nodes = [n for n in tree.get("nodes") or [] if n.get("state") not in ("superseded", "unused") and n.get("followed") is not False]
    if stage == "plan" or tree.get("replyId") not in (None, reply_id) or not nodes:
        return [F.Step(i) for i in items]
    by_parent: dict[str, list[dict]] = {}
    for n in nodes:
        if n.get("parentNode"):
            by_parent.setdefault(n["parentNode"], []).append(n)

    def step(n: dict) -> F.Step:
        kids = [step(k) for k in by_parent.get(n.get("node"), [])]
        return F.step_of_node(n, kids)
    level1 = {n.get("item"): n for n in nodes if n.get("level") == 1 and n.get("item")}
    out = []
    for i in items:
        n = level1.get(i)
        out.append(step(n) if n else F.Step(i, state="done"))
    # the row's own stopped search, planned into level 1 (no item): its nodes too
    out += [step(n) for n in nodes if n.get("level") == 1 and not n.get("item")]
    return out


def _calibrated(ctx: dict) -> bool:
    """Whether the backtest found the forecast reliable (agents/forecast_refresh.py: this installation's own Proves, or
    with too few of them every account's in the seed)."""
    from agents import forecast_refresh
    return bool(forecast_refresh.calibration().get("passes"))


async def compute(ctx: dict, claim_id: str, reply_id: str, stage: str, *, told=None, rates: dict | None = None) -> dict | None:
    """One forecast as the event it is written as, or None when the row or its plan is gone."""
    bus = ctx["bus"]
    state = await bus.state()
    cur = next((c for c in state["claims"] if c["id"] == claim_id), None)
    if not cur:
        return None
    rec = cur.get("record") or {}
    steps = steps_of(rec, reply_id, stage=stage)
    if not steps and stage == "plan":
        return None
    models, controlled, cheap, planner = _models(ctx)
    prices = await _prices(planner, models)
    rep = None
    try:
        rep = await planner.hold_report() if hasattr(planner, "hold_report") else None
    except Exception:  # noqa: BLE001
        rep = None
    quota = (ctx.get("budgets") or {}).get("forecast", {}).get("quota") or {}
    lim = F.limits(rep, quota=quota)
    if rates is None:
        # the driver only reads files; a stale file starts the refresh as its own process
        from agents import forecast_refresh
        await forecast_refresh.start_if_stale(ctx.get("log", print))
        rates = R.load()
    nodes_spent = sum(float(n.get("cost") or (n.get("told") or {}).get("cost") or 0) for n in (rec.get("tree") or {}).get("nodes") or []
                      if n.get("state") != "superseded")
    fixed_spent = None if stage == "plan" or told is None else max(0.0, float(told.cost) - nodes_spent)
    slots = int(((ctx.get("budgets") or {}).get("formal") or {}).get("max_concurrent", 8))
    fcfg = (ctx.get("budgets") or {}).get("forecast", {})
    out = await asyncio.to_thread(F.forecast, steps, rates, models=models, prices=prices, lim=lim, cheap=cheap,
                                  fixed_spent=fixed_spent, controlled=controlled, slots=slots, calibrated=_calibrated(ctx),
                                  min_steps=int(fcfg.get("min_steps", F.MIN_STEPS)))
    costly = F.costly_steps([n for n in (rec.get("tree") or {}).get("nodes") or []
                             if n.get("followed") is not False]) if stage != "plan" else {}
    return {"type": "forecast", "id": new_id("fc"), "claimId": claim_id, "replyId": reply_id, "author": "driver", "stage": stage,
            "statementId": cur.get("statementId"), **out, "costly": costly,
            "prices": {m: {k: p.get(k) for k in ("in_price", "out_price", "cache_read", "cache_write")} for m, p in prices.items()},
            "spent": round(float(told.cost), 4) if told is not None else None}


async def emit(ctx: dict, claim_id: str, reply_id: str | None, stage: str, *, told=None) -> dict | None:
    """Compute and write one forecast; its failure is a log line only."""
    if not reply_id:
        return None
    try:
        ev = await compute(ctx, claim_id, reply_id, stage, told=told)
        if ev is None:
            return None
        await ctx["bus"].append(ev)
        ctx["log"](f"forecast {stage} on {claim_id}: {ev['line']}"[:300])
        return ev
    except Exception as e:  # noqa: BLE001
        ctx["log"](f"forecast {stage} on {claim_id} not computed: {type(e).__name__}: {e}"[:300])
        return None


class Watch:
    """A running tree's forecast: written when every first round is done (stage `first`), and again when a step closes,
    fails a round or splits, at most every EVERY_S seconds, the last change never lost."""

    def __init__(self, ctx: dict, claim_id: str, reply_id: str | None, told=None):
        self.ctx, self.claim_id, self.reply_id, self.told = ctx, claim_id, reply_id, told
        self.last, self.pending, self.first_sent = 0.0, None, False

    def changed(self, t, node: dict) -> None:
        if not self.reply_id:
            return
        stage = "running"
        if not self.first_sent and not getattr(t, "firsts", None) and getattr(t, "second", None):
            stage, self.first_sent = "first", True
        if self.pending is not None and not self.pending.done():
            return
        wait = 0.0 if stage == "first" else max(0.0, EVERY_S - (time.monotonic() - self.last))

        async def later():
            await asyncio.sleep(wait)
            self.last = time.monotonic()
            await emit(self.ctx, self.claim_id, self.reply_id, stage, told=self.told)
        try:
            self.pending = asyncio.get_running_loop().create_task(later())
        except RuntimeError:
            pass


def ended_band(ev: dict | None, cost: float) -> str:
    """Where the job actually ended, against the limits the job's first forecast read."""
    lim = (ev or {}).get("limits") or {}
    bands = [(k, float(lim[k])) for k in ("hold", "part", "day") if lim.get(k) is not None]
    return F.band_name(cost, bands)


async def end(ctx: dict, claim_id: str, reply_id: str | None, told, *, status: str, first: dict | None) -> None:
    """The job's end: the last forecast, with where it ended set against it (the backtest adds the automatic Ideas call
    it was charged with, `forJob`, when that has run)."""
    if not reply_id:
        return
    try:
        ev = await compute(ctx, claim_id, reply_id, "end", told=told)
        if ev is None:
            return
        cost = float(told.cost)
        ev["ended"] = {"band": ended_band(first, cost), "cost": round(cost, 4), "status": str(status)[:120],
                       "proved": str(status).startswith("proved")}
        await ctx["bus"].append(ev)
        ctx["log"](f"forecast end on {claim_id}: ended {ev['ended']['band']} at ${cost:.2f} ({status})"[:300])
    except Exception as e:  # noqa: BLE001
        ctx["log"](f"forecast end on {claim_id} not written: {type(e).__name__}: {e}"[:300])
