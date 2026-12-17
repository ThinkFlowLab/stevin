"""The research fetch route of the egress gateway (R-275): a web page read by its URL, for web research.

  GET /fetch?service=research&url=<http or https URL>      with the header X-Research-Token (the research task) or
                                                           X-Server-Token (the workspace server, for a URL the
                                                           mathematician confirmed), beside the gateway's own token

One GET request without a body per hop, over ports 80 and 443. A URL can carry a search, or a piece of a page, so what it
may hold is bounded here, before anything leaves: its length, the length of its query string (the same as a query's), the
result pages of search engines, and the hosts of services the gateway has a route for, whose own route checks a query.
The name is resolved here and the connection goes to the very address that was checked, so that a name that resolves
differently a moment later reaches nothing on this computer or its network. Every check is made again at each redirect.

A refusal is typed: {"error": in words, "refused": true, "reason": one of REASONS, and what the caller needs to do better
(`limit` and `length`, `use`, `redirectedTo`)}. It is never an empty answer, so a model can tell it from a page that says
nothing. Standard library only, like the gateway."""

from __future__ import annotations

import contextlib
import fnmatch
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request

REASONS = ("consent", "zone", "url", "scheme", "address", "url-length", "search-page", "own-route", "query-length", "redirects",
           "paused", "capped", "too-large", "content-type", "web-proxy")
HOST = re.compile(r"^(?=.{1,253}$)([a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")
PATH_SAFE = "/%:@!$&'()*+,;=~-._"
NAT64 = ipaddress.ip_network("64:ff9b::/96")


class Refused(Exception):
    """Nothing more is sent for this URL: why, for the agent that asked."""

    def __init__(self, reason: str, text: str, status: int = 403, **more):
        super().__init__(text)
        self.status, self.body = status, {"error": text, "refused": True, "reason": reason, **more}


class NoHost(Exception):
    """The name is no site's: nothing was asked of anyone but the name service."""


class Target:
    """A URL taken apart: what is asked, and of whom. Non-ASCII characters are percent-encoded and the fragment dropped, as a
    browser does before it asks."""

    def __init__(self, url: object, max_chars: int):
        if not isinstance(url, str) or not url.strip() or re.search(r"[\x00-\x20\x7f\\]", url.strip()):
            raise Refused("url", "not a URL that can be read: it is empty, or holds a space, a backslash or a control character", 400)
        url = url.strip()
        try:
            u = urllib.parse.urlsplit(url)
            port = u.port
            host = (u.hostname or "").rstrip(".").lower()
        except ValueError:
            raise Refused("url", "not a URL that can be read", 400) from None
        if u.scheme not in ("http", "https"):
            raise Refused("scheme", "only http and https URLs are read", 400)
        self.port = port or (443 if u.scheme == "https" else 80)
        if port not in (None, 80, 443):
            raise Refused("scheme", "only the ports 80 and 443 are asked", 400)
        if u.username is not None or u.password is not None:
            raise Refused("url", "a URL with a name or a password in it is not read", 400)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise Refused("address", "a URL names its host by its name, not by an address")
        try:
            host = host.encode("ascii").decode() if host.isascii() else host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            host = ""
        if not HOST.match(host):
            raise Refused("address", "the URL's host is not the name of a site on the internet")
        self.scheme, self.host = u.scheme, host
        self.path = urllib.parse.quote(u.path or "/", safe=PATH_SAFE)
        self.query = urllib.parse.quote(u.query, safe=PATH_SAFE + "?")
        default = {"https": 443, "http": 80}[self.scheme]
        self.netloc = host if self.port == default else f"{host}:{self.port}"
        self.target = self.path + (f"?{self.query}" if self.query else "")
        self.url = f"{self.scheme}://{self.netloc}{self.target}"
        if len(self.url) > max_chars:
            raise Refused("url-length", f"the URL has {len(self.url)} characters and at most {max_chars} are sent",
                          limit=max_chars, length=len(self.url))


def under(host: str, suffix: str) -> bool:
    return host == suffix or host.endswith("." + suffix)


