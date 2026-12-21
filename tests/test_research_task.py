"""The research task (R-277, agents/research.py) without its loop: every refusal reaches the model as the tool's answer with
its reason, the budget's word at 80 % and the refusal at 100 %, the relay that counts the loop's model calls, the gate's
notices, the task's record, and Stop that ends the loop with whatever it started. The loop itself is a stand-in here, a
script of the standard library that speaks to the socket as research/loop.py does; tests/test_research_loop_slow.py runs the
real one."""

import asyncio
import json
import os
import shutil
import sys
import textwrap
import threading
import time
import tomllib
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from agents import librarian, research
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.told import Counting, Told
from corpus import egress as egress_client
from corpus.egress import Egress
from proxy import egress
from proxy import research as route
from server import consent
from server.marks import research_print
from agents import research_report
from server.store import fold, validate
from test_chair_task import Bus

ROOT = Path(__file__).resolve().parent.parent
CFG = tomllib.loads((ROOT / "config" / "egress.toml").read_text())
LONG = "every finite subset of the integers " * 6


class Site:
    def __init__(self):
        self.answers, self.asked = {}, []

    def resolve(self, host, port):
        return ["93.184.216.34"]

    def ask(self, t, address, *, headers, timeout, max_bytes):
        self.asked.append(t.url)
        a = self.answers.get(t.url, (200, {"content-type": "text/plain"}, b"Lemma 3. Every sum-free set ..."))
        if isinstance(a, Exception):
            raise a
        return a


@pytest.fixture(autouse=True)
def no_hook_left():
    token = consent.REFUSED.set(None)
    yield
    consent.REFUSED.reset(token)


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    """The real gateway and its research route, a fake site behind it; the client reads the research token as installed."""
    monkeypatch.setattr(egress, "ROOT", tmp_path)
    for v in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(v, raising=False)
    site = Site()
    gw = egress.Gateway({**CFG, "gateway": {**CFG["gateway"], "log": "egress.jsonl", "cache": "cache"}}, "t", sleep=lambda s: None,
                        server_token="server-token", research_token="research-token")
    monkeypatch.setattr(route, "own_network", lambda ip: False)
    gw.research = route.Research(gw, resolver=site.resolve, ask=site.ask)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), egress.handler_for(gw))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    home = tmp_path / "root"
    (home / "config").mkdir(parents=True)
    (home / "proxy").mkdir()
    shutil.copy(ROOT / "config" / "egress.toml", home / "config" / "egress.toml")
    (home / CFG["gateway"].get("research_token_file", "proxy/.egress-research-token")).write_text("research-token\n")
    monkeypatch.setattr(egress_client, "ROOT", home)
    consent.save({"literature": True, "web_research": True, "experiments": False})
    yield gw, site, Egress(f"http://127.0.0.1:{srv.server_address[1]}", "t")
    srv.shutdown()


def make_task(client=None, *, script=(), cost=0.0, budgets=None, claim=None):
    told = Told(job="jb-1")
    told.cost = cost
    fake = FakeLLM(list(script), Ledger())
    ctx = {"bus": Bus(), "log": lambda *_: None, "llm_for": lambda role: Counting(fake, told, role),
           "online": librarian.Online(egress=client, sandbox_url=""), "budgets": budgets or {"research": {"usd": 2.0, "minutes": 20}}}
    claim = claim or {"id": "c1", "kind": "claim", "prose": "Every set of $n$ integers holds a sum-free subset of more than $n/3$."}
    return research.Task(ctx, claim, "rq-1", told, research.question_of(claim, None)), fake, told


async def mcp(task, method, params=None, token="tk", mid=1):
    async with TestClient(TestServer(task.app(token))) as c:
        body = {"jsonrpc": "2.0", "method": method, **({"id": mid} if mid is not None else {}), **({"params": params} if params else {})}
        r = await c.post("/mcp", json=body, headers={"Authorization": f"Bearer {token}"})
        return r.status, (await r.json() if r.status == 200 else None)


