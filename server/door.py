"""The door of a basic install (doc/spec/7-platform/door.md): how a tablet, or any browser on another device, reaches the
workspace server over the network the computer is already on, and who it admits.

Off by default: the server then listens on loopback only, and nothing on the network reaches it. `./stevinctl door on`
(or the gear) turns it on; from the next start the server listens

- in plain HTTP on loopback only, for this computer's own browser and the page drivers, as before;
- in HTTPS on the computer's network addresses, with a certificate from a certificate authority of this computer's own,
  limited by a name constraint to the door's addresses and names, so that installing its root on a tablet lets it
  vouch for nothing else. Its key stays in config/tls/door/, readable by this account alone.

On the network the server answers nothing but the pairing page to a browser without a device's cookie. A device is
admitted by a link of its own (`./stevinctl door pair`, or the gear on this computer): 192 random bits in the link's
fragment, which no server or proxy log sees, valid five minutes and once. The page sends it back, and the server answers
with the device's cookie: `Secure`, `HttpOnly`, `SameSite=Strict`, kept as a hash in config/door-devices.json with
the device's label and when it was last seen, revocable one device at a time. Failed claims are limited per address.

Every state-changing request over the door carries `Origin`, which must be the door's own (server/origin.py), and a
CSRF token tied to the device (`X-Stevin-CSRF`, read from /api/me). A consent turned on from a device waits for the
mathematician to confirm it on this computer (`./stevinctl consent confirm`, or the gear here), since a script injected
into the page could complete any confirmation on the device itself.

The names the server answers to (server/origin.py, R-226) include the door's: the names its certificate is issued for.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import subprocess
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "config" / "door.toml"              # on, names: the mathematician's choice (ignored by git)
DEVICES = ROOT / "config" / "door-devices.json"    # the admitted devices, by hash (ignored by git)
TLS = ROOT / "config" / "tls" / "door"
COOKIE = "stevin_device"
CSRF_HEADER = "X-Stevin-CSRF"
LINK_S = 300                       # a pairing link is good for five minutes
LINK_BYTES = 24                    # 192 bits
CLAIMS_PER_MINUTE = 5              # failed claims per address
DEVICE_DAYS = 365
SEEN_FLUSH_S = 60.0                # last-seen times are written at most once a minute
# What a browser without a device's cookie may fetch over the door: the pairing page and what it needs, and the
# authority's public certificate to install
OPEN_PATHS = frozenset({"/pair", "/pair.js", "/pair.css", "/api/door/claim", "/tablet/ca.crt", "/favicon.ico"})


# ---- the mathematician's choice ----

def load(path: Path = STATE) -> dict:
    try:
        d = tomllib.loads(path.read_text())
    except (OSError, ValueError):
        d = {}
    names = [str(n).lower().rstrip(".") for n in (d.get("names") or []) if _name_ok(str(n))]
    return {"on": d.get("on") is True, "names": sorted(set(names))}


def save(state: dict, path: Path = STATE) -> None:
    names = ", ".join(f'"{n}"' for n in state.get("names") or [] if _name_ok(n))
    path.write_text("# The door (server/door.py): ./stevinctl door on|off, door names add|remove, or the gear.\n"
                    f"on = {'true' if state.get('on') else 'false'}\nnames = [{names}]\n")


def _is_ip(n: str) -> bool:
    try:
        ipaddress.ip_address(n)
    except ValueError:
        return False
    return True


def _name_ok(n: str) -> bool:
    """A name the door may answer to: a DNS name (letters, digits, dots and dashes), or an IP address the computer is
    reached at that is not its own, such as a hotspot's on the Windows side of WSL. `.local` names only when listed by
    hand (they are harder to rebind from afar, not on a hostile local network)."""
    n = n.lower().rstrip(".")
    return bool(n) and len(n) <= 253 and all(c.isalnum() or c in ".-" for c in n) and not n.startswith(("-", "."))


def addresses() -> list[str]:
    """This computer's IPv4 addresses on its networks (not loopback), as `ip` lists them."""
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr", "show", "scope", "global"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.splitlines():
        parts = line.split()
        if "inet" in parts:
            ip = parts[parts.index("inet") + 1].split("/")[0]
            try:
                if not ipaddress.ip_address(ip).is_loopback:
                    found.append(ip)
            except ValueError:
                continue
    return sorted(set(found))


