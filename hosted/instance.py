#!/usr/bin/env python3
"""The worker's registry of installations (a hosted installation): one Linux account per user, each with its own
checkout, ports moved by an offset, and the files that make it one installation among several.

The registry is `/etc/stevin/worker.toml` (root's): the worker's tunnel address, the public origin, the shared Mathlib
project and the shared search services, and per user an offset. From it this writes, standard library only:

    instance.py local <user>        the account's config/endpoints.local.toml
    instance.py budgets <user>      the account's config/budgets.local.toml (the worker's cores, not a laptop's)
    instance.py nft                 the worker's nftables rules: nothing in but ssh, and on the tunnel the users' servers;
                                    an account's own ports reached only by that account and root
    instance.py ports               every user's server port, for hosted/front.py on the front
    instance.py slots <user>        the account's worktree slots (`worktrees = N`), one `<k> <server port>` per line
    instance.py developers          the accounts marked `developer = true`: hosted/update.sh never pulls or restarts them
    instance.py zone                the zone's name, exit 1 when the machine is in none
    instance.py web-proxy           the zone's web proxy, for the scripts' own downloads (exit 1 outside a zone)
    instance.py zone-policy         /etc/stevin-zone.toml: the consent components locked off (server/consent.zone)
    instance.py without <user>      the registry's text without the user's tables, checked (hosted/remove-user.sh)
    instance.py add-user <user> --offset N --author NAME
                                    the user's table written into the registry, its other keys kept (hosted/add-user.sh)
    instance.py zone-registry --conf ZONE.toml --toolchain TOOLCHAIN
                                    the registry for a zone's server, from the zone's file, its users kept
                                    (hosted/provision-zone.sh)

A machine in a restricted network zone has a `[zone]` table: its model on a vLLM
server inside the zone, the web proxy the egress gateway alone goes out through, the addresses the firewall lets anything
reach directly, the components locked off. The users' servers then listen on the loopback, where Caddy on the same
machine reaches them; there is no tunnel and no front elsewhere.

An account may have worktree slots: `worktrees = N` (0 to 9) gives it N more installations in the
same account, each a git worktree `~/stevin-wt/wt<k>` started by `./stevinctl wt` with its ports at the account's offset
+ 100·k. The firewall protects a slot's ports like the account's own, and the account's endpoints.local.toml says how
many slots it has (`[instance] worktree_slots`), since the account cannot read this registry.

`--registry FILE` changes the path (the tests use it).
"""

from __future__ import annotations

import argparse
import pwd
import re
import sys
import tomllib
from pathlib import Path

REGISTRY = Path("/etc/stevin/worker.toml")
SERVER_PORT = 8765
NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
OWN = (8402, 8403, 8404, 8600, 8610, 8620, 8765, 8766)      # an installation's own ports before the offset (server/config.OWN_PORTS)
SHARED = (8002, 8088, 8089, 8090)     # the worker's own services (embeddings, Loogle, the zbMATH mirror, LeanSearch): no slot may take one
SLOT_STEP = 100                       # a worktree slot's ports: the account's + 100·k (no two OWN ports differ by a multiple of 100)
MAX_SLOTS = 9
# The agents' tables of config/endpoints.toml that make model calls (tests/test_instance.py holds them to the file): in a zone
# every one goes to the zone's model, which reads text only.
ZONE_ROLES = ("conjecturer", "reader", "formaliser", "sage", "librarian", "critic", "genius", "verifier", "experimenter")
# Off in a zone whatever the gear says: each runs on the machine itself (an endpoint with `controlled = true`) or not at
# all. Literature search and web research stay the account's to choose: simple search queries and downloads may leave.
ZONE_LOCKED = ("models", "speech", "mathlib_search", "experiments", "kernel", "telemetry", "updates")


def load(path: Path) -> dict:
    with path.open("rb") as f:
        reg = tomllib.load(f)
    bad = check(reg)
    if bad:
        raise SystemExit("; ".join(bad))
    return reg


