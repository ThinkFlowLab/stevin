"""The Mathlib coverage spike.

Whether some way of judging "does Mathlib have what this step needs" (present / near / missing) predicts how the step
actually ended in the records, better than the base rate, and whatever model asks. Four methods, each on the steps that
reached an end on this account's pages:

  A  a model's judgement without tools, from the step's prose (the baseline)
  B  the Lemma retriever's search by code: LeanSearch's best score for the step, by the names and notions a small model
     gives (as `agents/retriever.candidates` searches), or by the prose's words alone with no model at all
  C  a cheap model with the Mathlib tools (`mathlib.search`, `mathlib.get`, `mathlib.area`) deciding
  D  the kernel on the stated step: `exact?` in place of the `sorry`

Nothing here is imported by the driver; the method the spike keeps is built into the agents afterwards.

  uv run python -m agents.coverage_spike extract
  uv run python -m agents.coverage_spike run A --model deepseek [--limit 5] [--subset] [--dry-run]
  uv run python -m agents.coverage_spike score

Every call is one JSON line under <dir>/calls/<method>-<model>.jsonl, keyed by node; a run resumes from what is there.
All runs together stop at CAP_USD, summed from those lines.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import glob
import json
import math
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "logs" / "benches" / "coverage-spike"      # a run's files; --dir names a recorded one
CAP_USD = 7.0
MODELS = {"deepseek": "deepseek/deepseek-v4.1-flash", "qwen": "qwen/qwen3.8-27b", "opus": "anthropic/claude-opus-5.5"}
CALLS = ("present", "near", "missing")
RANK = {c: i for i, c in enumerate(CALLS)}
SUBSET_SEED, SUBSET_EACH = 20261104, 75

# the prompt of method C is the production lookup's (agents/coverage.py)
from agents.coverage import SYSTEM, TOOLS_NOTE  # noqa: E402



# ---------------------------------------------------------------- the steps

def _events(f: str):
    for line in open(f):
        try:
            yield json.loads(line)
        except ValueError:
            pass


def node_class(e: dict, kids: int, had_sheet: bool) -> str:
    """As agents/forecast_rates.py classifies a node's last event."""
    from agents.forecast_rates import node_class as cls
    return cls(e, kids, had_sheet)


def _plain(text: str) -> str:
    return " ".join(str(text or "").split())


def statement_of(lean: str, theorem: str) -> str:
    """The node's own theorem, from `theorem <name>` to its `:=`, without the page's definitions above it."""
    i = lean.find(f"theorem {theorem}") if theorem else -1
    if i < 0:
        return ""
    j = lean.find(":= by", i)
    return lean[i:j if j > 0 else i + 1500].strip()[:1500]


def extract(pages: str = "server/pages/*/*.jsonl") -> list[dict]:
    """Every node that reached an end, with its class, its plan (the cluster) and its prose as at plan time: the reply
    step's text for a step of an answer's plan, the node's title and read-back for a hidden step (the planner's own text
    is not recorded)."""
    out = []
    for f in sorted(glob.glob(str(ROOT / pages))):
        page = f.split("pages/")[1][:-6]
        model = prover = None
        last, sheet, at, replies, first = {}, set(), {}, {}, {}
        for e in _events(f):
            t = e.get("type")
            if t == "setting" and e.get("key") == "model":
                model = e.get("value")
            if t == "setting" and e.get("key") == "prover_model":
                prover = e.get("value")
            if t == "reply":
                replies[e["id"]] = e
            if t == "subgoal":
                last[e["node"]] = e
                at.setdefault(e["node"], (model, prover))
                if e.get("readback"):
                    first.setdefault(e["node"], e["readback"])
                if e.get("sheet"):
                    sheet.add(e["node"])
        kids = collections.Counter(e.get("parentNode") for e in last.values())
        for n, e in last.items():
            cls = node_class(e, kids[n], n in sheet)
            if cls in ("superseded", "censored"):
                continue
            m, p = at[n]
            step = None
            if e.get("origin") == "answer" and e.get("replyId") in replies and re.fullmatch(r"s\d+", str(e.get("item") or "")):
                steps = replies[e["replyId"]].get("steps") or []
                k = int(e["item"][1:]) - 1
                step = steps[k] if 0 <= k < len(steps) else None
            if step:
                prose = f"{step.get('title') or ''}: {_plain(step.get('text'))}".strip(": ")
                source = "reply step"
            else:
                # a hidden step is born stated in Lean by the planner: where it has no read-back, its theorem is its text
                rb = _plain(e.get("readback") or first.get(n) or "")
                stmt = statement_of(e.get("lean") or "", e.get("theorem") or "")
                prose = (f"{e.get('title') or ''}: {rb}" if rb else f"{e.get('title') or ''}, in Lean:\n{stmt}" if stmt
                         else e.get("title") or "").strip(": ")
                source = "title + read-back" if rb else "title + Lean statement" if stmt else "title"
            out.append({"page": page, "node": n, "claim": e.get("claimId"), "level": e["level"], "origin": e.get("origin"),
                        "plan": e.get("replyId") if e["level"] == 1 else e.get("parentNode"), "class": cls,
                        "costly": cls != "round1-closed", "split": cls == "split", "cheap": bool(p and m and p != m),
                        "cost": float(e.get("cost") or 0), "model": m, "prover": p, "hard": bool((step or {}).get("hard")),
                        "label": (step or {}).get("label"), "prose": prose, "prose_from": source, "lean": e.get("lean") or "",
                        "theorem": e.get("theorem")})
    return out


