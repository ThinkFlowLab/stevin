"""The lines `./stevinctl status` prints about each running service, from the JSON that service answers.

`python3 -m server.status_lines <source>` reads the answer on its standard input and prints the lines: curl stays in
stevinctl, which passes a token to curl as a header read from a file descriptor, never as an argument (`bearer`
there). `search-services` asks the search services itself, since they take no token. Standard library only: stevinctl
runs it with the system's python3."""

from __future__ import annotations

import json
import sys
import time
import urllib.request


def proxy(state: dict) -> list[str]:
    """The proxy's state (`/api/state` on its admin port): the agents' spending today."""
    a = (state.get("apps") or {}).get("agents")
    if not a:
        return ["  no application agents"]
    u = a["used"]
    since = time.strftime("%H:%M", time.localtime(a.get("period_start", 0)))
    return [f"  agents: ${u.get('cost', 0):.4f} of ${a.get('budget_usd', 0):.2f} today · {u['requests']} calls · "
            f"{u['input']} in / {u['output']} out tokens · blocked {u['blocked']} · since {since}"]


def app_token(state: dict) -> list[str]:
    """The agents' token from the proxy's state, for proxy/.app-token."""
    return [state["apps"]["agents"]["token"]]


def kernel(d: dict) -> list[str]:
    """The kernel service's /info."""
    out = [f"  {d['kernel']} {d['toolchain']} · Mathlib {(d['mathlib_rev'] or '?')[:10]} · {d['where']} ({d['machine']})"]
    ck = d.get("checker") or "comparator"
    tag = (d.get("comparator") or {}).get("tag") if ck != "lake comparator" else None
    out.append(f"  checker {ck}{' ' + tag if tag else ''} · landrun {'real' if d['landrun']['real'] else 'FAKE'} · "
               f"nanoda {'on' if d['nanoda']['enabled'] else 'off'} · systemd-run {d['systemd_run']}")
    s = d.get("sandbox") or {}
    if not s.get("on"):
        walls = "OFF in the config"
    elif s.get("ok"):
        walls = "self-test passed, %d escapes refused" % len(s.get("checks") or {})
    else:
        walls = "UNSAFE, the service answers 503: %s" % (s.get("error") or s.get("checks"))
    out.append("  walls: " + walls)
    return out


def sandbox(d: dict) -> list[str]:
    """The sandbox service's /info."""
    s, lim = d["selfTest"], d["limits"]
    if s.get("ok"):
        test = "self-test passed, %d checks" % len(s["checks"])
    else:
        test = "UNSAFE, the service answers 503: %s" % (s.get("error") or [k for k, v in s.get("checks", {}).items() if v is not True])
    return ["  " + test,
            f"  python {d['python']} · {d['cores']} cores at {lim['cpuQuotaPercent']}% · {lim['concurrent']} runs x "
            f"{lim['memoryMbPerRun']} MB, swap {lim['swap']}, network {lim['network']} · {len(d['tools'])} packages · "
            f"languages: {', '.join(d['languages'])}"]


def strip(d: dict) -> list[str]:
    """The workspace server's /api/status, as the status strip shows it."""
    k = d["kernel"]
    out = ["  kernel: " + (f"{k['kernel']} {k['toolchain'].split(':')[-1]} · Mathlib {(k['mathlib_rev'] or '?')[:7]} · "
                           f"{k['where']} ({k['machine']})" if k.get("available") else "unreachable")]
    by: dict[str, list[str]] = {}
    for m in d["models"]:
        by.setdefault(m["machine"], []).append(m["model"].split("/")[-1])
    out += [f"  models: {', '.join(dict.fromkeys(ms))} on {mach}" for mach, ms in by.items()]
    b = d["budget"]
    out.append("  budget: " + (f"${b['spent_usd']:.2f} of ${b['budget_usd']:.0f} today · {b['calls']} cloud calls · "
                               f"{b['blocked']} blocked" if b.get("available") else b.get("reason", "?")))
    return out


def boards(d: dict) -> list[str]:
    """The workspace server's /api/boards, the welcome page's list."""
    b = d["boards"]
    newest = ""
    if b:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(b[0]["modified"] / 1000))
        newest = f", the newest {b[0]['board']} (page {b[0]['latest']}, {when})"
    return [f"  {len(b)} boards, {sum(x['pages'] for x in b)} pages{newest}"]


