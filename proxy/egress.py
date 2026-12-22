"""Egress gateway: the one door through which the Librarian asks the outside world (R-18).

  GET /search?service=arxiv|zbmath|s2|crossref&q=<keywords>&max=<1..10>
  GET /paper?service=arxiv&id=<identifier>&what=pdf|abstract
  GET /paper?service=zenodo&id=<file name>&what=file          a dataset file of a fixed record, for a manual index build
  GET /paper?service=arxiv&id=<id>&what=source                a paper's LaTeX source
  GET /paper?service=crossref&id=<DOI>&what=work               one Crossref record
  GET /paper?service=releases&id=<owner/name>&what=releases     Stevin's published releases, for the check for updates
  GET /fetch?service=papers&url=<https URL>                    a page's paper by its URL: the server's token only, and
                                                               only a host the author allowed
  GET /fetch?service=web&url=<https URL>       a work out of copyright at a page a web search found
  GET /fetch?service=research&url=<URL>        a page of the web, for web research: proxy/research.py, its callers and bounds
  GET /stats                                   requests today, per service, and of the research route per host

The caller supplies a URL to /fetch alone (R-64), whose routes are the three above. A page's paper is fetched for the
workspace server only (a token no driver holds), when the mathematician named it by its URL, from a host the mathematician
allowed by name (config/consent.toml [papers] domains); its redirects stay among those hosts. Everywhere else the caller names a service and gives a short query or an identifier; the upstream URL is
built here from config/egress.toml. That is what keeps a page's content from being posted somewhere: what can leave is
at most `max_query_chars` characters of keywords from a restricted alphabet (no `$`, no backslash, no braces: not a
formula, not a paragraph), to one of a few scholarly hosts, by GET, without a body or a cookie, and every request is
written to logs/egress.jsonl and shown on the page as a `lookup` event. Redirects are followed only to a host of the
same service. Responses are capped in size and checked for their content type. Requests need the bearer token of
proxy/.egress-token. Standard library only, like the broker beside it.
"""

from __future__ import annotations

import base64
import email.utils
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:          # run as `python3 proxy/egress.py`: server/consent.py is stdlib too
    sys.path.insert(0, str(ROOT))
CACHED_MARK = ";cached"        # fetch() marks a cached answer on its content type; the handler turns it into a header
QUERY_OK = re.compile(r"^[\w .,:;'()\-+/=<>*|]+$", re.UNICODE)       # words, digits, spaces and a little punctuation


def load_config(path: Path | None = None) -> dict:
    with (path or ROOT / "config" / "egress.toml").open("rb") as f:
        return tomllib.load(f)


def with_local(cfg: dict, local: dict) -> dict:
    """config/egress.toml with the installation's `[egress]` of config/endpoints(.local).toml over it (a restricted
    zone's): `user_agent` in place of the gateway's, which names a person, and `off`, services the gateway does
    not offer there at all."""
    out = {**cfg, "gateway": dict(cfg.get("gateway") or {}), "services": dict(cfg.get("services") or {})}
    if local.get("user_agent"):
        out["gateway"]["user_agent"] = str(local["user_agent"])
    for name in local.get("off") or []:
        out["services"].pop(str(name), None)
    return out


def query_refusal(q: object, max_chars: int, sentence: bool = False) -> dict | None:
    """Why a query may not leave, typed ({"error", "refused", "reason", …}), or None. Keywords only: short, and from an alphabet
    that cannot carry a formula or a file. A service that takes a sentence (`query = "sentence"`, under web research alone) is
    held to the length, the one ground there (R-276), and to one line."""
    no = {"refused": True}
    if not isinstance(q, str) or not q.strip():
        return {**no, "error": "empty query", "reason": "empty"}
    if len(q) > max_chars:
        return {**no, "error": f"query longer than {max_chars} characters", "reason": "length", "limit": max_chars, "length": len(q)}
    if sentence and q.isprintable() or not sentence and QUERY_OK.match(q):
        return None
    return {**no, "reason": "characters", "error": "query may hold one line of text" if sentence else
            "query may hold words, digits, spaces and . , : ; ' ( ) - + / = < > * | only"}


