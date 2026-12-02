"""Where a Prove will end in money and time (doc/spec/4-proof/forecast.md): before the hold, before the half day's end,
or beyond. Pure: given a plan's steps and what is known of each (facts first), the page's models, the
catalogue's prices, the rates the records give (agents/forecast_rates.py) and the limits as the proxy reads them, a Monte
Carlo of the remaining cost gives a P10, P50 and P90, the band the job most likely ends in, and its sign. Information
only: it never stops or delays anything (invariant 8) and carries no mark (invariant 1)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

DRAWS = 2000
MIN_STEPS = 20                  # finished steps on these models (own and the seed) below which there is no forecast
MAX_LEVEL = 3                   # agents/tree.MAX_LEVEL; not a setting
# the classes of a leaf, best first: "one better" moves a step one place to the left
ORDER = ("round1-closed", "round2-closed", "round2-open", "split")
FAILED_ROUND1 = ("round2-closed", "round2-open", "round1-open", "split", "false")
LIVE = ("stated", "attacking", "restating", "searching", "planning")
DONE = ("closed", "false", "dead", "superseded", "unused", "residue", "open", "stopped")


def role_of_tag(tag: str) -> str:
    """Which of the page's roles a ledger tag runs on (server/config.role_config): the prover, the Critic, or the rest."""
    t = tag.split("@", 1)[0]
    if t in ("prover", "coverage") or t.startswith("experimenter"):
        return "prover"
    if t.startswith("critic") or t.startswith("verifier"):
        return "critic"
    return "model"


@dataclass
class Limits:
    """What is left, read when the forecast is computed. `hold` is None when there is no hold; `part` is this half day's
    (the day's in daily mode), `day` today's with whatever a Continue could take; `minutes` to the part's end; `tokens` a
    model's quota where one is configured ({model: tokens left})."""
    hold: float | None = None
    part: float | None = None
    day: float | None = None
    minutes: float | None = None
    tokens: dict = field(default_factory=dict)
    weekly: bool = False

    def bands(self) -> list[tuple[str, float]]:
        """The money limits in the order a job crosses them; a limit equal to the one before adds no band."""
        out, last = [], None
        for name, v in (("hold", self.hold), ("part", self.part), ("day", self.day)):
            if v is None or (last is not None and v <= last + 1e-9):
                continue
            out.append((name, float(v)))
            last = v
        return out


def limits(report: dict | None, *, quota: dict | None = None, now_s: float | None = None) -> Limits:
    """The proxy's hold report (proxy/broker.hold_report, both its weekly and its daily shapes) as the forecast's limits."""
    import time
    r = report or {}
    hold = r.get("left_before_hold") if r.get("hold") else None
    w = r.get("weekly") or None
    if w:
        part = float(w.get("left") or 0.0)
        day = max(part, float(w.get("day_usd") or 0.0) + float(w.get("taken_usd") or 0.0) - float(w.get("spent_day") or 0.0))
        end = float(w.get("part_end") or 0.0)
        minutes = max(0.0, (end - (now_s if now_s is not None else time.time())) / 60) if end else None
    else:
        part = r.get("left_today")
        day = part
        minutes = None
    return Limits(hold=None if hold is None else float(hold), part=None if part is None else float(part),
                  day=None if day is None else float(day), minutes=minutes, tokens=dict(quota or {}), weekly=bool(w))


BAND_WORDS = {"hold": "before the hold", "part": "this half day", "day": "today"}
# what a user reads: no "hold", no "split"
LIMIT_WORDS = {"hold": "the automatic spending hold", "part": "this half day's budget", "day": "today's budget"}
BEYOND_WORDS = {"hold": "what is left before the automatic spending hold", "part": "this half day's budget", "day": "today's budget"}
FALLBACK_WORDS = {"priced as": "some costs as recorded on other models", "no price": "a model without a catalogue price",
                  "no round1-closed": "few records of some outcomes", "no round2-closed": "few records of some outcomes",
                  "no round2-open": "few records of some outcomes", "no round1-open": "few records of some outcomes",
                  "no split": "few records of some outcomes", "no false": "few records of some outcomes"}


