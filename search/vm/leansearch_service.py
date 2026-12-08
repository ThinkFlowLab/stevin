#!/usr/bin/env python3
"""The self-hosted LeanSearch as a small HTTP service on a GPU machine the author controls. Standard library and numpy.

    GET /info                  {"built", "declarations", "ours", "published", "model", "dims", "mathlibRev"}
    GET /search?q=<English>&k= {"hits": [{"name", "kind", "module", "sig", "informal_name", "informal_description", "source", "score"}], "mathlibRev"}

The query is embedded by the embedding service on this machine (with the instruction the model wants for a query), and the
answer is the k nearest descriptions by cosine: one matrix product over the whole index. Every name in the index exists at
the pinned Mathlib revision (leansearch_index.py took only names Lean itself listed). It listens on 127.0.0.1 only, and the
systemd unit lets it speak to localhost and nothing else.
"""

import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import numpy as np
except ImportError:          # the workspace's tests read `title_bonus` and need no index
    np = None

DIR = Path(os.environ.get("STEVIN_LEANSEARCH_DIR", str(Path.home() / "stevin-search" / "leansearch" / "index")))
PORT = int(os.environ.get("STEVIN_LEANSEARCH_PORT", "8090"))
REV = os.environ.get("STEVIN_MATHLIB_REV", "")
EMBED_URL, MODEL = os.environ.get("STEVIN_EMBED_URL", "http://127.0.0.1:8002/v1/embeddings"), "qwen3-embedding-8b"
TASK = "Given a mathematical statement or the name of a theorem, in natural language, retrieve the Lean 4 Mathlib declaration that states it"
MAX_QUERY, MAX_K = 1200, 40
POOL, TITLE_WEIGHT = 300, 0.12      # the cosines of near neighbours lie within 0.05 of each other: a title that is the query decides among them
_STOP = frozenset("a an and as at by for from in is of on or over the to with s theorem lemma".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{2,}", text.lower()) if w not in _STOP}      # one letter is a variable, not a word


def title_bonus(query: str, title: str) -> float:
    """How much of the query is the declaration's English title, 0 to 1 (Jaccard over the telling words). A query that is a
    name ("mean value theorem") loses to four variants of Darboux's theorem by cosine alone; a query that is a
    whole statement shares few words with any title and is left to the embedding."""
    q, t = _words(query), _words(title)
    return len(q & t) / len(q | t) if q and t else 0.0


class Index:
    def __init__(self):
        self.lock, self.loaded, self.vectors, self.meta, self.info = threading.Lock(), None, None, [], {}

    def load(self):
        stamp = (DIR / "info.json").stat().st_mtime
        with self.lock:
            if self.loaded != stamp:                # a rebuilt index is picked up without a restart
                self.vectors = np.load(DIR / "vectors.npy").astype(np.float32)
                self.meta = [json.loads(l) for l in (DIR / "meta.jsonl").open(encoding="utf-8")]
                self.info = json.loads((DIR / "info.json").read_text())
                self.loaded = stamp
        return self

    def search(self, q: str, k: int) -> dict:
        q = " ".join(q.split())[:MAX_QUERY]
        if not q:
            return {"error": "an English query in q"}
        t0 = time.monotonic()
        req = urllib.request.Request(EMBED_URL, data=json.dumps({"model": MODEL, "input": [f"Instruct: {TASK}\nQuery: {q}"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            v = np.array(json.loads(r.read())["data"][0]["embedding"], dtype=np.float32)[: self.info["dims"]]
        v /= max(float(np.linalg.norm(v)), 1e-9)
        scores = self.vectors @ v
        pool = np.argpartition(-scores, min(max(k, POOL), len(scores) - 1))[:max(k, POOL)]
        ranked = sorted(((float(scores[i]) + TITLE_WEIGHT * title_bonus(q, self.meta[i].get("informal_name") or ""), int(i)) for i in pool), reverse=True)[:k]
        return {"hits": [{**self.meta[i], "score": round(float(scores[i]), 4), "ranked": round(r, 4)} for r, i in ranked], "seconds": round(time.monotonic() - t0, 3), "mathlibRev": REV}


INDEX = Index()


class Handler(BaseHTTPRequestHandler):
    server_version = "stevin-leansearch"

    def log_message(self, *a):
        pass

    def reply(self, status: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        p = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            idx = INDEX.load()
            if u.path == "/info":
                return self.reply(200, {**idx.info, "mathlibRev": REV})
            if u.path == "/search":
                k = max(1, min(int(p["k"]) if p.get("k", "").isdigit() else 10, MAX_K))
                out = idx.search(p.get("q", ""), k)
                return self.reply(200 if "hits" in out else 400, out)
        except Exception as e:  # noqa: BLE001
            return self.reply(503, {"error": f"{type(e).__name__}: {e}"})
        self.reply(404, {"error": "routes: /info, /search?q=&k="})


if __name__ == "__main__":
    if len(sys.argv) > 1:
        DIR = Path(sys.argv[1])
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