def subset(steps: list[dict]) -> set[str]:
    """The stratified 150 for the dearer runs: 75 costly and 75 closed in round 1, drawn by a fixed seed."""
    rng = random.Random(SUBSET_SEED)
    pick = []
    for costly in (True, False):
        xs = sorted(s["node"] for s in steps if s["costly"] == costly)
        pick += rng.sample(xs, min(SUBSET_EACH, len(xs)))
    return set(pick)


def load_steps(d: Path = DIR) -> list[dict]:
    return [json.loads(l) for l in open(d / "steps.jsonl")]


# ---------------------------------------------------------------- the calls

def calls_file(d: Path, method: str, model: str) -> Path:
    return d / "calls" / f"{method}-{model}.jsonl"


def read_calls(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return {r["node"]: r for r in (json.loads(l) for l in open(path) if l.strip())}


def spent(d: Path = DIR) -> float:
    return sum(float(r.get("usd") or 0) for f in (d / "calls").glob("*.jsonl") for r in read_calls(f).values())


from agents.coverage import parse_call  # noqa: E402


def user_text(s: dict) -> str:
    return f"The step (from a proof plan in {s['page'].split('/')[0]}):\n{s['prose']}"


def make_llm(model: str, ledger):
    """The model behind the Librarian's table (the quick, cheap role), reasoning off, with the page's host lists as any
    role gets them (server/config.role_config)."""
    from agents.llm import LLM
    from server.config import load_config, role_config
    cfg = load_config()
    table = role_config(cfg["agents"], "librarian", {"model": MODELS[model]}, hosts=cfg.get("hosts"))
    table["reasoning"] = {"enabled": False}
    return LLM(table, cfg["proxy"], ledger, name="spike", log=lambda *_: None)


async def method_a(s: dict, model: str) -> dict:
    from agents.ledger import Ledger
    ledger = Ledger(max_turns_per_claim=10_000)
    llm = make_llm(model, ledger)
    r = await llm.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_text(s)}],
                       tag="spike.coverage.A", cache=False)
    return {**parse_call(r.get("content") or ""), "usd": ledger.cost_usd, "error": r.get("error"),
            "tokens_in": ledger.tokens_in, "tokens_out": ledger.tokens_out}


async def method_c(s: dict, model: str, tools) -> dict:
    from agents.ledger import Ledger
    from agents.tools import run_with_tools
    ledger = Ledger(max_turns_per_claim=10_000)
    llm = make_llm(model, ledger)
    used: list[dict] = []
    msgs = [{"role": "system", "content": SYSTEM + "\n\n" + TOOLS_NOTE}, {"role": "user", "content": user_text(s)}]
    r, why = await run_with_tools(llm, msgs, tools, tag="spike.coverage.C", tool_calls=8, lean_calls=8, used=used,
                                  log=lambda *_: None, cache=True)
    return {**parse_call((r or {}).get("content") or ""), "usd": ledger.cost_usd, "error": why,
            "tools_used": [u.get("tool") for u in used], "tokens_in": ledger.tokens_in, "tokens_out": ledger.tokens_out}


