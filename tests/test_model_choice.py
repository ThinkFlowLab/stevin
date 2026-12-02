"""The page's models and effort: the `setting` events, the one rule that turns them into a role's table
(server/config.role_config), the driver taking them at a job's start, and the gear's routes."""

import asyncio
import json
from pathlib import Path

import pytest

from server.config import choice_line, model_defaults, quick_models, role_config, save_quick_models
from server.store import fold, validate

AGENTS = {
    "autostart": True,
    "conjecturer": {"url": "u", "model": "deepseek/flash", "reasoning": {"enabled": False}},
    "formaliser": {"url": "u", "model": "deepseek/flash", "reasoning": {"enabled": False}, "timeout_s": 300},
    "critic": {"url": "u", "model": "deepseek/flash", "reasoning": {"enabled": False}},
    "genius": {"url": "u", "model": "deepseek/flash", "reasoning": {"effort": "medium"}, "retry_reasoning": {"effort": "low"},
               "provider": {"sort": "throughput"}, "max_tokens_cap": 48000},
    "verifier": {"url": "u", "model": "qwen/qwen3", "reasoning": {"effort": "medium"}},
}


def setting(key, value, i=1):
    return {"type": "setting", "id": f"st-{i}", "board": "t", "page": "1", "author": "a", "t0": 1000 + i, "key": key, "value": value}


# ---- the record ----

@pytest.mark.parametrize("key,value", [("model", "deepseek/deepseek-v4.1-flash"), ("critic_model", "qwen/qwen3.8-27b"),
                                       ("model", "anthropic/claude-sonnet-5:thinking"), ("effort", "off"), ("effort", "high"),
                                       ("model", "noslash"),       # a bare name, as a vLLM server serves one
                                       ("critic_model", "local:Qwen/Qwen3-32B"), ("model", "oai:gpt-5")])   # through another upstream
def test_a_setting_the_record_accepts(key, value):
    assert validate(setting(key, value)) is None


@pytest.mark.parametrize("key,value", [("model", "deepseek flash"), ("model", "https://evil.example/x"), ("model", "a/b/c"),
                                       ("model", "a/" + "b" * 120), ("model", "a:b/c/d"), ("effort", "extreme"), ("effort", 2), ("colour", "red"),
                                       ("lookups", "tap")])
def test_a_setting_the_record_refuses(key, value):
    assert validate(setting(key, value)) is not None


def test_the_last_setting_of_each_key_stands():
    st = fold([setting("model", "a/one", 1), setting("effort", "low", 2), setting("model", "b/two", 3)])
    assert st["settings"] == {"model": "b/two", "effort": "low"}


# ---- the rule ----

def test_without_settings_every_role_is_as_configured():
    for role in ("conjecturer", "formaliser", "critic", "genius", "verifier"):
        assert role_config(AGENTS, role, {}) == AGENTS[role]
    assert role_config(AGENTS, "experimenter") == AGENTS["formaliser"], "the fallbacks of the driver"


def test_model_moves_every_agent_but_the_critics():
    s = {"model": "x/rest"}
    for role in ("conjecturer", "formaliser", "genius", "experimenter"):
        assert role_config(AGENTS, role, s)["model"] == "x/rest", role
    assert role_config(AGENTS, "critic", s)["model"] == "deepseek/flash"
    assert role_config(AGENTS, "verifier", s)["model"] == "qwen/qwen3"


def test_critic_model_moves_the_breakdown_and_the_verification():
    s = {"critic_model": "y/critic"}
    assert role_config(AGENTS, "critic", s)["model"] == role_config(AGENTS, "verifier", s)["model"] == "y/critic"
    assert role_config(AGENTS, "genius", s)["model"] == "deepseek/flash"


def test_effort_moves_only_the_agents_that_reason_at_length():
    s = {"effort": "high"}
    g = role_config(AGENTS, "genius", s)
    assert g["reasoning"] == {"effort": "high"} and g["retry_reasoning"] == {"effort": "medium"}
    assert g["provider"] == {"sort": "throughput"} and g["max_tokens_cap"] == 48000, "the rest of the table is kept"
    assert role_config(AGENTS, "verifier", s)["reasoning"] == {"effort": "high"}
    assert role_config(AGENTS, "formaliser", s)["reasoning"] == {"enabled": False}, "short turns stay short"
    assert role_config(AGENTS, "critic", s)["reasoning"] == {"enabled": False}