def check_query(q: object, max_chars: int, sentence: bool = False) -> str | None:
    """The words of `query_refusal`, or None."""
    return (query_refusal(q, max_chars, sentence) or {}).get("error")


def build_url(cfg: dict, service: str, kind: str, *, q: str | None = None, ident: str | None = None, n: int = 5) -> tuple[str | None, str | None]:
    """(url, None) or (None, reason). The only place an upstream URL is made."""
    svc = (cfg.get("services") or {}).get(service)
    if not svc or kind not in svc or kind in ("hosts", "id_regex"):
        return None, f"no {kind} on service {service!r}"
    template = svc[kind]
    if kind == "search" and "search_json" in svc:       # the query goes in a body the gateway posts (post_body), not in the URL
        bad = check_query(q, int(cfg["gateway"].get("max_query_chars", 160)), svc.get("query") == "sentence")
        if bad:
            return None, bad
        url = template
    elif "{q}" in template:
        bad = check_query(q, int(cfg["gateway"].get("max_query_chars", 160)))
        if bad:
            return None, bad
        url = template.format(q=urllib.parse.quote(q.strip(), safe=""), max=results(svc, n))
    else:
        if not isinstance(ident, str) or not re.match(svc.get("id_regex", r"^$"), ident):
            return None, "identifier does not have the service's form"
        url = template.format(id=ident, max=results(svc, n))
    if not host_allowed(svc, url):
        return None, "the template's host is not on the service's list"      # a configuration error, caught here
    return url, None


REPO_PART = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")       # an owner or a repository's name
COMMIT = re.compile(r"^[0-9a-f]{40}$")                    # a whole commit: what a source records and fetches at
REF = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")              # a branch or a tag as one path segment, or HEAD
REPO_KINDS = ("file", "archive", "head")


def repo_url(cfg: dict, service: str, kind: str, *, owner: object, repo: object, commit: object = None, ref: object = None,
             path: object = None) -> tuple[str | None, str | None]:
    """(url, None) or (None, reason): a repository host's URL (R-289), from its entry's template and parts each checked
    here, so that no caller makes a URL. `file` and `archive` are at a whole commit, `head` asks where a ref is."""
    svc = (cfg.get("services") or {}).get(service)
    if not svc or not svc.get("repository") or kind not in REPO_KINDS or not svc.get(kind):
        return None, f"no {kind} on a repository host {service!r}"
    if not (isinstance(owner, str) and REPO_PART.match(owner) and isinstance(repo, str) and REPO_PART.match(repo)) \
            or owner in (".", "..") or repo in (".", ".."):
        return None, "an owner and a repository of letters, digits, _ . - only"
    parts = {"owner": owner, "repo": repo, "commit": "", "ref": "", "path": ""}
    if kind in ("file", "archive"):
        if not (isinstance(commit, str) and COMMIT.match(commit)):
            return None, "a file or an archive is fetched at a whole commit (40 hexadecimal digits)"
        parts["commit"] = commit
    if kind == "file":
        segs = path.split("/") if isinstance(path, str) else []
        if not segs or len(path) > 1000 or any(not x or x in (".", "..") or any(ord(c) < 32 for c in x) for x in segs):
            return None, "a file's path of at most 1000 characters, without empty, . or .. parts"
        parts["path"] = "/".join(urllib.parse.quote(x, safe="") for x in segs)
    if kind == "head":
        if not (isinstance(ref, str) and REF.match(ref)) or ref in (".", ".."):
            return None, "a branch or a tag of letters, digits, _ . - only, or HEAD"
        parts["ref"] = urllib.parse.quote(ref, safe="")
    url = svc[kind].format(**parts)
    if not host_allowed(svc, url):
        return None, "the template's host is not on the service's list"      # a configuration error, caught here
    return url, None


def results(svc: dict, n: int) -> int:
    """How many results are asked for: at most 10, or the service's `max_results`."""
    return max(1, min(int(n), int(svc.get("max_results", 10))))