async def method_b(s: dict, model: str) -> dict:
    """LeanSearch's best score among the theorems it returns, as the retriever asks it: by the names and notions a small
    model gives (model "deepseek" or "qwen"), each kept only when it matches them (`retriever.relevant`), and by the prose's
    own words; model "none": by the prose's words alone."""
    from agents import librarian, retriever
    from agents.ledger import Ledger
    from kernel import mathlib_index as mi
    from search import client as services
    ledger = Ledger(max_turns_per_claim=10_000)
    called, notions = [], []
    if model != "none":
        llm = make_llm(model, ledger)
        called, notions = await librarian.names_and_notions(llm, {"prose": s["prose"], "short": s["node"], "kind": "claim"},
                                                            log=lambda *_: None)
    keys = retriever._keys(called + notions)
    words = retriever.plain_words(s["prose"]) or s["prose"]
    rev = mi.status().get("rev")
    best, best_any, top = 0.0, 0.0, None
    for q in called[:2] + notions[:4] + [words]:
        ans = await services.leansearch(q[:500], expect_rev=rev, k=8)
        if ans.get("hits") is None:
            return {"call": None, "score": None, "error": str(ans.get("error"))[:200], "usd": ledger.cost_usd}
        for h in ans["hits"]:
            d = mi.get(str(h.get("name") or ""))
            if not d or d["kind"] not in ("theorem", "lemma"):
                continue
            sc = float(h.get("score") or 0)
            best_any = max(best_any, sc)
            if (not keys or q == words or retriever.relevant(retriever._candidate(d, "leansearch"), keys)) and sc > best:
                best, top = sc, d["name"]
    return {"call": None, "score": round(best, 4), "score_any": round(best_any, 4), "top": top, "names": called,
            "notions": notions, "usd": ledger.cost_usd}


def exact_source(lean: str) -> str | None:
    """The stated step with its last `sorry` replaced by `exact?`; None when it has none."""
    i = lean.rfind("sorry")
    return lean[:i] + "exact?" + lean[i + 5:] if i >= 0 else None


async def method_d(s: dict, kernel) -> dict:
    src = exact_source(s["lean"])
    if not src:
        return {"call": None, "error": "no sorry in the stated step", "usd": 0.0}
    t0 = time.monotonic()
    r = await kernel.compile(src, [], timeout_s=120)
    msgs = r.get("messages") or []
    tried = any("Try this" in str(m.get("text")) for m in msgs)
    errs = [m for m in msgs if m.get("severity") == "error"]
    other = [m for m in errs if "exact?" not in str(m.get("text")) and "Try this" not in str(m.get("text"))]
    return {"call": "present" if tried and not errs else "missing", "statement_errors": len(other),
            "seconds": round(time.monotonic() - t0, 1), "usd": 0.0,
            "said": next((str(m.get("text"))[:300] for m in msgs if "Try this" in str(m.get("text"))), None)}


async def run(method: str, model: str, *, d: Path = DIR, limit: int | None = None, only_subset: bool = False,
              dry_run: bool = False, at_once: int = 8) -> None:
    steps = load_steps(d)
    if only_subset:
        keep = subset(steps)
        steps = [s for s in steps if s["node"] in keep]
    path = calls_file(d, method, model)
    done = read_calls(path)
    todo = [s for s in steps if s["node"] not in done][:limit]
    print(f"{method}-{model}: {len(done)} done, {len(todo)} to do, ${spent(d):.3f} of ${CAP_USD:.2f} spent")
    if dry_run:
        for s in todo[:3]:
            print("---", s["node"], s["class"], s["prose_from"]) or print(user_text(s)[:600])
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tools = kernel = None
    if method == "C":
        from agents.lean_tools import lean_tools
        from search import client as services
        tools = [t for t in lean_tools(None, search=services, log=lambda *_: None)
                 if t.name in ("mathlib.search", "mathlib.get", "mathlib.area")]
    if method == "D":
        from agents.kernel_client import KernelClient
        kernel = KernelClient("http://127.0.0.1:8600", timeout_s=300)
    gate = asyncio.Semaphore(at_once)
    lock = asyncio.Lock()
    total = [spent(d)]

    async def one(s: dict) -> None:
        async with gate:
            if total[0] >= CAP_USD:
                return
            t0 = time.monotonic()
            try:
                got = (await method_a(s, model) if method == "A" else await method_b(s, model) if method == "B"
                       else await method_c(s, model, tools) if method == "C" else await method_d(s, kernel))
            except Exception as e:  # noqa: BLE001  (one step failed; recorded, the run goes on)
                got = {"call": None, "error": f"{type(e).__name__}: {e}"[:300], "usd": 0.0}
            row = {"node": s["node"], "method": method, "model": model, "seconds": round(time.monotonic() - t0, 1), **got}
            async with lock:
                total[0] += float(row.get("usd") or 0)
                with open(path, "a") as o:
                    o.write(json.dumps(row, ensure_ascii=False) + "\n")
    await asyncio.gather(*(one(s) for s in todo))
    rows = read_calls(path)
    calls = collections.Counter(r.get("call") for r in rows.values())
    print(f"{method}-{model}: {len(rows)} rows, calls {dict(calls)}, ${sum(float(r.get('usd') or 0) for r in rows.values()):.3f}"
          f" this run file, ${spent(d):.3f} in all")


