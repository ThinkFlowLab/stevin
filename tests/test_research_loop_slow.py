"""The research task's real loop (research/loop.py, Deep Agents in research/.venv), confined as the driver runs it, against a
scripted model behind the driver's relay: it reaches its tools over MCP through the socket alone, a refused query comes back
to it with its reason, and its report comes back to the task. Needs `./stevinctl setup research`; skipped without it."""

import asyncio
import json

import pytest

from agents import research
from server import consent
from test_research_task import make_task

pytestmark = pytest.mark.slow
needs = pytest.mark.skipif(not research.installed(), reason="the research loop is not installed (./stevinctl setup research)")


@pytest.fixture(autouse=True)
def no_hook_left():
    token = consent.REFUSED.set(None)
    yield
    consent.REFUSED.reset(token)


@needs
@pytest.mark.parametrize("confined", [True, False])
async def test_the_loop_reaches_its_tools_through_the_socket_and_writes_its_report(confined):
    argv, why = research.confinement()
    if confined and argv is None:
        pytest.skip(why)
    consent.save({"literature": True, "web_research": True})
    long = "sum free subsets of sets of integers of size more than a third " * 3
    script = [
        # the orchestrator's first turn: one search with a query over the limit
        {"match": "The question:", "once": True, "calls": [{"name": "search", "args": {"service": "zbmath", "query": long}}]},
        # the refusal comes back with its reason: it writes up
        {"match": "at most 160 are sent", "once": True,
         "reply": "Verdict: not found\n\nThe zbMATH query was refused as too long (no search was made).\n\n### Sources\n(none)"},
    ]
    task, fake, told = make_task(script=script)
    got = await asyncio.wait_for(research.loop(task, "1. zbMATH: sum-free subsets", argv if confined else []), 240)
    assert not got.get("error"), got
    assert got["report"].startswith("Verdict: not found") and "search" in got["tool_calls"]
    (q,) = task.adapter.record
    assert (q["service"], q["outcome"], q["reason"]) == ("zbmath", "refused", "length")
    loop_calls = [s for s in fake.sent if s["tag"] == "research.loop"]
    assert len(loop_calls) == 2 and told.calls == 2, "every model call of the loop went through the relay and was counted"
    offered = set(loop_calls[0]["tools"])
    assert {"search", "cites", "fetch_page", "get_paper", "ask_genius", "compare_statements", "run_program", "think_tool"} <= offered
    first = loop_calls[0]["messages"]
    assert "Verdict: stated" in json.dumps(first) and "1. zbMATH: sum-free subsets" in first[-1]["content"], "Stevin's section and the plan"


@needs
async def test_the_confined_loop_reaches_no_address_but_the_socket():
    argv, why = research.confinement()
    if argv is None:
        pytest.skip(why)
    import subprocess
    code = ("import httpx\ntry:\n    httpx.get('https://1.1.1.1', timeout=5); print('reached')\n"
            "except Exception as e:\n    print('refused', type(e).__name__)")
    out = subprocess.run([*argv, str(research.PYTHON), "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.startswith("refused"), (out.stdout, out.stderr[-500:])
