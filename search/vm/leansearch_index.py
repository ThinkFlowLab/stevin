#!/usr/bin/env python3
"""The self-hosted LeanSearch index, built on a GPU machine the author controls. Standard library and numpy.

    python3 leansearch_index.py build <constants.jsonl> <published corpus.jsonl> <our descriptions.jsonl> <out dir>
    python3 leansearch_index.py names <published corpus.jsonl> <names.tsv>
        each declaration of the published corpus as its full name, a tab and its kind (search/data/names.tsv.gz)

A declaration is found by the embedding of its English description. Descriptions: the LeanSearch project's published corpus
(Mathlib v4.28.0-rc1, Apache-2.0) for every declaration it covers that still exists at our revision, and ours
(search/describe.py on this machine) for the rest; each row says which (`source`), so all of them can be redone later. Only
names in `constants.jsonl`, Lean's own list of what exists at the pinned revision, are indexed, with Lean's signature.
Embedded by Qwen3-Embedding-8B on this machine (LeanSearch v2's model), truncated to DIMS and normalised (the
model is trained for that), stored as float16. Resumable: embedded chunks are kept and not embedded again.
"""

import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:                                # where the index is built; the tests read `rows` without it
    import numpy as np
except ModuleNotFoundError:         # pragma: no cover
    np = None

EMBED_URL, MODEL, DIMS, CHUNK, BATCH, THREADS = "http://127.0.0.1:8002/v1/embeddings", "qwen3-embedding-8b", 1024, 8192, 32, 12
KINDS = {"theorem", "def", "inductive", "opaque", "axiom", "definition", "abbrev", "structure", "class"}


def embed(texts: list[str]):
    req = urllib.request.Request(EMBED_URL, data=json.dumps({"model": MODEL, "input": texts}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read())["data"]
    v = np.array([d["embedding"] for d in sorted(data, key=lambda d: d["index"])], dtype=np.float32)[:, :DIMS]
    return (v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)).astype(np.float16)


def text_of(row: dict) -> str:
    return f"{row['informal_name']}. {row['informal_description']}"[:1800]


def rows(constants: Path, published: Path, ours: Path) -> list[dict]:
    exists = {}
    with constants.open(encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            exists[c["name"]] = c
    out, seen = [], set()
    def take(name, informal_name, description, source, model=None):
        c = exists.get(name)
        if c is None or name in seen or c.get("kind") not in KINDS or not informal_name or not description:
            return
        seen.add(name)
        out.append({"name": name, "kind": c["kind"], "module": c["module"], "sig": " ".join((c.get("sig") or "").split())[:700],
                    "informal_name": informal_name, "informal_description": description, "source": source, **({"model": model} if model else {})})
    mine = []
    if ours.exists():
        with ours.open(encoding="utf-8") as f:
            mine = [json.loads(line) for line in f if line.strip()]
    covered = {d["name"] for d in mine}             # ours win: written for this very revision
    # the published ones first and ours after them, so that ours arriving later leaves the embedded chunks before them as they are
    with published.open(encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            name = ".".join(d["name"])
            if name not in covered and d.get("kind") in ("theorem", "definition", "abbrev", "inductive", "opaque"):
                take(name, d.get("informal_name"), d.get("informal_description"), "published")
    for d in mine:
        take(d["name"], d["informal_name"], d["informal_description"], "ours", d.get("model"))
    return out


def reusable(index: Path) -> tuple[dict, "np.ndarray"] | None:
    """{text: row} and the vectors of a built index, so that a rebuild for another Mathlib revision embeds only what is
    new: the text embedded is a declaration's informal name and description, which do not depend on the
    revision; a full build takes hours of the GPU."""
    try:
        vecs = np.load(index / "vectors.npy", mmap_mode="r")
        with (index / "meta.jsonl").open(encoding="utf-8") as f:
            texts = [text_of(json.loads(line)) for line in f if line.strip()]
    except (OSError, ValueError):
        return None
    if len(texts) != len(vecs):
        return None
    return {t: i for i, t in enumerate(texts)}, vecs


def build(constants: Path, published: Path, ours: Path, out: Path, log=print, reuse: Path | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    old = reusable(reuse) if reuse else None
    reused = 0
    all_rows = rows(constants, published, ours)
    log(f"{len(all_rows)} declarations with a description ({sum(r['source'] == 'ours' for r in all_rows)} ours); embedding in chunks of {CHUNK}")
    (out / "meta.building.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in all_rows), encoding="utf-8")
    parts = []
    for i in range(0, len(all_rows), CHUNK):
        part = out / f"chunk-{i // CHUNK:04d}.npy"
        chunk = all_rows[i:i + CHUNK]
        key = out / f"chunk-{i // CHUNK:04d}.names"
        names = "\n".join(r["name"] + "\t" + r["source"] for r in chunk)
        if not (part.exists() and key.exists() and key.read_text(encoding="utf-8") == names):       # a chunk whose rows changed is embedded again
            texts = [text_of(r) for r in chunk]
            vec: list = [None] * len(texts)
            if old is not None:
                for j, t in enumerate(texts):
                    if t in old[0]:
                        vec[j] = np.asarray(old[1][old[0][t]])
                reused += sum(v is not None for v in vec)
            todo = [j for j, v in enumerate(vec) if v is None]
            batches = [[texts[j] for j in todo[b:b + BATCH]] for b in range(0, len(todo), BATCH)]
            with ThreadPoolExecutor(THREADS) as pool:
                got = list(pool.map(embed, batches))
            for j, v in zip(todo, (row for g in got for row in g)):
                vec[j] = v
            np.save(part, np.stack(vec).astype(np.float16) if vec else np.zeros((0, DIMS), np.float16))
            key.write_text(names, encoding="utf-8")
            log(f"  chunk {i // CHUNK + 1} of {-(-len(all_rows) // CHUNK)} embedded ({time.time() - t0:.0f} s)")
        parts.append(np.load(part))
    np.save(out / "vectors.npy", np.concatenate(parts))
    (out / "meta.building.jsonl").replace(out / "meta.jsonl")
    info = {"built": time.strftime("%Y-%m-%d %H:%M"), "declarations": len(all_rows), "ours": sum(r["source"] == "ours" for r in all_rows),
            "published": sum(r["source"] == "published" for r in all_rows), "model": MODEL, "dims": DIMS, "seconds": round(time.time() - t0),
            "reused": reused}
    (out / "info.json").write_text(json.dumps(info))
    log(f"leansearch index: {info}")
    return info


def write_names(corpus: Path, out: Path) -> int:
    """`names`: one line per declaration of the published corpus, its name's parts joined by dots, a tab, its kind."""
    n = 0
    with corpus.open() as src, out.open("w") as dst:
        for line in src:
            d = json.loads(line)
            dst.write(".".join(d["name"]) + "\t" + d["kind"] + "\n")
            n += 1
    return n


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "names":
        write_names(Path(sys.argv[2]), Path(sys.argv[3]))
    elif len(sys.argv) in (6, 8) and sys.argv[1] == "build" and (len(sys.argv) == 6 or sys.argv[6] == "--reuse"):
        build(*(Path(a) for a in sys.argv[2:6]), reuse=Path(sys.argv[7]) if len(sys.argv) == 8 else None)
    else:
        print(__doc__)