def check(reg: dict) -> list[str]:
    bad = []
    w = reg.get("worker", {})
    for k in ("public_origin", "mathlib_project") + (() if reg.get("zone") else ("wg_address",)):
        if not w.get(k):
            bad.append(f"[worker] {k} is missing")
    z = reg.get("zone")
    if z is not None:
        for k in ("name", "model_url", "model", "web_proxy"):
            if not z.get(k):
                bad.append(f"[zone] {k} is missing")
        if "reasoning_off" in z and not isinstance(z["reasoning_off"], dict):
            bad.append("[zone] reasoning_off must be a table of request fields, e.g. { chat_template_kwargs = { thinking = false } }")
        for c in z.get("locked_off") or []:
            if c not in ZONE_LOCKED + ("literature", "web_research", "web"):      # "web": web_research's older name
                bad.append(f"[zone] locked_off: {c!r} is not a consent component")
    taken: dict[int, str] = {}
    for name, u in reg.get("users", {}).items():
        if not NAME.match(name):
            bad.append(f"{name}: not a valid account name")
        off = u.get("offset")
        if not isinstance(off, int) or off < 0 or off % 1000 or off > 50000:
            bad.append(f"{name}: offset must be 0, 1000, 2000, …")
            continue
        if "developer" in u and not isinstance(u["developer"], bool):
            bad.append(f"{name}: developer must be true or false")
        ps = u.get("part_share")
        if ps is not None and (not isinstance(ps, (int, float)) or isinstance(ps, bool) or not 0 < ps <= 1):
            bad.append(f"{name}: part_share must be more than 0 and at most 1")
        n = u.get("worktrees", 0)
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= MAX_SLOTS:
            bad.append(f"{name}: worktrees must be 0 to {MAX_SLOTS}")
            n = 0
        for who, o in [(name, off)] + [(f"{name} slot {k}", off + SLOT_STEP * k) for k in range(1, n + 1)]:
            for p in OWN:
                if p + o in taken:
                    bad.append(f"{who}: port {p + o} is also {taken[p + o]}'s")
                elif p + o in SHARED:
                    bad.append(f"{who}: port {p + o} is a shared service's")
                taken[p + o] = who
    return bad


def without(text: str, user: str) -> str:
    """The registry's text with `[users.<user>]` and every table under it taken out, the rest as written (comments
    included); refused when the user is not in it, when the cut would change anything else, or when what is left does
    not pass `check`."""
    if user not in tomllib.loads(text).get("users", {}):
        raise SystemExit(f"no user {user} in the registry")
    head = re.compile(rf"^\[users\.{re.escape(user)}(\.[^\]]*)?\]\s*(#.*)?$")
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("["):
            skipping = bool(head.match(line.strip()))
        if not skipping:
            out.append(line)
    left = "".join(out).rstrip("\n") + "\n"      # a cut table's blank lines go with it: none are added or merged elsewhere
    reg, want = tomllib.loads(left), tomllib.loads(text)
    del want["users"][user]
    if reg != want:
        raise SystemExit(f"taking out {user}'s tables would change more than {user}: edit the registry by hand")
    bad = check(reg)
    if bad:
        raise SystemExit("; ".join(bad))
    return left


def with_user(text: str, user: str, offset: int, author: str) -> str:
    """The registry's text with `[users.<user>]` written at the end, at `offset` with `author`: a rerun keeps the
    account's other keys (developer, kernel_slots, …). Refused when the result does not pass `check`."""
    reg = tomllib.loads(text)
    keep = reg.get("users", {}).get(user, {})
    if user in reg.get("users", {}):
        text = re.sub(rf"(?ms)^\[users\.{re.escape(user)}\]\n.*?(?=^\[|\Z)", "", text).rstrip("\n") + "\n"
    text += f"\n[users.{user}]\noffset = {int(offset)}\nauthor = {_q(author)}\n" + "".join(
        f"{k} = {_q(v)}\n" for k, v in keep.items() if k not in ("offset", "author") and not isinstance(v, (dict, list)))
    bad = check(tomllib.loads(text))
    if bad:
        raise SystemExit("; ".join(bad))
    return text