async def tool(task, name, **args):
    status, said = await mcp(task, "tools/call", {"name": name, "arguments": args})
    assert status == 200 and said["result"]["isError"] is False
    (part,) = said["result"]["content"]
    assert part["type"] == "text" and part["text"].strip(), "never an empty answer"
    return part["text"]


# ---- every refusal reaches the model with its reason (plan §4.3 item 8) -------------------------------------------------

@pytest.mark.parametrize("url, reason, words", [
    ("ftp://example.org/a", "scheme", "Only http and https"),
    ("https://example.org:8443/a", "scheme", "ports 80 and 443"),
    ("http://127.0.0.1/a", "address", "may not be reached"),
    ("https://example.org/" + "a" * 600, "url-length", "limit 500, this one 620"),
    ("https://example.org/s?q=" + LONG.strip().replace(" ", "+"), "query-length", "limit 160, this one"),
    ("https://www.google.com/search?q=lemma", "search-page", "Use the search tool"),
    ("https://arxiv.org/abs/2401.12345", "own-route", "use "),
])
async def test_a_refused_page_reaches_the_model_with_its_reason(gateway, url, reason, words):
    gw, site, client = gateway
    task, _, _ = make_task(client)
    text = await tool(task, "fetch_page", url=url)
    assert text.startswith(f"Refused ({reason}), and nothing was read: ") and words in text, text
    assert site.asked == [] and task.fetches[-1]["outcome"] == "refused" and task.fetches[-1]["reason"] == reason
    assert task.fetches[-1].get("possibleSearch") is (True if "?" in url else None)


async def test_the_consent_and_a_zones_lock_reach_the_model_and_the_chair(gateway, tmp_path, monkeypatch):
    gw, site, client = gateway
    task, _, _ = make_task(client)
    said, hook = [], consent.REFUSED.set(lambda c, what: said.append(c))
    try:
        consent.save({"web_research": False})
        text = await tool(task, "fetch_page", url="https://example.org/a")
        assert text.startswith("Refused (consent)") and "→ Web research." in text and said == ["web_research"]
        zone = tmp_path / "zone.toml"
        zone.write_text('[zone]\nname = "the zone"\nlocked_off = ["web_research"]\n')
        monkeypatch.setenv("STEVIN_ZONE", str(zone))
        assert (await tool(task, "fetch_page", url="https://example.org/a")).startswith("Refused (zone)")
    finally:
        consent.REFUSED.reset(hook)
    assert site.asked == []


async def test_a_redirect_a_pause_a_cap_and_the_byte_cap_reach_the_model(gateway):
    gw, site, client = gateway
    task, _, _ = make_task(client)
    site.answers["https://example.org/loop"] = (302, {"location": "/loop"}, b"")
    assert (await tool(task, "fetch_page", url="https://example.org/loop")).startswith("Refused (redirects)")
    site.answers["https://busy.example.org/a"] = (429, {"retry-after": "120"}, b"")
    assert (await tool(task, "fetch_page", url="https://busy.example.org/a")).startswith("Not read: ")
    paused = await tool(task, "fetch_page", url="https://busy.example.org/b")
    assert paused.startswith("Refused (paused)") and "ask again after" in paused
    cap = CFG["services"]["research"]["max_bytes"]
    site.answers["https://example.org/big"] = (200, {"content-type": "text/plain"}, b"x" * (cap + 1))
    big = await tool(task, "fetch_page", url="https://example.org/big")
    assert big.startswith("Refused (too-large)") and f"limit {cap}" in big
    gw.research.svc["max_per_day"] = 0
    try:
        assert (await tool(task, "fetch_page", url="https://example.org/a")).startswith("Refused (capped)")
    finally:
        gw.research.svc["max_per_day"] = 1000


