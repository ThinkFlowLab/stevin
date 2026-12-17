"""The model endpoints the metering proxy forwards to, and what each one understands.

An installation names its upstreams in `config/endpoints.toml` as tables `[upstream.<name>]`, and one of them as the
default (`[proxy] upstream`). ./stevinctl writes them, with their key files' paths and never the keys, to
`.run/upstreams.json`, which proxy/broker.py reads through `UPSTREAMS_FILE`. Without that file the broker serves the one
upstream its environment names (`UPSTREAM`, `API_TOKEN`), as a test does.

Which upstream serves a call is said by the call's model id: `local:Qwen/Qwen3-32B` goes to `[upstream.local]` as
`Qwen/Qwen3-32B`, and a bare id (`deepseek/deepseek-v4.1-flash`, `openai/gpt-5:online`) goes to the default. The part
before the first `:` is read as a prefix only when it is a configured upstream's name, so OpenRouter's suffixes
(`:online`, `:free`) and a server's own ids with a colon (`qwen3:32b`) go to the default as they are; an upstream's name
is therefore refused when it holds a `/` or a `:`.

The agents write every request in OpenRouter's form (agents/llm.py). `adapt` turns it into what the upstream's kind
takes, so that a strict upstream never answers 400 for a field it does not know, and `refusal` says when a call asks for
something its upstream cannot do at all (OpenRouter's web search, the Responses API), so that it is refused with a
sentence instead of quietly done without.

Money (R-50): a call is charged the cost its reply reports; when it reports none, at the prices the installation states
in `[upstream.<name>.prices]` (dollars per million tokens, `[input, output]`, per model id or `default`); else at the
prices the upstream's catalogue lists. An upstream whose kind reports no cost and a model with neither price is refused
before the call is sent (`price_for`), so the daily limit and the hold never miss a call. A self-hosted model states its
price, 0.

Stdlib only, as the broker is.
"""

import json
import os
import urllib.parse

# What each kind of upstream takes. `cost`: its replies report their cost (usage.cost). `reasoning`: how it takes the
# reasoning asked for: "openrouter" its single `reasoning` field, "effort" OpenAI's `reasoning_effort`, None not at all
# (a self-hosted model takes the endpoint's own `reasoning_off_body` instead, agents/llm.py). `provider`: OpenRouter's
# provider routing (sort, only, ignore). `cache_key`: the field that keeps a conversation's prompt cache with one server
# ("session_id" on OpenRouter, "prompt_cache_key" on OpenAI). `web`: OpenRouter's web plugin and `:online` models.
# `responses`: the Responses API with OpenRouter's tools (`openrouter:apply_patch`). `reasoning_details`: the encrypted
# reasoning handed back with tool calls. `catalogue_prices`: its /models lists prices per token (OpenRouter's shape).
KINDS = {
    "openrouter": {"cost": True, "reasoning": "openrouter", "provider": True, "cache_key": "session_id", "web": True,
                   "responses": True, "reasoning_details": True, "catalogue_prices": True},
    "openai": {"cost": False, "reasoning": "effort", "provider": False, "cache_key": "prompt_cache_key", "web": False,
               "responses": False, "reasoning_details": False, "catalogue_prices": False},
    "anthropic": {"cost": False, "reasoning": None, "provider": False, "cache_key": None, "web": False,
                  "responses": False, "reasoning_details": False, "catalogue_prices": False},
    "vllm": {"cost": False, "reasoning": None, "provider": False, "cache_key": None, "web": False,
             "responses": False, "reasoning_details": False, "catalogue_prices": False},
    "generic": {"cost": False, "reasoning": None, "provider": False, "cache_key": None, "web": False,
                "responses": False, "reasoning_details": False, "catalogue_prices": False},
}
# SGLang speaks what vLLM speaks
KINDS["sglang"] = KINDS["vllm"]

# The request fields only OpenRouter reads, removed for every other kind. `temperature` among them: OpenRouter drops it
# for a model that takes none, where OpenAI's and Anthropic's own APIs refuse the whole call for their current models
# (HTTP 400: "Unsupported value: 'temperature'", "`temperature` is deprecated for this model")
OPENROUTER_ONLY = ("provider", "plugins", "session_id", "transforms", "models", "route", "usage", "temperature")
# OpenAI's effort names; OpenRouter's `{enabled: true}` without an effort is taken as medium
EFFORTS = ("minimal", "low", "medium", "high")