def zone_registry(reg: dict, zone_file: dict, toolchain: str) -> str:
    """The registry of a zone's server (hosted/provision-zone.sh): `[worker]` with a zone's defaults under what the
    registry already says, `[worker.search]` as it was, `[zone]` from the zone's file, and the users as they were.
    Refused when the result does not pass `check`."""
    z = zone_file["zone"]
    version = toolchain.rsplit(":", 1)[-1]
    worker = {"wg_address": "127.0.0.1", "public_origin": f"https://{z['host']}",
              "mathlib_project": f"/srv/stevin/mathlib-{version}", "machine": f"the server in {z['name']}",
              "kernel_slots": 12, "lean_pool_dir": "/srv/stevin/lean-pool", "lean_pool": 24, "cpu_quota_percent": 800,
              **{k: v for k, v in (reg.get("worker") or {}).items() if not isinstance(v, dict)}}
    search = (reg.get("worker") or {}).get("search") or {}
    zone = {k: z[k] for k in ("name", "model_url", "model", "web_proxy", "locked_off", "reasoning_off") if k in z}
    tables = [("worker", worker)] + ([("worker.search", search)] if search else []) + [("zone", zone)]
    text = toml(tables, "# The registry (hosted/instance.py), written by hosted/provision-zone.sh; add-user.sh adds the users.")
    for name, u in (reg.get("users") or {}).items():
        text += f"\n[users.{name}]\n" + "".join(f"{k} = {_q(v)}\n" for k, v in u.items())
    bad = check(tomllib.loads(text))
    if bad:
        raise SystemExit("; ".join(bad))
    return text


def developers(reg: dict) -> list[str]:
    """Accounts someone develops in: their checkout is on the developer's branches."""
    return sorted(u for u, v in reg.get("users", {}).items() if v.get("developer") is True)


def server_port(reg: dict, user: str) -> int:
    return SERVER_PORT + int(reg["users"][user]["offset"])


def slots(reg: dict, user: str) -> list[tuple[int, int]]:
    """The account's worktree slots: (k, the slot's offset), k = 1 … `worktrees`."""
    u = reg["users"][user]
    return [(k, int(u["offset"]) + SLOT_STEP * k) for k in range(1, int(u.get("worktrees", 0)) + 1)]


def _q(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_q(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_q(x)}" for k, x in v.items()) + " }"
    s = str(v)
    if any(c in s for c in '"\\\n'):
        raise ValueError(f"unsafe value {s!r}")
    return f'"{s}"'


def toml(tables: list[tuple[str, dict]], head: str) -> str:
    out = [head]
    for name, t in tables:
        out += ["", f"[{name}]"] + [f"{k} = {_q(v)}" for k, v in t.items()]
    return "\n".join(out) + "\n"


def toolchain_of(project: Path) -> str | None:
    try:
        return (project / "lean-toolchain").read_text().strip()
    except OSError:
        return None


def mathlib_for(base: Path, toolchain: str | None) -> tuple[Path, list[Path]]:
    """The shared Mathlib project for an account's toolchain, and the others there are:
    `[worker] mathlib_project` names the first, and the one of another toolchain sits beside it as
    `<mathlib_project>-<version>` (hosted/provision-mathlib.sh). An account moves when its checkout's `lean-toolchain`
    does, so an account not yet updated keeps the Mathlib its kernel was built for."""
    found = [base] + sorted(base.parent.glob(base.name + "-v*"))
    found = [m for m in found if toolchain_of(m)]
    want = next((m for m in found if toolchain_of(m) == toolchain), base)
    return want, [m for m in found if m != want]