def band_name(x: float, bands: list[tuple[str, float]]) -> str:
    for name, v in bands:
        if x <= v + 1e-9:
            return name
    return "beyond"


# ---------------------------------------------------------------- pricing a sample

def price_of(prices: dict, model: str | None) -> dict | None:
    """$ per token for a model, from the catalogue as agents/llm.LLM.caps keeps it ({in_price, out_price, cache_read,
    cache_write}); None when the catalogue has no price for it."""
    p = (prices or {}).get(model or "")
    if not p or p.get("in_price") is None or p.get("out_price") is None:
        return None
    return p


def token_cost(t: dict, p: dict) -> float:
    fresh = max(0, int(t.get("in") or 0) - int(t.get("cached") or 0))
    cr = p.get("cache_read") if p.get("cache_read") is not None else p["in_price"]
    cw = p.get("cache_write") if p.get("cache_write") is not None else p["in_price"]
    return fresh * p["in_price"] + int(t.get("cached") or 0) * cr + int(t.get("cacheWrite") or 0) * cw + int(t.get("out") or 0) * p["out_price"]


def host_factors(rates: dict, prices: dict) -> dict:
    """Paid ÷ catalogue per model, over every recorded tag that ran on one model with its tokens: the `[hosts]` lists send
    some models to dearer hosts (a prover at 1.7 times the catalogue, for one)."""
    paid, cat = {}, {}
    for P in (rates.get("pools") or {}).values():
        for xs in list(P.get("nodes", {}).values()) + [P.get("splitOwn") or []]:
            for s in xs:
                for t in (s.get("tags") or {}).values():
                    m, p = t.get("model"), price_of(prices, t.get("model"))
                    if m and p and (t.get("in") or t.get("out")):
                        paid[m] = paid.get(m, 0.0) + float(t.get("cost") or 0)
                        cat[m] = cat.get(m, 0.0) + token_cost(t, p)
    return {m: round(paid[m] / cat[m], 3) for m in paid if cat.get(m, 0) > 0 and paid[m] > 0}


@dataclass
class Pricing:
    """The page's models now, their prices and host factors, and which run on the author's own machines (no price)."""
    models: dict                                # {"model": …, "prover": …, "critic": …}
    prices: dict
    hosts: dict = field(default_factory=dict)
    controlled: frozenset = frozenset()
    fallback: set = field(default_factory=set)  # what had no record on these models: said on the line

    def sample(self, s: dict) -> tuple[float, float, dict]:
        """One recorded sample priced on the page's models now: ($, seconds, {model: tokens}). A tag that ran on the
        model its role runs on now keeps what it paid; one that ran on another is repriced from its tokens at the
        catalogue and the host factor; one without tokens keeps what it paid, and the line says so."""
        tags = s.get("tags")
        if not tags:
            m = self.models.get("model")
            if m in self.controlled:
                return 0.0, float(s.get("seconds") or 0), {}
            return float(s.get("cost") or 0), float(s.get("seconds") or 0), {}
        usd, toks = 0.0, {}
        for tag, t in tags.items():
            now = self.models.get(role_of_tag(tag)) or self.models.get("model")
            n = int(t.get("in") or 0) + int(t.get("out") or 0)
            if now:
                toks[now] = toks.get(now, 0) + n
            if now in self.controlled:
                continue
            if t.get("model") == now or not (t.get("in") or t.get("out")):
                if t.get("model") not in (None, now):
                    self.fallback.add("priced as paid")
                usd += float(t.get("cost") or 0)
                continue
            p = price_of(self.prices, now)
            if p is None:
                self.fallback.add(f"no price for {now}")
                usd += float(t.get("cost") or 0)
                continue
            usd += token_cost(t, p) * float(self.hosts.get(now, 1.0))
        return usd, float(s.get("seconds") or 0), toks