def url_problem(url: object) -> str | None:
    """Why a paper's URL may not be fetched, or None: https on its standard port, a host name, no credentials, short."""
    if not isinstance(url, str) or not url or len(url) > 2000:
        return "a URL of at most 2000 characters"
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        return "only an https URL"
    try:
        port = u.port
    except ValueError:
        return "a URL with a bad port"
    if port not in (None, 443) or u.username is not None or u.password is not None:
        return "an https URL on its standard port, without credentials"
    if not u.hostname or not re.match(r"^([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$", u.hostname):
        return "a URL with a host name, not an address"
    return None


def post_body(svc: dict, q: str, n: int) -> bytes | None:
    """The JSON body of a service that takes its search by POST (LeanSearch), made here from the query
    build_url has checked: the caller still only names a service and keywords, and the gateway alone writes what is sent."""
    template = svc.get("search_json")
    if not template:
        return None
    return template.replace("{max}", str(results(svc, n))).replace("{q}", json.dumps(q.strip())).encode()      # the query last: it may say "{max}"


def host_allowed(svc: dict, url: str) -> bool:
    """https on its standard port, no credentials, and a host of the service's list. An entry beginning with "." names a
    domain and every host under it (archive.org's downloads are served from dn710907.ca.archive.org); a
    service with `hosts_from = "any"` (a page web search found) takes any host name that url_problem accepts."""
    u = urllib.parse.urlsplit(url)
    try:
        port = u.port
    except ValueError:
        return False
    if u.scheme != "https" or u.username is not None or port not in (None, 443) or not u.hostname:
        return False
    if svc.get("hosts_from") == "any":
        return url_problem(url) is None
    hosts = set(svc.get("hosts") or [])
    return u.hostname in hosts or any(h.startswith(".") and u.hostname.endswith(h) for h in hosts)


