"""A bearer token on the kernel and the sandbox services. On a machine with one installation
per account, every account's processes reach every other account's loopback ports; the token, in a file only the
account reads, keeps one account's kernel and sandbox for that account. Off unless `[kernel] token_file` or
`[sandbox] token_file` names a file; `./stevinctl start` writes it when it is missing. `GET /info` stays open: the status
strip reads it, and it says nothing a token would protect.

The page drivers' token is of the same kind: `.run/agents.token`, written by the workspace server at its start
(`ensure`) and sent by every driver (`agents_headers`), by which the server tells its own drivers from a browser on
the same computer (server/origin.py). So is the token of a program that is a client of the workspace,
`.run/external.token` (server/external.py): it opens that program's routes and nothing else."""

from __future__ import annotations

import hmac
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def token_path(table: dict, root: Path = ROOT) -> Path | None:
    f = (table or {}).get("token_file")
    if not f:
        return None
    p = Path(f).expanduser()
    return p if p.is_absolute() else root / p


def token(table: dict, root: Path = ROOT) -> str | None:
    p = token_path(table, root)
    return p.read_text().strip() if p and p.exists() else None


def headers(table: dict, root: Path = ROOT) -> dict:
    """What a client of the service sends: the token when one is configured, else nothing."""
    t = token(table, root)
    return {"Authorization": f"Bearer {t}"} if t else {}


def middleware(table: dict, root: Path = ROOT):
    """Refuses every request but `GET /info` without the token. A token file configured but missing refuses them all:
    the service fails closed rather than open."""
    from aiohttp import web                     # here, not at the top: ./stevinctl reads token_path with the system's python3

    configured = token_path(table, root) is not None
    expected = token(table, root)

    @web.middleware
    async def require(request: web.Request, handler):
        if not configured or (request.method == "GET" and request.path == "/info"):
            return await handler(request)
        got = request.headers.get("Authorization", "")
        if expected and hmac.compare_digest(got.encode(), f"Bearer {expected}".encode()):
            return await handler(request)
        return web.json_response({"error": "this service belongs to another installation" if expected
                                  else "no token file; ./stevinctl start writes it"}, status=401)
    return require


AGENTS_TOKEN = ROOT / ".run" / "agents.token"     # the page drivers' secret (server/origin.py): the server writes it
EXTERNAL_TOKEN = ROOT / ".run" / "external.token"  # the secret of a program that is a client (server/external.py): likewise


def ensure(path: Path) -> str:
    """The token in `path`, written first (random, readable by the account alone) when it is missing or empty."""
    import os
    import secrets
    if path.exists() and path.read_text().strip():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    t = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(t + "\n")
    os.chmod(path, 0o600)
    return t


def agents_headers(path: Path | None = None) -> dict:
    """What a page driver sends to its own workspace server: the drivers' token (`AGENTS_TOKEN` unless `path`) when the
    file exists, else nothing (the server then refuses it as a driver)."""
    path = AGENTS_TOKEN if path is None else path
    t = path.read_text().strip() if path.exists() else ""
    return {"Authorization": f"Bearer {t}"} if t else {}


def main(argv: list[str], root: Path = ROOT) -> int:
    """The shell scripts' commands for tokens (`python3 -m server.bearer <command>`):
      ensure <file>...   write a token into each file that is missing or empty, readable by the account alone
      token-files        the kernel's and the sandbox's token files, where the configuration names them
      mcp-token-file     stevin-mcp's token file (`.run/mcp.token` unless `[mcp] token_file` names another)"""
    import sys
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "ensure" and args:
        for f in args:
            ensure(Path(f))
        return 0
    if cmd in ("token-files", "mcp-token-file") and not args:
        from server.config import load_config
        cfg = load_config(root)
        if cmd == "token-files":
            print(" ".join(str(p) for p in (token_path(cfg.get(n) or {}, root) for n in ("kernel", "sandbox")) if p))
        else:
            print(token_path({"token_file": ".run/mcp.token", **(cfg.get("mcp") or {})}, root))
        return 0
    print(main.__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