async def test_a_page_is_read_and_a_query_over_the_limit_is_refused_with_its_length(gateway):
    gw, site, client = gateway
    task, _, _ = make_task(client)
    text = await tool(task, "fetch_page", url="https://example.org/notes.txt")
    assert "Lemma 3. Every sum-free set" in text and task.fetches[-1]["outcome"] == "read"
    said = await tool(task, "search", service="zbmath", query=LONG)
    assert "215 characters and at most 160 are sent" in said and "nothing was sent" in said
    assert task.adapter.record[-1]["outcome"] == "refused"
    assert (await tool(task, "search", service="nowhere", query="x")).startswith("Refused: the services are")
    assert (await tool(task, "fetch_page", url=" ")).startswith("Refused: fetch_page needs url")
    assert (await tool(task, "no_such_tool")).startswith("Refused: there is no tool")


# ---- the budget: a target, not a limit (R-50) ------------------------------------------------------------------------------

async def test_at_80_percent_every_answer_says_to_write_up_and_at_100_no_tool_is_offered(gateway):
    gw, site, client = gateway
    task, _, told = make_task(client, cost=1.0)
    assert "Write the report now" not in await tool(task, "fetch_page", url="https://example.org/a")
    told.cost = 1.7
    text = await tool(task, "fetch_page", url="https://example.org/a")
    assert "Lemma 3" in text and "$1.70 of $2.00" in text and "Write the report now" in text
    told.cost = 2.0
    n = len(site.asked)
    text = await tool(task, "fetch_page", url="https://example.org/a")
    assert text.startswith("Refused (budget)") and "Write the report now" in text and len(site.asked) == n
    task2, _, _ = make_task(client, budgets={"research": {"usd": 50.0, "minutes": 0.0001}})
    time.sleep(0.01)
    assert (await tool(task2, "search", service="zbmath", query="sum-free")).startswith("Refused (budget)"), "the minutes count too"


# ---- the socket: who may speak, and what --------------------------------------------------------------------------------

async def test_the_mcp_endpoint_lists_the_tools_and_refuses_a_stranger():
    task, _, _ = make_task()
    status, said = await mcp(task, "initialize", {"protocolVersion": "2025-06-18"})
    assert said["result"]["protocolVersion"] == "2025-06-18" and said["result"]["capabilities"] == {"tools": {}}
    _, said = await mcp(task, "tools/list")
    names = [t["name"] for t in said["result"]["tools"]]
    assert names == ["search", "cites", "fetch_page", "get_paper", "ask_genius", "compare_statements", "run_program"]
    assert all(t["inputSchema"]["type"] == "object" and t["inputSchema"]["required"] for t in said["result"]["tools"])
    assert (await mcp(task, "notifications/initialized", mid=None))[0] == 202
    async with TestClient(TestServer(task.app("tk"))) as c:
        assert (await c.get("/mcp")).status == 405
        assert (await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers={"Authorization": "Bearer no"})).status == 401
        assert (await c.post("/v1/chat/completions", json={"messages": []})).status == 401


async def test_the_relay_counts_each_call_of_the_loop_and_passes_tool_calls_on():
    task, fake, told = make_task(script=[{"match": "find it", "calls": [{"name": "search", "args": {"service": "theorems", "query": "x"}}]},
                                         {"match": "nothing", "reply": ""}])
    tools = [{"type": "function", "function": {"name": "search", "parameters": {"type": "object"}}}]
    async with TestClient(TestServer(task.app("tk"))) as c:
        h = {"Authorization": "Bearer tk"}
        r = await (await c.post("/v1/chat/completions", headers=h, json={"messages": [{"role": "user", "content": "find it"}], "tools": tools})).json()
        (choice,) = r["choices"]
        assert choice["finish_reason"] == "tool_calls" and choice["message"]["tool_calls"][0]["function"]["name"] == "search"
        assert json.loads(choice["message"]["tool_calls"][0]["function"]["arguments"]) == {"service": "theorems", "query": "x"}
        fake.script.append({"match": "write", "reply": "Verdict: not found"})
        r = await (await c.post("/v1/chat/completions", headers=h, json={"messages": [{"role": "user", "content": "write"}]})).json()
        assert r["choices"][0]["message"] == {"role": "assistant", "content": "Verdict: not found"}
    assert told.calls == 2 and [s["tag"] for s in fake.sent] == ["research.loop", "research.loop"] and fake.sent[0]["tools"] == ["search"]