# ---------------------------------------------------------------- scoring (pure)

def auc(xs: list[tuple[float, bool]]) -> float | None:
    """P(a positive's value > a negative's), ties a half: higher value = predicted more likely positive."""
    pos = [v for v, y in xs if y]
    neg = [v for v, y in xs if not y]
    if not pos or not neg:
        return None
    s = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return s / (len(pos) * len(neg))


def within_auc(xs: list[tuple[float, bool, str]]) -> tuple[float | None, int]:
    """AUC over pairs from the same plan only: whether the call sorts steps within a plan, not just plans."""
    s = n = 0
    by = collections.defaultdict(list)
    for v, y, g in xs:
        by[g].append((v, y))
    for g in by.values():
        for p, yp in g:
            if not yp:
                continue
            for q, yq in g:
                if yq:
                    continue
                n += 1
                s += 1.0 if p > q else 0.5 if p == q else 0.0
    return (s / n if n else None), n


def boot_ci(xs: list[tuple[float, bool, str]], reps: int = 1000, seed: int = 1) -> tuple[float | None, float | None]:
    """95% interval of the AUC, pages resampled with replacement."""
    rng = random.Random(seed)
    by = collections.defaultdict(list)
    for v, y, g in xs:
        by[g].append((v, y))
    keys = sorted(by)
    vals = []
    for _ in range(reps):
        sample = [r for k in (rng.choice(keys) for _ in keys) for r in by[k]]
        a = auc(sample)
        if a is not None:
            vals.append(a)
    if not vals:
        return None, None
    vals.sort()
    return vals[int(0.025 * (len(vals) - 1))], vals[int(0.975 * (len(vals) - 1))]


def lopo_brier(xs: list[tuple[str, bool, str]]) -> tuple[float | None, float | None]:
    """Brier score of P(positive | call) fitted on the other pages (Laplace-smoothed), against the other pages' base rate."""
    if not xs:
        return None, None
    b_call = b_base = 0.0
    for c, y, g in xs:
        rest = [(c2, y2) for c2, y2, g2 in xs if g2 != g]
        base = (sum(y2 for _, y2 in rest) + 1) / (len(rest) + 2)
        same = [y2 for c2, y2 in rest if c2 == c]
        p = (sum(same) + 2 * base) / (len(same) + 2)
        b_call += (p - y) ** 2
        b_base += (base - y) ** 2
    return b_call / len(xs), b_base / len(xs)


