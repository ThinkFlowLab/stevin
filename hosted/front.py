#!/usr/bin/env python3
"""The front door of a hosted installation: who may come in, and the Caddyfile that lets them.

Runs on the front, standard library only. The list of users is `/etc/stevin/users.toml` (0600,
root): per user a token and the port of that user's workspace server on the worker, reached through the WireGuard
tunnel. A user is sent the link `https://<host>/k/<token>` once; opening it sets a cookie and redirects to `/`, and
from then on Caddy routes every request carrying that cookie to the user's server. The token never appears in the
address bar again, and Caddy does not log the link's request (it redacts cookies in its logs by default).

    front.py add <name> <port>      a new user with a fresh token; prints the link
    front.py rotate <name>          a new token for a user (the old link and cookie stop working); prints the link
    front.py revoke <name>          the user's token removed (the link and cookie stop working)
    front.py links [<name>]         every user's link, or one user's
    front.py caddyfile              print the Caddyfile
    front.py apply                  write /etc/caddy/Caddyfile, check it, reload Caddy
    front.py front <host> <worker> internal | files <cert> <key>
                                    the [front] table, the users kept (hosted/provision-zone.sh, on a zone's server)

In a restricted zone the front is Caddy on the zone's server itself: `worker` is
127.0.0.1, and since no certificate authority on the internet can reach it, `tls` in [front] is "internal" (Caddy's own
authority, whose root certificate the users' browsers are given) or "files", with `tls_cert` and `tls_key` the zone's.

`--users FILE` and `--caddyfile FILE` change the paths (the tests use them). Every change ends with `apply` unless
`--no-apply` is given. `--qr` draws each printed link as a QR code in the terminal as well (`qrencode`, installed by
provision-front.sh), to be scanned from the screen; the code is the link, so it is shown only to its user.
"""

from __future__ import annotations

import argparse
import grp
import os
import re
import secrets
import subprocess
import sys
import tomllib
from pathlib import Path

USERS = Path("/etc/stevin/users.toml")
CADDYFILE = Path("/etc/caddy/Caddyfile")
ADMIN_SOCKET = "/run/caddy/admin.sock"
NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
RESERVED = {"k", "api", "ws", "probe", "tablet", "vendor"}     # the front's and the page's own paths: no user's address
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,}$")
COOKIE = "stevin"
COOKIE_DAYS = 120               # about four months; a rotation ends it sooner

REFUSED = """Stevin: this address needs the personal link you were sent. Ask the system administrator for a new one."""


def load(path: Path) -> dict:
    if not path.exists():
        return {"front": {}, "users": {}}
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("front", {})
    cfg.setdefault("users", {})
    return cfg


