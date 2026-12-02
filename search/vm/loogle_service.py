#!/usr/bin/env python3
"""Loogle over the pinned Mathlib, as a small HTTP service on a machine the author controls. Standard library only.

    GET /info                 {"mathlibRev", "toolchain", "loogleRev", "ready", "queries", "restarts"}
    GET /loogle?q=<query>     {"hits": [{"name", "type", "module", "doc"}], "count", "error", "suggestions", "seconds", "mathlibRev"}

One `loogle --interactive --json` process holds the index in memory; queries are fed to it one at a time, and a query that
does not answer within QUERY_TIMEOUT_S kills and restarts it. It listens on 127.0.0.1 only: the workspace runs on the same
machine or reaches it through an SSH tunnel of the author's. Loogle elaborates the query as Lean text, which a model may have written, so the systemd unit
(deploy.sh) lets this service and its child speak to localhost only and write nowhere.
"""

import json
import os
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOOGLE = os.environ.get("STEVIN_LOOGLE_BIN", "loogle")
REV, TOOLCHAIN = os.environ.get("STEVIN_MATHLIB_REV", ""), os.environ.get("STEVIN_TOOLCHAIN", "")
PORT = int(os.environ.get("STEVIN_LOOGLE_PORT", "8088"))
QUERY_TIMEOUT_S, START_TIMEOUT_S, MAX_QUERY, MAX_HITS = 30.0, 300.0, 400, 40


class Loogle:
    def __init__(self):
        self.lock, self.proc, self.queries, self.restarts = threading.Lock(), None, 0, 0
        try:
            self.rev = (Path.home() / ".stevin-search-deploy" / "loogle.rev").read_text().strip()
        except OSError:
            self.rev = ""

    def _start(self):
        self.proc = subprocess.Popen([LOOGLE, "--interactive", "--json", "--index-mode", "read", "--max-results", str(MAX_HITS)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.restarts += 1
        # It says "Loogle is ready." once the index is loaded, and only then answers. Read that line here: taken for the first
        # answer it puts every reply one query behind.
        if self._line(START_TIMEOUT_S) is None:
            self.proc.kill()

    def _line(self, timeout: float) -> str | None:
        got: list[str] = []
        reader = threading.Thread(target=lambda: got.append(self.proc.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout)
        return got[0] if got and got[0] else None

    def ask(self, q: str) -> dict:
        q = " ".join(q.split())
        if not q or len(q) > MAX_QUERY:
            return {"error": f"a query of 1 to {MAX_QUERY} characters, on one line"}
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            if self.proc.poll() is not None:
                return {"error": "loogle did not start"}
            t0 = time.monotonic()
            try:
                self.proc.stdin.write(q + "\n")
                self.proc.stdin.flush()
            except OSError:
                self.proc.kill()
                return {"error": "loogle went away; asked again it will be restarted"}
            line = self._line(QUERY_TIMEOUT_S)
            while line is not None and not line.lstrip().startswith("{"):        # anything that is not an answer is not taken for one
                line = self._line(QUERY_TIMEOUT_S)
            if line is None:
                self.proc.kill()                        # the next query starts a fresh one; a late answer can never be read as the next one's
                return {"error": f"no answer within {QUERY_TIMEOUT_S:.0f} s", "seconds": round(time.monotonic() - t0, 2)}
            self.queries += 1
        try:
            d = json.loads(line)
        except ValueError:
            return {"error": "loogle's answer was not JSON"}
        hits = [{"name": h.get("name"), "type": " ".join(str(h.get("type") or "").split())[:700], "module": h.get("module"),
                 "doc": " ".join(str(h.get("doc") or "").split())[:400]} for h in (d.get("hits") or [])[:MAX_HITS]]
        return {"hits": hits, "count": d.get("count", len(hits)), "error": d.get("error"), "suggestions": (d.get("suggestions") or [])[:5],
                "seconds": round(time.monotonic() - t0, 2), "mathlibRev": REV}


LOOGLE_PROC = Loogle()


class Handler(BaseHTTPRequestHandler):
    server_version = "stevin-loogle"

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
        if u.path == "/info":
            return self.reply(200, {"mathlibRev": REV, "toolchain": TOOLCHAIN, "loogleRev": LOOGLE_PROC.rev, "queries": LOOGLE_PROC.queries,
                                    "restarts": LOOGLE_PROC.restarts, "ready": LOOGLE_PROC.proc is not None and LOOGLE_PROC.proc.poll() is None})
        if u.path == "/loogle":
            q = (urllib.parse.parse_qs(u.query).get("q") or [""])[0]
            out = LOOGLE_PROC.ask(q)
            return self.reply(200 if "hits" in out else 400, out)
        self.reply(404, {"error": "routes: /info, /loogle?q="})


if __name__ == "__main__":
    threading.Thread(target=lambda: LOOGLE_PROC.ask("Nat.succ_le_iff"), daemon=True).start()       # load the index before the first caller waits for it
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
