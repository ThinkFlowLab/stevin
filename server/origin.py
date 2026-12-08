"""Who may reach the workspace server: the page it serves itself and its own page drivers, nobody else.

Two attacks reach a server on the mathematician's computer from any website open in the same browser, and the
same holds for any device on the network that reaches the server's port:
- a foreign page opens the page's WebSocket or sends a state-changing request (browsers neither preflight a
  WebSocket nor apply CORS to it, and send `Origin` with every cross-origin request that is not a plain GET);
- DNS rebinding: a foreign name made to resolve to this machine, after which the browser treats the server as
  the foreign page's own origin and sends no `Origin` that differs. Only the `Host` header still names it.

So every request passes two checks, in every configuration:
- `Host` names this server: an IP address, `localhost`, the hosted front's name (`[instance] public_origin`) or a
  name in `[server] names` (a computer's `.local` name, the door's). A DNS name an attacker controls is none of these;
- `Origin`, when sent, is the origin of `Host`: the page this server served. A request without `Origin` is not a
  foreign page's (browsers send it on every WebSocket and on every cross-origin request that changes anything).

The page drivers are told apart by a secret, not by the peer's address: the mathematician's browser on this
computer is a loopback peer too. The server writes the secret into a file only the account reads (`.run/agents.token`,
`server/bearer.py`); a driver sends it as a bearer token (`agents/bus.py`), or, on a socket a page opens in a browser
(the browser suite's probes, which cannot set a header there), as the subprotocol `stevin-driver.<token>`, never in the
address, which the access log keeps. Pure, apart from the middleware."""

from __future__ import annotations

import hmac
import ipaddress
from urllib.parse import urlsplit

LOCAL_NAMES = ("localhost",)
DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}


def _host_port(netloc: str) -> tuple[str, int | None] | None:
    """(lowercase host, port or None) of a Host header's value; None when it does not parse."""
    try:
        u = urlsplit(f"//{netloc}")
        host, port = (u.hostname or "").rstrip("."), u.port
    except ValueError:
        return None
    return (host, port) if host else None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def allowed_names(server: dict | None, instance: dict | None) -> frozenset[str]:
    """The DNS names this server answers to besides IP addresses and localhost: `[server] names`, and the hosted
    front's name from `[instance] public_origin`."""
    names = {str(n).lower().rstrip(".") for n in ((server or {}).get("names") or [])}
    public = (instance or {}).get("public_origin")
    if public:
        h = urlsplit(str(public)).hostname
        if h:
            names.add(h.lower().rstrip("."))
    return frozenset(names)


def host_problem(host_header: str | None, names: frozenset[str]) -> str | None:
    """Why `Host` does not name this server, or None. An IP address or localhost always does; a DNS name only
    when it is one of `names`, so that a rebound name is refused."""
    if not host_header:
        return "no Host header"
    hp = _host_port(host_header)
    if hp is None:
        return "a Host header that does not parse"
    host = hp[0]
    if _is_ip(host) or host in LOCAL_NAMES or host in names:
        return None
    return (f"this server does not answer to the name {host}; "
            "a name of this computer's own goes into [server] names in config/endpoints.local.toml")


def origin_problem(origin: str | None, host_header: str | None) -> str | None:
    """Why `Origin` is not the page this server served, or None. No `Origin`: not a foreign page's request."""
    if origin is None:
        return None
    try:
        u = urlsplit(origin)
        scheme, ohost, oport = u.scheme.lower(), (u.hostname or "").rstrip("."), u.port
    except ValueError:
        return "foreign origin"
    if scheme not in DEFAULT_PORTS or not ohost:                     # "null" (a sandboxed paper, a file), or garbage
        return "foreign origin"
    hp = _host_port(host_header or "")
    if hp is None:
        return "foreign origin"
    if oport == DEFAULT_PORTS[scheme]:
        oport = None
    hhost, hport = hp
    if hport in (80, 443):
        hport = None
    return None if (ohost, oport) == (hhost, hport) else "foreign origin"


def driver_token_ok(authorization: str | None, token: str | None) -> bool:
    """Whether a request carries the page drivers' secret."""
    if not token or not authorization:
        return False
    return hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode())


# One message on a driver's socket at most: an output kept whole (16 MiB of characters, `agents/views.OUTPUT_MAX`) at
# four bytes a character, and its event around it. The server's socket takes it and the driver's bus sends nothing
# larger (`agents/bus.PageBus.append`): a larger message would close the socket, and the driver would end with it.
DRIVER_MSG_MAX = 65 * 2**20
DRIVER_PROTOCOL = "stevin-driver."


def driver_protocol(offered: str | None, token: str | None) -> str | None:
    """The subprotocol a socket offered that carries the drivers' token, to be echoed back; None if none does."""
    if not token or not offered:
        return None
    for p in (x.strip() for x in offered.split(",")):
        if p.startswith(DRIVER_PROTOCOL) and hmac.compare_digest(p[len(DRIVER_PROTOCOL):].encode(), token.encode()):
            return p
    return None


def middleware(names_of):
    """Refuses, before any handler, a request whose `Host` is not this server's or whose `Origin` is foreign.
    `names_of(app)` gives the allowed names, read once per request so that a test app may set them."""
    from aiohttp import web

    @web.middleware
    async def same_origin(request: web.Request, handler):
        why = host_problem(request.headers.get("Host"), names_of(request.app))
        if why is None:
            why = origin_problem(request.headers.get("Origin"), request.headers.get("Host"))
        if why is not None:
            return web.Response(status=403, text=why)
        return await handler(request)
    return same_origin
