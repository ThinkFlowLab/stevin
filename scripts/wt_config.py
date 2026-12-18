#!/usr/bin/env python3
"""A worktree slot's configuration, derived from the account's main installation (scripts/wt.sh).

An account may have worktree slots: more installations in the same account, each a git worktree `~/stevin-wt/wt<k>` on
a branch of its own, with its own server, driver, kernel, sandbox, proxy and gateway, its ports at the account's offset
+ 100·k. How many slots the account has is in its main installation's `config/endpoints.local.toml`
(`[instance] worktree_slots`, written by hosted/instance.py from the registry, which also has the firewall protect the
slots' ports). This writes, standard library only, from the main installation's files:

    wt_config.py slots <live root>                   how many slots the account has (0: none)
    wt_config.py offset <live root> <k>              the slot's port offset
    wt_config.py local <live root> <k>               the slot's config/endpoints.local.toml
    wt_config.py spending <live root> [--daily USD]  the slot's config/spending.toml: a fifth of the live daily limit
    wt_config.py earlier <live root>                 the kept earlier kernel projects, `<lean_dir> <mathlib project>`
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

STEP = 100                    # a slot's offset above the account's (hosted/instance.SLOT_STEP)
SLOT_KERNEL_SLOTS = 8         # every kernel draws from the machine's pool of 64 Lean runs anyway (kernel/pool.py)
SPENDING_SHARE = 5            # a slot's daily limit: a fifth of the live one, unless --daily
# The checker tools of the earlier toolchain, built once in the main checkout (kernel/tools/setup.sh): a slot names them
# there by absolute path instead of building or copying them (config/endpoints.toml [kernel], paths relative to a root).
TOOLS = ("comparator", "lean4export", "nanoda")


def slot_offset(live: dict, k: int) -> int:
    return int((live.get("instance") or {}).get("port_offset") or 0) + STEP * k


def slice_names(k: int) -> tuple[str, str]:
    """The slot's systemd slices: kernel, sandbox. Under stevin.slice like the main installation's, never under them
    (systemd nests a slice under the one its name extends by a dash), so a slot's caps neither overwrite nor share the
    main installation's `stevin-sandbox.slice`."""
    return f"stevin-wt{k}-kernel.slice", f"stevin-wt{k}-sandbox.slice"


def slot_local(live: dict, k: int, live_root: Path, base: dict | None = None) -> dict:
    """The slot's endpoints.local.toml as a dict: the main installation's, with the slot's offset, fewer kernel slots,
    slices of its own, and the checker tools named in the main checkout."""
    if not 1 <= k <= 9:
        raise ValueError(f"slot {k}: 1 to 9")
    n = int((live.get("instance") or {}).get("worktree_slots") or 0)
    if k > n:
        raise ValueError(f"slot {k}: the account has {n} slot{'s' if n != 1 else ''} (the admin sets `worktrees` in the registry)")
    out = {t: (dict(v) if isinstance(v, dict) else v) for t, v in live.items()}
    inst = dict(out.get("instance") or {})
    inst.pop("worktree_slots", None)
    inst["port_offset"] = slot_offset(live, k)
    inst["worktree_slot"] = k
    out["instance"] = inst
    ks, ss = slice_names(k)
    kernel = dict(out.get("kernel") or {})
    kernel["slots"] = min(int(kernel.get("slots", SLOT_KERNEL_SLOTS)), SLOT_KERNEL_SLOTS)
    kernel["repls"] = min(int(kernel.get("repls", 1)), 1)      # each holds about 5 GB while a page is open in the slot
    kernel["slice"] = ks
    for tool in TOOLS:
        rel = kernel.get(tool) or ((base or {}).get("kernel") or {}).get(tool)
        if isinstance(rel, str) and not rel.startswith(("/", "~")):
            kernel[tool] = str(live_root / rel)
    out["kernel"] = kernel
    out["sandbox"] = {**(out.get("sandbox") or {}), "slice": ss}
    return out


def slot_spending(text: str, daily: float | None) -> str:
    """The live spending.toml with the slot's daily limit: `daily`, or a fifth of the live one. Text that is not Lean:
    the one `daily_usd` line is replaced, comments and the rest kept."""
    m = re.search(r"(?m)^daily_usd\s*=\s*([0-9.]+)\s*$", text)
    live = float(m.group(1)) if m else None
    usd = daily if daily is not None else (round(live / SPENDING_SHARE, 2) if live is not None else None)
    if usd is None:
        return text
    line = f"daily_usd = {usd:.2f}"
    return text[:m.start()] + line + text[m.end():] if m else text.replace("[spending]", f"[spending]\n{line}", 1)


# --- writing TOML (standard library only) -----------------------------------------------------------------------------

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


def dumps(d: dict, head: str) -> str:
    """Tables of scalars, lists and inline tables, nested tables as dotted names (what endpoints.local.toml holds)."""
    out = [head]

    def table(name: str, t: dict) -> None:
        scalars = {k: v for k, v in t.items() if not isinstance(v, dict)}
        if scalars or not name:
            if name:
                out.extend(["", f"[{name}]"])
            out.extend(f"{k} = {_q(v)}" for k, v in scalars.items())
        for k, v in t.items():
            if isinstance(v, dict):
                table(f"{name}.{k}" if name else k, v)

    table("", d)
    return "\n".join(out) + "\n"


def front_links(live: dict, user: str, k: int, port: int) -> list[str]:
    """What `./stevinctl wt link <k>` says about the front: each installation has its own address there,
    `<origin>/<name>/`, the slot's name being `<user>-wt<k>`. The front's list is on the front, so the line that adds the
    slot is printed for the admin to run there once; its link (`/k/<token>`) opens the slot's address in a browser, after
    which the address alone does."""
    origin = (live.get("instance") or {}).get("public_origin")
    if not origin:
        return ["no front: this installation has no [instance] public_origin"]
    name = f"{user}-wt{k}"
    return [f"on the front, once:  sudo stevin-front add {name} {port}   (prints the slot's link; open it once per browser)",
            f"the slot:            {origin}/{name}/",
            f"the main one:        {origin}/{user}/"]


def read(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["slots", "offset", "local", "spending", "earlier", "links"])
    ap.add_argument("live_root", type=Path)
    ap.add_argument("k", type=int, nargs="?")
    ap.add_argument("--daily", type=float)
    ap.add_argument("--user")
    ap.add_argument("--port", type=int)
    a = ap.parse_args(argv)
    root = a.live_root.expanduser().resolve()
    local_file = root / "config" / "endpoints.local.toml"
    live = read(local_file) if local_file.exists() else {}
    if a.cmd == "slots":
        print(int((live.get("instance") or {}).get("worktree_slots") or 0))
    elif a.cmd == "offset":
        if a.k is None:
            ap.error("offset needs the slot number")
        print(slot_offset(live, a.k))
    elif a.cmd == "local":
        if a.k is None:
            ap.error("local needs the slot number")
        try:
            d = slot_local(live, a.k, root, read(root / "config" / "endpoints.toml"))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        print(dumps(d, f"# Worktree slot {a.k}: written by scripts/wt_config.py from {local_file}; `./stevinctl wt refresh {a.k}`"
                       " writes it again."), end="")
    elif a.cmd == "links":
        print("\n".join(front_links(live, a.user, a.k, a.port)))
    elif a.cmd == "spending":
        f = root / "config" / "spending.toml"
        print(slot_spending(f.read_text() if f.exists() else "[spending]\n", a.daily), end="")
    else:
        for e in (live.get("kernel") or {}).get("earlier") or []:
            print(e["lean_dir"], e["mathlib_project"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