def wsl_nat(ips: list[str] | None = None) -> bool:
    """WSL2 in its default NAT networking: an address of the Linux side is not reachable from the network, so a tablet
    cannot reach the door without WSL's mirrored networking (doc/how-to/tablet-hotspot.md says how). Asked of
    `wslinfo --networking-mode` where WSL has it; else read from the addresses, NAT giving only one in 172.16.0.0/12."""
    try:
        if "microsoft" not in Path("/proc/version").read_text().lower():
            return False
    except OSError:
        return False
    try:
        mode = subprocess.run(["wslinfo", "--networking-mode"], capture_output=True, text=True, timeout=5).stdout.strip().lower()
        if mode:
            return mode == "nat"
    except (OSError, subprocess.TimeoutExpired):
        pass
    ips = addresses() if ips is None else ips
    return bool(ips) and all(ipaddress.ip_address(i) in ipaddress.ip_network("172.16.0.0/12") for i in ips)


# ---- the certificate authority and the door's certificate ----

def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, capture_output=True)


def constraints(ips: list[str], names: list[str]) -> str:
    """The authority's name constraint: these addresses alone, and these names, with loopback's."""
    parts = ["permitted;IP:127.0.0.1/255.255.255.255", "permitted;DNS:localhost"]
    parts += [f"permitted;IP:{ip}/255.255.255.255" for ip in ips]
    parts += [f"permitted;DNS:{n}" for n in names]
    return "critical," + ",".join(parts)


def certificates(ips: list[str], names: list[str], tls: Path = TLS) -> str:
    """The authority (made again when its constraint no longer covers the door's addresses and names: the tablet then
    installs the new root) and the door's certificate. A listed name that is an IP address is an address. Returns what
    happened, in a sentence."""
    ips = sorted(set(ips) | {n for n in names if _is_ip(n)})
    names = [n for n in names if not _is_ip(n)]
    tls.mkdir(parents=True, exist_ok=True)
    os.chmod(tls, 0o700)
    ca_key, ca_crt, key, crt = tls / "ca.key", tls / "ca.crt", tls / "server.key", tls / "server.crt"
    want = constraints(ips, names)
    stamp = tls / "constraint.txt"
    said = []
    if not (ca_key.exists() and ca_crt.exists()) or not stamp.exists() or stamp.read_text() != want:
        _run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
              "-keyout", str(ca_key), "-out", str(ca_crt), "-days", "3650",
              "-subj", "/O=Stevin (this computer)/CN=Stevin workspace door (local authority)",
              "-addext", f"nameConstraints={want}",
              "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0", "-addext", "keyUsage=critical,keyCertSign,cRLSign"])
        os.chmod(ca_key, 0o600)
        stamp.write_text(want)
        crt.unlink(missing_ok=True)
        said.append("a new authority: install its root on the tablet (and remove the old one)")
    if not crt.exists() or not key.exists():
        san = ",".join([f"IP:{ip}" for ip in ips] + ["IP:127.0.0.1", "DNS:localhost"] + [f"DNS:{n}" for n in names])
        ext = tls / "server.ext"
        ext.write_text("basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n"
                       f"subjectAltName={san}\n")
        _run(["openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
              "-keyout", str(key), "-out", str(tls / "server.csr"), "-subj", "/CN=Stevin workspace door"])
        _run(["openssl", "x509", "-req", "-in", str(tls / "server.csr"), "-CA", str(ca_crt), "-CAkey", str(ca_key),
              "-CAcreateserial", "-out", str(crt), "-days", "397", "-extfile", str(ext)])
        os.chmod(key, 0o600)
        said.append(f"the door's certificate for {', '.join(ips + names) or 'loopback'}")
    return "; ".join(said) or "certificates unchanged"


def tls_context(tls: Path = TLS):
    import ssl
    crt, key = tls / "server.crt", tls / "server.key"
    if not (crt.exists() and key.exists()):
        return None
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(crt), str(key))
    return ctx


# ---- pairing and devices ----

