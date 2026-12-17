#!/usr/bin/env python3
"""Three of hosted/zone-check.sh's checks of an account on a zone's server, each printing `<what> ok` or
`<what> FAIL …` lines:

    zone_check.py proxy-zone <checkout>/proxy/upstreams.py /proc/<proxy's pid>/environ
        exit 0 when the running proxy's default model service is the zone's, marked controlled: read by the proxy's
        own loader from that process's environment (as root, python3 -I)
    zone_check.py egress-log <checkout>
        every host the account's egress gateway reached is one config/egress.toml names (or a paper domain the author
        allowed), and every search it sent is short (as root, python3 -I)
    zone_check.py account <the zone's web proxy>
        the configuration and the consent as the account's own processes read them: run AS the account, in its
        checkout, from this file on standard input (`hosted/as.sh <user> python3 - account <proxy> < zone_check.py`),
        since the account cannot read the admin's checkout and its own may be older
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlsplit


def proxy_zone(upstreams_py: str, environ: str) -> bool:
    spec = importlib.util.spec_from_file_location("upstreams", upstreams_py)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with open(environ, "rb") as fh:
        env = dict(kv.split("=", 1) for kv in fh.read().decode(errors="replace").split("\0") if "=" in kv)
    d = mod.load(env).default
    return d.name == "zone" and d.controlled


def egress_log(root: Path) -> list[str]:
    eg = tomllib.loads((root / "config" / "egress.toml").read_text())
    hosts = {h for s in eg.get("services", {}).values() for h in s.get("hosts") or []}
    try:
        consent = tomllib.loads((root / "config" / "consent.toml").read_text())
        domains = set((consent.get("papers") or {}).get("domains") or [])
    except OSError:
        domains = set()

    def known(host: str, service) -> bool:
        return (service == "web" or host in hosts or host in domains
                or any(h.startswith(".") and host.endswith(h) for h in hosts))
    odd, long, n = [], [], 0
    log = root / "logs" / "egress.jsonl"
    for line in (log.open() if log.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        n += 1
        host = urlsplit(r.get("url") or "").hostname or ""
        if r.get("url") and not known(host, r.get("service")):
            odd.append(host)
        if r.get("kind") == "search" and len(str(r.get("asked") or "")) > 300:
            long.append(str(r["asked"])[:60])
    return [f"hosts {'ok' if not odd else 'FAIL ' + ', '.join(sorted(set(odd))[:5])} {n}",
            f"queries {'ok' if not long else 'FAIL ' + ' | '.join(long[:3])} {n}"]


def account(web_proxy: str) -> list[str]:
    sys.path.insert(0, ".")
    from server import config, consent
    cfg = config.load_config()
    u = config.upstream(cfg)
    out = ["upstream " + ("ok" if u["name"] == "zone" and not u["openrouter"] else "FAIL " + u["url"])]
    agents = cfg.get("agents") or {}
    roles = [r for r, t in agents.items() if isinstance(t, dict) and t.get("url")]
    wrong = [r for r in roles if agents[r].get("controlled") is not True or agents[r].get("vision") is not False]
    out.append("agents " + ("ok" if roles and not wrong else "FAIL " + ",".join(wrong or ["none"])))
    out.append("egress " + ("ok" if config.egress_proxy(cfg) == web_proxy else "FAIL " + repr(config.egress_proxy(cfg))))
    z = consent.zone()
    os.environ["CONSENT_FILE"] = os.path.join(tempfile.mkdtemp(), "consent.toml")
    consent.save({c: True for c in consent.COMPONENTS}, who="zone-check")
    on = [c for c in z.get("locked") or {} if consent.load()[c]]
    out.append("locked " + ("ok" if z.get("locked") and not on else "FAIL " + (",".join(on) or "no zone file read")))
    return out


def main(argv: list[str]) -> int:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "proxy-zone" and len(args) == 2:
        return 0 if proxy_zone(*args) else 1
    if cmd == "egress-log" and len(args) == 1:
        print("\n".join(egress_log(Path(args[0]))))
    elif cmd == "account" and len(args) == 1:
        print("\n".join(account(args[0])))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
