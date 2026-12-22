"""config/endpoints.toml, with a machine's own config/endpoints.local.toml merged over it: one loader for every
process that reads the endpoints (the server, the driver, the kernel service), so a local file changes all of them
alike. The local file is ignored by git; on a machine that runs the kernel for another it sets, for instance,
`[kernel] slots`."""

from __future__ import annotations

import re
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def merge_config(base: dict, override: dict) -> dict:
    """`override` on top of `base`, table by table: a key in the override replaces the same key in the base,
    and a table in both is merged the same way, so a local file can set [server] host alone."""
    out = dict(base)
    for k, v in override.items():
        out[k] = merge_config(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(root: Path = ROOT) -> dict:
    """config/endpoints.toml, and config/endpoints.local.toml merged over it when the file exists, with the instance's
    port offset applied (`with_port_offset`). `STEVIN_MATHLIB_PROJECT`, when set, is `[kernel] mathlib_project`:
    setup sets it for the steps it runs, so that what they build reads the Mathlib it installed, with or without a
    configuration (`./stevinctl setup --prefetch` writes none)."""
    with (root / "config" / "endpoints.toml").open("rb") as f:
        cfg = tomllib.load(f)
    local = root / "config" / "endpoints.local.toml"
    if local.exists():
        with local.open("rb") as f:
            cfg = merge_config(cfg, tomllib.load(f))
    if os.environ.get("STEVIN_MATHLIB_PROJECT"):
        cfg = merge_config(cfg, {"kernel": {"mathlib_project": os.environ["STEVIN_MATHLIB_PROJECT"]}})
    return with_service_machine(with_port_offset(cfg))


def with_service_machine(cfg: dict) -> dict:
    """Every table whose calls go through the metering proxy (`[agents.*]`, `[speech]`) and that names no `machine` of
    its own given the default model service's: its host, and "cloud" unless the service is on a machine the
    mathematician controls. The status strip and a `told` record say it (R-4), so they follow a change of service."""
    try:
        up = upstream(cfg)
    except ValueError:
        return cfg
    from urllib.parse import urlsplit
    label = f"{urlsplit(up['url']).hostname or up['name']} ({'' if up['controlled'] else 'cloud, '}via proxy)"
    port = (cfg.get("proxy") or {}).get("port")
    proxied = re.compile(rf"^https?://(?:127\.0\.0\.1|localhost):{port}(?=/|$)") if port else None

    def fill(t):
        if isinstance(t, dict) and "machine" not in t and proxied and proxied.match(str(t.get("url") or "")):
            t["machine"] = label
    for t in (cfg.get("agents") or {}).values():
        fill(t)
    fill(cfg.get("speech"))
    return cfg


# The ports of one installation's own processes (hosting): several installations share a machine, one
# account each, and `[instance] port_offset` moves all of these together; the egress gateway's port is in egress.toml.
OWN_PORTS = (("proxy", "port"), ("proxy", "admin_port"), ("server", "port"), ("server", "tls_port"), ("kernel", "port"),
             ("sandbox", "port"), ("mcp", "port"))
EGRESS_PORT = 8404


def port_offset(cfg: dict) -> int:
    return int((cfg.get("instance") or {}).get("port_offset") or 0)


def with_port_offset(cfg: dict) -> dict:
    """The configuration with `[instance] port_offset` added to this installation's own ports and to every loopback URL
    that names one of them (the agents' URLs to the proxy, the kernel's, the sandbox's). The ports of services the
    machine shares (Loogle, the zbMATH mirror) are not this installation's and stay. Applied once: the result says so."""
    off = port_offset(cfg)
    if not off or (cfg.get("instance") or {}).get("_offset_applied"):
        return cfg
    own = {int(cfg[t][k]) for t, k in OWN_PORTS if isinstance(cfg.get(t), dict) and k in cfg[t]} | {EGRESS_PORT}
    loopback = re.compile(r"^(https?://(?:127\.0\.0\.1|localhost)):(\d+)(?=/|$)")

    def move(v):
        if isinstance(v, dict):
            return {k: move(x) for k, x in v.items()}
        if isinstance(v, list):
            return [move(x) for x in v]
        if isinstance(v, str):
            m = loopback.match(v)
            if m and int(m.group(2)) in own:
                return f"{m.group(1)}:{int(m.group(2)) + off}{v[m.end():]}"
        return v
    out = move(cfg)
    for t, k in OWN_PORTS:
        if isinstance(out.get(t), dict) and k in out[t]:
            out[t] = {**out[t], k: int(out[t][k]) + off}
    out["instance"] = {**out["instance"], "_offset_applied": True}
    return out


def egress_port(egress_cfg: dict, root: Path = ROOT) -> int:
    """The egress gateway's port for this installation: config/egress.toml's, moved by the instance's port offset."""
    return int(egress_cfg.get("gateway", {}).get("port", EGRESS_PORT)) + port_offset(load_config(root))


def upstream(cfg: dict) -> dict:
    """The model endpoint the metering proxy forwards to: `[proxy] upstream` names a table `[upstream.<name>]` (default
    "openrouter"), whose `url` and `api_key_file` ./stevinctl hands to proxy/broker.py. A restricted zone names its own vLLM
    there. `openrouter` says whether it is OpenRouter, whose key and catalogue (weekly limit, prices) the proxy may ask
    about; `controlled` that it is on a machine the author controls (a zone's own model), so that the proxy asks no
    consent for it."""
    name = str((cfg.get("proxy") or {}).get("upstream") or "openrouter")
    table = (cfg.get("upstream") or {}).get(name)
    if not isinstance(table, dict) or not table.get("url"):
        raise ValueError(f"[proxy] upstream = {name!r}, but [upstream.{name}] has no url")
    kind = upstream_kind(table)
    return {"name": name, "url": str(table["url"]), "key_file": key_file(name, table), "kind": kind,
            "openrouter": kind == "openrouter", "controlled": table.get("controlled") is True}


UPSTREAM_KINDS = ("openrouter", "openai", "anthropic", "vllm", "sglang", "generic")


def upstream_kind(table: dict) -> str:
    """An upstream's kind (proxy/upstreams.py says what each takes): its table's `kind`, else "openrouter" for
    openrouter.ai and "generic" for any other URL."""
    k = str(table.get("kind") or "").strip().lower()
    if k:
        return k if k in UPSTREAM_KINDS else "generic"
    return "openrouter" if "openrouter.ai" in str(table.get("url") or "") else "generic"


def key_file(name: str, table: dict) -> str:
    """An upstream's key file: its `api_key_file`, else ~/.apikeys/<name>; "" when the table says `api_key_file = ""`
    (a server on the author's own machine that asks for no key)."""
    if "api_key_file" in table and not table["api_key_file"]:
        return ""
    fallback = "~/.apikeys/openrouter_ai" if name == "openrouter" else f"~/.apikeys/{name}"
    return str(Path(str(table.get("api_key_file") or fallback)).expanduser())


def upstreams(cfg: dict) -> dict:
    """Every model endpoint the metering proxy may forward to, as ./stevinctl hands them to proxy/broker.py in
    `.run/upstreams.json`: {"default": name, "upstreams": {name: {url, key_file, kind, controlled, prices}}}. The key
    files' paths only, never the keys. A table without a url, or whose name holds `/` or `:` (a model id names its
    upstream before a `:`), is left out."""
    default = upstream(cfg)["name"]
    out = {}
    for name, t in (cfg.get("upstream") or {}).items():
        if not isinstance(t, dict) or not t.get("url") or "/" in name or ":" in name:
            continue
        out[name] = {"url": str(t["url"]), "key_file": key_file(name, t), "kind": upstream_kind(t),
                     "controlled": t.get("controlled") is True, "prices": dict(t.get("prices") or {})}
    return {"default": default, "upstreams": out}


def egress_proxy(cfg: dict) -> str:
    """The web proxy the egress gateway alone goes out through (for a zone whose internet is behind one): `[egress]
    proxy`, or "" when the gateway goes out directly. ./stevinctl gives it to the gateway and to no other process."""
    return str((cfg.get("egress") or {}).get("proxy") or "")


def kernel_urls(cfg: dict) -> list[str]:
    """The kernel services to try, in order: [kernel] url, then fallback_url. Which machine answers is the kernel's
    own /info to say, never this file's (invariant 5: any machine the author controls)."""
    k = cfg.get("kernel", {})
    urls = [str(u).rstrip("/") for u in (k.get("url"), k.get("fallback_url")) if u]
    return list(dict.fromkeys(urls)) or ["http://127.0.0.1:8600"]


def mathlib_rev(cfg: dict) -> str | None:
    """The Mathlib revision of this machine's project ([kernel] mathlib_project): the one the Lemma retriever's index,
    the search services and every kernel must share."""
    import os
    return manifest_rev(Path(os.path.expanduser(cfg.get("kernel", {}).get("mathlib_project", ""))))


def lake_packages(project: Path) -> list[tuple[str, str, str, str]]:
    """Every git package of a Lean project's lake-manifest.json: (the packages' directory, its name, its url, its
    revision), for hosted/lake-prefetch.sh."""
    import json
    m = json.loads((project / "lake-manifest.json").read_text())
    d = m.get("packagesDir") or ".lake/packages"
    return [(d, p["name"], p["url"], p["rev"]) for p in m["packages"] if p.get("type") == "git"]


def manifest_rev(project: Path, package: str = "mathlib") -> str | None:
    """The revision of a package in a Lean project's lake-manifest.json, or None."""
    import json
    try:
        manifest = json.loads((project / "lake-manifest.json").read_text())
        return next(p["rev"] for p in manifest["packages"] if p["name"] == package)
    except Exception:  # noqa: BLE001
        return None


async def kernel_info(url: str, timeout_s: float = 3.0) -> dict | None:
    """A kernel service's /info, or None when it does not answer in time."""
    import aiohttp
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout_s)) as s:
            async with s.get(url.rstrip("/") + "/info") as r:
                return await r.json() if r.status == 200 else None
    except Exception:  # noqa: BLE001
        return None