def local(reg: dict, user: str, *, home: Path | None = None) -> str:
    """config/endpoints.local.toml for one account. The kernel, the sandbox and the proxy are the account's own (their
    ports moved by the offset when the file is read, server/config.with_port_offset); Loogle and the zbMATH mirror are
    the worker's, shared; LeanSearch is the worker's own when the registry names it (`[worker.search] leansearch`, on the
    worker's GPU, hosted/leansearch-worker.sh), else the public one through the account's egress gateway."""
    w, u = reg["worker"], reg["users"][user]
    machine = w.get("machine", "the Stevin worker")
    search = w.get("search", {})
    if home is None:
        try:
            home = Path(pwd.getpwnam(user).pw_dir)
        except KeyError:
            home = Path("/nonexistent")
    mathlib, others = mathlib_for(Path(w["mathlib_project"]), toolchain_of(home / "stevin" / "kernel" / "lean"))
    # re-checks of certificates graded with an earlier toolchain, by the kernel project kept for it:
    # kernel/lean-<version> with that toolchain's Mathlib
    earlier = [{"lean_dir": f"kernel/lean-{toolchain_of(m).rsplit(':', 1)[-1]}", "mathlib_project": str(m)} for m in others
               if (home / "stevin" / "kernel" / f"lean-{toolchain_of(m).rsplit(':', 1)[-1]}").is_dir()]
    z = reg.get("zone")
    hosts = ["127.0.0.1"] if z or w.get("wg_address") in (None, "127.0.0.1") else ["127.0.0.1", w["wg_address"]]
    tables = [
        ("instance", {"port_offset": int(u["offset"]), "author": u.get("author", user), "public_origin": w["public_origin"],
                      **({"worktree_slots": int(u["worktrees"])} if u.get("worktrees") else {}),
                      # the operator's notice on the welcome page, an HTML fragment in a file of the site's (R-117)
                      **({"notice": str(w["notice"])} if w.get("notice") else {})}),
        ("server", {"host": hosts, "tls": False}),
        ("kernel", {"url": "http://127.0.0.1:8600", "fallback_url": "http://127.0.0.1:8600", "machine": machine,
                    "fallback_machine": machine, "controlled": True, "fallback_controlled": True,
                    "slots": int(u.get("kernel_slots", w.get("kernel_slots", 32))),
                    "repls": int(u.get("repls", w.get("repls", 2))), "mathlib_project": str(mathlib),
                    # the machine's pool of Lean runs, shared by every account's kernel (kernel/pool.py)
                    **({"pool_dir": w["lean_pool_dir"], "pool_size": int(w.get("lean_pool", 64))} if w.get("lean_pool_dir") else {}),
                    "token_file": ".run/kernel.token", **({"earlier": earlier} if earlier else {})}),
        # the Sage image the admin saved once for every account (hosted/sage-image.sh): `setup sage` loads it
        ("sandbox", {"token_file": ".run/sandbox.token", **({"docker_image_file": str(w["sage_image"])} if w.get("sage_image") else {})}),
        # the account's share of a part of a shared key's week (proxy/broker.py PART_SHARE); none: not capped
        *([("proxy", {"part_share": float(u["part_share"])})] if "part_share" in u else []),
        ("search.loogle", {"url": search.get("loogle", "http://127.0.0.1:8088"), "controlled": True, "machine": machine}),
        ("search.zbmath", {"url": search.get("zbmath", "http://127.0.0.1:8089"), "controlled": True, "machine": machine}),
        ("search.leansearch", {"url": search["leansearch"], "controlled": True, "machine": machine, "timeout_s": 20}
                              if search.get("leansearch") else
                              {"url": "https://leansearch.net", "controlled": False, "via": "egress", "machine": "leansearch.net",
                               "timeout_s": 60}),
        ("speech.local", {"url": ""}),          # no Whisper here: speech goes through the account's proxy, with consent
    ]
    if w.get("librarian_contact") and not z:
        # the site's contact for the services that ask for one (config/egress.toml says why); never in the code
        tables.append(("egress", {"user_agent": f"stevin librarian (mailto:{w['librarian_contact']})"}))
    if z:
        tables = [t for t in tables if t[0] != "search.leansearch"] + zone_tables(z, search)
    return toml(tables, f"# Written by hosted/instance.py for {user} from {REGISTRY}; edits here are overwritten.")