def engine(host: str, path: str, pages: list[str]) -> bool:
    """Is this a search engine's result page? An entry is a host, or a host and the start of a path; `google.*` is the host
    and whatever is under it in every country. The path is compared decoded, without doubled slashes or capitals."""
    labels = host.split(".")
    tails = [".".join(labels[i:]) for i in range(len(labels) - 1)]
    plain = re.sub(r"/{2,}", "/", urllib.parse.unquote(urllib.parse.unquote(path))).lower()
    for entry in pages:
        name, slash, start = entry.partition("/")
        if any(fnmatch.fnmatchcase(t, name) for t in tails) and (not slash or plain.startswith("/" + start)):
            return True
    return False


def own_network(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Is this public address this computer's own, or of its own IPv6 network? Asked of the routing table: a datagram socket
    is connected, which sends nothing, and its own end read."""
    family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.connect((str(ip), 443))
            mine = ipaddress.ip_address(s.getsockname()[0].split("%")[0])
    except OSError:
        return False
    return mine == ip or (ip.version == 6 and not mine.is_loopback and ip in ipaddress.ip_network(f"{mine}/64", strict=False))


def reachable(address: str) -> bool:
    """May this address be asked: a public one, and none of this computer's or its network's. An IPv4 address written inside
    an IPv6 one is judged as the IPv4 address it is."""
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None) \
            or (ipaddress.ip_address(int(ip) & 0xFFFFFFFF) if ip in NAT64 else None)
        if inner is not None:
            return reachable(str(inner))
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not own_network(ip)


def resolve(host: str, port: int) -> list[str]:
    return list(dict.fromkeys(str(a[4][0]) for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))


class Pinned(http.client.HTTPConnection):
    """A connection to the address that was checked, whatever the name resolves to now; the certificate is the name's."""

    def __init__(self, t: Target, address: str, timeout: float):
        super().__init__(t.host, t.port, timeout=timeout)
        self.address, self.tls = address, t.scheme == "https"

    def connect(self) -> None:
        self.sock = socket.create_connection((self.address, self.port), self.timeout)
        if self.tls:
            tls = ssl.create_default_context()
            tls.minimum_version = ssl.TLSVersion.TLSv1_2          # older versions are broken; no site worth reading needs them
            self.sock = tls.wrap_socket(self.sock, server_hostname=self.host)


def ask(t: Target, address: str, *, headers: dict, timeout: float, max_bytes: int) -> tuple[int, dict, bytes]:
    """One GET: (status, its headers in lower case, at most max_bytes + 1 bytes of its body), all within `timeout`."""
    conn, late = Pinned(t, address, timeout), threading.Event()

    def expire() -> None:                   # a site that sends a byte now and then would never reach a socket's own timeout
        late.set()
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
    sock = None
    clock = threading.Timer(timeout, expire)
    clock.daemon = True
    clock.start()
    try:
        conn.connect()
        sock = conn.sock                    # the response takes the socket over, and the connection forgets it
        conn.putrequest("GET", t.target, skip_host=True, skip_accept_encoding=True)
        for k, v in {"Host": t.netloc, "Accept-Encoding": "identity", "Connection": "close", **headers}.items():
            conn.putheader(k, v)
        conn.endheaders()
        r = conn.getresponse()
        got = {k.lower(): v for k, v in r.getheaders()}
        body = b""
        while r.status == 200 and len(body) <= max_bytes:
            piece = r.read1(min(65536, max_bytes + 1 - len(body)))
            if not piece:
                break
            body += piece
        whole = got.get("content-length", "")
        if r.status == 200 and len(body) <= max_bytes and whole.isdigit() and len(body) < int(whole):
            raise ConnectionError(f"the page broke off after {len(body)} of {whole} bytes")
        if late.is_set():
            raise TimeoutError(f"not finished after {timeout:.0f} s")
        return r.status, got, body
    except (OSError, http.client.HTTPException):
        if late.is_set():
            raise TimeoutError(f"not finished after {timeout:.0f} s") from None
        raise
    finally:
        clock.cancel()
        conn.close()


class Research:
    """The route's state, beside the gateway's: per host one request in flight, a minimum interval, a pause after refusals; per
    caller the day's count. `resolver`, `reachable` and `ask` are given by the tests."""

    def __init__(self, gw, *, resolver=resolve, reachable=reachable, ask=ask):
        self.gw, self.resolver, self.reachable, self.ask = gw, resolver, reachable, ask
        self.lock = threading.Lock()
        self.locks: dict[str, threading.Lock] = {}
        self.last: dict[str, float] = {}
        self.day, self.by_caller, self.by_host = "", {}, {}
        svc = (gw.cfg.get("services") or {}).get("research") or {}
        self.svc, self.component = svc, svc.get("component", "web_research")
        self.max_query = int(gw.gw.get("max_query_chars", 160))
        # the hosts with a route of their own: those named with the tool to use, and every host of every other service
        self.own: dict[str, str] = dict(svc.get("own_routes") or {})
        for name, s in (gw.cfg.get("services") or {}).items():
            for h in s.get("hosts") or []:
                h = h.lstrip(".")
                if not any(under(h, o) for o in self.own):
                    self.own[h] = f"the gateway's service {name}"

    # ---- what may be asked ----
    def check(self, url: object) -> Target:
        """The URL as it will be asked, or Refused. Nothing has left yet, no name has been looked up."""
        t = Target(url, int(self.svc.get("max_url_chars", 500)))
        for suffix, use in self.own.items():
            if under(t.host, suffix):
                raise Refused("own-route", f"{t.host} is not read by URL: use {use}", use=use)
        if engine(t.host, t.path, self.svc.get("search_pages") or []):
            raise Refused("search-page", f"{t.host} is a search engine: its result pages are not read; search with the search tool instead")
        said = urllib.parse.unquote_plus(t.query)
        if len(said) > self.max_query:
            raise Refused("query-length", f"the URL's query string has {len(said)} characters and at most {self.max_query} are sent",
                          limit=self.max_query, length=len(said))
        return t

    def address(self, t: Target) -> str:
        """The address to connect to: every address the name has must be one that may be asked."""
        try:
            found = self.resolver(t.host, t.port)
        except OSError as e:
            raise NoHost(f"{t.host} was not found ({e.strerror or e})") from None
        if not found or not all(self.reachable(a) for a in found):
            raise Refused("address", f"{t.host} is at an address that may not be reached: it is on this computer or on a private network")
        return found[0]

    def consented(self) -> None:
        if self.svc.get("controlled") is not True and not self.gw.consent.allows(self.component):
            from server.consent import refusal
            r = refusal(self.component)
            raise Refused(r["reason"], r["error"], component=r["component"])

    # ---- traffic ----
    def _today(self) -> None:
        today = time.strftime("%Y-%m-%d", time.localtime(self.gw.clock()))
        if today != self.day:
            self.day, self.by_caller, self.by_host = today, {}, {}

    def stats(self) -> dict:
        with self.lock:
            self._today()
            return dict(self.by_host)

    def _may_send(self, t: Target, caller: str) -> None:
        """Refused while the host is paused or the caller has had its requests for today; else this request is counted."""
        key, now = f"research:{t.host}", self.gw.clock()
        until = self.gw.paused_until.get(key, 0.0)
        if until > now:
            raise Refused("paused", f"{t.host} is not asked again before {time.strftime('%H:%M:%S', time.localtime(until))}: "
                                    f"{self.gw.paused_why.get(key, 'it did not answer')}", 503, paused=True, retryAfter=round(until - now))
        cap = int(self.svc.get("max_per_day", 1000))
        with self.lock:
            self._today()
            if self.by_caller.get(caller, 0) >= cap:
                raise Refused("capped", f"the day's {cap} pages are read; no more today", 429, capped=True, limit=cap)
            self.by_caller[caller] = self.by_caller.get(caller, 0) + 1
            self.by_host[t.host] = self.by_host.get(t.host, 0) + 1

    def _after(self, t: Target, status: int, why: str | None, after: float | None) -> None:
        """A host that refuses or does not answer is paused, as a service is (R-72); one that answers starts again."""
        from proxy.egress import pause_reason
        key, gw = f"research:{t.host}", self.gw
        if not (status == 429 or status >= 500):
            gw.failures[key], gw.pauses[key] = 0, 0.0
            return
        gw.failures[key] = gw.failures.get(key, 0) + 1
        gw.paused_why[key] = pause_reason(status, why)
        if status in (429, 503) and after is not None:
            gw._pause(key, self.svc, min(after, 86400.0))
        elif gw.failures[key] >= int(self.svc.get("breaker_failures", gw.gw.get("breaker_failures", 3))):
            gw._pause(key, self.svc)

    def fetch(self, url: object, caller: str, job: str = "") -> tuple[int, str, bytes, str]:
        """(status, content type, body, the URL that answered). One line per request in the gateway's log, with its whole URL,
        and one for a refusal, which was not sent."""
        t0, asked = self.gw.clock(), str(url)[:2000]
        entry = {"ts": round(t0, 3), "service": "research", "kind": "fetch", "caller": caller, **({"job": job[:80]} if job else {}), "url": asked}
        came_from = None
        try:
            self.consented()
            if urllib.request.getproxies().keys() & {"http", "https", "all"}:
                raise Refused("web-proxy", "pages are not read here: this installation goes out through a web proxy, which would resolve the "
                                           "name itself, so the address could not be checked")
            t = self.check(url)
            for _hop in range(int(self.svc.get("max_redirects", 5)) + 1):
                entry = {**entry, "url": t.url, **({"possibleSearch": True} if t.query else {}), **({"from": came_from} if came_from else {})}
                status, ctype, body, to = self._one(t, caller, entry)
                if to is None:
                    return status, ctype, body, t.url
                came_from = t.url
                entry.pop("possibleSearch", None)
                entry["url"] = to[:2000]
                t = self.check(to)
            raise Refused("redirects", f"more than {int(self.svc.get('max_redirects', 5))} redirects", 502)
        except Refused as r:
            more = {"redirectedTo": entry["url"]} if came_from else {}
            self.gw.record({**entry, "status": r.status, "bytes": 0, "seconds": 0.0, "sent": False, "error": str(r), "reason": r.body["reason"]})
            return r.status, "application/json", json.dumps({**r.body, **more}).encode(), entry["url"]

    def _one(self, t: Target, caller: str, entry: dict) -> tuple[int, str, bytes, str | None]:
        """One request: (status, content type, body, None), or with the URL it redirects to. The consent is read again after
        the wait for the host's turn, so that a withdrawal holds for what has not been sent."""
        from proxy.egress import retry_after_seconds
        gw, key = self.gw, f"research:{t.host}"
        with self.lock:
            lock = self.locks.setdefault(t.host, threading.Lock())
        with lock:
            wait = float(self.svc.get("min_interval_s", 1.0)) - (gw.clock() - self.last.get(key, float("-inf")))
            if wait > 0:
                gw.sleep(wait)
            self.consented()
            cap = int(self.svc.get("max_bytes", 20_000_000))
            t0, got, body, why, after = gw.clock(), {}, b"", None, None
            try:
                address = self.address(t)
                self._may_send(t, caller)
                status, got, body = self.ask(t, address, headers={"User-Agent": gw.gw["user_agent"], "Accept": "*/*"},
                                             timeout=float(gw.gw.get("timeout_s", 60)), max_bytes=cap)
                after = retry_after_seconds(got.get("retry-after"), gw.clock())
                why = None if status == 200 or 300 <= status < 400 else f"{t.host} answered HTTP {status}"
            except NoHost as e:
                gw.record({**entry, "status": 504, "bytes": 0, "seconds": round(gw.clock() - t0, 2), "sent": False, "error": str(e)})
                return 504, "application/json", json.dumps({"error": str(e)}).encode(), None
            except (OSError, http.client.HTTPException) as e:
                status, why = 504, f"{type(e).__name__}: {e}"
            self.last[key] = gw.clock()
            self._after(t, status, why, after)
        ctype = (got.get("content-type") or "").split(";")[0].strip().lower()
        refused = None
        if status == 200 and len(body) > cap:
            refused = Refused("too-large", f"the page is larger than {cap} bytes", 502, limit=cap)
        elif status == 200 and (ctype not in self.svc.get("content_types", []) or got.get("content-encoding", "identity").lower() != "identity"):
            refused = Refused("content-type", f"the page is of a kind that is not read ({ctype or 'it does not say which'})", 502)
        gw.record({**entry, "status": status, "bytes": len(body), "seconds": round(gw.clock() - t0, 2), "attempts": 1,
                   **({"error": str(refused or why)} if refused or why else {}), **({"reason": refused.body["reason"]} if refused else {})})
        if refused:
            return 502, "application/json", json.dumps(refused.body).encode(), None
        if status in (301, 302, 303, 307, 308) and got.get("location"):
            where = got["location"].encode("latin-1", "replace").decode("utf-8", "replace")
            return status, "", b"", urllib.parse.urljoin(t.url, where)
        if status != 200:
            return status, "application/json", json.dumps({"error": why or f"{t.host} answered HTTP {status}"}).encode(), None
        return status, ctype, body, None