def kernel_fit(info: dict | None, expect_rev: str | None) -> str | None:
    """Why a kernel with this /info cannot be used, or None when it can: it must answer, run the workspace's Mathlib
    revision and have passed its own escape probe (a kernel whose walls are down runs nothing anyway)."""
    if info is None:
        return "no answer"
    if expect_rev and info.get("mathlib_rev") != expect_rev:
        return f"Mathlib {str(info.get('mathlib_rev'))[:7]}, not this machine's {expect_rev[:7]}"
    walls = info.get("sandbox") or {}
    if walls.get("on") and walls.get("ok") is not True:
        return "its walls failed their self-test"
    return None


async def choose_kernel(urls: list[str], expect_rev: str | None, info=kernel_info) -> tuple[str, list[str]]:
    """The first of `urls` fit to use, and a line for each one passed over; the first URL when none is (its errors
    then say what is wrong, as before there was a choice)."""
    passed: list[str] = []
    for url in urls:
        why = kernel_fit(await info(url), expect_rev)
        if why is None:
            return url, passed
        passed.append(f"{url}: {why}")
    return urls[0], passed


# The page's choice of models: two models, the Critic's and the rest's, and one effort for the agents that
# reason at length. A `setting` event carries each (server/store.SETTINGS); this is the one rule that turns them into
# the table a role's calls are made with, used by the driver and by the status strip alike.
FALLBACK = {"verifier": "critic", "experimenter": "formaliser", "genius": "conjecturer", "chair": "genius",
            "planner": "chair",     # the planning stage of a stuck search takes the Chair's model and settings
            "reader": "conjecturer",  # the vision reading of a paper's pages, a model that reads images
            "sage": "formaliser",     # Sage's stages, where an installation has no [agents.sage] of its own
            "prover": "formaliser",   # the proof search's compile turns: the Formaliser's table, a model of their own
            # the planner's two writings for a cheaper prover, its table and each its own thinking (`[agents.efforts]`)
            "sheet": "planner", "toolkit": "planner",
            "research": "librarian"}    # the research task's loop (agents/research.py): the Librarian's table
