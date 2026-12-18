"""One daily limit, and a hold on spending the mathematician has not seen (R-108): the settings, the
checkpoints the server sends on every action of the mathematician, and the answer to a hold (server/spending.py,
server/app.py). The proxy's own side is tests/test_consent_gates.py."""

import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from server import spending as sp
from server.app import make_app
from server.store import validate
from conftest import as_driver


def test_settings_default_save_and_refuse(tmp_path):
    p = tmp_path / "spending.toml"
    d = sp.load(p)
    assert d["hold"] is True and d["hold_percent"] == 10.0 and d["daily_usd"] == sp.default_daily()
    now = sp.save({"daily_usd": 12, "hold_percent": 25}, path=p, who="gear")
    assert now == {"daily_usd": 12.0, "hold": True, "hold_percent": 25.0, "day_marker_utc": 5, "split_marker_utc": 12,
                   "plan_early": True} and sp.load(p) == now
    sp.save({"hold": False}, path=p, who="gear")
    assert sp.load(p)["hold"] is False and sp.load(p)["daily_usd"] == 12.0
    lines = [json.loads(l) for l in p.with_suffix(".jsonl").read_text().splitlines()]
    assert [l["changed"] for l in lines] == [{"daily_usd": 12.0, "hold_percent": 25.0}, {"hold": False}]
    for bad in ({}, {"daily_usd": 0}, {"daily_usd": True}, {"hold": "no"}, {"hold_percent": 0}, {"hold_percent": 101}, {"colour": 1}):
        assert sp.valid_change(bad), bad
    assert sp.valid_change({"daily_usd": 30, "hold": True, "hold_percent": 10}) is None


def test_a_halt_is_an_event_of_its_own():
    assert validate({"type": "halt", "id": "ha-1", "board": "t", "page": "1", "author": "server", "reason": "cancelled at a hold"}) is None
    assert "halt" in validate({"type": "halt", "id": "ha-1", "board": "t", "page": "1", "author": "server", "reason": 3})
    # a row's Stop: a halt naming its row
    assert validate({"type": "halt", "id": "ha-2", "board": "t", "page": "1", "author": "w", "claimId": "c-1"}) is None
    assert "claimId" in validate({"type": "halt", "id": "ha-2", "board": "t", "page": "1", "author": "w", "claimId": 3})


@pytest.fixture
async def setup(tmp_path, monkeypatch, aiohttp_client):
    """The workspace server with a fake proxy admin API that records what it was asked."""
    asked: list = []
    hold = {"held": None}

    async def report(_r):
        return web.json_response({"held": hold["held"], "daily_usd": 30.0, "spent_today": 1.0, "since_checkpoint": 0.5,
                                  "hold": True, "hold_percent": 10.0, "left_today": 29.0, "left_before_hold": 2.5})

    async def verb(r):
        asked.append((r.match_info["verb"], await r.json()))
        if r.match_info["verb"] == "release":
            hold["held"] = None
        return web.json_response({"ok": True})
    fake = web.Application()
    fake.router.add_get("/api/apps/agents/hold", report)
    fake.router.add_post("/api/apps/agents/{verb}", verb)
    srv = TestServer(fake)
    await srv.start_server()
    token = tmp_path / "admin-token"
    token.write_text("t")
    monkeypatch.setenv("SPENDING_FILE", str(tmp_path / "spending.toml"))
    app = make_app(pages_root=tmp_path / "pages", recogniser={})
    app["spend_proxy"] = sp.Proxy({"admin_url": f"http://127.0.0.1:{srv.port}", "admin_token_file": str(token), "application": "agents"})
    app["checkpoints"] = sp.Checkpoints(app["spend_proxy"], every_s=0)
    client = await aiohttp_client(app)
    yield client, app, asked, hold
    await srv.close()


