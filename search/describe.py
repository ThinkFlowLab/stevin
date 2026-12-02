"""English descriptions for the Mathlib declarations that the published LeanSearch corpus does not have.

LeanSearch retrieves a declaration by the embedding of an English description of it. The project published its descriptions
for Mathlib v4.28.0-rc1 (Hugging Face `FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl`, Apache-2.0); ours is some months newer.
The author's decision: reuse theirs for every declaration they cover, and write only the rest, in their style, with the agents'
own model through the metering proxy. **Every description records where it came from** (`source`: "published" or "ours", with
the model and the date), so that all of them can be redone later for our own revision and in our own style: that is a flag
here (`--all`), not new tooling.

    uv run python -m search.describe todo    <constants.jsonl(.gz)> <published names.tsv.gz>      what is missing, counted
    uv run python -m search.describe write   <constants.jsonl(.gz)> <published names.tsv.gz> [--limit N] [--budget USD] [--all]

Resumable: `search/data/descriptions.jsonl` is appended to, and a name already in it is not asked again. Several declarations
go into one call; the reply is a JSON list whose names must be the ones asked for, and what does not parse is asked again
alone. A ceiling in dollars of its own, so a long run cannot empty the day's budget that the workspace shares.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import re
import sys
import time
import tomllib
from pathlib import Path

from agents.ledger import Budget, Ledger
from agents.llm import LLM
from agents.schemas import extract_json_tex, fix_latex_escapes

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "search" / "data" / "descriptions.jsonl"
KINDS = ("theorem", "def", "inductive", "opaque", "axiom")
BATCH, CONCURRENCY = 8, 28          # 24 declarations take 12 s at 10 at a time: forty thousand want more lanes
# what is described beyond Mathlib itself: the numbers and the logic a mathematician's claim touches, not arrays and bit vectors
CORE_MODULES = ("Init.Data.Nat", "Init.Data.Int", "Init.Data.Rat", "Init.Core", "Init.PropLemmas", "Init.Classical", "Init.Data.Fin", "Batteries.Data.Nat",
                "Batteries.Data.Int", "Batteries.Data.Rat")
_GENERATED = re.compile(r"(^|\.)(inst[A-Z_]\w*|_\w+|match_\d+|proof_\d+|eq_\d+|\w+\._\w+|brecOn|below|casesOn|recOn|noConfusion\w*|sizeOf_spec|injEq|inj"
                        r"|congr_simp|eq_def|ctorIdx|ctorElim\w*|parenthesizer|formatter|delabOf\w*)$")   # this line: Lean's too

PROMPT = """You write the English descriptions by which declarations of Lean 4's Mathlib are found with a natural-language search. \
For each declaration you are given its name, kind, signature and docstring. Reply with how a mathematician would NAME it and STATE it:

- "informal_name": a short title, as in a textbook's index ("Mean Value Theorem", "Commutativity of Double Sums over Finite Sets").
- "informal_description": one to three sentences that state it fully and exactly: every hypothesis, the conclusion, the objects and \
their types in words. Formulas in LaTeX between dollars. No Lean syntax, no declaration names, no "this theorem states that".

Examples of the style:
{"name": "exists_deriv_eq_slope", "informal_name": "Mean Value Theorem", "informal_description": "Let $f : \\\\mathbb{R} \\\\to \\\\mathbb{R}$ be \
continuous on $[a, b]$ and differentiable on $(a, b)$, with $a < b$. Then there exists $c \\\\in (a, b)$ such that $f'(c) = \\\\frac{f(b) - f(a)}{b - a}$."}
{"name": "add_comm", "informal_name": "Commutativity of Addition in Additive Commutative Magmas", "informal_description": "For any additive \
commutative magma $G$ and all $a, b \\\\in G$, it holds that $a + b = b + a$."}