CRITIC_ROLES = ("critic", "verifier")
# trial and error against a checker (Lean, the sandbox): the page's `prover_model`, else its `model` (plans and ideas
# by a capable model, trial and error by a cheap one)
CHEAP_ROLES = ("prover", "experimenter")
OWN_MODEL_ROLES = ("reader",)   # the page's model setting does not apply: a text-only model there cannot read a page's image
EFFORTS = ("off", "low", "medium", "high")


def reasons_at_length(agent_cfg: dict) -> bool:
    """An endpoint whose configured reasoning names an effort (the Genius, the Critic's verification): the only ones
    the effort setting moves. The short turns keep reasoning off whatever the page says."""
    return isinstance(agent_cfg.get("reasoning"), dict) and "effort" in agent_cfg["reasoning"]


def upstream_of(model: str, upstream_tables: dict | None) -> tuple[str, dict] | None:
    """(name, table) of the upstream a model id's prefix names (`local:Qwen/Qwen3-32B`), or None for a bare id, which
    goes to the default upstream (proxy/upstreams.py: only a configured name counts as a prefix)."""
    head, sep, _rest = str(model or "").partition(":")
    t = (upstream_tables or {}).get(head) if sep and "/" not in head else None
    return (head, t) if isinstance(t, dict) and t.get("url") else None


