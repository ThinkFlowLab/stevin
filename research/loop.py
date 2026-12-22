"""The research task's loop: LangChain's Deep Agents, given Stevin's tools and nothing else (agents/research.py).

Run by the driver, never by hand: `research/.venv/bin/python -I research/loop.py` inside a network namespace of its own
with no interface (`unshare -rn`), so that it reaches nothing but the one Unix socket the driver serves. Through that
socket it has the driver's relay for its model calls (`/v1/chat/completions`, counted on the row and subject to the
day's limit and the hold) and the driver's MCP endpoint for its tools (`/mcp`). It holds no key and no token of a
service; it runs no program of its own.

stdin: one JSON object {question, plan, socket, token, date, max_chars, sub_agents, rounds, recursion_limit}.
stdout: one JSON line at the end {report, files, tool_calls, messages, error?}; progress lines before it on stderr.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["LANGSMITH_TRACING"] = "false"        # no tracing service: nothing could reach it, and nothing should try
os.environ.pop("LANGCHAIN_TRACING_V2", None)

import httpx  # noqa: E402
from deepagents import create_deep_agent  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from langchain_mcp_adapters.client import MultiServerMCPClient  # noqa: E402
from langchain_openai import ChatOpenAI  # noqa: E402

import prompts  # noqa: E402

TOOL_TIMEOUT_S = 900            # a tool may ask the Genius or run a program: minutes, not seconds


@tool(parse_docstring=True)
def think_tool(reflection: str) -> str:
    """Tool for strategic reflection on research progress and decision-making.

    Args:
        reflection: Your detailed reflection on research progress, findings, gaps, and next steps
    """
    return f"Reflection recorded: {reflection}"


def clients(sock: str, token: str):
    """The model and the MCP client, both over the driver's socket. The host name in the URLs is a placeholder: the
    transport goes to the socket, whatever the URL says."""
    headers = {"Authorization": f"Bearer {token}"}

    def factory(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=sock), headers=headers, auth=auth,
                                 timeout=timeout or httpx.Timeout(TOOL_TIMEOUT_S))
    model = ChatOpenAI(model="stevin-research", base_url="http://driver/v1", api_key=token, temperature=0.0, streaming=False,
                       max_retries=0, timeout=TOOL_TIMEOUT_S, use_responses_api=False,
                       http_client=httpx.Client(transport=httpx.HTTPTransport(uds=sock), timeout=TOOL_TIMEOUT_S),
                       http_async_client=httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=sock), timeout=TOOL_TIMEOUT_S))
    mcp = MultiServerMCPClient({"stevin": {"transport": "streamable_http", "url": "http://driver/mcp", "headers": headers,
                                           "timeout": timedelta(seconds=TOOL_TIMEOUT_S),
                                           "sse_read_timeout": timedelta(seconds=TOOL_TIMEOUT_S),
                                           "httpx_client_factory": factory}})
    return model, mcp


def instructions(task: dict) -> tuple[str, str]:
    """(the orchestrator's system prompt, the sub-agent's)."""
    stevin = prompts.STEVIN.replace("{max_chars}", str(task.get("max_chars", 160)))
    main = (prompts.RESEARCH_WORKFLOW_INSTRUCTIONS + "\n\n" + "=" * 80 + "\n\n"
            + prompts.SUBAGENT_DELEGATION_INSTRUCTIONS.format(max_concurrent_research_units=task.get("sub_agents", 3),
                                                             max_researcher_iterations=task.get("rounds", 3))
            + "\n\n" + "=" * 80 + "\n\n" + stevin)
    sub = prompts.RESEARCHER_INSTRUCTIONS.format(date=task.get("date", "")) + "\n\n" + stevin
    return main, sub


def opening(task: dict) -> str:
    """The user message: the question, and the plan Stevin's agents made for it."""
    out = f"The question:\n\n{task['question']}"
    if task.get("plan"):
        out += f"\n\nWhat Stevin's agents made of it before you start (use it, check it):\n\n{task['plan']}"
    return out


async def run(task: dict) -> dict:
    model, mcp = clients(task["socket"], task["token"])
    tools = [*await mcp.get_tools(), think_tool]
    main, sub = instructions(task)
    agent = create_deep_agent(model=model, tools=tools, system_prompt=main, subagents=[{
        "name": "research-agent",
        "description": "Delegate research to the sub-agent researcher. Only give this researcher one topic at a time.",
        "system_prompt": sub, "tools": tools}])
    result: dict = {}
    async for state in agent.astream({"messages": [{"role": "user", "content": opening(task)}]},
                                     config={"recursion_limit": int(task.get("recursion_limit", 200))}, stream_mode="values"):
        result = state
        msgs = state.get("messages") or []
        if msgs:
            last = msgs[-1]
            calls = [tc.get("name") for tc in (getattr(last, "tool_calls", None) or [])]
            print(json.dumps({"step": len(msgs), "calls": calls}), file=sys.stderr, flush=True)
    msgs = result.get("messages") or []
    files = result.get("files") or {}

    def text(v) -> str:
        if isinstance(v, dict):
            c = v.get("content")
            return "\n".join(c) if isinstance(c, list) else str(c or "")
        return str(v)
    report = text(files["/final_report.md"]) if "/final_report.md" in files else (str(msgs[-1].content) if msgs else "")
    return {"report": report, "files": sorted(files), "messages": len(msgs),
            "tool_calls": [tc["name"] for m in msgs for tc in (getattr(m, "tool_calls", None) or [])]}


def main() -> int:
    task = json.loads(sys.stdin.read())
    try:
        out = asyncio.run(run(task))
    except Exception as e:  # noqa: BLE001  (the driver records it: the task ends with what was found)
        out = {"report": "", "error": f"{type(e).__name__}: {' '.join(str(e).split())[:400]}"}
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
