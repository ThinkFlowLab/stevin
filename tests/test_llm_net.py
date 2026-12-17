"""Network tests: one metered call through the proxy to the real model, and the 402 path with a
temporarily tiny budget (restored afterwards). Skipped unless the proxy answers and the app token exists."""

import asyncio
import json
import socket
import tomllib
import urllib.request
from pathlib import Path

import pytest

from server.config import load_config

from agents.ledger import Budget, Ledger
from agents.llm import LLM, app_token

pytestmark = pytest.mark.net
ROOT = Path(__file__).resolve().parent.parent
# this installation's configuration, its local file and a worktree slot's port offset included, so that the test
# reaches this checkout's own proxy (server/config.load_config)
CFG = load_config(ROOT)
BUDGETS = tomllib.loads((ROOT / "config" / "budgets.toml").read_text())


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


if not (_port_open(CFG["proxy"]["port"]) and app_token(CFG["proxy"])):
    pytest.skip("proxy not running or no app token (./stevinctl proxy start)", allow_module_level=True)


def admin(path: str, body: dict | None = None) -> dict:
    token = (ROOT / CFG["proxy"]["admin_token_file"]).read_text().strip()
    req = urllib.request.Request(CFG["proxy"]["admin_url"].rstrip("/") + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "content-type": "application/json"},
                                 method="POST" if body else "GET")
    return json.load(urllib.request.urlopen(req, timeout=10))


def test_metered_call_and_a_hold_at_the_daily_limit():
    ledger = Ledger()
    llm = LLM(CFG["agents"]["critic"], CFG["proxy"], ledger, name="test")
    asyncio.run(llm.caps())             # the catalogue, read once per process through the proxy, is a request too
    before = admin("/api/state")["apps"]["agents"]["used"]
    r = asyncio.run(llm.chat([{"role": "user", "content": "Reply with the single word: ready"}], reasoning={"enabled": False}))
    assert r["content"] and "ready" in r["content"].lower()
    assert ledger.calls == 1 and ledger.cost_usd > 0 and ledger.tokens_reasoning == 0
    secs = ledger.seconds("untagged")                       # the response time is kept, per call and per agent
    assert secs["n"] == 1 and abs(secs["max"] - r["seconds"]) < 0.02 and ledger.errors == 0
    print(f"\none call through the proxy: {r['seconds']} s, ${r['cost']:.5f}")
    after = admin("/api/state")["apps"]["agents"]["used"]
    assert after["requests"] == before["requests"] + 1 and after["cost"] > before["cost"]

    # the daily limit reached holds the call: it waits, charges nothing, and goes on when released
    if (ROOT / "config" / "spending.toml").exists():
        pytest.skip("config/spending.toml sets the limit here; the hold is checked by tests/test_consent_gates.py")
    hold = admin("/api/apps/agents/hold")
    if hold.get("mode") == "weekly":
        pytest.skip("the key has a weekly limit, which sets the day's limit here (R-210); the hold is checked by "
                    "tests/test_weekly_proxy.py")
    budget = hold["daily_usd"]
    admin("/api/apps/agents/budget_usd", {"budget_usd": 1e-9})

    async def held_then_released():
        t = asyncio.create_task(llm.chat([{"role": "user", "content": "Reply with the single word: ready"}], reasoning={"enabled": False}))
        await asyncio.sleep(2)
        assert not t.done(), "the call should be on hold"
        assert (admin("/api/apps/agents/hold")["held"] or {}).get("reason") == "daily"
        admin("/api/apps/agents/budget_usd", {"budget_usd": budget})
        admin("/api/apps/agents/release", {"continue": True})
        return await asyncio.wait_for(t, 120)
    try:
        r = asyncio.run(held_then_released())
        assert r["content"] and ledger.calls == 2 and not ledger.errors
    finally:
        admin("/api/apps/agents/budget_usd", {"budget_usd": budget})
        admin("/api/apps/agents/release", {"continue": True})


def test_a_web_search_through_the_proxy_names_its_pages():
    """OpenRouter's web plugin, forwarded by the proxy, its url_citations parsed."""
    ledger = Ledger()
    llm = LLM(CFG["agents"]["librarian"] if "librarian" in CFG["agents"] else CFG["agents"]["critic"], CFG["proxy"], ledger, name="test")
    r = asyncio.run(llm.chat([{"role": "user", "content": "Joseph Plateau, Statique expérimentale et théorique des liquides (1873): where can its full text be read?"}],
                             plugins=[{"id": "web", "max_results": 3}], reasoning={"enabled": False}, tag="librarian.web"))
    if "consent: web search" in str(r.get("error")):
        pytest.skip("web research is off in this installation, and the proxy refuses the search (R-166)")
    assert r["content"] and r.get("citations"), r
    assert all(c["url"].startswith("https://") for c in r["citations"])
    print(f"\nweb search through the proxy: {r['seconds']} s, ${r['cost']:.5f}, {len(r['citations'])} pages")