# ---- the gate: the Chair's conversation says why (R-107) ----------------------------------------------------------------

async def test_web_research_off_starts_nothing_and_the_chair_says_so(monkeypatch):
    consent.save({"web_research": False})
    task, fake, told = make_task()
    ctx, bus = task.ctx, task.ctx["bus"]
    out = await research.work(ctx, task.claim, request_id="rq-1", told=told)
    assert out == "not started: web research is off" and fake.sent == []
    notice = [e for e in bus.log if e.get("role") == "notice"]
    assert notice and notice[-1]["component"] == "web_research" and "A research task was not started" in notice[-1]["text"]
    (lit,) = [e for e in bus.log if e["type"] == "literature"]
    assert lit["kind"] == "research" and lit["note"] == out and lit["requestId"] == "rq-1" and lit["counts"]["queries"] == 0


async def test_without_the_install_the_notice_says_how_to_add_it(monkeypatch, tmp_path):
    consent.save({"web_research": True})
    monkeypatch.setattr(research, "PYTHON", tmp_path / "none" / "python")
    task, fake, told = make_task()
    bus = task.ctx["bus"]
    assert await research.work(task.ctx, task.claim, request_id="rq-1", told=told) == "not started: the research loop is not installed"
    (n,) = [e for e in fold(bus.log)["thread"] if e.get("role") == "notice"]
    assert n["install"] == "research" and "./stevinctl setup research" in n["text"] and fake.sent == []


# ---- the loop, a stand-in: the socket, the record, the findings, Stop ---------------------------------------------------

STAND_IN = textwrap.dedent('''
    import json, socket, sys, os, subprocess, time
    task = json.loads(sys.stdin.read())

    def post(path, body):
        s = socket.socket(socket.AF_UNIX); s.connect(task["socket"])
        data = json.dumps(body).encode()
        s.sendall(("POST %s HTTP/1.1\\r\\nHost: driver\\r\\nAuthorization: Bearer %s\\r\\nContent-Type: application/json\\r\\n"
                   "Content-Length: %d\\r\\nConnection: close\\r\\n\\r\\n" % (path, task["token"], len(data))).encode() + data)
        out = b""
        while True:
            b = s.recv(65536)
            if not b: break
            out += b
        return json.loads(out.split(b"\\r\\n\\r\\n", 1)[1])

    if os.environ.get("STAND_IN_SLEEP") or "sleep" in task["question"]:
        child = subprocess.Popen(["sleep", "300"])
        open(task["question"].split()[-1], "w").write(f"{os.getpid()} {child.pid}")
        time.sleep(300)
    said = post("/v1/chat/completions", {"messages": [{"role": "user", "content": "plan: " + task["plan"]}]})
    found = post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "search", "arguments": {"service": "zbmath", "query": "x" * 200}}})
    report = said["choices"][0]["message"]["content"] + "\\n" + found["result"]["content"][0]["text"][:300]
    print(json.dumps({"report": report, "files": ["/final_report.md"], "messages": 3, "tool_calls": 1}))
''')


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    script = tmp_path / "loop.py"
    script.write_text(STAND_IN)
    monkeypatch.setattr(research, "PYTHON", Path(sys.executable))
    monkeypatch.setattr(research, "LOOP", script)
    monkeypatch.setattr(research, "confinement", lambda: ([], ""))
    consent.save({"literature": True, "web_research": True, "experiments": False})
    return script