async def until(cond, what, s=3.0):
    for _ in range(int(s / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out: {what}")


async def test_every_action_of_the_mathematician_is_a_checkpoint_and_the_agents_are_not(setup):
    client, app, asked, _ = setup
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()
    await agent.send_json({"type": "stroke", "id": "s-a", "board": "t", "page": "1", "author": "agents", "t0": 1,
                           "points": [[1, 2, 0.5, 0, 0, 0]], "color": "#111", "width": 2})
    await asyncio.sleep(0.2)
    assert not [a for a in asked if a[0] == "checkpoint"]
    await page.send_json({"type": "stroke", "id": "s-1", "board": "t", "page": "1", "author": "w", "t0": 2,
                          "points": [[1, 2, 0.5, 0, 0, 0]], "color": "#111", "width": 2})
    await until(lambda: [a for a in asked if a[0] == "checkpoint"], "a checkpoint")


async def test_the_panel_changes_the_limit_and_the_share(setup, tmp_path):
    client, _, asked, _ = setup
    d = await (await client.get("/api/spending")).json()
    assert d["settings"]["hold_percent"] == 10.0 and d["hold"]["left_before_hold"] == 2.5
    r = await client.put("/api/spending", json={"daily_usd": 12, "hold_percent": 20})
    assert r.status == 200 and (await r.json())["settings"]["daily_usd"] == 12.0
    assert ("budget_usd", {"budget_usd": 12.0}) in asked and asked[-1][0] == "checkpoint"     # a change of settings is an action
    assert (await client.put("/api/spending", json={"hold_percent": 0})).status == 400
    st = await (await client.get("/api/status")).json()
    assert st["spending"]["hold_percent"] == 20.0 and "hold" in st


async def test_cancel_all_halts_every_page_with_agents_and_continue_raises_first(setup):
    client, app, asked, hold = setup
    hold["held"] = {"reason": "share"}
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()
    r = await client.post("/api/hold", json={"choice": "cancel"})
    body = await r.json()
    assert r.status == 200 and body["halted"] == 1 and asked[-1][0] == "release"
    assert [e["type"] for e in app["pages"].store("t", "1").events].count("halt") == 1
    while (m := await asyncio.wait_for(page.receive_json(), 3))["type"] != "hold":        # the hold's end reaches the page
        pass
    assert m["hold"]["held"] is None
    hold["held"] = {"reason": "daily"}
    r = await client.post("/api/hold", json={"choice": "continue", "raise_to": 40})
    assert r.status == 200 and ("budget_usd", {"budget_usd": 40.0}) in asked and asked[-1][0] == "release"
    assert sp.load()["daily_usd"] == 40.0
    assert (await client.post("/api/hold", json={"choice": "later"})).status == 400


def test_the_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SPENDING_FILE", str(tmp_path / "s.toml"))
    assert sp.main(["daily", "12.5"]) == 0 and sp.load()["daily_usd"] == 12.5
    assert sp.main(["hold", "20"]) == 0 and sp.load()["hold_percent"] == 20.0
    assert sp.main(["hold", "off"]) == 0 and sp.load()["hold"] is False
    assert sp.main(["hold", "nope"]) == 2 and sp.main(["daily", "0"]) == 2 and sp.main(["what"]) == 2
    assert "no hold" in capsys.readouterr().out
    assert sp.main(["plan-early", "off"]) == 0 and sp.load()["plan_early"] is False
    assert sp.main(["plan-early", "maybe"]) == 2
    assert "starts after its search has failed" in capsys.readouterr().out


def test_show_says_a_hold_in_force_though_the_setting_is_off(tmp_path, monkeypatch, capsys):
    """A part hold the money set is kept until answered, across a restart and a new key; with the share hold off,
    `show` said only "no hold" while every call waited."""
    monkeypatch.setenv("SPENDING_FILE", str(tmp_path / "s.toml"))
    sp.save({"hold": False})
    week = {"limit": 100.0, "week_spent": 0.0, "key_left": 100.0, "wallet": None, "day_start": 0, "day_end": 1, "day_usd": 20.0,
            "spent_day": 0.0, "part": "Monday morning", "part_start": 0, "part_end": 1, "part_usd": 10.0, "taken_usd": 0.0,
            "spent_part": 0.0, "left": 10.0}
    rep = {"mode": "weekly", "weekly": week, "held": {"reason": "part", "at": 1797220080.0, "part_start": 0}}
    monkeypatch.setattr(sp, "proxy_report", lambda root=sp.ROOT: rep)
    assert sp.main(["show"]) == 0
    out = capsys.readouterr().out
    assert "held since" in out and "half day's money was spent" in out and "$10.00 left now" in out
    assert "./stevinctl spending continue" in out
    monkeypatch.setattr(sp, "proxy_report", lambda root=sp.ROOT: {**rep, "held": None})
    assert sp.main(["show"]) == 0 and "held since" not in capsys.readouterr().out


@pytest.mark.parametrize("host, want", [(None, "127.0.0.1"), ("127.0.0.1", "127.0.0.1"), ("0.0.0.0", "127.0.0.1"),
                                        (["127.0.0.1", "10.1.2.3"], "127.0.0.1"), (["10.1.2.3"], "10.1.2.3"),
                                        ("::", "127.0.0.1"), ("fd00::1", "[fd00::1]")])
def test_continue_reaches_the_server_on_an_address_it_listens_on(host, want):
    assert sp.local_host(host) == want


def test_continue_answers_the_hold_through_the_workspace_else_the_proxy(tmp_path, monkeypatch, capsys):
    import urllib.request
    monkeypatch.setenv("SPENDING_FILE", str(tmp_path / "s.toml"))
    monkeypatch.setattr(sp, "proxy_report", lambda root=sp.ROOT: None)
    import server.config
    monkeypatch.setattr(server.config, "load_config", lambda root=None: {"server": {"host": ["127.0.0.1", "10.1.2.3"],
                                                                                   "port": 8765}})
    asked, up = [], {"server": True, "proxy": True}

    class R:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=None):
        asked.append((req.full_url, req.data))
        if req.full_url.endswith("/api/hold") and up["server"] or "/release" in req.full_url and up["proxy"]:
            return R()
        raise OSError("refused")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(sp.Proxy, "configured", property(lambda self: True))
    tok = tmp_path / "t"
    tok.write_text("x")
    monkeypatch.setattr(sp.Proxy, "__init__", lambda self, cfg, root=sp.ROOT: (setattr(self, "token_path", tok),
                        setattr(self, "url", "http://127.0.0.1:1"), setattr(self, "app", "agents"))[0])
    assert sp.main(["continue"]) == 0 and json.loads(asked[-1][1]) == {"choice": "continue"}
    assert asked[-1][0] == "http://127.0.0.1:8765/api/hold"
    assert "continued: the hold is lifted" in capsys.readouterr().out
    up["server"] = False
    assert sp.main(["continue"]) == 0 and asked[-1][0].endswith("/api/apps/agents/release")
    assert "at the proxy" in capsys.readouterr().out
    up["proxy"] = False
    assert sp.main(["continue"]) == 1 and "nothing was lifted" in capsys.readouterr().out


async def test_a_held_call_waits_for_the_answer_and_then_goes_on(monkeypatch):
    """A 423 is waited out, asking the proxy's hold report, and the call is sent again once the hold is lifted; the call is
    sized by the money left before the hold."""
    from agents import llm as L
    from agents.ledger import Ledger
    monkeypatch.setattr(L, "HOLD_POLL_S", 0.05)
    state = {"held": True, "posts": 0, "asked": 0, "max_tokens": []}

    async def chat(r):
        state["posts"] += 1
        body = await r.json()
        state["max_tokens"].append(body["max_tokens"])
        if state["held"]:
            return web.json_response({"error": {"type": "held"}}, status=423)
        return web.json_response({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.001}})

    async def hold(_r):
        state["asked"] += 1
        if state["asked"] >= 3:
            state["held"] = False
        return web.json_response({"held": {"reason": "share"} if state["held"] else None, "left_today": 20.0, "left_before_hold": 0.0012})
    fake = web.Application()
    fake.router.add_post("/agents/v1/chat/completions", chat)
    fake.router.add_get("/agents/hold", hold)
    srv = TestServer(fake)
    await srv.start_server()
    try:
        L._LIMITS["m/test"] = {"max_out": 100000, "out_price": 0.000001}
        llm = L.LLM({"url": f"http://127.0.0.1:{srv.port}/agents/v1", "model": "m/test"}, {}, Ledger(), name="t")
        llm.caps = lambda: asyncio.sleep(0, result=None)
        L._HOLD.clear()
        r = await asyncio.wait_for(llm.chat([{"role": "user", "content": "hi"}]), 5)
        assert r["content"] == "ok" and state["posts"] == 2 and state["asked"] >= 3
        assert state["max_tokens"][0] == 1200                    # $0.0012 left before the hold buys 1 200 tokens at $1 a million
    finally:
        await srv.close()
        L._HOLD.clear()