Reply with ONLY a JSON list, one object per declaration, in the order given, each with "name" exactly as given, "informal_name" and \
"informal_description". Inside JSON strings every backslash must be doubled."""


def read_jsonl(path: Path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def published_names(path: Path) -> set[str]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return {line.split("\t", 1)[0] for line in f}


def wanted(c: dict) -> bool:
    """Worth a description: a theorem, a definition or a structure of Mathlib or of the core's numbers and logic, written by a
    person (not an instance, an auxiliary definition or what `structure` and `inductive` generate)."""
    mod = c.get("module") or ""
    name = c.get("name") or ""
    return (c.get("kind") in KINDS and (mod.startswith("Mathlib.") or mod.startswith(CORE_MODULES)) and not _GENERATED.search(name)
            and "«" not in name and bool(c.get("sig")))            # «term_×ₗ_»: a notation's syntax node, not mathematics


def todo(constants: Path, published: Path, *, redo_all: bool = False) -> list[dict]:
    have = set() if redo_all else published_names(published)
    done = {d["name"] for d in read_jsonl(OUT)} if OUT.exists() else set()
    return [c for c in read_jsonl(constants) if wanted(c) and c["name"] not in have and c["name"] not in done]


def ask(batch: list[dict]) -> str:
    return "\n\n".join(f"name: {c['name']}\nkind: {c['kind']}\nsignature: {' '.join(c['sig'].split())[:900]}"
                       + (f"\ndocstring: {' '.join(c['doc'].split())[:500]}" if c.get("doc") else "") for c in batch)


def json_list(text: str) -> list | None:
    """The first JSON list of objects in a reply. extract_json tries an object first, and in `[{…}, {…}]` that is the
    first item alone (a batch of eight would give one description and ask the other seven again one by one)."""
    for t in dict.fromkeys((fix_latex_escapes(text), text)):
        at = t.find("[")
        while at >= 0:
            try:
                d, _ = json.JSONDecoder().raw_decode(t, at)
                if isinstance(d, list) and d and all(isinstance(x, dict) for x in d):
                    return d
            except json.JSONDecodeError:
                pass
            at = t.find("[", at + 1)
    return None


def parse(text: str, batch: list[dict]) -> dict[str, dict]:
    d = json_list(text or "") or extract_json_tex(text or "")
    items = d if isinstance(d, list) else (d.get("declarations") if isinstance(d, dict) and isinstance(d.get("declarations"), list) else [d] if isinstance(d, dict) else [])
    asked = {c["name"] for c in batch}
    out = {}
    for it in items:
        if (isinstance(it, dict) and it.get("name") in asked and isinstance(it.get("informal_name"), str) and isinstance(it.get("informal_description"), str)
                and 3 <= len(it["informal_name"].strip()) <= 200 and 20 <= len(it["informal_description"].strip()) <= 1500):
            out[it["name"]] = {"informal_name": " ".join(it["informal_name"].split()), "informal_description": " ".join(it["informal_description"].split())}
    return out


async def write(constants: Path, published: Path, *, limit: int | None, budget_usd: float, redo_all: bool, log=print) -> dict:
    endpoints = tomllib.loads((ROOT / "config" / "endpoints.toml").read_text())
    ledger = Ledger.from_config({"ceiling_usd": budget_usd, "wall_clock_minutes": 24 * 60})
    llm = LLM(endpoints["agents"]["librarian"], endpoints["proxy"], ledger, name="describe", log=lambda *_: None)
    items = todo(constants, published, redo_all=redo_all)[:limit]
    log(f"describe: {len(items)} declarations to describe, in calls of {BATCH}, {CONCURRENCY} at a time, ceiling ${budget_usd:.2f}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    sem, lock, t0 = asyncio.Semaphore(CONCURRENCY), asyncio.Lock(), time.time()
    n = {"written": 0, "failed": 0, "calls": 0}
    stop: list[str] = []

    async def one(batch: list[dict], depth: int = 0) -> None:
        if stop:
            return
        if ledger.cost_usd >= budget_usd:       # the ledger has no dollar ceiling (R-108): ours, here
            stop.append(f"the ceiling of ${budget_usd:.2f} reached")
            return
        try:
            async with sem:
                r = await llm.chat([{"role": "system", "content": PROMPT}, {"role": "user", "content": ask(batch)}], reasoning={"enabled": False},
                                   temperature=0.2, tag="describe")
        except Budget as b:
            stop.append(str(b))
            return
        n["calls"] += 1
        got = parse(r.get("content") or "", batch)
        async with lock:
            with OUT.open("a", encoding="utf-8") as f:
                for c in batch:
                    if c["name"] in got:
                        f.write(json.dumps({"name": c["name"], "kind": c["kind"], "module": c["module"], **got[c["name"]], "source": "ours",
                                            "model": r.get("model"), "at": time.strftime("%Y-%m-%d")}, ensure_ascii=False) + "\n")
                        n["written"] += 1
        missing = [c for c in batch if c["name"] not in got]
        if missing and depth == 0 and len(batch) > 1:          # what a batch reply lost is asked again, one by one, once
            await asyncio.gather(*(one([c], 1) for c in missing))
        else:
            n["failed"] += len(missing)
        if n["calls"] % 100 == 0:
            log(f"describe: {n['written']} written, {n['failed']} failed, {n['calls']} calls, ${ledger.summary()['cost_usd']:.2f}, {time.time() - t0:.0f} s")

    await asyncio.gather(*(one(items[i:i + BATCH]) for i in range(0, len(items), BATCH)))
    sm = ledger.summary()
    out = {**n, "cost_usd": round(sm["cost_usd"], 4), "tokens_in": ledger.tokens_in, "tokens_out": ledger.tokens_out,
           "tokens_reasoning": ledger.tokens_reasoning, "seconds": round(time.time() - t0), "stopped": stop[:1]}
    log(f"describe: done {out}")
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] not in ("todo", "write"):
        print(__doc__)
        return 2
    constants, published = Path(argv[1]), Path(argv[2])
    redo_all = "--all" in argv
    if argv[0] == "todo":
        items = todo(constants, published, redo_all=redo_all)
        by = {}
        for c in items:
            by[c["module"].split(".")[0]] = by.get(c["module"].split(".")[0], 0) + 1
        print(f"{len(items)} declarations without a description: {by}")
        for c in items[:5]:
            print("  ", c["name"], "|", " ".join(c["sig"].split())[:140])
        return 0
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
    budget = float(argv[argv.index("--budget") + 1]) if "--budget" in argv else 12.0
    asyncio.run(write(constants, published, limit=limit, budget_usd=budget, redo_all=redo_all, log=lambda m: print(m, flush=True)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