# ---------------------------------------------------------------- the pools

def finished(P: dict | None) -> int:
    """How many finished steps a pool holds: its leaves and its splits, censored steps not counted."""
    if not P:
        return 0
    return sum((P.get("leaf") or {}).values()) + len(P.get("b") or [])


def pool_for(rates: dict, models: dict, cheap: bool) -> tuple[dict, list[str]]:
    """The rates for these models: their own pair when it has records, else the pool of their kind (a cheaper prover or
    one model for both), else everything; what was pooled is said, in the words the page shows."""
    pools = rates.get("pools") or {}
    pair = f"{models.get('model')}|{models.get('prover') or models.get('model')}"
    kind = "cheap" if cheap else "same"
    said = []
    P = pools.get(pair)
    if finished(P) < MIN_STEPS:
        P = pools.get(kind)
        if finished(P) >= MIN_STEPS:
            said.append("estimated from other models' records")
    if finished(P) < MIN_STEPS:
        P = _pooled(pools)
        if finished(P) >= MIN_STEPS:
            said.append("estimated from other models' records")
    return P or {}, said


def _pooled(pools: dict) -> dict:
    from agents.forecast_rates import merge
    return merge([{"pools": {"all": P}, "fixed": {}} for k, P in pools.items() if k in ("cheap", "same")])["pools"].get("all") or {}


def _q(P: dict, level: int) -> float:
    if level >= MAX_LEVEL:
        return 0.0
    a, b = (P.get("q") or {}).get(str(level), [0, 0])
    if b < 3:                                   # too few at this level: all levels above the last together
        a = sum(x[0] for k, x in (P.get("q") or {}).items() if int(k) < MAX_LEVEL)
        b = sum(x[1] for k, x in (P.get("q") or {}).items() if int(k) < MAX_LEVEL)
    return (a + 0.5) / (b + 1.0) if b else 0.15


@dataclass
class Step:
    """A step of the plan, or a node of its tree, as the forecast sees it: `state` is what is known (`pending` before
    its first round, `failed1` after a failed first round, `split` with its children, `planning`, or done), `spent` what
    its own job has spent so far, `coverage` the lookup's call when there is one."""
    item: str
    level: int = 1
    state: str = "pending"
    spent: float = 0.0
    coverage: str | None = None
    children: list = field(default_factory=list)
    title: str = ""

    @property
    def done(self) -> bool:
        return self.state == "done"


def step_of_node(node: dict, kids: list["Step"] | None = None) -> Step:
    """A folded tree node (server/plans.tree_view) as a Step."""
    st = node.get("state")
    spent = float(node.get("cost") or (node.get("told") or {}).get("cost") or 0)
    cov = (node.get("coverage") or {}).get("call") if isinstance(node.get("coverage"), dict) else None
    title = node.get("title") or node.get("theorem") or ""
    item = node.get("item") or node.get("theorem") or node.get("node") or "?"
    lv = int(node.get("level") or 1)
    if kids:
        return Step(item, lv, "split", spent, cov, kids, title)
    if st in ("closed", "false", "dead", "superseded", "unused", "residue") or (st == "open" and not str(node.get("why") or "").startswith("stopped")):
        return Step(item, lv, "done", spent, cov, [], title)
    if st == "planning" or st == "planned":
        return Step(item, lv, "planning", spent, cov, [], title)
    if (node.get("round") or 1) >= 2 or node.get("sheet"):
        return Step(item, lv, "failed1", spent, cov, [], title)
    return Step(item, lv, "pending", spent, cov, [], title)


# ---------------------------------------------------------------- the Monte Carlo

