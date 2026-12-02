"""Prompt caching live, for cents: three turns of one conversation on a padded prefix,
once on a model whose cache costs extra to write (explicit) and once on one whose cache is automatic, each picked from the
configured models and the gear's quick list by the catalogue's prices, never by name. Skipped unless the proxy answers."""

import socket
from pathlib import Path

import pytest

from server.config import load_config

from agents import llm as L
from agents.ledger import Ledger
from server.config import quick_models

pytestmark = pytest.mark.net
ROOT = Path(__file__).resolve().parent.parent
# this installation's configuration, its local file and a worktree slot's port offset included, so that the test
# reaches this checkout's own proxy (server/config.load_config)
CFG = load_config(ROOT)


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


if not (_port_open(CFG["proxy"]["port"]) and L.app_token(CFG["proxy"])):
    pytest.skip("proxy not running or no app token (./stevinctl proxy start)", allow_module_level=True)

# about 5 000 tokens of fixed text: above every family's minimum cacheable prefix (512 to 4 096 tokens on OpenRouter)
PAD = "\n".join(f"Fact {i}: the {i}-th triangular number is {i * (i + 1) // 2}." for i in range(1, 420))


def _candidates() -> list[str]:
    models = [a["model"] for a in CFG["agents"].values() if isinstance(a, dict) and a.get("model")]
    return list(dict.fromkeys(quick_models() + models))


async def _pick(kind: str) -> str | None:
    probe = L.LLM(CFG["agents"]["critic"], CFG["proxy"], Ledger(), name="probe")
    await probe.caps()
    for m in _candidates():
        lim = L._LIMITS.get(m) or {}
        p, r, w = lim.get("in_price"), lim.get("cache_read"), lim.get("cache_write")
        if not (p and r is not None and r < p):
            continue
        if (kind == "explicit") == bool(w is not None and w > p):
            return m
    return None


@pytest.mark.parametrize("kind", ["explicit", "automatic"])
async def test_three_turns_read_what_the_first_wrote_from_one_provider(kind):
    model = await _pick(kind)
    if model is None:
        pytest.skip(f"no configured model with an {kind} cache")
    logs: list[str] = []
    led = Ledger()
    llm = L.LLM({**CFG["agents"]["critic"], "model": model, "reasoning": {"enabled": False}}, CFG["proxy"], led, name="cache",
                log=logs.append)
    msgs = [{"role": "system", "content": "You answer with one short sentence.\n\n" + PAD},
            {"role": "user", "content": "Which fact is number 7? Answer in five words."}]
    served, usages = [], []
    for turn in range(3):
        before = (led.tokens_cached, led.tokens_cache_write, led.tokens_in, led.cost_usd)
        r = await llm.chat(msgs, tag="cache.net")
        assert r.get("content"), r
        usages.append((led.tokens_cached - before[0], led.tokens_cache_write - before[1], led.tokens_in - before[2],
                       led.cost_usd - before[3]))
        line = [x for x in logs if " out (" in x][-1]
        served.append(line.split(" via ")[-1].split(" · ")[0] if " via " in line else None)
        msgs = msgs + [{"role": "assistant", "content": r["content"]},
                       {"role": "user", "content": f"And fact number {11 + turn}? Five words."}]
    print(model, served, usages, sep="\n")
    lim = L._LIMITS[model]
    assert len(set(served)) == 1, f"the conversation changed provider: {served}"
    assert usages[1][0] > 0 and usages[2][0] > 0, f"no reads from the second turn on: {usages}"
    if kind == "automatic":
        assert sum(u[1] for u in usages) == 0 or lim.get("cache_write") is not None
    # reads cover the conversation's input from the second turn on; the cost is the record's, not asserted: a provider's own
    # price may differ from the catalogue's cheapest
    assert all(u[0] >= 0.8 * u[2] for u in usages[1:]), usages
    assert led.cost_usd < 0.25