def upstream_machine(name: str, table: dict) -> str:
    """What the status strip and a `told` record say for an upstream's machine: its table's `machine`, else its name and
    host."""
    from urllib.parse import urlsplit
    return str(table.get("machine") or f"{name}: {urlsplit(str(table.get('url') or '')).hostname or '?'}"
               + ("" if table.get("controlled") is True else " (outside, via proxy)"))


def role_config(agents_cfg: dict, role: str, settings: dict | None = None, hosts: dict | None = None,
                upstreams: dict | None = None) -> dict:
    """The `[agents.<role>]` table (or its fallback's) with the page's settings applied: `critic_model` for the Critic's
    roles, `model` for every other, `effort` where the endpoint reasons at length. Without a setting, as configured.
    `hosts` is `[hosts]`: the providers a model's calls may go to, by model, applied to whichever model the
    page's setting chose, since a provider list in the role's table would follow a page's other model to hosts that do
    not serve it. `upstreams` is `[upstream]`: a model on an upstream other than the default (its id's prefix) is said to
    run where that upstream is, and is `controlled` as that upstream is, which is what consent is decided on (R-107)."""
    r, partial = role, []
    # a chain: the planner takes the Chair's, which takes the Genius's. A table without a `url` (`[agents.prover]` with a
    # `model` alone, as setup writes it) is laid over the table its role falls back to, so it follows that table's
    # endpoint, and an installation's own change to that table, in everything it does not say
    while (r not in agents_cfg or "url" not in agents_cfg[r]) and r in FALLBACK:
        if r in agents_cfg:
            partial.append(agents_cfg[r])
        r = FALLBACK[r]
    base = dict(agents_cfg[r])
    for t in reversed(partial):
        base.update(t)
    settings = settings or {}
    out = dict(base)
    model = (None if role in OWN_MODEL_ROLES else settings.get("critic_model") if role in CRITIC_ROLES
             else settings.get("prover_model") or settings.get("model") if role in CHEAP_ROLES else settings.get("model"))
    if model:
        out["model"] = model
    on = upstream_of(out.get("model"), upstreams)
    if on:
        out["machine"], out["controlled"] = upstream_machine(*on), on[1].get("controlled") is True
        out.pop("provider", None)            # OpenRouter's routing means nothing elsewhere (proxy/upstreams.py)
    only = (hosts or {}).get(out.get("model"))
    if only:                                 # the routing preference (the throughput sort) is kept among them
        out["provider"] = {**(out.get("provider") or {}), "only": list(only)}
    effort = settings.get("effort")
    if effort in EFFORTS and reasons_at_length(base):
        if effort == "off":
            out["reasoning"] = {"enabled": False}
            out["retry_reasoning"] = {"enabled": False}
        else:
            out["reasoning"] = {"effort": effort}
            # a reply that was all thinking is asked again one step lower, never below low (a Genius draft written
            # without reasoning has been seen to carry fatal errors)
            out["retry_reasoning"] = {"effort": EFFORTS[max(1, EFFORTS.index(effort) - 1)]}
    own = (agents_cfg.get("efforts") or {}).get(role)
    if own:                                  # measured for this role, whatever the page's effort
        out["reasoning"] = {"effort": own}
    return out