def zone_tables(z: dict, search: dict) -> list[tuple[str, dict]]:
    """What a zone adds to an account's endpoints: the proxy forwards to the zone's model (its key in ~/.apikeys/zone),
    every agent's table names that model, on a machine the zone controls, reading text only; the egress gateway goes out
    through the zone's web proxy; LeanSearch is the machine's own (on its CPU, hosted/leansearch-worker.sh --cpu), never
    the public one."""
    model, where = str(z["model"]), str(z["name"])
    return ([("proxy", {"upstream": "zone"}),
             ("upstream.zone", {"url": str(z["model_url"]), "api_key_file": "~/.apikeys/zone", "controlled": True, "kind": "vllm"}),
             # the zone's own model costs nothing per call: stated, so that the daily limit counts it (proxy/upstreams.py)
             ("upstream.zone.prices", {"default": [0, 0]}),
             ("models", {"quick": [model]}),
             # the gateway goes out through the zone's proxy, says no name of anyone, and fetches no page by an arbitrary
             # URL: the `web` service serves only OpenRouter's web search, which the zone's model never answers, and the
             # `research` route checks the address it connects to, which a web proxy would choose in its place;
             # TheoremSearch takes a sentence and keeps it
             ("egress", {"proxy": str(z["web_proxy"]), "user_agent": "stevin librarian", "off": ["web", "research", "theoremsearch"]}),
             ("search.leansearch", {"url": search.get("leansearch", "http://127.0.0.1:8090"), "controlled": True,
                                    "machine": where, "timeout_s": 20})]
            + [(f"agents.{r}", {"model": model, "controlled": True, "vision": False, "machine": where,
                                **({"reasoning_off_body": dict(z["reasoning_off"])} if isinstance(z.get("reasoning_off"), dict) else {})})
               for r in ZONE_ROLES]
            # the prover's table is a model alone, laid over the Formaliser's (server/config.FALLBACK): the zone's model
            # too, or it would ask the zone's server for the model shipped for the prover
            + [("agents.prover", {"model": model})])


def zone_policy(reg: dict) -> str:
    """/etc/stevin-zone.toml, read by server/consent.zone in every account: the zone's name and what stays off."""
    z = reg["zone"]
    # the defaults and whatever the registry adds, never fewer: a list there does not replace them
    locked = list(dict.fromkeys(list(ZONE_LOCKED) + list(z.get("locked_off") or [])))
    return toml([("zone", {"name": str(z["name"]), "locked_off": locked})],
                f"# Written by hosted/instance.py zone-policy from {REGISTRY}; the accounts read it and cannot write it.")


def budgets(reg: dict, user: str) -> str:
    w, u = reg["worker"], reg["users"][user]
    sb = {"cpu_quota_percent": int(u.get("cpu_quota_percent", w.get("cpu_quota_percent", 1600))),
          "max_concurrent": int(u.get("sandbox_runs", w.get("sandbox_runs", 2)))}
    return toml([("sandbox", sb)], f"# Written by hosted/instance.py for {user}: the worker's cores, not a laptop's.")


def own_ports(reg: dict, user: str) -> list[int]:
    """The account's ports and its worktree slots' (a slot runs under the account's uid, so one rule covers both)."""
    offs = [int(reg["users"][user]["offset"])] + [o for _, o in slots(reg, user)]
    return [p + o for o in offs for p in OWN]