async def test_a_task_runs_to_its_record_and_checks_the_works_its_report_cites(stand_in, monkeypatch):
    checked = []

    async def check_works(bus, llm, second, claim, ids, online, *, request_id, **kw):
        checked.append((ids, request_id))
        return None, ids, [{"id": i, "outcome": "no passage"} for i in ids]
    monkeypatch.setattr(librarian, "check_works", check_works)
    task, fake, told = make_task(Egress("http://127.0.0.1:9", "t"), script=[
        {"tag": "research.clarify", "reply": "It asks for Erdős's sum-free subset theorem.\nSMALL CASES: none"},
        {"tag": "research.plan", "reply": "1. TheoremSearch: every set of integers has a large sum-free subset."},
        {"match": "plan: 1. TheoremSearch", "reply": "Verdict: stated\nErdős 1965, improved in arXiv:1301.4579v2.\n## Sources\n- arXiv:1301.4579"}])
    bus = task.ctx["bus"]
    out = await research.work(task.ctx, task.claim, request_id="rq-1", told=told)
    assert out == "stated" and checked == [(["1301.4579"], "rq-1")]
    (lit,) = [e for e in bus.log if e["type"] == "literature"]
    assert validate(lit) is None and lit["verdict"] == "stated" and lit["plan"].startswith("1. TheoremSearch")
    assert lit["report"].startswith("Verdict: stated") and "at most 160 are sent" in lit["report"], "the refusal reached the loop"
    assert lit["counts"] == {"queries": 1, "refused": 1, "fetches": 0, "calls": 1}
    assert lit["queries"] == [{"query": "x" * 200, "service": "zbmath", "outcome": "refused", "found": 0, "reason": "length",
                               "limit": 160, "length": 200, "error": "the query has 200 characters and at most 160 are sent"}]
    assert lit["checked"] == [{"id": "1301.4579", "outcome": "no passage"}] and lit["budget"] == {"usd": 2.0, "minutes": 20.0}
    assert [s["tag"] for s in fake.sent] == ["research.clarify", "research.plan", "research.loop"]
    progress = [e["text"] for e in bus.log if e["type"] == "progress" and e.get("lane") == "research"]
    assert progress[:2] == ["clarifying the question with the Genius", "writing the plan"] and any("checking 1 cited work" in p for p in progress)
    row = next(c for c in fold(bus.log)["claims"] if c["id"] == "c1") if any(c["id"] == "c1" for c in fold(bus.log)["claims"]) else None
    assert row is None or row["record"]["literature"][-1]["verdict"] == "stated"


async def test_stop_ends_the_loop_and_what_it_started(stand_in, tmp_path):
    pids = tmp_path / "pids"
    task, _, told = make_task(claim={"id": "c1", "kind": "claim", "prose": f"sleep {pids}"})
    task.question = f"sleep {pids}"
    job = asyncio.create_task(research.loop(task, "", []))
    async with asyncio.timeout(20):
        while not pids.exists() or not pids.read_text().strip():
            await asyncio.sleep(0.05)
    loop_pid, child = map(int, pids.read_text().split())
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job

    def gone(pid):
        try:
            return Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0] == "Z"
        except FileNotFoundError:
            return True
    async with asyncio.timeout(10):
        while not (gone(loop_pid) and gone(child)):
            await asyncio.sleep(0.05)


async def test_a_loop_that_ends_without_a_result_says_how_it_ended(stand_in):
    stand_in.write_text("import sys\nsys.stderr.write('Traceback: ModuleNotFoundError: deepagents\\n')\nsys.exit(3)\n")
    task, _, _ = make_task()
    got = await research.loop(task, "", [])
    assert got["report"] == "" and "exit 3" in got["error"] and "ModuleNotFoundError" in got["error"]


# ---- the record and its small print ------------------------------------------------------------------------------------------

def test_the_report_names_its_works_and_its_verdict():
    rep = "Verdict: related\nSee arXiv:1301.4579v2, https://arxiv.org/abs/math/0601001 and arxiv:1301.4579."
    assert research.cited_arxiv(rep) == ["1301.4579", "math/0601001"] and research.verdict_of(rep) == "related"
    assert research.verdict_of("**Verdict: Not found**") == "not found" and research.verdict_of("no verdict") is None


