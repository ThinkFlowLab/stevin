"""The corpus's way out: a client of the egress gateway (proxy/egress.py). Nothing in corpus/ or agents/ opens a
connection to the outside itself. Errors are values."""

from __future__ import annotations

import json
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# What a typed refusal of the gateway says beside its words: the reason's name, and what to do better (proxy/research.py).
TYPED = ("ask", "reason", "component", "limit", "length", "use", "redirectedTo", "retryAfter")


def limits() -> dict:
    """What a query may be, from the gateway's own configuration."""
    return {"max_query_chars": int(tomllib.loads((ROOT / "config" / "egress.toml").read_text())["gateway"].get("max_query_chars", 160))}


class Egress:
    def __init__(self, url: str | None = None, token: str | None = None):
        from server.config import egress_port
        full = tomllib.loads((ROOT / "config" / "egress.toml").read_text())
        cfg = full["gateway"]
        self.url = (url or f"http://{cfg.get('host', '127.0.0.1')}:{egress_port(full)}").rstrip("/")
        self.token_file = ROOT / cfg["token_file"]
        self._token = token

    @property
    def token(self) -> str:
        if self._token is None:
            self._token = self.token_file.read_text().strip() if self.token_file.exists() else ""
        return self._token

    def get(self, path: str, params: dict, timeout: float = 150, headers: dict | None = None) -> dict:
        """{"status", "body": bytes, "type", "url": the upstream URL} or {"status": None, "error"}."""
        req = urllib.request.Request(f"{self.url}{path}?{urllib.parse.urlencode(params)}",
                                     headers={"Authorization": f"Bearer {self.token}", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return {"status": r.status, "body": r.read(), "type": r.headers.get("Content-Type", ""), "url": r.headers.get("X-Upstream-Url"),
                        "cached": r.headers.get("X-Egress-Cache") == "hit"}
        except urllib.error.HTTPError as e:
            body = e.read()
            try:
                said = json.loads(body)
                reason = said.get("error")
            except (ValueError, AttributeError):
                said, reason = {}, body[:200].decode("utf-8", "replace")
            if said.get("reason") in ("consent", "zone"):       # the Chair's notice (R-107), where a page's driver is listening
                from server import consent
                consent.refused(str(said.get("component")))
            # "paused" and "capped": the gateway answered by itself and sent nothing (its traffic control); the page says so
            return {"status": e.code, "body": b"", "error": reason or str(e.reason), "url": e.headers.get("X-Upstream-Url"),
                    "paused": bool(said.get("paused")), "capped": bool(said.get("capped")), "refused": bool(said.get("refused")),
                    **({k: said[k] for k in TYPED if said.get(k) is not None})}
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return {"status": None, "body": b"", "error": f"egress gateway unreachable: {type(e).__name__}: {e}"}

    def search(self, service: str, q: str, n: int = 5) -> dict:
        return self.get("/search", {"service": service, "q": q, "max": n})

    def paper(self, service: str, ident: str, what: str = "pdf", n: int | None = None) -> dict:
        return self.get("/paper", {"service": service, "id": ident, "what": what, **({"max": n} if n else {})})

    def file(self, service: str, name: str, timeout: float = 1800) -> dict:
        """A dataset file of a fixed record (config/egress.toml names the record; the caller names the file only)."""
        return self.get("/paper", {"service": service, "id": name, "what": "file"}, timeout=timeout)

    def fetch_url(self, url: str, timeout: float = 300) -> dict:
        """A page's paper by its URL: the workspace server only, with its own token; a host the author has not
        allowed comes back 403 with `ask`, the host to ask about."""
        f = ROOT / tomllib.loads((ROOT / "config" / "egress.toml").read_text())["gateway"].get("server_token_file", "proxy/.egress-server-token")
        token = f.read_text().strip() if f.exists() else ""
        return self.get("/fetch", {"service": "papers", "url": url}, timeout=timeout, headers={"X-Server-Token": token})

    def fetch_web(self, url: str, timeout: float = 300) -> dict:
        """A work out of copyright at a URL a web search found: the agents' own token, the `web` service, under
        the consent to web research; the gateway checks the URL, follows redirects over https only."""
        return self.get("/fetch", {"service": "web", "url": url}, timeout=timeout)

    def read_page(self, url: str, job: str = "", timeout: float = 400) -> dict:
        """A page of the web for the research task (R-275), with the task's own token. A refusal comes back with its `reason`
        and what to do better, never as an empty page: the task tells its model."""
        f = ROOT / tomllib.loads((ROOT / "config" / "egress.toml").read_text())["gateway"].get("research_token_file", "proxy/.egress-research-token")
        token = f.read_text().strip() if f.exists() else ""
        return self.get("/fetch", {"service": "research", "url": url}, timeout=timeout, headers={"X-Research-Token": token, "X-Job": job})

    def _server_token(self) -> str:
        f = ROOT / tomllib.loads((ROOT / "config" / "egress.toml").read_text())["gateway"].get("server_token_file", "proxy/.egress-server-token")
        return f.read_text().strip() if f.exists() else ""

    def fetch_page(self, url: str, timeout: float = 400) -> dict:
        """A source of a page at a URL on no repository host (R-289): the research fetch route (R-275) with the workspace
        server's token, after the mathematician's tap. A refusal comes back with its `reason` and what to use instead."""
        return self.get("/fetch", {"service": "research", "url": url}, timeout=timeout, headers={"X-Server-Token": self._server_token()})

    def repo(self, service: str, kind: str, owner: str, repo: str, *, commit: str | None = None, ref: str | None = None,
             path: str | None = None, timeout: float = 600) -> dict:
        """A repository host's file or archive at a commit, or the commit a ref is at (R-289): the workspace server only."""
        params = {"service": service, "kind": kind, "owner": owner, "repo": repo,
                  **{k: v for k, v in (("commit", commit), ("ref", ref), ("path", path)) if v}}
        return self.get("/repo", params, timeout=timeout, headers={"X-Server-Token": self._server_token()})

    def stats(self) -> dict:
        r = self.get("/stats", {}, timeout=3)
        try:
            return json.loads(r["body"]) if r.get("status") == 200 else {"error": r.get("error")}
        except ValueError:
            return {"error": "bad stats"}