def nft(reg: dict, uid=lambda name: pwd.getpwnam(name).pw_uid) -> str:
    """The worker's filter. In: nothing but ssh (keys only, sshd's own setting) and, on the tunnel, the users' workspace
    servers; WireGuard's own packets are answers to the worker's own keepalives and pass as established. Out (for
    accounts with a shell here): an account's own ports, the workspace server above all, which has no
    authentication of its own, are reached only by that account's processes and by root (hosted/update.sh asks each
    server's /api/idle); any other local account gets a reset. The front's requests come in on wg0 and are not
    affected."""
    users = sorted(reg.get("users", {}))
    z = reg.get("zone")
    ports = ", ".join(str(server_port(reg, u)) for u in users)
    # the front reaches a worktree slot's server on the tunnel too (its own link, hosted/front.py)
    slot_ports = [SERVER_PORT + o for u in users for _, o in slots(reg, u)]
    tunnel = ", ".join([ports] + [str(p) for p in slot_ports]) if ports else ports
    lines = ["#!/usr/sbin/nft -f", "# Written by hosted/instance.py nft; applied by hosted/firewall.sh.",
             "table inet stevin", "delete table inet stevin", "table inet stevin {", "\tchain input {",
             "\t\ttype filter hook input priority filter; policy drop;",
             "\t\tiif lo accept",
             "\t\tct state established,related accept",
             "\t\tct state invalid drop",
             "\t\tmeta l4proto { icmp, ipv6-icmp } accept",
             "\t\tudp dport 68 accept",
             "\t\ttcp dport 22 accept"]
    if z:
        lines.append("\t\ttcp dport 443 accept      # Caddy, the users' door on this machine (a zone: no tunnel, no front)")
    elif ports:
        lines.append(f'\t\tiifname "wg0" tcp dport {{ {tunnel} }} accept')
    lines += ["\t}", "\tchain output {", "\t\ttype filter hook output priority filter; policy accept;"]
    if z and ports:
        # Caddy on this machine reaches the users' workspace servers, and no other port of theirs (without it the rule
        # below resets its connections and every link answers 502; on the worker Caddy's come in through the tunnel)
        try:
            lines.append(f'\t\toif "lo" tcp dport {{ {ports} }} meta skuid {uid("caddy")} accept   # Caddy, the users\' door')
        except KeyError:
            pass
    for u in users:
        own = ", ".join(str(p) for p in own_ports(reg, u))
        lines.append(f"\t\tct state new tcp dport {{ {own} }} meta skuid != {{ 0, {uid(u)} }} reject with tcp reset   # {u}")
    # nothing refused on the way out, in a zone too: the company's firewall stops what leaves the intranet, and the way
    # out it leaves open, the web proxy on the loopback, every account reaches anyway
    lines += ["\t}", "}", ""]
    return "\n".join(lines)



def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["local", "budgets", "nft", "ports", "slots", "developers", "zone", "zone-policy",
                                    "web-proxy", "without", "add-user", "zone-registry"])
    ap.add_argument("user", nargs="?")
    ap.add_argument("--registry", type=Path, default=REGISTRY)
    ap.add_argument("--offset", type=int)
    ap.add_argument("--author")
    ap.add_argument("--conf", type=Path)
    ap.add_argument("--toolchain")
    a = ap.parse_args(argv)
    if a.cmd == "add-user":
        if not a.user or a.offset is None or not a.author:
            ap.error("add-user <user> --offset N --author NAME")
        a.registry.write_text(with_user(a.registry.read_text(), a.user, a.offset, a.author))
        return 0
    if a.cmd == "zone-registry":
        if not a.conf or not a.toolchain:
            ap.error("zone-registry --conf ZONE.toml --toolchain TOOLCHAIN")
        reg = tomllib.loads(a.registry.read_text()) if a.registry.exists() else {}   # not yet complete: not `load`
        with a.conf.open("rb") as f:
            text = zone_registry(reg, tomllib.load(f), a.toolchain)
        a.registry.write_text(text)
        z = tomllib.loads(text)
        print(f"{a.registry}: [zone] {z['zone']['name']}, {len(z.get('users') or {})} users kept")
        return 0
    if a.cmd == "without":
        print(without(a.registry.read_text(), a.user), end="")
        return 0
    reg = load(a.registry)
    if a.cmd == "slots":
        if a.user not in reg.get("users", {}):
            print(f"no user {a.user} in {a.registry}", file=sys.stderr)
            return 2
        for k, o in slots(reg, a.user):
            print(k, SERVER_PORT + o)
        return 0
    if a.cmd in ("local", "budgets"):
        if a.user not in reg.get("users", {}):
            print(f"no user {a.user} in {a.registry}", file=sys.stderr)
            return 2
        print((local if a.cmd == "local" else budgets)(reg, a.user), end="")
    elif a.cmd == "nft":
        print(nft(reg), end="")
    elif a.cmd == "developers":
        for u in developers(reg):
            print(u)
    elif a.cmd in ("zone", "web-proxy"):
        if not reg.get("zone"):
            return 1
        print(reg["zone"]["name" if a.cmd == "zone" else "web_proxy"])
    elif a.cmd == "zone-policy":
        if not reg.get("zone"):
            print(f"{a.registry} has no [zone]", file=sys.stderr)
            return 2
        print(zone_policy(reg), end="")
    else:
        for u in sorted(reg.get("users", {})):
            print(u, server_port(reg, u))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