def test_the_record_is_checked_and_its_small_print_says_what_was_searched():
    base = {"type": "literature", "id": "lt1", "claimId": "c1", "author": "librarian", "requestId": "rq1", "kind": "research",
            "searched": [{"where": "theorems", "query": "q", "hits": 0}, {"where": "fetch", "query": "u", "hits": 0}], "found": [],
            "verdict": "not found", "queries": [{"query": "q", "service": "theorems", "outcome": "answered", "found": 0}],
            "counts": {"queries": 34, "refused": 2, "fetches": 1, "calls": 40}}
    assert validate(base) is None
    assert validate({**base, "verdict": "maybe"}) and validate({**base, "kind": "deep"})
    assert validate({**base, "queries": [{"query": "q", "outcome": "sent"}]}) and validate({**base, "report": "x" * (16 * 2**20 + 1)}) and validate({**base, "report": "x" * 40_001}) is None
    assert validate({"type": "request", "id": "r", "claimId": "c1", "verb": "research", "question": "What is known?"}) is None
    assert validate({"type": "request", "id": "r", "claimId": "c1", "verb": "literature", "question": "What is known?"})
    day = time.strftime("%-d %b", time.localtime(1_800_000_000))
    assert research_print({**base, "t0": 1_800_000_000_000}) == f"research {day} · nothing found · 34 queries"
    assert research_print({**base, "verdict": None, "note": "not started: web research is off"}) == "research not started: web research is off"
    assert research_print({**base, "t0": 1_800_000_000_000, "verdict": "stated", "report": "r"}) == f"research {day} · stated in a work · 34 queries"
    assert validate({**base, "cut": 20_000_000}) is None and validate({**base, "cut": 100}) and validate({**base, "cut": "20000000"})
    assert research_print({**base, "t0": 1_800_000_000_000, "verdict": "stated", "report": "r", "cut": 20_000_000}) == \
        f"research {day} · stated in a work · 34 queries · report cut at 16,777,216 of 20,000,000 characters"


def test_a_report_longer_than_the_store_keeps_says_where_it_was_cut():
    from agents.research_report import REPORT_CHARS, cut_report
    from server.store import OUTPUT_CHARS
    assert 16 * 2**20 == REPORT_CHARS <= OUTPUT_CHARS, "a report may be as long as the largest event a page holds"
    assert cut_report("short") == ("short", 0)
    r, n = cut_report("x" * (REPORT_CHARS + 5))
    assert n == REPORT_CHARS + 5 and len(r) == REPORT_CHARS and r.endswith(f"it was {REPORT_CHARS + 5:,} characters, and {REPORT_CHARS:,} are kept)")
    assert validate({"type": "literature", "id": "lt", "claimId": "c1", "author": "librarian", "requestId": "rq", "kind": "research",
                     "searched": [], "found": [], "report": r, "cut": n}) is None


REPORT = """Verdict: stated

## Relationship with the question

Background [1].

## Bottom line

Alpöge and Furman (2026) claim it [1].

## Chronology and primary-source quotations

August, then November [2].

### Sources
[1] More than two thirds…, Alpöge and Furman, 2026: https://arxiv.org/abs/2608.13637
[2] A note, Someone, 2026: https://example.org
"""


def test_the_bottom_line_comes_first_and_the_summary_is_it_with_the_sources():
    r = research_report.bottom_line_first(REPORT)
    assert r.index("## Bottom line") < r.index("## Relationship") < r.index("## Chronology") < r.index("### Sources")
    assert r.startswith("Verdict: stated\n\n## Bottom line") and sorted(r.split()) == sorted(REPORT.split())
    assert research_report.bottom_line_first(r) == r and research_report.bottom_line_first("Verdict: related\n\nno headings") == "Verdict: related\n\nno headings"
    s = research_report.summary_of(REPORT)
    assert s.startswith("## Bottom line\n\nAlpöge and Furman (2026) claim it [1].") and "[2] A note" in s and "Chronology" not in s
    long = REPORT.replace("[2] A note", "[2] " + "x" * 5000)
    assert research_report.summary_of(long).endswith("x" * 5000 + ", Someone, 2026: https://example.org"), "the sources are never cut"
    assert research_report.summary_of("## Only\n\nthis") == "## Only\n\nthis"