async def test_a_storage_hold_holds_the_proxy_reaches_the_pages_and_is_answered_like_money(setup, tmp_path, monkeypatch):
    """One hold, two reasons (R-112). A storage hold asks the proxy to hold, is in the status and
    on every page, and continue or cancel releases it with the money hold."""
    client, app, asked, hold = setup
    app["storage_watch"].cancel()                                # the numbers below are set by hand, not measured
    held_services = []
    monkeypatch.setattr("server.app._post_services", lambda app_, verb: _rec(held_services, verb))
    page = await client.ws_connect("/ws?board=t&page=1")
    await page.receive_json()
    from server import app as srv
    st = app["storage"]
    st.used, st.at_checkpoint = 2 * 2**30, 0
    st.held = {"reason": "share", "at": 0, "since_checkpoint": 2 * 2**30, "used": 2 * 2**30}
    await srv.hold_storage(app, st.held)
    assert ("hold", {"reason": "storage"}) in asked and held_services == ["hold"]
    while (m := await asyncio.wait_for(page.receive_json(), 3))["type"] != "hold":
        pass
    assert m["storage"]["held"]["reason"] == "share"
    s = await (await client.get("/api/status")).json()
    assert s["storage"]["held"]["reason"] == "share" and s["storage"]["percent"] == 20.0
    r = await client.post("/api/hold", json={"choice": "continue", "raise_gb": 20})
    body = await r.json()
    assert r.status == 200 and body["storage"]["held"] is None and held_services == ["hold", "release"] and asked[-1][0] == "release"
    assert (await (await client.get("/api/storage")).json())["budget_gb"] == 20.0
    assert (await client.put("/api/storage", json={"budget_gb": -1})).status == 400


