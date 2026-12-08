#!/usr/bin/env python3
"""Is the worker's embedding model good enough to build LeanSearch's index on?

    python3 embed_check.py [--reference] [--corpus <published corpus.jsonl>] [--sample N] [--queries M]

Turing has no bfloat16, the model's published precision; the worker runs it in float16, where a large activation can
overflow, and whether one does depends on the text. So the check embeds what the index will embed: six hand-written pairs,
and with --corpus a sample of N (200) real descriptions of the published corpus, a third of them the longest, a third the
richest in LaTeX, the rest at random, with M (50) of their titles as queries. It asks the running embedding service
(embed_service.py on 127.0.0.1:8002), one text at a time with the largest activation recorded, and checks:
- every value finite, and the largest activation anywhere at least HEADROOM (2) times below float16's 65 504: one
  description that overflows makes the service refuse its batch and stops the index;
- each hand-written query, with LeanSearch's instruction, nearest to its own description;
- with --reference, the same model in float32 on the CPU (about 32 GB of memory; with the sample about a quarter of an
  hour, estimated): every embedding within cosine MIN_COS (0.999) of float32 (the first 1024 dimensions, normalised, as
  the index uses them), and the queries' rankings over all the descriptions the same: the first result differing for at
  most MAX_TOP1_DIFF queries, the first ten shared on average at least MIN_TOP10 (0.9).
Prints one JSON verdict line and exits 0 when every check passed.
"""

from __future__ import annotations    # np.ndarray in signatures without numpy, before Python 3.14

import json
import random
import sys
import urllib.request
from pathlib import Path

try:                                # on the worker; the workspace's tests sample and judge without it
    import numpy as np
except ModuleNotFoundError:         # pragma: no cover
    np = None

URL = "http://127.0.0.1:8002/v1/embeddings"
DIMS, MIN_COS, F16_MAX, HEADROOM, MIN_TOP10, MAX_TOP1_DIFF = 1024, 0.999, 65504.0, 2.0, 0.9, 1
BATCH = 16
TASK = "Given a mathematical statement or the name of a theorem, in natural language, retrieve the Lean 4 Mathlib declaration that states it"
PAIRS = [   # (query, the description of the declaration it should find), in LeanSearch's own wording
    ("mean value theorem", "Mean value theorem. If f is continuous on [a, b] and differentiable on (a, b), there is c in (a, b) with f'(c) = (f(b) - f(a)) / (b - a)."),
    ("Cauchy-Schwarz inequality", "Cauchy-Schwarz inequality. In a real inner product space, the absolute value of the inner product of x and y is at most the product of their norms."),
    ("extreme points of the convex hull of a set lie in the set", "Extreme points of a convex hull. Every extreme point of the convex hull of a set s belongs to s."),
    ("there are infinitely many primes", "Infinitude of primes. For every natural number n there is a prime p with n ≤ p."),
    ("the dihedral group of order 2n has 2n elements", "Cardinality of the dihedral group. The dihedral group of order 2n has exactly 2n elements, for n ≠ 0."),
    ("an isometry of a real normed space is affine", "Mazur-Ulam theorem. Every isometric bijection between real normed spaces is an affine map."),
]


def text_of(row: dict) -> str:     # as leansearch_index.text_of
    return f"{row['informal_name']}. {row['informal_description']}"[:1800]


def latex(text: str) -> int:
    return text.count("\\") + text.count("$")