@dataclass
class Model:
    P: dict
    pricing: Pricing
    cheap: bool
    rng: random.Random

    def _samples(self, cls: str) -> list[dict]:
        xs = (self.P.get("nodes") or {}).get(cls) or []
        if not xs and cls == "round2-open":
            xs = (self.P.get("nodes") or {}).get("round1-open") or []
        if not xs:
            xs = [s for k, v in (self.P.get("nodes") or {}).items() if k != "censored" for s in v]
            self.pricing.fallback.add(f"no {cls} on record")
        return xs

    def leaf_cost(self, cls: str, spent: float) -> tuple[float, float, dict]:
        xs = self._samples(cls)
        if not xs:
            return 0.0, 0.0, {}
        usd, sec, toks = self.pricing.sample(self.rng.choice(xs))
        return max(0.0, usd - spent), sec, toks

    def classes(self, level: int, given: str, coverage: str | None) -> list[tuple[str, float]]:
        """The class distribution of a step at `level`: split with q, else the leaf mix; after a failed first round only
        the classes that follow one; with a coverage call, its own rates where the records have them."""
        leaf = {k: v for k, v in (self.P.get("leaf") or {}).items() if k in ORDER + ("round1-open", "false")}
        if not self.cheap:                      # one model for both: no sheet, so no second round
            leaf = {("round1-open" if k == "round2-open" else k): v for k, v in leaf.items() if k != "round2-closed"}
        q = _q(self.P, level)
        cov = ((self.P.get("coverage") or {}).get(coverage) or {}) if coverage else {}
        if coverage and sum(cov.values()) >= 5:
            tot = sum(cov.values())
            qs = cov.get("split", 0) / tot if level < MAX_LEVEL else 0.0
            leaf = {k: v for k, v in cov.items() if k != "split"} or leaf
            q = qs
        if given == "failed1":
            leaf = {k: v for k, v in leaf.items() if k in FAILED_ROUND1}
            failed = sum(v for k, v in (self.P.get("leaf") or {}).items() if k in FAILED_ROUND1) + \
                sum(x[0] for x in (self.P.get("q") or {}).values())
            splits = sum(x[0] for x in (self.P.get("q") or {}).values())
            q = (splits / failed) if failed and level < MAX_LEVEL else 0.0
        tot = sum(leaf.values()) or 1.0
        out = [(k, (1 - q) * v / tot) for k, v in leaf.items()] + ([("split", q)] if q > 0 else [])
        return out or [("round1-closed", 1.0)]

    def draw_class(self, level: int, given: str, coverage: str | None) -> str:
        dist = self.classes(level, given, coverage)
        x, acc = self.rng.random(), 0.0
        for k, p in dist:
            acc += p
            if x <= acc:
                return k
        return dist[-1][0]

    def step(self, s: Step, force: str | None = None) -> tuple[float, float, dict, int]:
        """One draw of what a step still costs: ($, seconds, tokens, leaves to come)."""
        if s.done:
            return 0.0, 0.0, {}, 0
        if s.state == "split":
            usd = sec = 0.0
            toks: dict = {}
            leaves = 0
            for k in s.children:
                a, b, c, n = self.step(k)
                usd, sec, leaves = usd + a, sec + b, leaves + n
                for m, v in c.items():
                    toks[m] = toks.get(m, 0) + v
            return usd, sec, toks, leaves
        cls = force or ("split" if s.state == "planning" else self.draw_class(s.level, s.state, s.coverage))
        if cls == "split" and s.level < MAX_LEVEL:
            own = self.P.get("splitOwn") or []
            usd, sec, toks = self.pricing.sample(self.rng.choice(own)) if own else self.leaf_cost("round2-open", 0.0)
            usd = max(0.0, usd - s.spent)
            bs = [b for b in (self.P.get("b") or []) if b] or [5]
            leaves = 0
            for i in range(self.rng.choice(bs)):
                a, b, c, n = self.step(Step(f"{s.item}.{i + 1}", s.level + 1))
                usd, sec, leaves = usd + a, sec + b, leaves + n
                for m, v in c.items():
                    toks[m] = toks.get(m, 0) + v
            return usd, sec, toks, leaves
        if cls == "split":
            cls = "round2-open" if self.cheap else "round1-open"
        usd, sec, toks = self.leaf_cost(cls, s.spent)
        return usd, sec, toks, 1