def choice_line(agents_cfg: dict, settings: dict | None = None) -> str:
    """What a job ran on, for its `told` event: the rest's model, the Critic's, the effort of the long reasoning."""
    g, v = role_config(agents_cfg, "genius", settings), role_config(agents_cfg, "verifier", settings)
    p = role_config(agents_cfg, "prover", settings)
    r = g.get("reasoning") or {}
    effort = r.get("effort") or ("off" if r.get("enabled") is False else "?")
    return f"rest {g.get('model', '?')} · prover {p.get('model', '?')} · critic {v.get('model', '?')} · effort {effort}"


def model_defaults(agents_cfg: dict) -> dict:
    """What a page without a setting runs on, as the gear shows it: the Genius's model for the rest, the verifier's for
    the Critic, the Genius's effort; and the roles the effort moves."""
    g, v = role_config(agents_cfg, "genius"), role_config(agents_cfg, "verifier")
    gr = g.get("reasoning") or {}
    return {"model": g.get("model"), "critic_model": v.get("model"), "prover_model": role_config(agents_cfg, "prover").get("model"),
            "effort": gr.get("effort") or ("off" if gr.get("enabled") is False else "medium"),
            "effort_roles": [r for r, a in agents_cfg.items() if isinstance(a, dict) and "url" in a and reasons_at_length(a)]}


def quick_models(root: Path = ROOT) -> list[str]:
    """The shortlist the toolbar's model buttons offer (up to ten): config/models.local.toml when the gear's dialog saved
    one on the model service in use (`service`; a list saved without it was made on OpenRouter), else [models] quick,
    which names OpenRouter's models; on a service of another kind, the three models configured. A list made on another
    service names models this one does not have."""
    cfg = load_config(root)
    service = _service_name(cfg)
    try:
        openrouter = upstream(cfg)["openrouter"]
    except ValueError:
        openrouter = True
    local = _models_local(root)
    q = local.get("quick")
    if isinstance(q, list) and q and (str(local["service"]) == service if local.get("service") else openrouter):
        return [str(m) for m in q]
    if openrouter:
        return [str(m) for m in (cfg.get("models") or {}).get("quick", [])]
    try:
        d = model_defaults(cfg.get("agents") or {})
    except KeyError:
        return []
    return list(dict.fromkeys(str(m) for m in (d["model"], d["prover_model"], d["critic_model"]) if m))


def _service_name(cfg: dict) -> str:
    return str((cfg.get("proxy") or {}).get("upstream") or "openrouter")


def _models_local(root: Path) -> dict:
    local = root / "config" / "models.local.toml"
    if not local.exists():
        return {}
    with local.open("rb") as f:
        return tomllib.load(f).get("models") or {}


def cheap_edits(root: Path = ROOT) -> bool:
    """The gear's "Allow cheap models (< $1 / M out tokens) to edit": off unless the gear turned it on. Off, a model
    whose output costs under $1 per million tokens is offered no edit tool (agents/llm.may_edit): on a measured set of
    stopped searches, a cheap model closed 6 of 18 with edits and 14 of 18 with whole files."""
    return _models_local(root).get("cheap_edits") is True


def provider_probes(root: Path = ROOT) -> bool:
    """The gear's "Check providers while I work": on unless the gear turned it off. On, one probe is asked of a provider
    in any hour in which the installation is used (agents/provider_scan.hourly_probe), so that providers left out can
    come back and those trusted are checked again."""
    return _models_local(root).get("provider_probes") is not False


def _save_models_local(root: Path, quick: list[str] | None = None, edits: bool | None = None, probes: bool | None = None) -> None:
    import json
    cur = _models_local(root)
    q = quick if quick is not None else cur.get("quick")
    e = edits if edits is not None else cur.get("cheap_edits")
    pr = probes if probes is not None else cur.get("provider_probes")
    # the shortlist names the model service it was made on: on another, its ids are not that service's (quick_models)
    svc = _service_name(load_config(root)) if quick is not None else cur.get("service")
    body = ("# The gear's choices of models, written by the workspace (server/config.py). Delete to go back to\n"
            "# [models] quick in endpoints.toml and no edits for cheap models.\n[models]\n"
            + ("quick = [" + ", ".join(json.dumps(m) for m in q) + "]\n" if q else "")
            + (f"service = {json.dumps(str(svc))}\n" if q and svc else "")
            + (f"cheap_edits = {'true' if e else 'false'}\n" if e is not None else "")
            + (f"provider_probes = {'true' if pr else 'false'}\n" if pr is not None else ""))
    path = root / "config" / "models.local.toml"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body)
    tmp.replace(path)