def sample(corpus: Path, n: int, seed: int = 0) -> list[dict]:
    """n descriptions of the published corpus: the longest third, the third richest in LaTeX, the rest at random."""
    rows = []
    with corpus.open(encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if d.get("kind") in ("theorem", "definition", "abbrev", "inductive", "opaque") and d.get("informal_name") and d.get("informal_description"):
                rows.append({"name": ".".join(d["name"]), "informal_name": d["informal_name"], "informal_description": d["informal_description"]})
    picked, seen = [], set()
    def take(candidates, k):
        for r in candidates:
            if k <= 0:
                return
            if r["name"] not in seen:
                seen.add(r["name"]); picked.append(r); k -= 1
    take(sorted(rows, key=lambda r: -len(text_of(r))), n // 3)
    take(sorted(rows, key=lambda r: -latex(text_of(r))), n // 3)
    take(random.Random(seed).sample(rows, min(len(rows), 4 * n)), n - len(picked))
    return picked


def texts_for(rows: list[dict], n_queries: int, seed: int = 0) -> tuple[list[str], list[str]]:
    """The queries (the six pairs', then the titles of n_queries sampled rows, with LeanSearch's instruction) and the
    descriptions (the six pairs', then every sampled row's)."""
    titles = [r["informal_name"] for r in random.Random(seed).sample(rows, min(n_queries, len(rows)))]
    queries = [f"Instruct: {TASK}\nQuery: {q}" for q in [q for q, _ in PAIRS] + titles]
    return queries, [d for _, d in PAIRS] + [text_of(r) for r in rows]


def unit(v: np.ndarray) -> np.ndarray:
    v = v[:, :DIMS]
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


def compare(v16: np.ndarray, v32: np.ndarray, n_queries: int) -> dict:
    """float16 against float32, both unit rows, the first n_queries of them queries and the rest descriptions."""
    cos = (v16 * v32).sum(axis=1)
    s16, s32 = v16[:n_queries] @ v16[n_queries:].T, v32[:n_queries] @ v32[n_queries:].T
    top1_diff = int((s16.argmax(axis=1) != s32.argmax(axis=1)).sum())
    k = min(10, s16.shape[1])
    t16, t32 = np.argsort(-s16, axis=1)[:, :k], np.argsort(-s32, axis=1)[:, :k]
    overlap = float(np.mean([len(set(a) & set(b)) / k for a, b in zip(t16, t32)]))
    return {"min_cosine_to_float32": round(float(cos.min()), 6), "p1_cosine_to_float32": round(float(np.percentile(cos, 1)), 6),
            "top1_differs": top1_diff, "top10_overlap": round(overlap, 4)}


def verdict(out: dict) -> list[str]:
    """What failed, in words; empty when everything passed."""
    failed = []
    if not out["finite"]:
        failed.append("a non-finite value")
    if out["headroom"] < HEADROOM:
        failed.append(f"largest activation {out['max_activation']} in {out['where']}: less than {HEADROOM}x below float16's {F16_MAX:.0f}")
    if not all(out["retrieval"]):
        failed.append("a hand-written query not nearest its own description")
    if "min_cosine_to_float32" in out:
        if out["min_cosine_to_float32"] < MIN_COS:
            failed.append(f"cosine to float32 {out['min_cosine_to_float32']} < {MIN_COS}")
        if out["top1_differs"] > MAX_TOP1_DIFF:
            failed.append(f"first result differs from float32 for {out['top1_differs']} queries")
        if out["top10_overlap"] < MIN_TOP10:
            failed.append(f"first ten shared with float32 {out['top10_overlap']} < {MIN_TOP10}")
    return failed


def ask(texts: list[str]) -> tuple[np.ndarray, float, str]:
    vectors, top, where = [], 0.0, ""
    for i in range(0, len(texts), BATCH):
        req = urllib.request.Request(URL, data=json.dumps({"model": "x", "input": texts[i:i + BATCH], "stats": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            body = json.loads(r.read())
        vectors += [d["embedding"] for d in sorted(body["data"], key=lambda d: d["index"])]
        m = float(body["max_abs"])
        if m > top:
            top, where = m, body["where"]
    return np.array(vectors, dtype=np.float64), top, where


def arg(name: str, default: str | None) -> str | None:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main() -> int:
    corpus = arg("--corpus", None)
    rows = sample(Path(corpus), int(arg("--sample", "200"))) if corpus else []
    queries, docs = texts_for(rows, int(arg("--queries", "50")))
    raw, top, where = ask(queries + docs)
    out = {"texts": len(queries) + len(docs), "queries": len(queries), "finite": bool(np.isfinite(raw).all()),
           "max_activation": round(top, 1), "where": where, "headroom": round(F16_MAX / top, 2) if top else float("inf")}
    v = unit(raw)
    sims = v[: len(PAIRS)] @ v[len(queries): len(queries) + len(PAIRS)].T
    out["retrieval"] = [int(np.argmax(row)) == i for i, row in enumerate(sims)]
    out["margins"] = [round(float(row[i] - np.max(np.delete(row, i))), 4) for i, row in enumerate(sims)]
    if "--reference" in sys.argv:
        import embed_service as es
        tok, net, device = es.load(dtype="float32", device="cpu")
        texts = queries + docs
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))     # batches of like length: little padding
        ref = np.zeros_like(raw)
        for j in range(0, len(order), 8):
            idx = order[j:j + 8]
            ref[idx] = np.array(es.embed(tok, net, device, [texts[i] for i in idx]), dtype=np.float64)
        out.update(compare(v, unit(ref), len(queries)))
    failed = verdict(out)
    print(json.dumps({"ok": not failed, "failed": failed, **out}))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