def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class Door:
    """The door's live state in the server: pending links, admitted devices, failed claims."""

    def __init__(self, devices_path: Path = DEVICES, *, clock=time.time):
        self.path, self.clock = devices_path, clock
        self.links: dict[str, float] = {}                 # hash of a pending link's secret -> when it expires
        self.failed: dict[str, list[float]] = {}          # address -> times of failed claims in the last minute
        self.devices = self._read()
        self.seen_dirty, self.flushed = False, 0.0
        self.key = self._csrf_key()

    def _read(self) -> dict:
        try:
            d = json.loads(self.path.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(self.devices, fh, indent=1)
        tmp.replace(self.path)
        self.seen_dirty, self.flushed = False, self.clock()

    def _csrf_key(self) -> bytes:
        p = self.path.with_name("door-csrf.key")
        try:
            k = p.read_bytes()
            if len(k) >= 32:
                return k
        except OSError:
            pass
        k = secrets.token_bytes(32)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(k)
        return k

    def new_link(self) -> tuple[str, int]:
        """A pairing secret and the seconds it stays good; only its hash is kept."""
        now = self.clock()
        self.links = {h: t for h, t in self.links.items() if t > now}
        s = secrets.token_urlsafe(LINK_BYTES)
        self.links[_h(s)] = now + LINK_S
        return s, LINK_S

    def claim(self, secret: str, label: str, peer: str) -> tuple[str | None, str]:
        """(the cookie's value, the device's id) for a good link, spent at once; (None, why) otherwise."""
        now = self.clock()
        recent = [t for t in self.failed.get(peer, []) if t > now - 60]
        if len(recent) >= CLAIMS_PER_MINUTE:
            self.failed[peer] = recent
            return None, "too many tries from this device: wait a minute"
        exp = self.links.pop(_h(str(secret or "")), None)
        if exp is None or exp < now:
            self.failed[peer] = recent + [now]
            return None, "this link is spent or has expired: ask for a new one on the computer (./stevinctl door pair)"
        did, token = secrets.token_hex(6), secrets.token_urlsafe(32)
        label = " ".join(str(label or "a device").split())[:60] or "a device"
        self.devices[did] = {"hash": _h(token), "label": label, "created": int(now), "seen": int(now)}
        self._write()
        return f"{did}.{token}", did

    def device_of(self, cookie: str | None) -> str | None:
        """The device a cookie admits, or None; its last-seen time is kept."""
        if not cookie or "." not in cookie:
            return None
        did, token = cookie.split(".", 1)
        d = self.devices.get(did)
        if not d or not hmac.compare_digest(d.get("hash", ""), _h(token)):
            return None
        now = self.clock()
        d["seen"] = int(now)
        self.seen_dirty = True
        if now - self.flushed > SEEN_FLUSH_S:
            self._write()
        return did

    def revoke(self, did: str) -> bool:
        if did not in self.devices:
            return False
        del self.devices[did]
        self._write()
        return True

    def listing(self, this: str | None = None) -> list[dict]:
        return sorted(({"id": k, "label": v.get("label"), "created": v.get("created"), "seen": v.get("seen"), "this": k == this}
                       for k, v in self.devices.items()), key=lambda d: -(d["seen"] or 0))

    def csrf(self, did: str) -> str:
        return hmac.new(self.key, f"csrf:{did}".encode(), hashlib.sha256).hexdigest()

    def csrf_ok(self, did: str, presented: str | None) -> bool:
        return bool(presented) and hmac.compare_digest(self.csrf(did), presented)


def cookie_header(value: str) -> str:
    return (f"{COOKIE}={value}; Path=/; Max-Age={DEVICE_DAYS * 86400}; Secure; HttpOnly; SameSite=Strict")


# ---- who may pass ----

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def gate(*, local: bool, path: str, method: str, device: str | None, origin: str | None, csrf_ok: bool,
         websocket: bool) -> tuple[int, str] | None:
    """Why a request is refused at the door, as (status, reason), or None to let it pass. `local`: the peer is this
    computer (loopback), which the door does not concern."""
    if local:
        return None
    if path in OPEN_PATHS:
        if method not in SAFE_METHODS and origin is None:
            return 403, "a request that changes something carries Origin"
        return None
    if device is None:
        return 401, "not paired"
    if websocket:
        return None if origin is not None else (403, "a socket from a browser carries Origin")
    if method not in SAFE_METHODS:
        if origin is None:
            return 403, "a request that changes something carries Origin"
        if not csrf_ok:
            return 403, "no CSRF token, or not this device's: reload the page"
    return None


def middleware(local_of):
    """The door's gate (`gate`) for every request, once the door is on (`app["door"]` set), and the response headers
    every page gets in every configuration (`headers`). `local_of(request)` says whether the peer is this computer."""
    from aiohttp import web

    @web.middleware
    async def door_gate(request: web.Request, handler):
        door: Door | None = request.app.get("door")
        if door is not None:
            did = door.device_of(request.cookies.get(COOKIE))
            request["device"] = did
            why = gate(local=local_of(request), path=request.path, method=request.method, device=did,
                       origin=request.headers.get("Origin"),
                       csrf_ok=bool(did) and door.csrf_ok(did, request.headers.get(CSRF_HEADER)),
                       websocket=request.headers.get("Upgrade", "").lower() == "websocket")
            if why is not None:
                status, reason = why
                if status == 401 and request.method == "GET" and "text/html" in request.headers.get("Accept", ""):
                    raise web.HTTPFound("/pair")
                return web.Response(status=status, text=reason)
        resp = await handler(request)
        for k, v in headers(secure=request.secure).items():
            resp.headers.setdefault(k, v)
        return resp
    return door_gate


# The page's Content-Security-Policy: its own scripts only, no inline script, connections to its own origin only
# (the WebSocket included), no frame anywhere. Styles allow inline ones only because KaTeX sets its layout in style
# attributes; images allow blob: and data: for the page's own downloads and KaTeX's.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "font-src 'self' data:; connect-src 'self'; media-src 'self' blob:; object-src 'none'; frame-src 'none'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def headers(*, secure: bool) -> dict:
    out = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
           "X-Frame-Options": "DENY", "Cross-Origin-Opener-Policy": "same-origin"}
    if secure:
        out["Strict-Transport-Security"] = "max-age=31536000"
    return out