async def _rec(log, verb):
    log.append(verb)


def test_the_markers_of_the_weekly_key_budget(tmp_path):
    """The UTC hour a working day starts and the hour that splits it, set in the gear and ./stevinctl spending."""
    p = tmp_path / "spending.toml"
    assert sp.valid_change({"day_marker_utc": 6}, p) is None
    for bad in ({"day_marker_utc": 12}, {"split_marker_utc": 3}, {"day_marker_utc": 24}, {"day_marker_utc": 5.5},
                {"split_marker_utc": True}, {"day_marker_utc": 13, "split_marker_utc": 12}):
        assert sp.valid_change(bad, p), bad
    sp.save({"day_marker_utc": 6, "split_marker_utc": 13}, path=p, who="gear")
    d = sp.load(p)
    assert (d["day_marker_utc"], d["split_marker_utc"]) == (6, 13) and isinstance(d["day_marker_utc"], int)
    assert sp.valid_change({"split_marker_utc": 6}, p)             # checked against the day marker in force
    p.write_text("[spending]\nday_marker_utc = 14\nsplit_marker_utc = 7\n")
    assert (sp.load(p)["day_marker_utc"], sp.load(p)["split_marker_utc"]) == (5, 12)


async def test_continue_at_a_spent_part_takes_from_the_rest_of_the_week(setup):
    client, app, asked, hold = setup
    hold["held"] = {"reason": "part"}
    r = await client.post("/api/hold", json={"choice": "continue", "take_usd": 3})
    assert r.status == 200 and ("take", {"usd": 3.0}) in asked and asked[-1][0] == "release"
    assert (await client.post("/api/hold", json={"choice": "continue", "take_usd": -1})).status == 400
    r = await client.put("/api/spending", json={"day_marker_utc": 6, "split_marker_utc": 13})
    assert r.status == 200 and (await r.json())["settings"]["split_marker_utc"] == 13


def test_daily_alone_says_the_limit_for_the_proxy(tmp_path, monkeypatch, capsys):
    f = tmp_path / "spending.toml"
    f.write_text("[spending]\ndaily_usd = 12.5\n")
    monkeypatch.setenv("SPENDING_FILE", str(f))
    from server import spending as sp
    assert sp.main(["daily"]) == 0
    assert capsys.readouterr().out == "12.5\n"


def test_a_rows_plan_beside_its_search_is_on_unless_the_money_tab_turns_it_off(tmp_path):
    """R-115: `plan_early` in the gear's Money, on by default; off, a row's search runs its contexts to their end and
    plans after them. The driver reads it at each row's Prove (driver.plans_early)."""
    from agents import driver
    p = tmp_path / "spending.toml"
    assert sp.load(p)["plan_early"] is True
    sp.save({"plan_early": False}, path=p, who="gear")
    assert sp.load(p)["plan_early"] is False and "plan_early = false" in p.read_text()
    assert sp.valid_change({"plan_early": "no"}) and sp.valid_change({"plan_early": False}) is None
    assert driver.plans_early({}) is True                   # the test's own spending file: the default
    assert driver.plans_early({"plan_early": False}) is False