HOSTS = {"deepseek/flash": ["alibaba", "baidu"]}


def test_a_models_hosts_go_with_the_model_and_keep_the_tables_sort():
    """DeepSeek only on the hosts that do not loop. The list is
    the model's, so it follows the model into every role, and a page that chose another model leaves it behind."""
    g = role_config(AGENTS, "genius", {}, hosts=HOSTS)
    assert g["provider"] == {"sort": "throughput", "only": ["alibaba", "baidu"]}
    assert AGENTS["genius"]["provider"] == {"sort": "throughput"}, "the configured table is not changed"
    assert role_config(AGENTS, "critic", {}, hosts=HOSTS)["provider"] == {"only": ["alibaba", "baidu"]}
    assert "provider" not in role_config(AGENTS, "verifier", {}, hosts=HOSTS), "qwen is not listed"
    other = role_config(AGENTS, "genius", {"model": "x/rest"}, hosts=HOSTS)
    assert other["model"] == "x/rest" and other["provider"] == {"sort": "throughput"}
    assert role_config(AGENTS, "verifier", {"critic_model": "deepseek/flash"}, hosts=HOSTS)["provider"] == {"only": ["alibaba", "baidu"]}
    assert role_config(AGENTS, "genius", {}) == AGENTS["genius"], "without [hosts], as configured"


def test_no_model_is_held_to_named_hosts_as_shipped_and_the_agents_models_have_their_scan():
    """The providers a model leaves out are measured (config/providers.json); a list of the only hosts allowed is an
    installation's own choice."""
    import tomllib
    from pathlib import Path
    from server import providers
    root = Path(__file__).resolve().parent.parent
    shipped = tomllib.loads((root / "config" / "endpoints.toml").read_text())
    assert shipped.get("hosts") == {}
    assert "slow_tokens_per_s" not in shipped, "a model's price decides whether it is cut for slowness"
    scanned = json.loads(providers.shipped_file(root).read_text())["models"]
    # the shipped models whose weights are published: only those are scanned (agents/provider_scan.open_weight), since a
    # closed model is served by its maker or by resellers of the maker's own serving
    from server.config import role_config
    for role in ("prover",):
        model = role_config(shipped["agents"], role)["model"]
        assert any(e.get("text", {}).get("verdict") == "passed" for e in scanned[model]["providers"].values()), \
            f"{model}: the scan shipped found a provider that serves it well"


def test_effort_off_and_the_retry_never_below_low():
    off = role_config(AGENTS, "genius", {"effort": "off"})
    assert off["reasoning"] == off["retry_reasoning"] == {"enabled": False}
    low = role_config(AGENTS, "genius", {"effort": "low"})
    assert low["reasoning"] == low["retry_reasoning"] == {"effort": "low"}
    assert role_config(AGENTS, "genius", {"effort": "medium"})["retry_reasoning"] == {"effort": "low"}


def test_the_defaults_and_the_line_a_job_records():
    d = model_defaults(AGENTS)
    assert d == {"model": "deepseek/flash", "critic_model": "qwen/qwen3", "prover_model": "deepseek/flash", "effort": "medium", "effort_roles": ["genius", "verifier"]}
    assert choice_line(AGENTS, {}) == "rest deepseek/flash · prover deepseek/flash · critic qwen/qwen3 · effort medium"
    assert choice_line(AGENTS, {"model": "x/r", "critic_model": "y/c", "effort": "off"}) == "rest x/r · prover x/r · critic y/c · effort off"