def save_quick_models(models: list[str], root: Path = ROOT) -> None:
    """Written by the gear's second dialog; an installation's own choice, ignored by git (config/*.local.toml)."""
    _save_models_local(root, quick=models)


def save_provider_probes(on: bool, root: Path = ROOT) -> None:
    """Written by the gear's Models tab; the installation's own choice."""
    _save_models_local(root, probes=on)


def save_cheap_edits(on: bool, root: Path = ROOT) -> None:
    """Written by the gear's Models tab; the installation's own choice, as the shortlist is."""
    _save_models_local(root, edits=on)


def shell_value(v) -> str:
    """A configuration value as a shell script reads it: a string as it is, a boolean as TOML writes it, a table or a
    list as JSON."""
    import json
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v)
    return str(v)


def main(argv: list[str], root: Path = ROOT) -> int:
    """The shell scripts' one way to read the configuration (`python3 -m server.config [--root DIR] <command>`), so that
    none of them holds Python of its own. `--root` reads another checkout's configuration with this checkout's code (a
    worktree slot's, an account's on a hosted worker), which may be older and lack these commands:
      get <table.key>   a value of the merged configuration; nothing and exit 1 when it is not there
      upstream-info     the default model service: its url, its key file (- for none), 1 when it is OpenRouter, 1 when
                        it is on a machine the mathematician controls
      upstreams         every model service, as JSON for the proxy (`upstreams`)
      egress-port       the egress gateway's port (config/egress.toml, moved by the port offset)
      egress-proxy      the web proxy the egress gateway alone goes out through, or nothing
      port-offset       `[instance] port_offset`
      models            the models a page without a setting runs on, in one line
      mathlib-rev [DIR] the Mathlib revision of the Lean project in DIR, else of [kernel] mathlib_project; exit 1 when
                        its lake-manifest.json names none
      lake-packages DIR every git package of the Lean project in DIR: its directory, name, url and revision"""
    import json
    import sys
    if len(argv) >= 2 and argv[0] == "--root":
        root, argv = Path(argv[1]).expanduser().resolve(), argv[2:]
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "lake-packages" and len(args) == 1:
        try:
            for row in lake_packages(Path(args[0]).expanduser()):
                print(*row)
        except (OSError, ValueError, KeyError) as e:
            print(f"config: no lake-manifest.json to read in {args[0]} ({e})", file=sys.stderr)
            return 1
        return 0
    if cmd == "mathlib-rev" and len(args) == 1:                   # a project by its path: no configuration needed
        rev = manifest_rev(Path(args[0]).expanduser())
        print(rev or "")
        return 0 if rev else 1
    try:
        cfg = load_config(root)
        if cmd == "get" and len(args) == 1:
            v = cfg
            for k in args[0].split("."):
                if not isinstance(v, dict) or k not in v:
                    return 1
                v = v[k]
            print(shell_value(v))
        elif cmd == "upstream-info":
            u = upstream(cfg)
            print(u["url"], u["key_file"] or "-", int(u["openrouter"]), int(u["controlled"]))
        elif cmd == "upstreams":
            print(json.dumps(upstreams(cfg), indent=1))
        elif cmd == "egress-port":
            with (root / "config" / "egress.toml").open("rb") as f:
                print(egress_port(tomllib.load(f), root))
        elif cmd == "egress-proxy":
            print(egress_proxy(cfg))
        elif cmd == "port-offset":
            print(port_offset(cfg))
        elif cmd == "mathlib-rev" and not args:
            rev = mathlib_rev(cfg)
            print(rev or "")
            return 0 if rev else 1
        elif cmd == "models":
            m = model_defaults(cfg.get("agents") or {})
            print(f"agents {m['model']}, prover {m['prover_model']}, critic {m['critic_model']}")
        else:
            print(main.__doc__, file=sys.stderr)
            return 2
    except (OSError, ValueError, tomllib.TOMLDecodeError) as e:
        print(f"config: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