class SameService(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to a host of the same service, over https, by GET."""

    def __init__(self, svc: dict):
        self.svc = svc

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not host_allowed(self.svc, newurl):
            raise urllib.error.HTTPError(newurl, 502, f"redirect to a host outside the service: {urllib.parse.urlsplit(newurl).hostname}", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def retry_after_seconds(value: str | None, now: float) -> float | None:
    """`Retry-After` as the server gave it: a number of seconds, or an HTTP date. None when absent or unreadable."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, email.utils.parsedate_to_datetime(value).timestamp() - now)
    except (TypeError, ValueError, IndexError):
        return None


class Gateway:
    """Every request to the outside passes here, so this is where traffic is controlled (zbMATH's terms ask for
    "industry-standard best practices for traffic control", and arXiv refuses most requests retried in quick succession).
    Per service: one request in flight and a minimum interval between two; `Retry-After` obeyed on 429 and 503, up to
    `max_retry_after_s`, beyond which the service is paused and callers are told so at once; jittered exponential backoff
    where the server names no delay; no retry on any other refusal; a circuit breaker that pauses a service after
    `breaker_failures` failures in a row, doubling the pause up to a day while it keeps failing, and sends nothing meanwhile;
    a cache on disk, so the same question is asked once; a cap on requests per day. `clock`, `sleep` and `rng` are injected
    by the tests."""

    def __init__(self, cfg: dict, token: str, *, clock=time.time, sleep=time.sleep, rng=random.random, opener=None, consent=None,
                 server_token: str | None = None, research_token: str | None = None):
        from server.consent import Watched
        self.cfg, self.token = cfg, token
        # invariant 6: a service outside is asked only while its component is consented; read again when the
        # file changes, so a withdrawal holds from the next request
        self.consent = consent or Watched()
        self.gw = cfg["gateway"]
        self.clock, self.sleep, self.rng, self.opener = clock, sleep, rng, opener
        self.log_path = ROOT / self.gw.get("log", "logs/egress.jsonl")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_dir = ROOT / self.gw.get("cache", "proxy/cache")
        self.lock = threading.Lock()
        self.host_locks: dict[str, threading.Lock] = {}
        self.last: dict[str, float] = {}
        self.failures: dict[str, int] = {}          # consecutive, per service
        self.pauses: dict[str, float] = {}          # the length of the service's last pause, to double it
        self.paused_until: dict[str, float] = {}
        self.paused_why: dict[str, str] = {}        # what the service answered last before its pause, said beside it
        self.day, self.counts, self.cached = time.strftime("%Y-%m-%d"), {}, 0
        def kept(key: str) -> str | None:
            f = cfg["gateway"].get(key)
            return (ROOT / f).read_text().strip() if f and (ROOT / f).exists() else None
        self.server_token = server_token if server_token is not None else kept("server_token_file")
        self.research_token = research_token if research_token is not None else kept("research_token_file")
        self._domains = (None, [])
        from proxy.research import Research
        self.research = Research(self)

    def paper_domains(self) -> list[str]:
        """The author's paper domains, read again when the consent file changes (as the consent itself)."""
        from server.consent import paper_domains
        path = self.consent.path
        try:
            m = path.stat().st_mtime_ns
        except OSError:
            m = None
        if m != self._domains[0]:
            self._domains = (m, paper_domains(path))
        return self._domains[1]

    def _today(self) -> None:
        today = time.strftime("%Y-%m-%d", time.localtime(self.clock()))
        if today != self.day:
            self.day, self.counts, self.cached = today, {}, 0

    def record(self, entry: dict) -> None:
        with self.lock:
            self._today()
            if entry.get("sent", True):         # every request that went out counts towards the day's cap, the retries too
                self.counts[entry["service"]] = self.counts.get(entry["service"], 0) + int(entry.get("attempts", 1))
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def stats(self) -> dict:
        hosts = self.research.stats()
        with self.lock:
            self._today()
            now = self.clock()
            return {"hosts": hosts, "day": self.day, "requests": dict(self.counts), "total": sum(self.counts.values()), "cached": self.cached,
                    "paused": {s: round(t - now) for s, t in self.paused_until.items() if t > now},
                    "pausedWhy": {s: self.paused_why[s] for s, t in self.paused_until.items() if t > now and s in self.paused_why}}

    # ---- the cache: the same search is asked once a month, a record by its identifier once ----
    def _cache_file(self, service: str, kind: str, url: str) -> Path:       # a posted search's url carries its body after '#'
        return self.cache_dir / service / (hashlib.sha256(f"{kind}|{url}".encode()).hexdigest()[:32] + ".json")

    def _cached(self, service: str, kind: str, url: str, svc: dict) -> tuple[int, str, bytes] | None:
        days = float(svc.get("cache_days", self.gw.get("cache_days", 30))) if kind == "search" else \
            float(svc.get(f"cache_days_{kind}", svc.get("cache_days_by_id", 36500)))      # a repository's head: 0, asked each time
        p = self._cache_file(service, kind, url)
        try:
            d = json.loads(p.read_text())
            if d["status"] == 404:              # what was not there last week may be there now
                days = min(days, float(self.gw.get("cache_days_empty", 7)))
            if self.clock() - d["at"] > days * 86400:
                return None
            return d["status"], d["type"], base64.b64decode(d["body"])
        except (OSError, ValueError, KeyError):
            return None

    def _store(self, service: str, kind: str, url: str, status: int, ctype: str, body: bytes) -> None:
        if len(body) > int(self.gw.get("cache_max_bytes", 5_000_000)):      # a dataset file is kept by its caller, not here
            return
        p = self._cache_file(service, kind, url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"at": self.clock(), "url": url, "status": status, "type": ctype, "body": base64.b64encode(body).decode()}))

    def _pause(self, service: str, svc: dict, seconds: float | None = None) -> float:
        """Stop asking this service for a while: for as long as it said, else twice as long as last time, from `breaker_pause_s` up to a day."""
        if seconds is None:
            seconds = min(86400.0, max(float(svc.get("breaker_pause_s", 60)), 2 * self.pauses.get(service, 0.0)))
        self.pauses[service] = seconds
        self.paused_until[service] = self.clock() + seconds
        return seconds

    def fetch(self, service: str, kind: str, url: str, shown: str, body: bytes | None = None, svc: dict | None = None) -> tuple[int, str, bytes]:
        """(status, content type, body). Answers from the cache, or locally with 503 "paused" or 429 "capped", without a request;
        otherwise one request at a time per service, no sooner than its min_interval_s after the last. With `body` (made by
        post_body) the request is a POST of it; the cache keys on both."""
        svc = svc or self.cfg["services"][service]
        sent_body, url_only = body, url
        if body is not None:
            url = f"{url}#{body.decode()}"
        with self.lock:
            lock = self.host_locks.setdefault(service, threading.Lock())
        t0 = self.clock()
        entry = {"ts": round(t0, 3), "service": service, "kind": kind, "asked": shown, "url": url}

        def local(status: int, words: str, **flag) -> tuple[int, str, bytes]:
            self.record({**entry, "status": status, "bytes": 0, "seconds": 0.0, "sent": False, "error": words, **flag})
            return status, "application/json", json.dumps({"error": words, **flag}).encode()
        with lock:
            hit = self._cached(service, kind, url, svc)
            if hit is not None:
                with self.lock:
                    self.cached += 1
                self.record({**entry, "status": hit[0], "bytes": len(hit[2]), "seconds": 0.0, "sent": False, "cached": True})
                return hit[0], hit[1] + CACHED_MARK, hit[2]
            comp = svc.get("component", "literature")
            if comp != "setup" and svc.get("controlled") is not True and not self.consent.allows(comp):
                from server.consent import refusal
                typed = refusal(comp)
                return local(403, typed.pop("error"), **typed)
            until = self.paused_until.get(service, 0.0)
            if until > self.clock():
                return local(503, f"{service} is paused until {time.strftime('%H:%M:%S', time.localtime(until))} after {self.failures.get(service, 0)} "
                                  f"failures in a row; nothing was sent", paused=True)
            with self.lock:
                self._today()
                sent_today = self.counts.get(service, 0)
            cap = int(svc.get("max_per_day", self.gw.get("max_per_day", 500)))
            if sent_today >= cap:
                return local(429, f"{service}: the daily cap of {cap} requests is reached; nothing was sent", capped=True)
            wait = float(svc.get("min_interval_s", 1.0)) - (self.clock() - self.last.get(service, 0.0))
            if wait > 0:
                self.sleep(wait)
            opener = self.opener or urllib.request.build_opener(SameService(svc))          # no cookie processor, no proxy auth, nothing stored
            req = (urllib.request.Request(url_only, data=sent_body, method="POST", headers={
                       "User-Agent": self.gw["user_agent"], "Accept": "application/json", "Content-Type": "application/json"})
                   if sent_body is not None else
                   urllib.request.Request(url, method="GET", headers={"User-Agent": self.gw["user_agent"], "Accept": "*/*"}))
            status, ctype, body, err, after = 502, "", b"", None, None
            tries = 1 + int(svc.get("retries", 1))
            sent = 0
            for attempt in range(1, tries + 1):
                status, ctype, body, err, after = self._once(opener, req, svc)
                sent += 1
                self.last[service] = self.clock()
                if status not in (429, 503) or attempt == tries:       # only "too many" and "unavailable" are worth asking again
                    break
                if after is not None and after > float(self.gw.get("max_retry_after_s", 30)):
                    break                                               # it asked for longer than anyone should wait here: pause instead
                base = float(svc.get("min_interval_s", 1.0)) * 2 ** attempt
                self.sleep(after if after is not None else base * (0.5 + self.rng()))       # jitter: 0.5 to 1.5 of the doubling delay
            failed = status in (406, 429) or status >= 500
            if failed:
                self.failures[service] = self.failures.get(service, 0) + 1
                self.paused_why[service] = pause_reason(status, err)
                if status in (429, 503) and after is not None and after > float(self.gw.get("max_retry_after_s", 30)):
                    self._pause(service, svc, after)
                elif self.failures[service] >= int(svc.get("breaker_failures", self.gw.get("breaker_failures", 3))):
                    self._pause(service, svc)
            else:
                self.failures[service], self.pauses[service] = 0, 0.0
                if (status == 200 and not err) or status == 404:        # "nothing found" is an answer too, and is not asked again either
                    self._store(service, kind, url, status, ctype or "application/json", body)
        self.record({**entry, "status": status, "bytes": len(body), "seconds": round(self.clock() - t0, 2), "attempts": sent,
                     **({"error": err} if err else {}), **({"retryAfter": after} if after is not None else {}),
                     **({"pausedFor": round(self.paused_until[service] - self.clock())} if self.paused_until.get(service, 0) > self.clock() else {})})
        return status, ctype, body if not err else json.dumps({"error": err}).encode()

    def _once(self, opener, req, svc: dict) -> tuple[int, str, bytes, str | None, float | None]:
        try:
            with opener.open(req, timeout=float(self.gw.get("timeout_s", 60))) as r:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                cap = int(svc.get("max_bytes", 2_000_000))
                body = r.read(cap + 1)
                if len(body) > cap:
                    return 502, ctype, b"", f"response larger than {cap} bytes", None
                if ctype not in svc.get("content_types", []):
                    return 502, ctype, b"", f"unexpected content type {ctype!r}", None
                return r.status, ctype, body, None, None
        except urllib.error.HTTPError as e:
            return e.code, "", b"", str(e.reason), retry_after_seconds(e.headers.get("Retry-After") if e.headers else None, self.clock())
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return 504, "", b"", f"{type(e).__name__}: {e}", None