def _q(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    s = str(v)
    if any(c in s for c in '"\\\n'):
        raise ValueError(f"unsafe value {s!r}")
    return f'"{s}"'


def dump(cfg: dict) -> str:
    """users.toml again: the front table, then one table per user, in name order."""
    out = ["# The hosted installation's users (hosted/front.py). Tokens are secrets: this file is root's, mode 0600.", "", "[front]"]
    out += [f"{k} = {_q(v)}" for k, v in sorted(cfg.get("front", {}).items())]
    for name in sorted(cfg.get("users", {})):
        out += ["", f"[users.{name}]"] + [f"{k} = {_q(v)}" for k, v in sorted(cfg["users"][name].items())]
    return "\n".join(out) + "\n"


def save(cfg: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.chmod(0o600)
    tmp.write_text(dump(cfg))
    tmp.replace(path)


def check(cfg: dict) -> list[str]:
    """What is wrong with the list, or nothing."""
    bad = []
    front = cfg.get("front", {})
    for k in ("host", "worker"):
        if not front.get(k):
            bad.append(f"[front] {k} is missing")
    if front.get("worker") and not re.fullmatch(r"[0-9.]+|[0-9a-fA-F:]+", str(front["worker"])):
        bad.append("[front] worker must be the worker's tunnel address")
    tls = front.get("tls")
    if tls not in (None, "internal", "files"):
        bad.append('[front] tls must be "internal" or "files"')
    if tls == "files":
        for k in ("tls_cert", "tls_key"):
            if not str(front.get(k) or "").startswith("/") or any(c in str(front.get(k)) for c in ' "\\\n{}'):
                bad.append(f"[front] {k} must be an absolute path")
    ports, tokens = {}, {}
    for name, u in cfg.get("users", {}).items():
        if not NAME.match(name):
            bad.append(f"{name}: not a valid user name")
        elif name in RESERVED or matcher(name) in {matcher(n) for n in cfg["users"] if n != name}:
            bad.append(f"{name}: a name the front cannot give an address of its own")
        t = u.get("token")
        if t is not None and not TOKEN.match(str(t)):
            bad.append(f"{name}: the token is not one front.py made")
        if t in tokens:
            bad.append(f"{name}: same token as {tokens[t]}")
        tokens[t] = name
        p = u.get("port")
        if not isinstance(p, int) or not 1024 <= p <= 65535:
            bad.append(f"{name}: port must be a number between 1024 and 65535")
        elif p in ports:
            bad.append(f"{name}: same port as {ports[p]}")
        else:
            ports[p] = name
    return bad


def link(cfg: dict, name: str) -> str:
    return f"https://{cfg['front']['host']}/k/{cfg['users'][name]['token']}"


def qr(url: str) -> str:
    """The link as a QR code of half blocks, in fixed black on white so that it scans whatever the terminal's theme."""
    try:
        out = subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2", url], check=True, capture_output=True, text=True)
    except FileNotFoundError:
        raise SystemExit("--qr needs qrencode: sudo apt-get install qrencode") from None
    return out.stdout


def matcher(name: str) -> str:
    """A user's name as part of a Caddy matcher's name, which takes no dash."""
    return name.replace("-", "_")


def caddyfile(cfg: dict) -> str:
    """The front's whole Caddyfile. One ordered `route`:
    - the probe and the tablet's certificate are refused, and so is the agents' socket (the page drivers connect on the
      worker itself);
    - every user's link sets that user's cookie and goes to the user's own address, `/<name>/`. All the links come
      before any routing by cookie: a cookie route ahead of another user's link would send that link, token and all,
      to the cookie's server;
    - each installation is served at `/<name>/` to a request carrying its cookie, the prefix taken off. The cookie's
      Path is `/<name>/`, so one browser holds a cookie per installation and a tab of one never reaches another;
    - a cookie of the first front (Path=/): a page at the root goes on to its user's address, other
      requests at the root are served by that user's installation, as pages loaded before an update ask them;
    - anything else is refused with a sentence saying why."""
    bad = check(cfg)
    if bad:
        raise ValueError("; ".join(bad))
    front = cfg["front"]
    worker = front["worker"]
    # Caddy's admin API on a socket only Caddy's account may open: on 127.0.0.1:2019 any local user could read
    # the routes, every token with them, and replace them. /run/caddy is the unit's RuntimeDirectory (provision-front.sh).
    lines = ["# Written by hosted/front.py from /etc/stevin/users.toml; edits here are overwritten.", "{",
             f"\tadmin unix/{ADMIN_SOCKET}|0600"]
    if front.get("email"):
        lines.append(f"\temail {front['email']}")
    if front.get("tls") == "internal":
        lines.append("\tskip_install_trust")       # Caddy's account may not change the machine's trust store
    lines += ["}", "", f"{front['host']} {{"]
    if front.get("tls") == "internal":
        lines.append("\ttls internal")
    elif front.get("tls") == "files":
        lines.append(f"\ttls {front['tls_cert']} {front['tls_key']}")
    lines += [
              "\tlog {", "\t\toutput file /var/log/caddy/stevin.log {", "\t\t\troll_size 20MiB", "\t\t\troll_keep 10", "\t\t}", "\t}",
              "\trequest_body {", "\t\tmax_size 50MB", "\t}",      # a page's paper at most (the server says so too)
              "\troute {",
              "\t\tlog_skip /k/*",
              "\t\trespond /probe/* 403",
              "\t\trespond /tablet/* 403",
              "\t\t@agents query author=agents",
              "\t\trespond @agents 403"]
    max_age = COOKIE_DAYS * 86400
    users = [(name, cfg["users"][name]) for name in sorted(cfg["users"]) if cfg["users"][name].get("token")]  # revoked: none
    for name, u in users:
        m, t = matcher(name), u["token"]
        lines += [f"\t\t# {name}'s link",
                  f"\t\t@login_{m} path /k/{t}",
                  f'\t\theader @login_{m} Set-Cookie "{COOKIE}={t}; Path=/{name}/; Max-Age={max_age}; HttpOnly; Secure; SameSite=Lax"',
                  f"\t\tredir @login_{m} /{name}/ 303"]
    lines.append(f'\t\trespond /k/* "{REFUSED}" 403')
    for name, u in users:
        m, t = matcher(name), u["token"]
        lines += [f"\t\t# {name}'s installation",
                  f"\t\tredir /{name} /{name}/ 302",
                  f"\t\t@user_{m} {{",
                  f"\t\t\tpath /{name}/*",
                  f"\t\t\theader_regexp Cookie (^|;\\s*){COOKIE}={t}(;|$)",
                  "\t\t}",
                  f"\t\troute @user_{m} {{",
                  f"\t\t\turi strip_prefix /{name}",
                  "\t\t\trespond /probe/* 403",
                  "\t\t\trespond /tablet/* 403",
                  f"\t\t\treverse_proxy {worker}:{u['port']}",
                  "\t\t}",
                  f'\t\trespond /{name}/* "{REFUSED}" 403']
    # The first front's cookie (Path=/), left as it is: a page at the root goes on to its user's address,
    # so old bookmarks work, and every other request at the root (a page loaded before its installation was updated asks
    # `/api/…` and `/ws` there) is served by that user's installation as before.
    for name, u in users:
        m, t = matcher(name), u["token"]
        lines += [f"\t\t@rootpage_{m} {{", "\t\t\tpath /", f"\t\t\theader_regexp Cookie (^|;\\s*){COOKIE}={t}(;|$)", "\t\t}",
                  f"\t\tredir @rootpage_{m} /{name}{{uri}} 302",
                  f"\t\t@root_{m} header_regexp Cookie (^|;\\s*){COOKIE}={t}(;|$)",
                  f"\t\treverse_proxy @root_{m} {worker}:{u['port']}"]
    lines += [f'\t\trespond "{REFUSED}" 403', "\t}", "}", ""]
    return "\n".join(lines)


def apply(cfg: dict, target: Path) -> None:
    text = caddyfile(cfg)
    tmp = target.with_suffix(".new")
    tmp.write_text(text)
    # It holds the tokens: root and Caddy's group may read it, nobody else (whatever umask the caller left in force).
    os.chmod(tmp, 0o640)
    try:
        os.chown(tmp, 0, grp.getgrnam("caddy").gr_gid)
    except (KeyError, PermissionError):
        pass                                    # no caddy group (the tests' paths): the mode alone
    validate = ["caddy", "validate", "--adapter", "caddyfile", "--config", str(tmp)]
    try:                                        # as Caddy's own account: validating opens the log file, root would own it
        grp.getgrnam("caddy")
        validate = ["runuser", "-u", "caddy", "--"] + validate if os.geteuid() == 0 else validate
    except KeyError:
        pass
    subprocess.run(validate, check=True)
    tmp.replace(target)
    # A reload asks the admin address the NEW Caddyfile names; a Caddy still listening on the old one is not found there,
    # so it is restarted instead (the first apply after a change of admin address). The Caddyfile was validated above.
    if subprocess.run(["systemctl", "reload", "caddy"], capture_output=True).returncode != 0:
        subprocess.run(["systemctl", "restart", "caddy"], check=True)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["add", "rotate", "revoke", "links", "caddyfile", "apply", "front"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--users", type=Path, default=USERS)
    ap.add_argument("--caddyfile", type=Path, default=CADDYFILE)
    ap.add_argument("--no-apply", action="store_true")
    ap.add_argument("--qr", action="store_true", help="draw each printed link as a QR code too")
    a = ap.parse_args(argv)
    cfg = load(a.users)
    users = cfg["users"]
    if a.cmd == "front":            # front <host> <worker> internal | files <cert> <key>: the [front] table (provision-zone.sh)
        if len(a.args) not in (3, 5) or a.args[2] not in ("internal", "files") or (a.args[2] == "files") != (len(a.args) == 5):
            print("front <host> <worker> internal | front <host> <worker> files <cert> <key>", file=sys.stderr)
            return 2
        host, worker, tls = a.args[:3]
        cfg["front"] = {"host": host, "worker": worker, "tls": tls,
                        **({"tls_cert": a.args[3], "tls_key": a.args[4]} if tls == "files" else {})}
        save(cfg, a.users)
        return 0
    if a.cmd in ("add", "rotate", "revoke"):
        if not a.args or not NAME.match(a.args[0]):
            print("a user name: lower-case letters, digits, - and _", file=sys.stderr)
            return 2
        name = a.args[0]
        if a.cmd == "add":
            if name in users or len(a.args) != 2 or not a.args[1].isdigit():
                print("add <new name> <port of that user's server on the worker>", file=sys.stderr)
                return 2
            users[name] = {"token": secrets.token_urlsafe(32), "port": int(a.args[1])}
        elif name not in users:
            print(f"no user {name}", file=sys.stderr)
            return 2
        elif a.cmd == "rotate":
            users[name]["token"] = secrets.token_urlsafe(32)
        else:
            users[name].pop("token", None)
        bad = check(cfg)
        if bad:
            print("\n".join(bad), file=sys.stderr)
            return 1
        save(cfg, a.users)
        if not a.no_apply:
            apply(cfg, a.caddyfile)
        if a.cmd != "revoke":
            print(link(cfg, name))
            if a.qr:
                print(qr(link(cfg, name)), end="")
        return 0
    if a.cmd == "links":
        names = a.args or sorted(users)
        for name in names:
            if name not in users:
                print(f"no user {name}", file=sys.stderr)
                return 2
            print(f"{name:12s} {link(cfg, name) if users[name].get('token') else '(revoked)'}")
            if a.qr and users[name].get("token"):
                print(qr(link(cfg, name)), end="")
        return 0
    if a.cmd == "caddyfile":
        print(caddyfile(cfg), end="")
        return 0
    apply(cfg, a.caddyfile)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