def kappa(a: list[str], b: list[str]) -> float | None:
    if not a:
        return None
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def tertile_calls(steps: list[dict], rows: dict[str, dict], key: str = "score") -> dict[str, str]:
    """B's score cut into present / near / missing at the other pages' tertiles (leave one page out): the top third of
    scores present, the bottom third missing."""
    have = [(s, rows[s["node"]].get(key)) for s in steps if s["node"] in rows and rows[s["node"]].get(key) is not None]
    out = {}
    for s, v in have:
        rest = sorted(v2 for s2, v2 in have if s2["page"] != s["page"])
        if len(rest) < 3:
            continue
        lo, hi = rest[len(rest) // 3], rest[2 * len(rest) // 3]
        out[s["node"]] = "present" if v >= hi else "missing" if v < lo else "near"
    return out


def score_one(steps: list[dict], calls: dict[str, str], target: str = "costly") -> dict:
    """One method's calls ({node: present|near|missing}) against one outcome."""
    xs = [(s, calls[s["node"]]) for s in steps if calls.get(s["node"]) in RANK]
    if not xs:
        return {"n": 0}
    table = {c: collections.Counter() for c in CALLS}
    for s, c in xs:
        table[c][s[target]] += 1
    ordinal = [(RANK[c], s[target], s["page"]) for s, c in xs]
    a = auc([(v, y) for v, y, _ in ordinal])
    lo, hi = boot_ci(ordinal)
    w, wn = within_auc([(RANK[c], s[target], s["plan"] or s["node"]) for s, c in xs])
    bc, bb = lopo_brier([(c, s[target], s["page"]) for s, c in xs])
    return {"n": len(xs), "base": sum(s[target] for s, _ in xs) / len(xs),
            "rate": {c: (table[c][True] / sum(table[c].values()) if sum(table[c].values()) else None) for c in CALLS},
            "count": {c: sum(table[c].values()) for c in CALLS}, "auc": a, "ci": (lo, hi), "within": w, "within_pairs": wn,
            "brier": bc, "brier_base": bb}


def reliable(r: dict) -> bool:
    """The criteria fixed before the run (README): AUC >= 0.65 with the interval's lower end above 0.5, and the
    leave-one-page-out Brier below the base rate's. Model independence is judged beside it (kappa >= 0.6)."""
    return bool(r.get("n") and r["auc"] is not None and r["auc"] >= 0.65 and (r["ci"][0] or 0) > 0.5
                and r["brier"] is not None and r["brier"] < r["brier_base"])


def plan_level(steps: list[dict], calls: dict[str, str]) -> dict:
    """Per plan: the share of its steps called missing (or not present) against "a step of the plan split"."""
    by = collections.defaultdict(list)
    for s in steps:
        if calls.get(s["node"]) in RANK:
            by[s["plan"] or s["node"]].append(s)
    xs = [(sum(calls[s["node"]] != "present" for s in g) / len(g), any(s["split"] for s in g)) for g in by.values() if len(g) >= 2]
    return {"plans": len(xs), "auc_split": auc(xs)}


def all_calls(d: Path, steps: list[dict]) -> dict[str, dict[str, str]]:
    """{run name: {node: call}}; B's scores become calls by leave-one-page-out tertiles."""
    out = {}
    for f in sorted((d / "calls").glob("*.jsonl")):
        rows = read_calls(f)
        name = f.stem
        if name.startswith("B-"):
            out[name] = tertile_calls(steps, rows)
        else:
            out[name] = {n: r["call"] for n, r in rows.items() if r.get("call") in RANK}
    # signals by code, the baselines a coverage judgement must beat: a long or numeric step may only look hard
    for name, value in code_signals().items():
        rows = {s["node"]: {"score": -value(s)} for s in steps}      # longer, more numerals: less likely covered
        out[name] = tertile_calls(steps, rows)
    return out


def code_signals() -> dict:
    return {"S-length": lambda s: len(s["prose"]),
            "S-numerals": lambda s: len(re.findall(r"(?<![A-Za-z_])\d+(?:\.\d+)?", s["prose"]))}


def fmt(v, p: int = 2) -> str:
    return "–" if v is None else f"{v:.{p}f}"


def score(d: Path = DIR) -> str:
    steps = load_steps(d)
    runs = all_calls(d, steps)
    usd = {f.stem: sum(float(r.get("usd") or 0) for r in read_calls(f).values()) for f in (d / "calls").glob("*.jsonl")}
    lines = ["# The coverage spike's scores (agents/coverage_spike.py score); costly = anything but closed in round 1",
             "run\tsteps\tgroup\ttarget\tbase\tP|present\tP|near\tP|missing\tn present/near/missing\tAUC\tAUC 95%\twithin-plan AUC\tpairs\tBrier\tBrier base\treliable\tusd per step"]
    for name, calls in runs.items():
        for group, sel in (("all", lambda s: True), ("cheap prover", lambda s: s["cheap"]), ("prover = planner", lambda s: not s["cheap"]),
                           ("plan steps (prose)", lambda s: s["prose_from"] == "reply step"),
                           ("hidden steps", lambda s: s["prose_from"] != "reply step")):
            sub = [s for s in steps if sel(s)]
            for target in ("costly", "split"):
                r = score_one(sub, calls, target)
                if not r["n"]:
                    continue
                cnt = "/".join(str(r["count"][c]) for c in CALLS)
                lines.append("\t".join([name, str(r["n"]), group, target, fmt(r["base"]), *(fmt(r["rate"][c]) for c in CALLS), cnt,
                                        fmt(r["auc"]), f"{fmt(r['ci'][0])}–{fmt(r['ci'][1])}", fmt(r["within"]), str(r["within_pairs"]),
                                        fmt(r["brier"], 3), fmt(r["brier_base"], 3), "yes" if reliable(r) else "no",
                                        fmt(usd.get(name, 0) / max(1, len(calls)), 4)]))
    lines += ["", "# plan level: share of a plan's steps not called present, against 'a step of the plan split' (plans of two steps or more)",
              "run\tplans\tAUC"]
    for name, calls in runs.items():
        p = plan_level(steps, calls)
        lines.append(f"{name}\t{p['plans']}\t{fmt(p['auc_split'])}")
    lines += ["", "# model independence: Cohen's kappa between two runs' calls on the steps both called", "runs\tsteps\tagree\tkappa"]
    names = sorted(runs)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if a.split("-")[0] != b.split("-")[0]:
                continue
            both = [n for n in runs[a] if n in runs[b]]
            if both:
                xa, xb = [runs[a][n] for n in both], [runs[b][n] for n in both]
                lines.append(f"{a} vs {b}\t{len(both)}\t{fmt(sum(x == y for x, y in zip(xa, xb)) / len(both))}\t{fmt(kappa(xa, xb))}")
    # B's score as a continuous predictor, besides its tertile calls
    lines += ["", "# B's best LeanSearch score as a continuous predictor (higher = more likely covered)", "run\tsteps\tAUC costly\tAUC split\twithin-plan AUC costly"]
    for f in sorted((d / "calls").glob("B-*.jsonl")):
        rows = read_calls(f)
        xs = [(s, rows[s["node"]]["score"]) for s in steps if rows.get(s["node"], {}).get("score") is not None]
        lines.append("\t".join([f.stem, str(len(xs)), fmt(auc([(-v, s["costly"]) for s, v in xs])), fmt(auc([(-v, s["split"]) for s, v in xs])),
                                fmt(within_auc([(-v, s["costly"], s["plan"] or s["node"]) for s, v in xs])[0])]))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agents.coverage_spike", description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", default=str(DIR))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("extract", help="the steps that reached an end, into <dir>/steps.jsonl and steps.tsv")
    r = sub.add_parser("run", help="one method with one model over the steps not yet called")
    r.add_argument("method", choices=("A", "B", "C", "D"))
    r.add_argument("--model", default="deepseek", choices=(*MODELS, "none", "kernel"))
    r.add_argument("--limit", type=int)
    r.add_argument("--subset", action="store_true", help="only the stratified 150")
    r.add_argument("--at-once", type=int, default=8)
    r.add_argument("--dry-run", action="store_true")
    sub.add_parser("score", help="the tables, into <dir>/score.tsv")
    args = ap.parse_args(argv)
    d = Path(args.dir)
    if args.cmd == "extract":
        steps = extract()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "steps.jsonl", "w") as o:
            for s in steps:
                o.write(json.dumps(s, ensure_ascii=False) + "\n")
        keep = subset(steps)
        with open(d / "steps.tsv", "w") as o:
            o.write("# the steps that reached an end (agents/coverage_spike.py extract); prose cut at 160 characters, whole in steps.jsonl\n")
            o.write("page\tnode\tlevel\tclass\tcheap_prover\tin_subset\tprose_from\tcost_usd\tprose\n")
            for s in steps:
                o.write(f"{s['page']}\t{s['node']}\t{s['level']}\t{s['class']}\t{s['cheap']}\t{s['node'] in keep}\t{s['prose_from']}\t"
                        f"{s['cost']:.4f}\t{s['prose'][:160].replace(chr(9), ' ')}\n")
        print(f"{len(steps)} steps: {dict(collections.Counter(s['class'] for s in steps))}; "
              f"prose from {dict(collections.Counter(s['prose_from'] for s in steps))}")
    elif args.cmd == "run":
        asyncio.run(run(args.method, args.model, d=d, limit=args.limit, only_subset=args.subset, dry_run=args.dry_run,
                        at_once=args.at_once))
    elif args.cmd == "score":
        text = score(d)
        (d / "score.tsv").write_text(text)
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