def pause_reason(status: int, err: str | None) -> str:
    """What a service's failure was, in a few words, for the notice beside its pause: _once answers 504 with the
    exception's name when nothing came back, 502 with what was wrong with a reply, and the service's own status otherwise."""
    if status == 504 and err and err.split(":")[0].endswith(("Error", "Timeout")):
        return f"it did not answer ({err})"[:120]
    if status == 502 and err:
        return err[:120]
    return f"it answered HTTP {status}" + (" (too many requests)" if status == 429 else "")


def handler_for(gw: Gateway):
    class Handler(BaseHTTPRequestHandler):
        server_version = "stevin-egress"

        def log_message(self, *a):          # the JSONL log is the record
            pass

        def reply(self, status: int, body: bytes, ctype: str = "application/json", extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def refuse(self, status: int, reason: str) -> None:
            self.reply(status, json.dumps({"error": reason}).encode())

        def fetch_url(self, p: dict) -> None:
            """A page's paper by its URL: the server's own token, a service whose hosts are the author's paper domains. Or
            a work out of copyright that a web search found: a service of `hosts_from = "any"`, asked by the
            Librarian with the agents' token, under the consent to web research. Or a page for web research
            (proxy/research.py), for the research task or the workspace server, each by its token."""
            svc = (gw.cfg.get("services") or {}).get(p.get("service", ""))
            if svc and svc.get("hosts_from") == "research":
                mine = {"research": (gw.research_token, "X-Research-Token"), "page": (gw.server_token, "X-Server-Token")}
                caller = next((who for who, (token, header) in mine.items() if token and self.headers.get(header) == token), None)
                if caller is None:
                    return self.refuse(401, "a page is read for the research task or the workspace server only (proxy/.egress-research-token)")
                status, ctype, answer, final = gw.research.fetch(p.get("url", ""), caller, self.headers.get("X-Job") or "")
                return self.reply(status if status in (200, 400, 403, 404, 429, 503) else 502, answer, ctype or "application/json",
                                  {"X-Upstream-Url": final} if status == 200 else {})
            if svc and svc.get("hosts_from") == "any":
                url = p.get("url", "")
                why = url_problem(url)
                if why:
                    return self.refuse(400, why)
                status, ctype, answer = gw.fetch(p["service"], "fetch", url, url[:200], None, svc=svc)
                cached = ctype.endswith(CACHED_MARK)
                return self.reply(status if status in (200, 403, 404, 429, 503) else 502, answer, ctype.removesuffix(CACHED_MARK) or "application/json",
                                  {"X-Upstream-Url": url, **({"X-Egress-Cache": "hit"} if cached else {})})
            if not gw.server_token or self.headers.get("X-Server-Token") != gw.server_token:
                return self.refuse(401, "a URL is fetched for the workspace server only (proxy/.egress-server-token)")
            if not svc or svc.get("hosts_from") != "consent":
                return self.refuse(400, "no fetch by URL on that service")
            url = p.get("url", "")
            hosts = gw.paper_domains()
            why = url_problem(url)
            if why:
                return self.refuse(400, why)
            host = urllib.parse.urlsplit(url).hostname or ""
            if host not in hosts:
                return self.reply(403, json.dumps({"error": f"{host} is not among the hosts you allowed papers from", "ask": host}).encode())
            status, ctype, answer = gw.fetch(p["service"], "fetch", url, url[:200], None, svc={**svc, "hosts": hosts})
            cached = ctype.endswith(CACHED_MARK)
            self.reply(status if status in (200, 403, 404, 429, 503) else 502, answer, ctype.removesuffix(CACHED_MARK) or "application/json",
                       {"X-Upstream-Url": url, **({"X-Egress-Cache": "hit"} if cached else {})})

        def do_GET(self):  # noqa: N802
            if self.headers.get("Authorization") != f"Bearer {gw.token}":
                return self.refuse(401, "bearer token of proxy/.egress-token needed")
            u = urllib.parse.urlsplit(self.path)
            p = {k: v[0] for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
            if u.path == "/stats":
                return self.reply(200, json.dumps(gw.stats()).encode())
            body = None
            if u.path == "/search":
                kind, shown = "search", p.get("q", "")
                n = int(p["max"]) if p.get("max", "").isdigit() else 5
                url, why = build_url(gw.cfg, p.get("service", ""), "search", q=p.get("q"), n=n)
                svc = (gw.cfg.get("services") or {}).get(p.get("service", ""))
                no = query_refusal(p.get("q"), int(gw.gw.get("max_query_chars", 160)), svc.get("query") == "sentence") if svc and "search" in svc else None
                if no:
                    return self.reply(400, json.dumps(no).encode())
                if not why:
                    body = post_body(gw.cfg["services"][p["service"]], p["q"], n)
            elif u.path == "/paper":
                kind, shown = p.get("what") if p.get("what") in ("pdf", "abstract", "file", "source", "work", "text", "releases", "references", "citations") else "pdf", p.get("id", "")
                url, why = build_url(gw.cfg, p.get("service", ""), kind, ident=p.get("id"), n=int(p["max"]) if p.get("max", "").isdigit() else 5)
            elif u.path == "/fetch":
                return self.fetch_url(p)
            elif u.path == "/repo":
                # a source from a repository host (R-289): the workspace server's, after the mathematician's tap
                if not gw.server_token or self.headers.get("X-Server-Token") != gw.server_token:
                    return self.refuse(401, "a repository is fetched for the workspace server only (proxy/.egress-server-token)")
                kind = p.get("kind", "")
                url, why = repo_url(gw.cfg, p.get("service", ""), kind, owner=p.get("owner"), repo=p.get("repo"),
                                    commit=p.get("commit"), ref=p.get("ref"), path=p.get("path"))
                shown = "/".join(x for x in (p.get("owner", ""), p.get("repo", ""), p.get("commit") or p.get("ref") or "", p.get("path") or "") if x)
            else:
                return self.refuse(404, "routes: /search, /paper, /fetch, /repo, /stats")
            if why:
                return self.refuse(400, why)
            status, ctype, answer = gw.fetch(p["service"], kind, url, shown, body)
            cached = ctype.endswith(CACHED_MARK)
            self.reply(status if status in (200, 403, 404, 429, 503) else 502, answer, ctype.removesuffix(CACHED_MARK) or "application/json",
                       {"X-Upstream-Url": url, **({"X-Egress-Cache": "hit"} if cached else {})})

        def do_POST(self):  # noqa: N802
            self.refuse(405, "GET only: a caller posts nothing (the gateway alone writes a search's body, post_body)")

        do_PUT = do_DELETE = do_PATCH = do_POST

    return Handler


def main() -> None:
    from server import consent
    from server.config import load_config as endpoints
    cfg = with_local(load_config(), endpoints().get("egress") or {})
    consent.require_stated(endpoints(), cfg, who="egress gateway")
    token = os.environ.get("EGRESS_TOKEN") or (ROOT / cfg["gateway"]["token_file"]).read_text().strip()
    gw = Gateway(cfg, token)
    from server.config import egress_port
    host, port = cfg["gateway"].get("host", "127.0.0.1"), egress_port(cfg)       # moved by the instance's port offset
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    srv = ThreadingHTTPServer((host, port), handler_for(gw))
    print(f"egress gateway on http://{host}:{port}/ · services: {', '.join(cfg['services'])} · log {gw.log_path}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