def walls(d: dict) -> list[str]:
    """The kernel's self-test from its /info (R-63), in one word: `pending` until both the walls' probe and the
    certification have answered, `ok`, or `failed: ` with the reason (vm/distro/guest.sh waits on it)."""
    s = d.get("sandbox") or {}
    c = s.get("certify") or {}
    if "ok" not in s or ("ok" not in c and s.get("ok")):
        return ["pending"]
    if s["ok"] and c.get("ok"):
        return ["ok"]
    failed = {k: v for k, v in {**s.get("checks", {}), **c.get("checks", {})}.items() if not v}
    return ["failed: " + str(s.get("error") or c.get("error") or failed)[:300]]


def kernel_up(d: dict) -> list[str]:
    """A kernel on a server of its own once its walls' probe has answered (kernel/vm/deploy.sh); a `KeyError` before."""
    s = d["sandbox"]
    if s.get("ok") is None:
        raise KeyError("the walls' probe has not answered yet")
    return [f"kernel up: {d['machine']} slots {d.get('slots')} mathlib {str(d['mathlib_rev'])[:7]} walls "
            + ("ok" if s.get("ok") else "FAILED: " + str(s.get("error"))[:300])]


def row_marks(d: dict) -> list[str]:
    """Each row's marks on a page of the external routes (server/external.py), the rows apart by spaces."""
    return [" ".join(",".join(r.get("marks") or ["none"]) for r in d["rows"]) or "no row"]


def field(d, path: str) -> list[str]:
    """One value of a JSON answer, by its keys joined with dots: `field page`, `field money.spentTodayUsd`."""
    for k in path.split("."):
        d = d[k]
    return [d if isinstance(d, str) else json.dumps(d)]


SEARCH = (("loogle", "Loogle"), ("zbmath", "zbMATH mirror"), ("leansearch", "LeanSearch"))


def search_services(cfg: dict, here: str | None, info=None) -> list[str]:
    """Loogle, the zbMATH mirror and LeanSearch where the configuration puts them (search/vm/DEPLOY.md), each asked for
    its /info. `here` is the Mathlib revision of this machine's project: a service on another one is refused by
    search/client.py, so the line says so. `info(url)` answers a service's /info (urllib, unless a test gives one)."""
    if info is None:
        def info(url: str) -> dict:
            with urllib.request.urlopen(url.rstrip("/") + "/info", timeout=30) as r:
                return json.load(r)
    search = cfg.get("search") or {}
    out = []
    for name, say in SEARCH:
        t = search.get(name) or {}
        url = t.get("url")
        if not url:
            out.append(f"  {say}: not configured")
            continue
        if t.get("via") == "egress":                               # the public service, through the egress gateway
            out.append(f"  {say}: {url}, through the egress gateway (consent: Mathlib search)")
            continue
        try:
            d = info(url)
        except Exception as e:                                     # noqa: BLE001
            out.append(f"  {say}: not answering on {url} ({type(e).__name__}) · search/vm/DEPLOY.md")
            continue
        if name == "loogle":
            what = f"ready, {d.get('queries', 0)} queries" if d.get("ready") else "index not ready"
        elif name == "zbmath":
            what = f"{int(d.get('publications', 0)):,} publications, {int(d.get('reviews', 0)):,} with a review"
        else:
            what = f"{int(d.get('declarations', 0)):,} declarations"
        rev = d.get("mathlibRev")
        mism = (f" · Mathlib {str(rev)[:7]}, the kernel here has {here[:7]}: deploy search/vm again"
                if rev and here and rev != here else "")
        out.append(f"  {say}: {what}{mism}")
    return out


FROM_STDIN = {"proxy": proxy, "app-token": app_token, "kernel": kernel, "sandbox": sandbox, "strip": strip, "boards": boards,
              "walls": walls, "kernel-up": kernel_up, "row-marks": row_marks}


def main(argv: list[str]) -> int:
    """python3 -m server.status_lines proxy|app-token|kernel|sandbox|strip|boards|walls|kernel-up|row-marks < answer.json
    python3 -m server.status_lines field <key.key…> < answer.json
    python3 -m server.status_lines search-services"""
    cmd = argv[0] if len(argv) == 1 else ""
    if argv[:1] == ["field"] and len(argv) == 2:
        try:
            lines = field(json.load(sys.stdin), argv[1])
        except (ValueError, KeyError, TypeError, IndexError) as e:
            print(f"  the answer has no {argv[1]} ({type(e).__name__})", file=sys.stderr)
            return 1
    elif cmd == "search-services":
        from server.config import load_config, mathlib_rev
        cfg = load_config()
        lines = search_services(cfg, mathlib_rev(cfg))
    elif cmd in FROM_STDIN:
        try:
            lines = FROM_STDIN[cmd](json.load(sys.stdin))
        except (ValueError, KeyError, TypeError) as e:
            print(f"  the answer could not be read ({type(e).__name__}: {e})", file=sys.stderr)
            return 1
    else:
        print(main.__doc__, file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
