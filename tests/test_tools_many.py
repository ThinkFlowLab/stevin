"""Several tool calls in one reply (agents/tools.py): a model may ask for several rows at once, one JSON per line; each is
run and the loop goes on, rather than the lines being shown to the mathematician as its answer."""

import asyncio

from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.tools import Tool, parse_calls, run_with_tools

SIX = "\n".join('{"tool": "page.get", "args": {"ref": "%s"}}' % r for r in ("q1", "c1", "c2", "c3", "c4", "c5"))


def test_several_calls_are_read_as_several():
    calls = parse_calls(SIX, ("page.get", "page.search"))
    assert [c["args"]["ref"] for c in calls] == ["q1", "c1", "c2", "c3", "c4", "c5"]
    assert parse_calls('{"tool": "page.get", "args": {"ref": "q1"}}', ("page.get",)) is None            # one call: the usual path
    assert parse_calls('Here: {"tool": "page.get", "args": {"ref": "q1"}}', ("page.get",)) is None      # prose: not calls


def test_the_loop_runs_them_and_answers_in_words():
    seen = []

    async def get(args):
        seen.append(args["ref"])
        return f"row {args['ref']}"
    llm = FakeLLM([{"tag": "t", "match": "", "reply": SIX, "once": True}, {"tag": "t", "match": "", "reply": "c3 is the one."}], Ledger())
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "?"}], [Tool("page.get", get, counted=False)], tag="t",
                                        page_calls=4, log=lambda *a: None))
    assert why is None and r["content"] == "c3 is the one."
    assert seen == ["q1", "c1", "c2", "c3"]                     # within the cap of four page calls; the rest are told so


def test_tool_json_is_never_given_as_the_answer():
    llm = FakeLLM([{"tag": "t", "match": "", "reply": '{"tool": "page.nope", "args": {}}'}], Ledger())

    async def get(args):
        return "x"
    r, why = asyncio.run(run_with_tools(llm, [{"role": "user", "content": "?"}], [Tool("page.get", get, counted=False)], tag="t",
                                        log=lambda *a: None))
    assert r is None and why