def kind_of(table: dict) -> str:
    """An upstream's kind: its table's `kind`, else "openrouter" for openrouter.ai and "generic" for anything else."""
    k = str(table.get("kind") or "").strip().lower()
    if k:
        return k if k in KINDS else "generic"
    return "openrouter" if "openrouter.ai" in str(table.get("url") or "") else "generic"


def list_headers(kind: str, token: str) -> dict:
    """The headers of a GET of the upstream's model list. Anthropic's list reads its key from `x-api-key` with a version
    and refuses a bearer token (HTTP 401), though its chat endpoint takes one; every other kind reads the bearer token."""
    if not token:
        return {}
    if kind == "anthropic":
        return {"x-api-key": token, "anthropic-version": "2023-06-01"}
    return {"Authorization": "Bearer " + token}


def name_ok(name: str) -> bool:
    return bool(name) and "/" not in name and ":" not in name


def per_token(prices) -> dict:
    """`[upstream.<name>.prices]` ({model or "default": [input, output] dollars per million tokens}) as dollars per token;
    an entry that is not two non-negative numbers is left out."""
    out = {}
    for model, p in (prices or {}).items():
        try:
            a, b = (float(p[0]), float(p[1]))
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if a >= 0 and b >= 0:
            out[str(model)] = (a / 1e6, b / 1e6)
    return out


class Upstream:
    def __init__(self, name: str, url: str, token: str = "", *, kind: str = "", controlled: bool = False,
                 prices: dict | None = None, default: bool = False):
        self.name, self.url, self.token, self.controlled, self.default = name, url.rstrip("/"), token, controlled, default
        self.kind = kind if kind in KINDS else kind_of({"url": url})
        self.caps = KINDS[self.kind]
        self.prices = per_token(prices)
        u = urllib.parse.urlsplit(self.url)
        self.host = u.hostname
        self.tls = u.scheme == "https"
        self.port = u.port or (443 if self.tls else 80)
        # A base URL is written both ways in the wild, "https://host" and "https://host/v1", and the client's own path
        # already carries /v1: keeping both would make /v1/v1/... and a bare 404.
        prefix = u.path.rstrip("/")
        self.prefix = prefix[:-3].rstrip("/") if prefix.endswith("/v1") else prefix

    def public(self) -> dict:
        """What the agents and the gear may know of it: never its key."""
        return {"name": self.name, "kind": self.kind, "controlled": self.controlled, "default": self.default,
                "capabilities": dict(self.caps), "priced": sorted(self.prices)}

    def stated_price(self, model: str):
        return self.prices.get(model) or self.prices.get("default")


class Upstreams:
    """Every upstream of the installation, and the default one."""

    def __init__(self, items: list[Upstream]):
        if not items:
            raise ValueError("no upstream")
        self.by_name = {u.name: u for u in items}
        defaults = [u for u in items if u.default] or items[:1]
        self.default = defaults[0]
        self.default.default = True

    def route(self, model: str):
        """(upstream, the model id it knows) for a call's model id. Only a configured upstream's name is a prefix, so a
        model id with a colon of its own (`qwen3:32b`, `m:online`) goes to the default as it is."""
        model = str(model or "")
        head, sep, rest = model.partition(":")
        if sep and name_ok(head) and head in self.by_name:
            return self.by_name[head], rest
        return self.default, model

    def __iter__(self):
        return iter(self.by_name.values())


def _read_key(path: str) -> str:
    if not path:
        return ""
    try:
        with open(os.path.expanduser(path)) as fh:
            return fh.read().strip()
    except OSError:
        return ""


def load(env=os.environ) -> Upstreams:
    """The upstreams from `UPSTREAMS_FILE` ({"default": name, "upstreams": {name: {url, key_file, kind, controlled,
    prices}}}), else the one that `UPSTREAM`, `API_TOKEN` and `UPSTREAM_CONTROLLED` name. Raises ValueError when neither
    names a usable one."""
    path = env.get("UPSTREAMS_FILE")
    if path:
        with open(path) as fh:
            spec = json.load(fh)
        items = []
        for name, t in (spec.get("upstreams") or {}).items():
            if not name_ok(name) or not isinstance(t, dict) or not t.get("url"):
                continue
            items.append(Upstream(name, str(t["url"]), _read_key(str(t.get("key_file") or "")), kind=kind_of(t),
                                  controlled=t.get("controlled") is True, prices=t.get("prices"),
                                  default=name == spec.get("default")))
        return Upstreams(items)
    url = env.get("UPSTREAM", "").rstrip("/")
    if not url:
        raise ValueError("UPSTREAM or UPSTREAMS_FILE is required")
    return Upstreams([Upstream(env.get("UPSTREAM_NAME") or "default", url, env.get("API_TOKEN", ""),
                               kind=kind_of({"url": url, "kind": env.get("UPSTREAM_KIND")}),
                               controlled=env.get("UPSTREAM_CONTROLLED") == "1", default=True)])