def test_quick_models_from_the_config_then_the_dialog(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text('[models]\nquick = ["a/one", "b/two"]\n')
    assert quick_models(tmp_path) == ["a/one", "b/two"]
    save_quick_models(["c/three", "d/four", "e/five:free"], tmp_path)
    assert quick_models(tmp_path) == ["c/three", "d/four", "e/five:free"]


def test_the_committed_config_offers_its_own_models():
    root = Path(__file__).resolve().parent.parent
    import tomllib
    with (root / "config" / "endpoints.toml").open("rb") as f:
        cfg = tomllib.load(f)
    agents = cfg["agents"]
    assert agents["genius"]["model"] in cfg["models"]["quick"] and agents["verifier"]["model"] in cfg["models"]["quick"]


# ---- the driver takes the page's settings at a job's start ----

class Bus:
    def __init__(self, settings):
        self.settings = settings

    async def state(self):
        return {"claims": [], "settings": self.settings}


async def test_a_job_runs_on_the_settings_in_force_when_it_began():
    from agents.driver import begin_told
    made = []

    def llm_with(role, settings=None):
        cfg = role_config(AGENTS, role, settings)
        made.append((role, cfg["model"], cfg["reasoning"]))
        return object()
    bus = Bus({"model": "x/rest", "critic_model": "y/critic", "effort": "high"})
    ctx = {"bus": bus, "llm_for": llm_with, "llm_with": llm_with, "choice": lambda s: choice_line(AGENTS, s)}
    ctx_job, told = await begin_told(ctx, {"id": "c1", "short": "c"})
    bus.settings = {"model": "z/later"}           # a change mid-job reaches the next job, not this one
    ctx_job["llm_for"]("genius")
    ctx_job["llm_for"]("verifier")
    assert made == [("genius", "x/rest", {"effort": "high"}), ("verifier", "y/critic", {"effort": "high"})]
    assert told.event()["models"] == "rest x/rest · prover x/rest · critic y/critic · effort high"
    ev = {"type": "told", "id": "td-1", "board": "t", "page": "1", "author": "driver", "t0": 1, "claimId": "c1", "lane": "genius",
          "verb": "ideas", "agent": "Genius", "status": "done", "seconds": 1.0, **told.event()}
    assert validate(ev) is None


async def test_a_job_without_a_choice_hook_is_as_before():
    from agents.driver import begin_told
    ctx = {"bus": Bus({}), "llm_for": lambda role: role}
    ctx_job, told = await begin_told(ctx, {"id": "c1", "short": "c"})
    assert ctx_job["llm_for"]("genius").inner == "genius" and "models" not in told.event()


# ---- the gear's routes ----

@pytest.fixture
def app(tmp_path):
    from server.app import make_app
    a = make_app(pages_root=tmp_path / "pages")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text('[models]\nquick = ["a/one", "b/two"]\n')
    a["config_root"] = tmp_path
    return a


async def test_the_shortlist_is_saved_and_checked(aiohttp_client, app, tmp_path):
    """One to ten different ids (the toolbar's model buttons)."""
    client = await aiohttp_client(app)
    ten = [f"v{i}/m{i}" for i in range(10)]
    for bad in ({"quick": []}, {"quick": ten + ["v10/m10"]}, {"quick": ["a/one", "a/one", "b/two"]}, {"quick": ["a/one", "b/two", "no slash"]},
                {"quick": "a/one"}, ["x"]):
        assert (await client.put("/api/models/quick", json=bad)).status == 400, bad
    for good in (["a/one"], ["a/one", "b/two", "c/three"], ten):
        r = await client.put("/api/models/quick", json={"quick": good})
        assert r.status == 200 and (await r.json())["quick"] == good
        assert quick_models(tmp_path) == good


async def test_the_status_names_the_page_models(aiohttp_client, app, monkeypatch):
    import server.app as sa

    async def none(url):
        return None
    monkeypatch.setattr(sa, "kernel_info", none)
    app["proxy_cfg"] = {}
    app["config"] = {"agents": AGENTS}
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(setting("critic_model", "y/critic"))
    await ws.receive_json()
    d = await (await client.get("/api/status?board=t&page=1")).json()
    by_role = {m["role"]: m["model"] for m in d["models"]}
    assert by_role["critic"] == by_role["verifier"] == "y/critic" and by_role["genius"] == "deepseek/flash"
    assert d["choice"]["quick"] == ["a/one", "b/two"] and d["choice"]["critic_model"] == "qwen/qwen3"
    await ws.close()


async def test_the_catalogue_through_the_proxy_trimmed_and_kept(aiohttp_client, app, monkeypatch, tmp_path):
    from aiohttp import web
    calls = []

    async def models(request):
        calls.append(request.headers.get("Authorization"))
        return web.json_response({"data": [
            {"id": "b/two", "name": "Two", "context_length": 131072, "pricing": {"prompt": "0.0000003", "completion": "0.0000012"},
             "supported_parameters": ["reasoning", "max_tokens"], "reasoning": {"mandatory": True, "supported_efforts": ["high", "low"]}},
            {"id": "a/one", "name": "One", "context_length": 8192, "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": []},
            {"id": "openrouter/auto weird", "name": "refused by the record"},
            # a :batch variant, which the chat endpoint refuses: never offered
            {"id": "b/two:batch", "name": "Two (batch)", "supported_parameters": ["reasoning"]},
            # another upstream's, as the proxy lists it (proxy/upstreams.stevin_entry): OpenAI's takes an effort unlisted
            {"id": "oai:gpt-5", "pricing": {"prompt": "0.00000125", "completion": "0.00001"},
             "stevin": {"upstream": "oai", "kind": "openai", "controlled": False}}]})

    async def upstreams(request):
        return web.json_response({"data": [{"name": "oai", "kind": "openai"}]})
    fake = web.Application()
    fake.router.add_get("/agents/v1/models", models)
    fake.router.add_get("/agents/v1/stevin/upstreams", upstreams)
    proxy = await aiohttp_client(fake)
    app["proxy_cfg"] = {"url": str(proxy.make_url("")).rstrip("/"), "application": "agents", "app_token_file": str(tmp_path / "tok")}
    (tmp_path / "tok").write_text("app-secret\n")
    client = await aiohttp_client(app)
    d = await (await client.get("/api/models/catalogue")).json()
    assert d["models"] == [
        {"id": "a/one", "name": "One", "context": 8192, "in": 0.0, "out": 0.0, "reasoning": False, "mandatory": False,
         "vision": None, "maker": "a", "upstream": "", "kind": "openrouter"},
        {"id": "b/two", "name": "Two", "context": 131072, "in": 0.3, "out": 1.2, "reasoning": True, "mandatory": True,
         "vision": None, "maker": "b", "upstream": "", "kind": "openrouter"},
        {"id": "oai:gpt-5", "name": "oai:gpt-5", "context": None, "in": 1.25, "out": 10.0, "reasoning": None, "mandatory": False,
         "vision": None, "maker": "", "upstream": "oai", "kind": "openai"}]
    assert d["upstreams"] == [{"name": "oai", "kind": "openai"}]
    await client.get("/api/models/catalogue")
    assert calls == ["Bearer app-secret"], "fetched once, with the app token, then kept"


async def test_the_catalogue_says_why_when_the_proxy_is_down(aiohttp_client, app):
    app["proxy_cfg"] = {"url": "http://127.0.0.1:9", "application": "agents"}
    client = await aiohttp_client(app)
    d = await (await client.get("/api/models/catalogue")).json()
    assert "proxy unreachable" in d["error"]


def test_the_prover_and_the_experimenter_take_the_prover_model_and_every_other_role_the_page_s_model():
    # plans and ideas by a capable model, trial and error by a cheap one
    s = {"model": "anthropic/opus", "prover_model": "deepseek/flash-x", "critic_model": "openai/astra"}
    got = {r: role_config(AGENTS, r, s)["model"] for r in ("prover", "experimenter", "formaliser", "genius", "planner", "chair",
                                                         "critic", "verifier")}
    assert got == {"prover": "deepseek/flash-x", "experimenter": "deepseek/flash-x", "formaliser": "anthropic/opus",
                   "genius": "anthropic/opus", "planner": "anthropic/opus", "chair": "anthropic/opus",
                   "critic": "openai/astra", "verifier": "openai/astra"}
    # unset: the page's model, as before; no setting at all: the Formaliser's table
    assert role_config(AGENTS, "prover", {"model": "anthropic/opus"})["model"] == "anthropic/opus"
    assert role_config(AGENTS, "prover", {})["model"] == "deepseek/flash"
    assert role_config(AGENTS, "prover", s)["reasoning"] == {"enabled": False}, "the compile turns keep the Formaliser's table"
    assert choice_line(AGENTS, s) == "rest anthropic/opus · prover deepseek/flash-x · critic openai/astra · effort medium"
    assert validate({"type": "setting", "id": "st", "board": "t", "page": "1", "author": "w", "t0": 1, "key": "prover_model",
                     "value": "deepseek/deepseek-v4.1-flash"}) is None
    assert validate({"type": "setting", "id": "st", "board": "t", "page": "1", "author": "w", "t0": 1, "key": "prover_model",
                     "value": ""}) is None, "unset again: the page's model"
    assert role_config(AGENTS, "prover", {**s, "prover_model": ""})["model"] == "anthropic/opus"


# ---- "Allow cheap models (< $1 / M out tokens) to edit" ----

async def test_cheap_edits_is_off_by_default_saved_by_the_gear_and_kept_beside_the_shortlist(aiohttp_client, app, tmp_path):
    from server.config import cheap_edits
    client = await aiohttp_client(app)
    assert cheap_edits(tmp_path) is False
    for bad in ({"cheap": "yes"}, {}, ["x"]):
        assert (await client.put("/api/models/edits", json=bad)).status == 400, bad
    r = await client.put("/api/models/edits", json={"cheap": True})
    assert r.status == 200 and (await r.json())["cheapEdits"] is True and cheap_edits(tmp_path) is True
    await client.put("/api/models/quick", json={"quick": ["a/one"]})
    assert cheap_edits(tmp_path) is True and quick_models(tmp_path) == ["a/one"], "saving one keeps the other"
    await client.put("/api/models/edits", json={"cheap": False})
    assert cheap_edits(tmp_path) is False and quick_models(tmp_path) == ["a/one"]


def test_a_cheap_model_may_edit_only_when_the_gear_allows_it(monkeypatch):
    from agents import llm as L
    import server.config as sc
    monkeypatch.setitem(L._LIMITS, "deepseek/cheap", {"out_price": 0.9e-6})
    monkeypatch.setitem(L._LIMITS, "anthropic/dear", {"out_price": 25e-6})
    allowed = {"on": False}
    monkeypatch.setattr(sc, "cheap_edits", lambda root=None: allowed["on"])
    assert not L.may_edit("deepseek/cheap") and L.may_edit("anthropic/dear") and L.may_edit("unknown/model")
    allowed["on"] = True
    assert L.may_edit("deepseek/cheap")


def test_a_cheap_model_is_offered_no_edit_tool_in_a_tool_loop_nor_told_of_one(monkeypatch):
    import asyncio
    from agents import edits, llm as L, plan_edits
    from agents.tools import Tool, run_with_tools
    import server.config as sc
    monkeypatch.setitem(L._LIMITS, "deepseek/cheap", {"out_price": 0.9e-6})
    monkeypatch.setattr(sc, "cheap_edits", lambda root=None: False)
    seen = []

    class Model:
        model, native_tools = "deepseek/cheap", True

        async def chat(self, messages, **kw):
            seen.append([t.get("function", {}).get("name") or t.get("name") for t in kw.get("tools") or []])
            return {"content": "done"}

    async def h(args):
        return "x"
    tools = [Tool("lean.try", h), Tool("lean.edit", h), Tool("plan.edit", h)]
    asyncio.run(run_with_tools(Model(), [{"role": "user", "content": "go"}], tools, tag="t"))
    assert seen and not any("edit" in str(n) for n in seen[0])
    assert edits.hint(Model(), "lean", "x") == ""
    assert "plan.edit" not in plan_edits.asked("refused", {"proof": "p"}, "the JSON", Model())


def test_a_model_on_another_upstream_runs_where_that_upstream_is_and_is_controlled_as_it_is():
    ups = {"openrouter": {"url": "https://openrouter.ai/api/v1"},
           "local": {"url": "http://10.0.0.5:8000/v1", "controlled": True, "kind": "vllm"},
           "oai": {"url": "https://api.openai.com/v1", "machine": "OpenAI (cloud, via proxy)"}}
    agents = {**AGENTS, "genius": {**AGENTS["genius"], "machine": "openrouter.ai (cloud, via proxy)", "controlled": False}}
    g = role_config(agents, "genius", {"model": "local:Qwen/Qwen3-32B"}, upstreams=ups)
    assert g["model"] == "local:Qwen/Qwen3-32B" and g["controlled"] is True and g["machine"] == "local: 10.0.0.5"
    assert "provider" not in g                       # OpenRouter's routing goes nowhere else
    c = role_config(agents, "critic", {"critic_model": "oai:gpt-5"}, upstreams=ups)
    assert c["machine"] == "OpenAI (cloud, via proxy)" and c.get("controlled") is False
    plain = role_config(agents, "genius", {"model": "qwen/qwen3.8-27b"}, upstreams=ups)
    assert plain["machine"] == "openrouter.ai (cloud, via proxy)" and plain["provider"] == {"sort": "throughput"}
    assert role_config(agents, "genius", {"model": "nope:x/y"}, upstreams=ups)["machine"] == "openrouter.ai (cloud, via proxy)"


# ---- a new page takes the choices of the page it was made from (R-94) ----

def test_the_settings_copied_are_those_in_force_and_an_unset_prover_is_not():
    from server.app import copied_settings
    st = fold([setting("model", "a/one", 1), setting("model", "a/two", 2), setting("effort", "high", 3),
               setting("prover_model", "p/x", 4), setting("prover_model", "", 5)])
    assert copied_settings(st) == [("effort", "high"), ("model", "a/two")]
    assert copied_settings(fold([])) == []


async def _page_with_settings(client):
    await client.post("/api/boards/t/pages")                                           # page 1
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    for i, (k, v) in enumerate((("model", "anthropic/claude-opus-5.5"), ("critic_model", "qwen/qwen3.8-27b"),
                                ("prover_model", "openai/gpt-6"), ("effort", "high")), 1):
        await ws.send_json({"type": "setting", "id": f"st-1-{i}", "board": "t", "page": "1", "author": "w", "t0": 1000 + i, "key": k, "value": v})
    for _ in range(40):                                  # the settings are in the record before the next page is made
        if len((await (await client.get("/api/pages/t/1")).json())["settings"]) == 4:
            break
        await asyncio.sleep(0.05)
    return ws


async def test_a_new_page_starts_with_the_settings_of_the_page_it_was_made_from(aiohttp_client, tmp_path):
    from server.app import make_app
    client = await aiohttp_client(make_app(pages_root=tmp_path))
    ws = await _page_with_settings(client)
    one = (await (await client.get("/api/pages/t/1")).json())["settings"]
    r = await client.post("/api/boards/t/pages", json={"origin": {"page": "1"}})
    assert r.status == 201 and (await r.json())["page"] == "2"
    assert (await (await client.get("/api/pages/t/2")).json())["settings"] == one
    # made once: a later change on the origin does not reach the new page
    await ws.send_json({"type": "setting", "id": "st-1-9", "board": "t", "page": "1", "author": "w", "t0": 2000, "key": "model", "value": "x/later"})
    await ws.close()
    await asyncio.sleep(0.2)
    assert (await (await client.get("/api/pages/t/2")).json())["settings"]["model"] == "anthropic/claude-opus-5.5"
    # without an origin, on the configuration; an origin that is not a page of the board is refused
    await client.post("/api/boards/t/pages")
    assert (await (await client.get("/api/pages/t/3")).json())["settings"] == {}
    assert (await client.post("/api/boards/t/pages", json={"origin": {"page": "9"}})).status == 400


async def test_a_tutor_page_takes_its_origin_s_settings_after_its_first_event(aiohttp_client, tmp_path):
    from server.app import make_app
    app = make_app(pages_root=tmp_path)
    client = await aiohttp_client(app)
    ws = await _page_with_settings(client)
    await ws.close()
    r = await client.post("/api/boards/t/pages", json={"kind": "tutor", "subject": "rings", "origin": {"page": "1"}})
    assert r.status == 201
    events = app["pages"].store("t", "2").events
    kinds = [e["type"] for e in events]
    assert kinds[0] == "page" and kinds[1:5] == ["setting"] * 4 and kinds.index("say") > 4     # R-144: the kind first
    assert (await (await client.get("/api/pages/t/2")).json())["settings"]["prover_model"] == "openai/gpt-6"