def quantile(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    ys = sorted(xs)
    return ys[min(len(ys) - 1, max(0, int(math.ceil(q * len(ys))) - 1))]


def _run(m: Model, steps: list[Step], fixed: list[dict], fixed_spent: float, slots: int, n: int,
         force: tuple[int, str] | None = None) -> tuple[list[float], list[float], list[dict], list[int]]:
    usd, mins, toks, leaves = [], [], [], []
    for _ in range(n):
        u = s_ = 0.0
        tk: dict = {}
        lv = 0
        if fixed:
            a, b, c = m.pricing.sample(m.rng.choice(fixed))
            u += max(0.0, a - fixed_spent)
            s_ += b
        for i, s in enumerate(steps):
            a, b, c, k = m.step(s, force[1] if force and force[0] == i else None)
            u, s_, lv = u + a, s_ + b / max(1, slots), lv + k
            for mm, v in c.items():
                tk[mm] = tk.get(mm, 0) + v
        usd.append(u)
        mins.append(s_ / 60)
        toks.append(tk)
        leaves.append(lv)
    return usd, mins, toks, leaves


def forecast(steps: list[Step], rates: dict, *, models: dict, prices: dict, lim: Limits, cheap: bool,
             fixed_spent: float | None = None, controlled=frozenset(), slots: int = 8, seed: int = 0, draws: int = DRAWS,
             calibrated: bool = True, depends: bool = True, min_steps: int = MIN_STEPS) -> dict:
    """The verdict for the remaining work of one claim, unattended (doc/spec/4-proof/forecast.md): its P10/P50/P90 in
    dollars, minutes and tokens, the band it most likely ends in and how often, its sign, the binding limit, the steps it
    depends on, what the tree can still grow to, and the chance of a proof from the tree's shape. `fixed_spent` None:
    nothing of the job's fixed part is spent yet (the plan stage); a number: what the job has spent outside its nodes."""
    P, said = pool_for(rates, models, cheap)
    kind = "cheap" if cheap else "same"
    pair = f"{models.get('model')}|{models.get('prover') or models.get('model')}"
    fx = rates.get("fixed") or {}
    fixed = fx.get(pair) or fx.get(kind) or [x for k in ("cheap", "same") for x in fx.get(k) or []]
    have = finished(P)
    samples = [x for k, v in (P.get("nodes") or {}).items() if k != "censored" for x in v]
    if have < min_steps or not samples or (fixed_spent is None and not fixed):
        # too few records to forecast: an empty pool would read as "$0.00, fits in 10 of 10"
        return {"verdict": "too few records", "sign": None, "likely": None, "p10": None, "p50": None, "p90": None,
                "minutes": None, "tokens": {}, "within": {}, "binding": None, "depends": [], "growth": 0, "leaves": None,
                "proofChance": None, "notes": [], "records": have,
                "line": f"Too few finished proofs on these models to forecast yet ({min(have, min_steps)} of the {min_steps} needed)",
                "limits": {"hold": lim.hold, "part": lim.part, "day": lim.day}, "models": dict(models), "calibrated": calibrated}
    pricing = Pricing(models=models, prices=prices, hosts=host_factors(rates, prices), controlled=frozenset(controlled))
    rng = random.Random(seed)
    m = Model(P, pricing, cheap, rng)
    usd, mins, toks, leaves = _run(m, steps, fixed, fixed_spent or 0.0, slots, draws)
    p10, p50, p90 = (round(quantile(usd, q), 2) for q in (0.1, 0.5, 0.9))
    bands = lim.bands()
    within = {name: sum(1 for x in usd if x <= v + 1e-9) / len(usd) for name, v in bands}
    likely = band_name(p50, bands)
    # the binding limit: the one the fewest runs stay within, in its own unit
    checks = [(LIMIT_WORDS[name], within[name]) for name, _ in bands]
    if lim.minutes is not None:
        checks.append(("the end of this half day", sum(1 for x in mins if x <= lim.minutes) / len(mins)))
    for mm, q in (lim.tokens or {}).items():
        checks.append((f"{mm}'s token quota", sum(1 for t in toks if t.get(mm, 0) <= q) / len(toks)))
    binding = min(checks, key=lambda c: c[1])[0] if checks else None
    sign = None
    if not bands and lim.minutes is None and not lim.tokens:
        verdict = "no limit read"               # the proxy did not answer: the range alone
    elif lim.day is not None and p10 > lim.day:
        verdict, sign = "not today", "cross"
    elif lim.hold is not None and p50 > lim.hold:
        verdict, sign = "likely past the hold", "warn"
    elif lim.hold is not None and p90 <= lim.hold:
        verdict = "fits before the hold"
    elif lim.part is not None and p90 <= lim.part:
        verdict = "fits this half day"
    elif likely == "beyond":
        verdict = "likely beyond " + (BAND_WORDS[bands[-1][0]] if bands else "the limits")
    else:
        verdict = f"most likely {BAND_WORDS[likely]}"
    if lim.minutes is not None and quantile(mins, 0.5) > lim.minutes and sign is None:
        verdict, sign = "likely past the half day's end", "warn"
    # how often, never "certainly"
    if verdict == "fits before the hold":
        k = within.get("hold", 0)
    elif verdict == "fits this half day":
        k = within.get("part", 0)
    elif verdict == "not today":
        k = 1 - within.get("day", 0)
    elif verdict == "likely past the hold":
        k = 1 - within.get("hold", 0)
    else:
        k = within.get(likely, 1 - (within[bands[-1][0]] if bands else 0))
    tenths = max(0, min(10, round(k * 10)))
    tenths_part = max(0, min(10, round(within.get("part", 0) * 10)))
    open_steps = [s for s in steps if not s.done]
    # what the remaining tree can still grow to under the fixed depth of three levels
    bmax = max([b for b in (P.get("b") or []) if b] or [5])
    bmed = sorted([b for b in (P.get("b") or []) if b] or [5])[len([b for b in (P.get("b") or []) if b] or [5]) // 2]
    growth = max([bmed ** (MAX_LEVEL - s.level) for s in open_steps if s.state != "split" and s.level < MAX_LEVEL] or [0])
    a, b = P.get("closedFromKids") or [0, 0]
    proof = f"plans with a split have been closed from their children {a} of {b} times on these models" if b else None
    dep = []
    if depends and open_steps:
        for i, s in enumerate(steps):
            if s.done or s.state == "split":
                continue
            best = "round1-closed" if s.state == "pending" else "round2-closed" if cheap else "round1-open"
            m2 = Model(P, pricing, cheap, random.Random(seed + 1 + i))
            u2, *_ = _run(m2, steps, fixed, fixed_spent or 0.0, slots, max(200, draws // 8), force=(i, best))
            if band_name(quantile(u2, 0.5), bands) != likely:
                dep.append(s.item)
    # in the words of a user, not of the workspace's builders ("the hold" and "split" are our jargon)
    n = f"{tenths} out of 10 runs like this"
    words = {"fits before the hold": f"likely finishes unattended: {n} finish before the automatic spending hold",
             "fits this half day": (f"likely needs your Continue at the automatic spending hold, then finishes within this half "
                                    f"day's budget ({tenths_part} out of 10 runs like this)") if lim.hold is not None
             else f"likely finishes within this half day's budget: {n}",
             "not today": f"not today: {n} need more than today's budget has left",
             "likely past the hold": f"this run likely does not finish unattended: {n} trigger the automatic spending hold",
             "likely past the half day's end": f"likely does not finish before this half day ends: {n}",
             "no limit read": "no budget could be read"}
    if verdict.startswith("likely beyond "):
        words[verdict] = f"likely needs more than {BEYOND_WORDS.get(bands[-1][0], 'the budget') if bands else 'the budget'}: {n}"
    elif verdict.startswith("most likely "):
        words[verdict] = f"likely finishes within {BEYOND_WORDS.get(likely, 'the budget')}: {n}"
    line = words.get(verdict, f"{verdict} ({n})")
    line += f" · likely ${p50:.2f} more, between ${p10:.2f} and ${p90:.2f} in 8 out of 10 runs"
    if binding and binding != LIMIT_WORDS["hold"]:
        line += f" · limited by {binding}"
    if dep:
        line += f" · depends most on steps {', '.join(dep[:4])}"
    if growth >= 2:
        total = sum(1 for s in steps if s.done) + int(quantile(leaves, 0.5))
        line += (f" · this proof plan likely needs about {total} step{'s' if total != 1 else ''} in all, and up to {growth} "
                 "more if steps prove too hard to prove in one go")
    notes = sorted(set(said) | {FALLBACK_WORDS.get(x.split(" ", 2)[0] + " " + x.split(" ", 2)[1] if " " in x else x, x)
                                for x in pricing.fallback})
    if notes:
        line += f" · {'; '.join(notes)}"
    if not calibrated:
        line += " · this prediction is uncertain"
    return {"verdict": verdict, "sign": sign, "likely": likely, "p10": p10, "p50": p50, "p90": p90,
            "minutes": [round(quantile(mins, q), 1) for q in (0.1, 0.5, 0.9)],
            "tokens": {mm: int(quantile([t.get(mm, 0) for t in toks], 0.5)) for mm in sorted({k for t in toks for k in t})},
            "within": {k: round(v, 3) for k, v in within.items()}, "binding": binding, "depends": dep, "growth": growth,
            "leaves": int(quantile(leaves, 0.5)), "proofChance": proof, "notes": notes, "line": line,
            "limits": {"hold": lim.hold, "part": lim.part, "day": lim.day, "minutes": None if lim.minutes is None else round(lim.minutes, 1),
                       **({"tokens": lim.tokens} if lim.tokens else {})},
            "models": dict(models), "calibrated": calibrated}


def costly_steps(nodes: list[dict]) -> dict[str, dict]:
    """The steps facts show to be costly: one that failed its first round, one that split;
    and, marked predicted, one the coverage lookup called `missing`. {item or node: {why, cost, predicted}}."""
    kids: dict[str, int] = {}
    for n in nodes:
        if n.get("parentNode"):
            kids[n["parentNode"]] = kids.get(n["parentNode"], 0) + 1
    out = {}
    for n in nodes:
        key = n.get("item") if n.get("level") == 1 and n.get("item") else n.get("node")
        if not key or n.get("state") == "superseded":
            continue
        cost = float(n.get("cost") or (n.get("told") or {}).get("cost") or 0)
        if kids.get(n.get("node")) or n.get("costClass") == "split":
            out[key] = {"why": f"broken into {kids.get(n.get('node'), 0)} smaller steps", "cost": round(cost, 2), "predicted": False}
        elif (n.get("round") or 1) >= 2 or n.get("sheet") or n.get("costClass") in ("round2-closed", "round2-open"):
            out[key] = {"why": "its first proof attempt failed", "cost": round(cost, 2), "predicted": False}
        elif isinstance(n.get("coverage"), dict) and n["coverage"].get("call") == "missing" and n.get("state") not in ("closed",):
            out[key] = {"why": "Mathlib seems to lack something it needs", "cost": round(cost, 2), "predicted": True}
    return out
