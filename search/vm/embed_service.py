#!/usr/bin/env python3
"""The embedding model of the self-hosted LeanSearch on a hosted installation's worker.

    POST /v1/embeddings  {"model": <ignored>, "input": [text, …]}  ->  {"data": [{"index", "embedding"}], "model"}
                         with "stats": true also {"max_abs", "where"}: the largest activation anywhere in the network
                         (every module's output and every linear layer's input, one text at a time, so no padding),
                         for embed_check.py to say how far float16's 65 504 is
    GET  /health         {"model", "dtype", "device", "capability"}

A GPU machine with Docker runs Qwen3-Embedding-8B in vLLM's container (search/vm/docker-compose.yml); the worker has no Docker and a Turing
GPU (a TITAN RTX, compute capability 7.5, no bfloat16), so the same model runs here in transformers, in float16 unless
STEVIN_EMBED_DTYPE says otherwise, with the pooling vLLM uses for it: the last token's hidden state. leansearch_index.py and
leansearch_service.py call it as they call the container (the first 1024 dimensions, normalised by the caller). One batch at
a time on the GPU; requests queue. 127.0.0.1 only, and the systemd unit lets it speak to localhost and nothing else.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import torch
from transformers import AutoModel, AutoTokenizer

MODEL = os.environ.get("STEVIN_EMBED_MODEL", "Qwen/Qwen3-Embedding-8B")
DTYPE = os.environ.get("STEVIN_EMBED_DTYPE", "float16")
PORT = int(os.environ.get("STEVIN_EMBED_PORT", "8002"))
MAX_TOKENS = int(os.environ.get("STEVIN_EMBED_MAX_TOKENS", "640"))      # leansearch_index.text_of cuts at 1 800 characters
MAX_BATCH = 64


def load(model: str = MODEL, dtype: str = DTYPE, device: str | None = None):
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(model, padding_side="left")
    net = AutoModel.from_pretrained(model, torch_dtype=getattr(torch, dtype)).to(device).eval()
    return tok, net, device


@torch.inference_mode()
def embed(tok, net, device: str, texts: list[str]) -> list[list[float]]:
    """The last token's hidden state of each text (left padding, so the last position is every text's last token), as
    float32 lists; not normalised, as vLLM's are not truncated before the caller normalises."""
    batch = tok(texts, padding=True, truncation=True, max_length=MAX_TOKENS, return_tensors="pt").to(device)
    out = net(**batch).last_hidden_state[:, -1].float()
    if not torch.isfinite(out).all():
        raise ValueError(f"a non-finite embedding in {DTYPE}: run with STEVIN_EMBED_DTYPE=float32, or a smaller model")
    return out.cpu().tolist()


@torch.inference_mode()
def embed_with_stats(tok, net, device: str, texts: list[str]) -> tuple[list[list[float]], float, str]:
    """As embed, one text at a time, with the largest absolute activation seen in any module (an infinity or a NaN counts
    as infinite) and the module it was seen in. Slower; for the check, not for the index."""
    top = {"max": 0.0, "where": ""}

    def seen(name: str, t) -> None:
        if isinstance(t, tuple):
            t = t[0] if t else None
        if not isinstance(t, torch.Tensor) or not t.is_floating_point() or t.numel() == 0:
            return
        m = t.detach().abs().amax().float().item()
        m = float("inf") if m != m else m          # NaN
        if m > top["max"]:
            top["max"], top["where"] = m, name

    hooks = []
    for name, mod in net.named_modules():
        hooks.append(mod.register_forward_hook(lambda _m, _i, out, name=name: seen(name, out)))
        if isinstance(mod, torch.nn.Linear):
            hooks.append(mod.register_forward_pre_hook(lambda _m, inp, name=name: seen(name + " (input)", inp)))
    try:
        vectors = []
        for t in texts:
            batch = tok([t], truncation=True, max_length=MAX_TOKENS, return_tensors="pt").to(device)
            vectors.append(net(**batch).last_hidden_state[0, -1].float().cpu().tolist())
    finally:
        for h in hooks:
            h.remove()
    return vectors, top["max"], top["where"]


class Handler(BaseHTTPRequestHandler):
    server_version = "stevin-embed"

    def log_message(self, *a):
        pass

    def reply(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/health"):
            s = self.server
            cap = ".".join(map(str, torch.cuda.get_device_capability())) if s.device == "cuda" else None
            return self.reply(200, {"model": MODEL, "dtype": DTYPE, "device": s.device, "capability": cap})
        self.reply(404, {"error": "routes: POST /v1/embeddings, GET /health"})

    def do_POST(self):  # noqa: N802
        if not self.path.startswith("/v1/embeddings"):
            return self.reply(404, {"error": "POST /v1/embeddings"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            texts = body.get("input")
            texts = [texts] if isinstance(texts, str) else texts
            if not (isinstance(texts, list) and texts and all(isinstance(t, str) for t in texts)) or len(texts) > MAX_BATCH:
                return self.reply(400, {"error": f"input: 1 to {MAX_BATCH} strings"})
            s = self.server
            if body.get("stats"):
                with s.lock:
                    vectors, top, where = embed_with_stats(s.tok, s.net, s.device, texts)
                return self.reply(200, {"data": [{"index": i, "embedding": v} for i, v in enumerate(vectors)], "model": MODEL,
                                        "max_abs": top if top != float("inf") else "inf", "where": where})
            with s.lock:
                vectors = embed(s.tok, s.net, s.device, texts)
            self.reply(200, {"data": [{"index": i, "embedding": v} for i, v in enumerate(vectors)], "model": MODEL})
        except Exception as e:  # noqa: BLE001
            self.reply(500, {"error": f"{type(e).__name__}: {e}"})


def main() -> None:
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.tok, srv.net, srv.device = load()
    srv.lock = threading.Lock()
    srv.serve_forever()


if __name__ == "__main__":
    main()