def test_the_chairs_view_of_a_row_carries_the_research_reports_bottom_line():
    from agents.context import row_text
    from test_chair_actions import PAGE, logged
    long = REPORT.replace("[2] A note", "[2] " + "x" * 5000)       # a sources list longer than any former bound
    lit = {"type": "literature", "id": "lt1", "claimId": "c-c", "author": "librarian", "requestId": "rq-r", "kind": "research",
           "searched": [], "found": [], "verdict": "stated", "report": long, "counts": {"queries": 11}, "t0": 1_800_000_000_000}
    evs = logged(PAGE + [{"type": "request", "id": "rq-r", "claimId": "c-c", "verb": "research", "author": "author1", "t0": 1_799_999_999_000}, lit])
    row = next(c for c in fold(evs)["claims"] if c["id"] == "c-c")
    assert row["record"]["literature"][-1]["summary"] == research_report.summary_of(long), "taken from the report when the row is read"
    t = row_text(row)
    assert "research task (stated, 11 queries)" in t and "Alpöge and Furman (2026) claim it" in t and "lt1" in t
    assert "x" * 5000 + ", Someone, 2026: https://example.org" in t, "the Chair reads the sources whole"


@pytest.mark.skipif(not research.confinement()[0], reason="this system lets no user make a network namespace")
def test_the_confinement_has_no_network_but_the_socket():
    argv, _ = research.confinement()
    code = ("import socket\ns = socket.socket()\ns.settimeout(3)\n"
            "try:\n    s.connect(('1.1.1.1', 443)); print('reached')\nexcept OSError as e:\n    print('refused', e.errno)")
    import subprocess
    out = subprocess.run([*argv, sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=30).stdout
    assert out.startswith("refused"), out
    assert os.environ.get("PATH")


def test_a_row_researched_in_vain_stays_open_and_says_so_and_a_tap_on_it_is_done():
    from test_chair_actions import PAGE, logged
    t0 = 1_800_000_000_000
    lit = {"type": "literature", "id": "lt-r", "claimId": "c-c", "author": "librarian", "requestId": "rq-r", "kind": "research",
           "searched": [{"where": "theorems", "query": "q", "hits": 0}], "found": [], "verdict": "not found", "note": None,
           "report": "Verdict: not found", "queries": [], "counts": {"queries": 34, "refused": 0, "fetches": 0, "calls": 40}, "t0": t0}
    evs = logged(PAGE + [{"type": "request", "id": "rq-r", "claimId": "c-c", "verb": "research", "author": "author1", "t0": t0 - 1000}, lit])
    assert all(validate(e) is None for e in evs)
    row = next(c for c in fold(evs)["claims"] if c["id"] == "c-c")
    assert row["marks"] == ["open"] and row["record"]["literature"][-1]["kind"] == "research"
    assert row["record"]["literature"][-1]["counts"]["queries"] == 34 and "report" not in row["record"]["literature"][-1], "the report is behind a tap"
    assert research_print(lit) in row.get("smallPrint", ""), row.get("smallPrint")
    from agents.driver import request_done
    assert request_done({"id": "rq-r", "verb": "research", "t0": t0 - 1000}, row["record"])


def test_a_message_of_text_blocks_reaches_the_model_client_as_text():
    m = {"role": "tool", "tool_call_id": "c1", "content": [{"type": "text", "text": "Refused (length)"}, {"type": "text", "text": "more",
                                                             "cache_control": {"type": "ephemeral"}}, {"type": "image_url", "image_url": {}}]}
    assert research.flat(m) == {"role": "tool", "tool_call_id": "c1", "content": "Refused (length)\n\nmore"}
    assert research.flat({"role": "user", "content": "plain"}) == {"role": "user", "content": "plain"}