def asks_web(obj: dict) -> bool:
    """Does a call ask for OpenRouter's web search (a `web` plugin, or a model id ending in `:online`)?"""
    plugins = obj.get("plugins") if isinstance(obj.get("plugins"), list) else []
    return any(isinstance(p, dict) and p.get("id") == "web" for p in plugins) or str(obj.get("model") or "").endswith(":online")


def refusal(up: Upstream, obj: dict, rest: str) -> str | None:
    """Why a call cannot go to this upstream at all, or None. Said rather than quietly done without."""
    if rest.rstrip("/").endswith("/responses") and not up.caps["responses"]:
        return f"the Responses API is not offered through the model service {up.name!r} ({up.kind}); ask over Chat Completions"
    if asks_web(obj) and not up.caps["web"]:
        return (f"web search is not available through the model service {up.name!r} ({up.kind}); it is OpenRouter's web "
                f"plugin, so the Librarian's web search needs a model on OpenRouter")
    return None


def _effort(reasoning) -> str | None:
    if not isinstance(reasoning, dict) or reasoning.get("enabled") is False:
        return None
    e = str(reasoning.get("effort") or "medium").lower()
    return e if e in EFFORTS else ("high" if e in ("xhigh", "max") else "medium")


def adapt(up: Upstream, obj: dict, model: str) -> dict:
    """The request in the form the upstream's kind takes: the model id without its upstream's prefix, and every field
    the kind does not read removed or put as it reads it."""
    obj = dict(obj)
    if "model" in obj:
        obj["model"] = model
    if up.kind == "openrouter":
        return obj
    caps = up.caps
    key = obj.get("session_id")
    for f in OPENROUTER_ONLY:
        obj.pop(f, None)
    if key and caps["cache_key"] and caps["cache_key"] != "session_id":
        obj[caps["cache_key"]] = key
    reasoning = obj.pop("reasoning", None)
    if caps["reasoning"] == "effort":
        e = _effort(reasoning)
        if e:
            obj["reasoning_effort"] = e
        # OpenAI's reasoning models count their thinking in max_completion_tokens and refuse max_tokens
        if "max_tokens" in obj:
            obj["max_completion_tokens"] = obj.pop("max_tokens")
    if isinstance(obj.get("messages"), list):
        obj["messages"] = [_plain_message(m) for m in obj["messages"]]
    return obj


def _plain_message(m):
    """A message without OpenRouter's extras: the reasoning handed back, the cache marks on its parts."""
    if not isinstance(m, dict):
        return m
    m = {k: v for k, v in m.items() if k not in ("reasoning_details", "reasoning")}
    if isinstance(m.get("content"), list):
        m["content"] = [{k: v for k, v in p.items() if k != "cache_control"} if isinstance(p, dict) else p
                        for p in m["content"]]
    return m


def stevin_entry(up: Upstream, entry: dict) -> dict:
    """A catalogue entry of this upstream as the merged catalogue lists it: its id with the upstream's prefix (none for
    the default), the upstream named in `stevin`, and the stated prices in OpenRouter's pricing shape where the entry
    lists none."""
    e = dict(entry)
    mid = str(e.get("id") or "")
    if not up.default:
        e["id"] = f"{up.name}:{mid}"
    e["stevin"] = {"upstream": up.name, "kind": up.kind, "controlled": up.controlled}
    price = up.stated_price(mid)
    if price and not (e.get("pricing") or {}).get("prompt"):
        e["pricing"] = {**(e.get("pricing") or {}), "prompt": f"{price[0]:.12g}", "completion": f"{price[1]:.12g}"}
    return e


def key_files(path):
    """The key files a `.run/upstreams.json` names, `~` expanded: `./stevinctl start` restarts the proxy when one of them
    changed since it started."""
    try:
        spec = json.loads(open(path).read())
    except (OSError, ValueError):
        return []
    return [os.path.expanduser(u["key_file"]) for u in (spec.get("upstreams") or {}).values() if u.get("key_file")]


if __name__ == "__main__":       # python3 -m proxy.upstreams key-files .run/upstreams.json
    import sys
    if sys.argv[1:2] == ["key-files"] and len(sys.argv) == 3:
        print("\n".join(key_files(sys.argv[2])))
    else:
        sys.exit("usage: python3 -m proxy.upstreams key-files <upstreams.json>")