# ---- the command line: ./stevinctl door ----

def _local(method: str, path: str, body: dict | None = None) -> dict | None:
    """The running server's answer on loopback, or None when it does not answer."""
    import urllib.error
    import urllib.request
    from server.config import load_config
    port = int((load_config().get("server") or {}).get("port", 8765))
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            return {"error": f"HTTP {e.code}"}
    except (OSError, ValueError):
        return None


def main(argv: list[str]) -> int:
    import sys
    sys.path.insert(0, str(ROOT))
    cmd = argv[0] if argv else "status"
    st = load()
    if cmd in ("on", "off"):
        st["on"] = cmd == "on"
        if st["on"]:
            ips = addresses()
            if not ips:
                print("door: this computer has no network address; it stays off")
                return 1
            print("door: " + certificates(ips, st["names"]))
            if wsl_nat():
                print("door: this is WSL2 in NAT networking, where a tablet cannot reach the Linux side; turn on WSL's "
                      "mirrored networking (doc/how-to/tablet-hotspot.md)")
        save(st)
        print(f"door: {cmd} from the next start of the server (./stevinctl restart, or scripts/restart.sh)")
        return 0
    if cmd == "names" and len(argv) == 3 and argv[1] in ("add", "remove"):
        n = argv[2].lower().rstrip(".")
        if not _name_ok(n):
            print(f"door: {argv[2]!r} is not a name")
            return 2
        st["names"] = sorted((set(st["names"]) | {n}) if argv[1] == "add" else (set(st["names"]) - {n}))
        save(st)
        if st["on"]:
            print("door: " + certificates(addresses(), st["names"]))
        print(f"door: names {', '.join(st['names']) or '(none)'}; from the next start of the server")
        return 0
    if cmd == "pair":
        if not st["on"]:
            print("door: off; ./stevinctl door on first")
            return 1
        d = _local("POST", "/api/door/pairing", {"label": " ".join(argv[1:])[:60]})
        if not d or not d.get("urls"):
            print(f"door: the server did not give a link ({(d or {}).get('error') or 'is it running with the door on?'})")
            return 1
        import segno
        print(f"door: open one of these on the tablet within {d['seconds'] // 60} minutes; it works once:")
        for u in d["urls"]:
            print(f"  {u}")
        segno.make(d["urls"][0], error="m").terminal(compact=True)
        print(f"door: the tablet first installs this computer's root, {d['ca']} (the pairing page offers it too)")
        return 0
    if cmd == "devices":
        d = _local("GET", "/api/door") or {"devices": Door().listing()}
        for x in d.get("devices") or []:
            print(f"  {x['id']}  {x['label']}  seen {time.strftime('%Y-%m-%d %H:%M', time.localtime(x['seen'] or 0))}")
        return 0
    if cmd == "revoke" and len(argv) == 2:
        d = _local("DELETE", f"/api/door/devices/{argv[1]}")
        if d is None:                                   # the server is not running: the file alone
            d = {"revoked": Door().revoke(argv[1])}
        print("door: revoked" if d.get("revoked") else f"door: no device {argv[1]}")
        return 0
    print(f"door: {'on' if st['on'] else 'off'}; addresses {', '.join(addresses()) or 'none'}; names {', '.join(st['names']) or 'none'}")
    print("usage: ./stevinctl door [status] | on | off | pair | devices | revoke <id> | names add|remove <name>")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
